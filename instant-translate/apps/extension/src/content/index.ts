import { DomTranslator, TRANSLATED_ATTRIBUTES, type Unit } from "./dom"
import type { PageContext, PortRequest, PortResponse, RuntimeMessage, TabCommand, TabState } from "../shared/messages"
import { primaryTag } from "../shared/languages"
import { getSettings, hostOf } from "../shared/settings"

/** Parallel requests for the initial page. Text that appears later (menus, dialogs) skips the line. */
const MAX_PARALLEL = 4
/** The first batch is small so the top of the page comes back quickly. */
const FIRST_BATCH = { units: 10, chars: 700 }
const BATCH = { units: 50, chars: 3500 }
const URGENT_BATCH = { units: 40, chars: 3000 }

const isTopFrame = window === window.top

interface Batch {
  unitIds: number[]
  received: Set<number>
  retried: boolean
}

class PageTranslation {
  private readonly dom = new DomTranslator((root) => this.observe(root))
  private observer: MutationObserver | null = null
  private port: chrome.runtime.Port | null = null
  private active = false
  private queue: Unit[] = []
  private urgent: Unit[] = []
  private readonly batches = new Map<number, Batch>()
  private nextBatchId = 1
  private firstBatchSent = false
  /** Units waiting for the same source text; only the first one is sent. */
  private readonly waiting = new Map<string, number[]>()
  /** Translations received on this page, applied synchronously when the same text shows up again. */
  private readonly known = new Map<string, string>()
  private total = 0
  private done = 0
  private error: string | null = null
  private warning: string | undefined
  private urgentScheduled = false
  private stateTimer: ReturnType<typeof setTimeout> | null = null

  get isActive(): boolean {
    return this.active
  }

  state(): TabState {
    if (this.error) return { status: "error", message: this.error }
    if (!this.active) return { status: "idle" }
    const progress = { done: this.done, total: this.total, ...(this.warning ? { warning: this.warning } : {}) }
    if (this.done < this.total) return { status: "translating", ...progress }
    return { status: "translated", ...progress }
  }

  start(): void {
    if (this.active) return
    this.active = true
    this.error = null
    this.warning = undefined
    this.observer = new MutationObserver((records) => this.onMutations(records))
    this.observe(document)
    this.add(this.dom.collect(document.body ?? document.documentElement), false)
    window.addEventListener("scroll", this.onScroll, { passive: true, capture: true })
    this.reportState()
  }

  stop(): void {
    if (!this.active && !this.error) return
    this.active = false
    this.observer?.disconnect()
    this.observer = null
    window.removeEventListener("scroll", this.onScroll, { capture: true })
    this.send({ type: "cancel" })
    this.port?.disconnect()
    this.port = null
    this.queue = []
    this.urgent = []
    this.batches.clear()
    this.waiting.clear()
    this.dom.restore()
    this.total = 0
    this.done = 0
    this.error = null
    this.firstBatchSent = false
    this.reportState()
  }

  private observe(root: Node): void {
    this.observer?.observe(root, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: [...TRANSLATED_ATTRIBUTES, "value"],
    })
  }

  private onMutations(records: MutationRecord[]): void {
    if (!this.active) return
    const units: Unit[] = []
    for (const record of records) {
      if (record.type === "childList") {
        for (const node of Array.from(record.addedNodes)) {
          if (node.isConnected) units.push(...this.dom.collect(node))
        }
      } else if (record.type === "characterData") {
        const text = record.target as Text
        if (text.isConnected && !this.dom.isOwnTextChange(text)) units.push(...this.dom.collect(text, false))
      } else if (record.type === "attributes" && record.attributeName) {
        const el = record.target as Element
        if (!this.dom.isOwnAttributeChange(el, record.attributeName)) {
          units.push(...this.dom.collectAttribute(el, record.attributeName))
        }
      }
    }
    // Mutation callbacks run before the browser paints, so text seen before is replaced without a flash.
    if (units.length) this.add(units, true)
  }

  private add(units: Unit[], urgent: boolean): void {
    const fresh: Unit[] = []
    for (const unit of units) {
      const known = this.known.get(unit.source)
      if (known !== undefined) {
        this.dom.apply(unit.id, known)
        continue
      }
      this.total++
      const same = this.waiting.get(unit.source)
      if (same) {
        same.push(unit.id)
        continue
      }
      this.waiting.set(unit.source, [unit.id])
      fresh.push(unit)
    }
    if (fresh.length === 0) {
      this.reportState()
      return
    }
    if (urgent) {
      this.urgent.push(...fresh)
      if (!this.urgentScheduled) {
        this.urgentScheduled = true
        queueMicrotask(() => {
          this.urgentScheduled = false
          this.pump()
        })
      }
    } else {
      this.queue.push(...fresh)
      this.prioritize()
      this.pump()
    }
    this.reportState()
  }

  /** Orders queued text by distance from the viewport: visible first, then below, then above, then hidden. */
  private prioritize(): void {
    const height = window.innerHeight
    const rank = new Map<Unit, number>()
    this.queue.forEach((unit, order) => {
      const rect = unit.anchor.getBoundingClientRect()
      let value: number
      if (!unit.anchor.isConnected || (rect.width === 0 && rect.height === 0)) value = 4e9 + order
      else if (rect.bottom <= 0) value = 2e9 - rect.bottom
      else value = Math.max(0, rect.top) + (rect.top < height ? 0 : 1e6)
      rank.set(unit, value)
    })
    this.queue.sort((a, b) => rank.get(a)! - rank.get(b)!)
  }

  private scrollTimer: ReturnType<typeof setTimeout> | null = null
  private readonly onScroll = () => {
    if (this.scrollTimer || this.queue.length === 0) return
    this.scrollTimer = setTimeout(() => {
      this.scrollTimer = null
      this.prioritize()
    }, 150)
  }

  private pump(): void {
    if (!this.active) return
    while (this.urgent.length) this.dispatch(this.take(this.urgent, URGENT_BATCH))
    while (this.queue.length && this.batches.size < MAX_PARALLEL) {
      const limits = this.firstBatchSent ? BATCH : FIRST_BATCH
      this.firstBatchSent = true
      this.dispatch(this.take(this.queue, limits))
    }
  }

  private take(from: Unit[], limits: { units: number; chars: number }): Unit[] {
    let chars = 0
    let count = 0
    while (count < from.length && count < limits.units) {
      chars += from[count]!.source.length
      if (count > 0 && chars > limits.chars) break
      count++
    }
    return from.splice(0, count)
  }

  private dispatch(units: Unit[]): void {
    if (units.length === 0) return
    const batchId = this.nextBatchId++
    this.batches.set(batchId, { unitIds: units.map((u) => u.id), received: new Set(), retried: false })
    this.sendBatch(batchId, units)
  }

  private sendBatch(batchId: number, units: Unit[]): void {
    this.send({
      type: "translate",
      batchId,
      segments: units.map((u) => ({ id: u.id, text: u.source })),
      context: pageContext(),
    })
  }

  private connect(): chrome.runtime.Port {
    const port = chrome.runtime.connect({ name: "translate" })
    port.onMessage.addListener((message: PortResponse) => this.onResponse(message))
    port.onDisconnect.addListener(() => {
      if (this.port !== port) return
      this.port = null
      // The service worker restarted: send unfinished batches again, once.
      if (this.active) this.retryOpenBatches()
    })
    return port
  }

  private send(request: PortRequest): void {
    if (request.type === "cancel" && !this.port) return
    this.port ??= this.connect()
    try {
      this.port.postMessage(request)
    } catch {
      this.port = null
    }
  }

  private retryOpenBatches(): void {
    for (const [batchId, batch] of this.batches) {
      const units = batch.unitIds.filter((id) => !batch.received.has(id)).flatMap((id) => this.dom.unit(id) ?? [])
      if (batch.retried || units.length === 0) {
        this.finishBatch(batchId)
      } else {
        batch.retried = true
        this.sendBatch(batchId, units)
      }
    }
  }

  private onResponse(message: PortResponse): void {
    if (!this.active) return
    const batch = this.batches.get(message.batchId)
    if (!batch) return
    if (message.type === "segment") {
      batch.received.add(message.id)
      const unit = this.dom.unit(message.id)
      if (!unit) return
      this.known.set(unit.source, message.text)
      const ids = this.waiting.get(unit.source) ?? [unit.id]
      this.waiting.delete(unit.source)
      for (const id of ids) {
        this.dom.apply(id, message.text)
        this.done++
      }
      this.reportState()
    } else if (message.type === "done") {
      const missing = batch.unitIds.filter((id) => !batch.received.has(id))
      if (missing.length && !batch.retried) {
        // The model skipped some lines; ask once more for just those.
        batch.retried = true
        const units = missing.flatMap((id) => this.dom.unit(id) ?? [])
        if (units.length) {
          this.sendBatch(message.batchId, units)
          return
        }
      }
      this.finishBatch(message.batchId)
    } else if (message.type === "error") {
      this.finishBatch(message.batchId)
      if (message.fatal) {
        this.stop()
        this.error = message.message
      } else {
        this.warning = message.message
      }
      this.reportState()
    }
  }

  /** Gives up on whatever a batch did not translate and moves on to the next one. */
  private finishBatch(batchId: number): void {
    const batch = this.batches.get(batchId)
    if (!batch) return
    this.batches.delete(batchId)
    for (const id of batch.unitIds) {
      if (batch.received.has(id)) continue
      const unit = this.dom.unit(id)
      if (unit) {
        const ids = this.waiting.get(unit.source) ?? [id]
        this.waiting.delete(unit.source)
        for (const waitingId of ids) this.dom.forget(waitingId)
        this.done += ids.length
      }
    }
    this.reportState()
    this.pump()
  }

  /** Sends progress to the toolbar badge and an open popup, at most every 150ms. */
  private reportState(): void {
    if (!isTopFrame || this.stateTimer) return
    this.stateTimer = setTimeout(() => {
      this.stateTimer = null
      const message: RuntimeMessage = { type: "state", state: this.state() }
      chrome.runtime.sendMessage(message).catch(() => undefined)
    }, 150)
  }
}

function pageContext(): PageContext {
  const top = (() => {
    try {
      return window.top?.location.href ?? location.href
    } catch {
      return location.href
    }
  })()
  const url = new URL(top)
  return {
    title: document.title,
    // Only the address without query or fragment, which can hold personal data.
    url: url.origin + url.pathname,
    sourceLanguage: document.documentElement.lang,
    description: document.querySelector<HTMLMetaElement>('meta[name="description"]')?.content?.slice(0, 300) ?? "",
  }
}

async function detectLanguage(): Promise<string> {
  const declared = primaryTag(document.documentElement.lang)
  if (declared) return declared
  const sample = (document.body?.innerText ?? "").slice(0, 3000)
  if (!sample.trim()) return ""
  const result = await chrome.i18n.detectLanguage(sample).catch(() => null)
  const best = result?.languages.sort((a, b) => b.percentage - a.percentage)[0]
  return best && result?.isReliable ? primaryTag(best.language) : ""
}

async function shouldTranslateAutomatically(): Promise<boolean> {
  const settings = await getSettings()
  const host = hostOf(isTopFrame ? location.href : document.referrer || location.href)
  if (!host || settings.neverTranslate.includes(host)) return false
  if (settings.alwaysTranslate.includes(host)) return true
  if (settings.autoTranslate !== "foreign") return false
  const language = await detectLanguage()
  return language !== "" && language !== settings.targetLanguage
}

const page = new PageTranslation()

chrome.runtime.onMessage.addListener((command: TabCommand, _sender, sendResponse) => {
  if (command.type === "translate") page.start()
  else if (command.type === "restore") page.stop()
  else if (command.type === "toggle") {
    if (page.isActive) page.stop()
    else page.start()
  }
  sendResponse(page.state())
  return false
})

void shouldTranslateAutomatically().then((yes) => {
  if (yes) page.start()
})
