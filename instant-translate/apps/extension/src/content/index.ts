import { chromeTranslatorAvailability, detectWithChrome, translateWithChrome } from "./chrome-translator"
import { DomTranslator, TRANSLATED_ATTRIBUTES, type Unit } from "./dom"
import type {
  EngineInUse,
  PageContext,
  PortRequest,
  PortResponse,
  RuntimeMessage,
  TabCommand,
  TabState,
} from "../shared/messages"
import { languageName, primaryTag } from "../shared/languages"
import { getApiKey, getSettings, hostOf } from "../shared/settings"

/**
 * Two lanes:
 * - quick: text on screen when translation starts, and menus, dialogs and tooltips as they appear.
 *   Small batches spread across parallel requests, so everything visible streams in at once.
 * - normal: the rest of the page, nearest to the viewport first, in batches that grow as it goes.
 */
const QUICK = { parallel: 6, units: 8, chars: 500 }
const NORMAL_PARALLEL = 4
/** Batch sizes for the normal lane: the first ones are small so text just below the fold is quick. */
const NORMAL_SIZES = [
  { units: 12, chars: 900 },
  { units: 20, chars: 1500 },
  { units: 30, chars: 2400 },
  { units: 50, chars: 3500 },
]
const KNOWN_LIMIT = 5000
/** Text the page rewrites more often than this is left alone (clocks, "3 seconds ago", live search). */
const CHURN = { changes: 4, windowMs: 10_000 }

const isTopFrame = window === window.top

type Lane = "quick" | "normal"

interface Batch {
  lane: Lane
  unitIds: number[]
  received: Set<number>
  retried: boolean
}

class PageTranslation {
  private readonly dom = new DomTranslator(
    (root) => this.observe(root),
    (el) => chrome.dom?.openOrClosedShadowRoot?.(el as HTMLElement) ?? el.shadowRoot,
  )
  private observer: MutationObserver | null = null
  private port: chrome.runtime.Port | null = null
  private active = false
  private starting = false
  private engine: EngineInUse = "claude"
  private source = ""
  private target = ""
  private readonly localControllers = new Set<AbortController>()
  private readonly queues: Record<Lane, Unit[]> = { quick: [], normal: [] }
  private readonly inflight: Record<Lane, number> = { quick: 0, normal: 0 }
  private readonly batches = new Map<number, Batch>()
  private nextBatchId = 1
  private normalBatchesSent = 0
  /** Lowered after rate limits, raised again as requests succeed. */
  private parallelScale = 1
  private pausedUntil = 0
  private failures = 0
  private resumeTimer: ReturnType<typeof setTimeout> | null = null
  /** Units waiting for the same source text; only the first one is sent. */
  private readonly waiting = new Map<string, number[]>()
  /** Translations known on this page, applied synchronously when the same text shows up again. */
  private readonly known = new Map<string, string>()
  private readonly churn = new WeakMap<Node, { count: number; since: number }>()
  private total = 0
  private done = 0
  private error: string | null = null
  private warning: string | undefined
  private scheduled = false
  private prioritizeTimer: ReturnType<typeof setTimeout> | null = null
  private stateTimer: ReturnType<typeof setTimeout> | null = null
  private housekeeping: ReturnType<typeof setInterval> | null = null

  get isActive(): boolean {
    return this.active
  }

  state(): TabState {
    if (this.error) return { status: "error", message: this.error }
    if (!this.active) return { status: "idle" }
    const progress = {
      done: this.done,
      total: this.total,
      engine: this.engine,
      ...(this.warning ? { warning: this.warning } : {}),
    }
    if (this.done < this.total) return { status: "translating", ...progress }
    return { status: "translated", ...progress }
  }

  async start(): Promise<void> {
    if (this.active || this.starting) return
    this.starting = true
    this.error = null
    this.warning = undefined
    try {
      const choice = await this.chooseEngine()
      if (typeof choice !== "string") {
        this.error = choice.error
        this.reportState()
        return
      }
      this.engine = choice
    } finally {
      this.starting = false
    }
    this.active = true
    // Open the connection first so the service worker starts up while the page is being read.
    // With Chrome's translator it still serves translations saved for this site.
    this.send({ type: "preload", host: hostOf(topUrl()) })
    this.observer = new MutationObserver((records) => this.onMutations(records))
    this.observe(document)
    this.add(this.dom.collect(document.body ?? document.documentElement))
    window.addEventListener("scroll", this.onScroll, { passive: true, capture: true })
    this.housekeeping = setInterval(() => this.tidy(), 20_000)
    this.reportState()
  }

  /** Chrome's on-device translator when it supports the language pair, otherwise Claude if a key is set. */
  private async chooseEngine(): Promise<EngineInUse | { error: string }> {
    const [settings, apiKey] = await Promise.all([getSettings(), getApiKey()])
    this.target = settings.targetLanguage
    if (settings.engine === "claude") {
      return apiKey ? "claude" : { error: "Add your Claude API key in Settings to translate with Claude." }
    }
    this.source = await detectLanguage()
    const target = languageName(settings.targetLanguage)
    if (this.source === settings.targetLanguage) {
      return apiKey ? "claude" : { error: `This page says it's already in ${target}.` }
    }
    const availability = await chromeTranslatorAvailability(this.source, settings.targetLanguage)
    if (availability === "available") return "chrome"
    if (apiKey) return "claude"
    const source = this.source ? languageName(this.source) : "this page's language"
    if (availability === "downloadable" || availability === "downloading") {
      return { error: `Chrome needs to download its ${source} language pack. Select Translate page in the toolbar popup.` }
    }
    return {
      error: `Chrome's built-in translator can't translate ${source} into ${target} here (it needs Chrome 138 or later on a desktop computer). Add a Claude API key in Settings to use Claude instead.`,
    }
  }

  stop(): void {
    if (!this.active && !this.error) return
    this.active = false
    for (const controller of this.localControllers) controller.abort()
    this.localControllers.clear()
    this.observer?.disconnect()
    this.observer = null
    window.removeEventListener("scroll", this.onScroll, { capture: true })
    if (this.housekeeping) clearInterval(this.housekeeping)
    if (this.resumeTimer) clearTimeout(this.resumeTimer)
    this.housekeeping = this.resumeTimer = null
    this.send({ type: "cancel" })
    this.port?.disconnect()
    this.port = null
    this.queues.quick = []
    this.queues.normal = []
    this.inflight.quick = this.inflight.normal = 0
    this.batches.clear()
    this.waiting.clear()
    this.dom.restore()
    this.total = this.done = 0
    this.normalBatchesSent = this.failures = 0
    this.parallelScale = 1
    this.pausedUntil = 0
    this.error = null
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
        if (text.isConnected && !this.dom.isOwnTextChange(text) && !this.churning(text)) {
          units.push(...this.dom.collect(text, false))
        }
      } else if (record.type === "attributes" && record.attributeName) {
        const el = record.target as Element
        if (!this.dom.isOwnAttributeChange(el, record.attributeName) && !this.churning(el)) {
          units.push(...this.dom.collectAttribute(el, record.attributeName))
        }
      }
    }
    // Mutation callbacks run before the browser paints, so text seen before is replaced without a flash.
    if (units.length) this.add(units)
  }

  private churning(node: Node): boolean {
    const now = Date.now()
    const entry = this.churn.get(node)
    if (!entry || now - entry.since > CHURN.windowMs) {
      this.churn.set(node, { count: 1, since: now })
      return false
    }
    entry.count++
    return entry.count > CHURN.changes
  }

  /** Applies known text at once; queues the rest, visible text in the quick lane. */
  private add(units: Unit[]): void {
    let addedNormal = false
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
      if (isOnScreen(unit)) {
        this.queues.quick.push(unit)
      } else {
        this.queues.normal.push(unit)
        addedNormal = true
      }
    }
    if (addedNormal) this.schedulePrioritize()
    this.schedulePump()
    this.reportState()
  }

  private schedulePump(): void {
    if (this.scheduled) return
    this.scheduled = true
    queueMicrotask(() => {
      this.scheduled = false
      this.pump()
    })
  }

  private schedulePrioritize(): void {
    // The first ordering happens right away; later ones (busy single-page apps) are coalesced.
    if (this.normalBatchesSent === 0) {
      this.prioritize()
      return
    }
    this.prioritizeTimer ??= setTimeout(() => {
      this.prioritizeTimer = null
      this.prioritize()
    }, 150)
  }

  /** Orders the normal lane by distance from the viewport: below first, then above, then hidden. */
  private prioritize(): void {
    const height = window.innerHeight
    const rank = new Map<Unit, number>()
    this.queues.normal.forEach((unit, order) => {
      const rect = this.locate(unit)
      if (!rect) {
        rank.set(unit, 4e9 + order)
        return
      }
      if (rect.bottom <= 0) rank.set(unit, 2e9 - rect.bottom)
      else rank.set(unit, Math.max(0, rect.top) + (rect.top < height ? 0 : 1e6))
    })
    this.queues.normal.sort((a, b) => rank.get(a)! - rank.get(b)!)
  }

  /** Where a unit, or a re-rendered copy of it waiting for the same text, is on the page. */
  private locate(unit: Unit): DOMRect | null {
    const rect = rectOf(unit)
    if (rect) return rect
    for (const id of this.waiting.get(unit.source) ?? []) {
      const twin = this.dom.unit(id)
      const twinRect = twin && rectOf(twin)
      if (twinRect) return twinRect
    }
    return null
  }

  private scrollTimer: ReturnType<typeof setTimeout> | null = null
  private readonly onScroll = () => {
    if (this.scrollTimer || this.queues.normal.length === 0) return
    this.scrollTimer = setTimeout(() => {
      this.scrollTimer = null
      // Text that scrolled into view moves to the quick lane.
      const visible = this.queues.normal.filter(isOnScreen)
      if (visible.length) {
        this.queues.normal = this.queues.normal.filter((u) => !visible.includes(u))
        this.queues.quick.push(...visible)
      }
      this.prioritize()
      this.pump()
    }, 120)
  }

  private limit(lane: Lane): number {
    const base = lane === "quick" ? QUICK.parallel : NORMAL_PARALLEL
    return Math.max(1, Math.floor(base * this.parallelScale))
  }

  private pump(): void {
    if (!this.active) return
    const wait = this.pausedUntil - Date.now()
    if (wait > 0) {
      this.resumeTimer ??= setTimeout(() => {
        this.resumeTimer = null
        this.pump()
      }, wait)
      return
    }
    // Quick batches are kept small and spread over every free slot.
    while (this.queues.quick.length && this.inflight.quick < this.limit("quick") && !this.paused()) {
      const free = this.limit("quick") - this.inflight.quick
      const perBatch = Math.max(1, Math.min(QUICK.units, Math.ceil(this.queues.quick.length / free)))
      this.dispatch("quick", this.take(this.queues.quick, { units: perBatch, chars: QUICK.chars }))
    }
    while (this.queues.normal.length && this.inflight.normal < this.limit("normal") && !this.paused()) {
      const size = NORMAL_SIZES[Math.min(this.normalBatchesSent, NORMAL_SIZES.length - 1)]!
      this.normalBatchesSent++
      this.dispatch("normal", this.take(this.queues.normal, size))
    }
  }

  private paused(): boolean {
    return Date.now() < this.pausedUntil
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

  private dispatch(lane: Lane, units: Unit[]): void {
    if (units.length === 0) return
    const batchId = this.nextBatchId++
    this.batches.set(batchId, { lane, unitIds: units.map((u) => u.id), received: new Set(), retried: false })
    this.inflight[lane]++
    this.sendBatch(batchId, units, false)
  }

  private sendBatch(batchId: number, units: Unit[], retry: boolean): void {
    if (this.engine === "chrome") {
      void this.translateLocally(batchId, units)
      return
    }
    const batch = this.batches.get(batchId)
    this.send({
      type: "translate",
      batchId,
      lane: batch?.lane ?? "normal",
      retry,
      segments: units.map((u) => ({ id: u.id, text: u.source, ...(u.hint ? { hint: u.hint } : {}) })),
      context: pageContext(),
    })
  }

  /** Runs a batch through Chrome's on-device translator, reporting like the Claude stream does. */
  private async translateLocally(batchId: number, units: Unit[]): Promise<void> {
    const controller = new AbortController()
    this.localControllers.add(controller)
    try {
      await translateWithChrome(
        units.map((u) => ({ id: u.id, text: u.source })),
        this.source,
        this.target,
        controller.signal,
        (segment, text) => this.onResponse({ type: "segment", batchId, id: segment.id, text, cached: false }),
      )
      if (!controller.signal.aborted) this.onResponse({ type: "done", batchId })
    } catch (error) {
      if (controller.signal.aborted) return
      const message = `Chrome's translator failed: ${error instanceof Error ? error.message : String(error)}`
      this.onResponse({ type: "error", batchId, message, fatal: false, retryable: false })
    } finally {
      this.localControllers.delete(controller)
    }
  }

  private connect(): chrome.runtime.Port {
    const port = chrome.runtime.connect({ name: "translate" })
    port.onMessage.addListener((message: PortResponse) => this.onResponse(message))
    port.onDisconnect.addListener(() => {
      if (this.port !== port) return
      this.port = null
      // The service worker restarted: send unfinished batches again.
      if (this.active) this.requeueOpenBatches()
    })
    return port
  }

  private send(request: PortRequest): void {
    if (request.type === "cancel" && !this.port) return
    try {
      this.port ??= this.connect()
      this.port.postMessage(request)
    } catch {
      // The extension was reloaded or the worker is gone. Try again shortly.
      this.port = null
      if (this.active && request.type === "translate") {
        this.backOff()
        this.requeueOpenBatches()
      }
    }
  }

  /** Puts unfinished batches back at the front of their lanes. */
  private requeueOpenBatches(): void {
    for (const batchId of [...this.batches.keys()]) this.requeueBatch(batchId)
    this.schedulePump()
  }

  private requeueBatch(batchId: number): void {
    const batch = this.batches.get(batchId)
    if (!batch) return
    this.batches.delete(batchId)
    this.inflight[batch.lane] = Math.max(0, this.inflight[batch.lane] - 1)
    const units = batch.unitIds.filter((id) => !batch.received.has(id)).flatMap((id) => this.dom.unit(id) ?? [])
    this.queues[batch.lane].unshift(...units)
  }

  /** Pauses new requests and lowers parallelism after a rate limit or connection failure. */
  private backOff(): void {
    this.failures++
    this.parallelScale = Math.max(0.25, this.parallelScale / 2)
    this.pausedUntil = Date.now() + Math.min(30_000, 1000 * 2 ** (this.failures - 1))
  }

  private onResponse(message: PortResponse): void {
    if (!this.active) return
    if (message.type === "preloaded") {
      for (const [source, text] of message.entries) this.learn(source, text)
      this.applyKnownQueued()
      return
    }
    const batch = this.batches.get(message.batchId)
    if (!batch) return
    if (message.type === "partial") {
      this.dom.applyPartial(message.id, message.text)
    } else if (message.type === "segment") {
      batch.received.add(message.id)
      const unit = this.dom.unit(message.id)
      if (!unit) return
      this.learn(unit.source, message.text)
      const ids = this.waiting.get(unit.source) ?? [unit.id]
      this.waiting.delete(unit.source)
      for (const id of ids) {
        this.dom.apply(id, message.text)
        this.done++
      }
      this.reportState()
    } else if (message.type === "done") {
      this.failures = 0
      this.parallelScale = Math.min(1, this.parallelScale * 2)
      const missing = batch.unitIds.filter((id) => !batch.received.has(id))
      if (missing.length && !batch.retried) {
        // The model skipped some lines or broke their placeholders; ask once more for just those.
        batch.retried = true
        const units = missing.flatMap((id) => this.dom.unit(id) ?? [])
        if (units.length) {
          this.sendBatch(message.batchId, units, true)
          return
        }
      }
      this.finishBatch(message.batchId)
    } else if (message.type === "error") {
      if (message.fatal) {
        this.stop()
        this.error = message.message
      } else if (message.retryable && this.failures < 6) {
        this.warning = message.message
        this.requeueBatch(message.batchId)
        this.backOff()
        this.schedulePump()
      } else {
        this.warning = message.message
        this.finishBatch(message.batchId)
      }
      this.reportState()
    }
  }

  private learn(source: string, text: string): void {
    this.known.delete(source)
    this.known.set(source, text)
    if (this.known.size > KNOWN_LIMIT) this.known.delete(this.known.keys().next().value!)
  }

  /** Applies preloaded translations to text still waiting in the queues. */
  private applyKnownQueued(): void {
    for (const lane of ["quick", "normal"] as const) {
      this.queues[lane] = this.queues[lane].filter((unit) => {
        const text = this.known.get(unit.source)
        if (text === undefined) return true
        const ids = this.waiting.get(unit.source) ?? [unit.id]
        this.waiting.delete(unit.source)
        for (const id of ids) {
          this.dom.apply(id, text)
          this.done++
        }
        return false
      })
    }
    this.reportState()
  }

  /** Gives up on whatever a batch did not translate and moves on to the next one. */
  private finishBatch(batchId: number): void {
    const batch = this.batches.get(batchId)
    if (!batch) return
    this.batches.delete(batchId)
    this.inflight[batch.lane] = Math.max(0, this.inflight[batch.lane] - 1)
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

  /** Keeps the service worker awake while there is work, and drops references to removed nodes. */
  private tidy(): void {
    if (!this.active) return
    if (this.batches.size || document.visibilityState === "visible") this.send({ type: "ping" })
    this.dom.prune()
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

/** The box of a unit's text (not its whole container), or null when it isn't rendered. */
function rectOf(unit: Unit): DOMRect | null {
  const el = unit.anchor
  if (!el.isConnected) return null
  if (typeof el.checkVisibility === "function" && !el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) {
    return null
  }
  let rect: DOMRect
  const first = unit.kind === "text" ? unit.snapshot.keys().next().value : undefined
  if (first?.isConnected) {
    const range = document.createRange()
    range.selectNodeContents(first)
    rect = range.getBoundingClientRect()
  } else {
    rect = el.getBoundingClientRect()
  }
  return rect.width === 0 && rect.height === 0 ? null : rect
}

function isOnScreen(unit: Unit): boolean {
  const rect = rectOf(unit)
  return !!rect && rect.bottom > 0 && rect.top < window.innerHeight && rect.right > 0 && rect.left < window.innerWidth
}

function topUrl(): string {
  try {
    return window.top?.location.href ?? location.href
  } catch {
    return document.referrer || location.href
  }
}

function pageContext(): PageContext {
  const url = new URL(topUrl())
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
  const onDevice = primaryTag(await detectWithChrome(sample))
  if (onDevice) return onDevice
  const result = await chrome.i18n.detectLanguage(sample).catch(() => null)
  const best = result?.languages.sort((a, b) => b.percentage - a.percentage)[0]
  return best && result?.isReliable ? primaryTag(best.language) : ""
}

/** Frames smaller than this (ads, trackers, hidden helpers) are not translated. */
function isTinyFrame(): boolean {
  return !isTopFrame && window.innerWidth * window.innerHeight < 200 * 120
}

async function shouldTranslateAutomatically(): Promise<boolean> {
  if (isTinyFrame()) return false
  const settings = await getSettings()
  const host = hostOf(topUrl())
  if (!host || settings.neverTranslate.includes(host)) return false
  if (settings.alwaysTranslate.includes(host)) return true
  if (settings.autoTranslate !== "foreign") return false
  const language = await detectLanguage()
  return language !== "" && language !== settings.targetLanguage
}

const page = new PageTranslation()

chrome.runtime.onMessage.addListener((command: TabCommand, _sender, sendResponse) => {
  if (command.type === "getLanguage") {
    void detectLanguage().then(sendResponse)
    return true
  }
  let starting: Promise<void> = Promise.resolve()
  if (command.type === "translate" && !isTinyFrame()) starting = page.start()
  else if (command.type === "restore") page.stop()
  else if (command.type === "toggle") {
    if (page.isActive) page.stop()
    else if (!isTinyFrame()) starting = page.start()
  }
  void starting.then(() => sendResponse(page.state()))
  return true
})

void shouldTranslateAutomatically().then((yes) => {
  if (yes) void page.start()
})
