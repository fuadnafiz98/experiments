import { chromeTranslatorAvailability, detectWithChrome, extensionTranslatorAvailability, prepareChromeTranslator, translateWithChrome, unlockChromeTranslator, useExtensionTranslator } from "./chrome-translator"
import { claimPage, googleTranslated, releasePage } from "./chrome-translate-guard"
import { DomTranslator, TRANSLATED_ATTRIBUTES, type Unit } from "./dom"
import { adapt, template } from "./numbers"
import { pieces } from "./sentences"
import type {
  EngineInUse,
  PageContext,
  PortRequest,
  PortResponse,
  RuntimeMessage,
  Segment,
  TabCommand,
  TabState,
} from "../shared/messages"
import { languageName, primaryTag } from "../shared/languages"
import { getApiKey, getSettings, hostOf } from "../shared/settings"

/**
 * Two lanes:
 * - quick: text on screen, and menus, dialogs and tooltips as they appear. Small batches spread
 *   across parallel requests, so everything visible streams in at once.
 * - normal: the rest of the page, nearest to the viewport first, in batches that grow as it goes.
 *
 * Where text is on the page comes from IntersectionObservers, which the browser answers once per
 * frame for all elements together. Measuring elements one by one would force a layout for each,
 * which freezes dense pages.
 */
/**
 * Claude's output speed per request is the limit, so text on screen is spread over many requests.
 * Chrome's translator runs on this computer one call at a time, so fewer, larger batches suit it.
 */
const QUICK = {
  claude: { parallel: 20, units: 6, chars: 600 },
  // Up to 24 texts a call, so a menu or section that just opened changes language in one step,
  // not in waves that rewrap it several times.
  chrome: { parallel: 6, units: 24, chars: 900 },
}
/** Claude's API speaks HTTP/2, so many requests share one connection; Chrome's translator is one model. */
/**
 * Chrome's translator runs one call at a time and orders its own queue (text on screen, then the
 * rest of the page, then hidden text), so every batch goes to it at once: a limit here would let
 * batches waiting on hidden text hold back visible text.
 */
const NORMAL_PARALLEL = { claude: 16, chrome: 10_000 }
/**
 * Claude writes a few hundred characters a second per request, so a long paragraph on screen is
 * sent as runs of sentences of about this size, in parallel, each with the whole paragraph as
 * context. It then shows as fast as a short one.
 */
const PIECE_CHARS = 160
/** Batch sizes for the normal lane: the first ones are small so text just below the fold is quick. */
const NORMAL_SIZES = [
  { units: 12, chars: 900 },
  { units: 20, chars: 1500 },
  { units: 30, chars: 2400 },
  { units: 50, chars: 3500 },
]
/** Order of the normal lane: near the screen, then below it, above it, and hidden text last. */
const TIER = { near: 0, below: 1, above: 2, hidden: 3 }
/** "Near" is within one and a half screens above or below. */
const NEAR_MARGIN = "150% 0px 150% 0px"
/**
 * Text the observers haven't placed by then goes in page order. A tab in the background gets no
 * observer callbacks, so there it waits only briefly; a visible page may take a while to render.
 */
const PLACE_TIMEOUT_MS = { visible: 1500, hidden: 100 }
const KNOWN_LIMIT = 5000
/** Text the page rewrites more often than this is left alone (clocks, "3 seconds ago", live search). */
const CHURN = { changes: 4, windowMs: 10_000 }
/** How long writes wait for React or Vue to take over a server-rendered page. */
const HYDRATION = { pollMs: 40, maxMs: 8000, notStartedMs: 3000 }
const LOOKUP_TIMEOUT_MS = 250

const isTopFrame = window === window.top
/** Events that count as a click for Chrome; touch counts on release, so pointerup is here too. */
const UNLOCK_EVENTS = ["pointerdown", "pointerup", "keydown"] as const

type Lane = "quick" | "normal"

interface Batch {
  lane: Lane
  unitIds: number[]
  received: Set<number>
  retried: boolean
}

/** A long paragraph sent as pieces; `texts` fills in as they come back. */
interface Pieces {
  unit: Unit
  sources: string[]
  texts: (string | undefined)[]
  ids: number[]
}

class PageTranslation {
  private readonly dom = new DomTranslator(
    (root) => this.observe(root),
    (el) => (extensionAlive() ? chrome.dom?.openOrClosedShadowRoot?.(el as HTMLElement) : null) ?? el.shadowRoot,
  )
  private observer: MutationObserver | null = null
  private readonly onScreen = new IntersectionObserver((entries) => this.onIntersect(entries, false))
  private readonly nearScreen = new IntersectionObserver((entries) => this.onIntersect(entries, true), {
    rootMargin: NEAR_MARGIN,
  })
  private port: chrome.runtime.Port | null = null
  private googleWatch: MutationObserver | null = null
  private quickUnsorted = false
  private active = false
  private starting = false
  private engine: EngineInUse = "claude"
  private source = ""
  private target = ""
  /** With Claude: Chrome's translator shows a first draft while Claude works. */
  private preview = false
  private readonly localControllers = new Set<AbortController>()
  private readonly queues: Record<Lane, Unit[]> = { quick: [], normal: [] }
  /** Units read but not yet placed by the observers. */
  private unplaced: Unit[] = []
  private placeTimer: ReturnType<typeof setTimeout> | null = null
  /** The queued unit for each source text, and where it is. */
  private readonly queued = new Map<string, Unit>()
  private readonly laneOf = new Map<Unit, Lane | "unplaced">()
  private readonly tier = new Map<Unit, number>()
  /** Distance from the top of the screen when last reported, to order text near it. */
  private readonly position = new Map<Unit, number>()
  private readonly order = new Map<Unit, number>()
  private nextOrder = 0
  private normalUnsorted = false
  /** Elements being observed, with the units (queued or waiting for the same text) they hold. */
  private readonly watched = new Map<Element, Set<Unit>>()
  private readonly inflight: Record<Lane, number> = { quick: 0, normal: 0 }
  private readonly batches = new Map<number, Batch>()
  private nextBatchId = 1
  /** Piece ids (negative, so they never match a unit) and the paragraph each belongs to. */
  private readonly pieceOf = new Map<number, Pieces>()
  private nextPieceId = -1
  private normalBatchesSent = 0
  /** Lowered after rate limits, raised again as requests succeed. */
  private parallelScale = 1
  private pausedUntil = 0
  private failures = 0
  private resumeTimer: ReturnType<typeof setTimeout> | null = null
  /**
   * Units waiting for the same text, or text that differs only in its numbers; only the first one
   * is sent, and the others take its translation with their own numbers.
   */
  private readonly waiting = new Map<string, number[]>()
  /** Translations known on this page, applied synchronously when the same text shows up again. */
  private readonly known = new Map<string, { numbers: string[]; text: string }>()
  /** Each unit's key in `waiting`, `queued` and `known`. */
  private readonly keys = new WeakMap<Unit, string>()
  /** The lane each sent key went out in. */
  private readonly sentLane = new Map<string, Lane>()
  /** First drafts shown, by unit id, kept if Claude can't translate the unit. */
  private readonly drafts = new Map<number, string>()
  private readonly lookups = new Map<number, (entries: [number, string][]) => void>()
  private readonly churn = new WeakMap<Node, { count: number; since: number }>()
  /** False while a framework is taking over the page; writes wait in `held` until then. */
  private writesOpen = true
  private held: (() => void)[] = []
  private total = 0
  private done = 0
  private error: string | null = null
  /** Waiting for a click on the page so Chrome's translator can start on this site. */
  private unlock: { language: string; cancel: () => void } | null = null
  private retired = false
  /** The language pair Chrome's translator was set up for on this page after a click. */
  private unlocked = ""
  private downloadPercent: number | null = null
  private warning: string | undefined
  private scheduled = false
  private stateTimer: ReturnType<typeof setTimeout> | null = null
  private housekeeping: ReturnType<typeof setInterval> | null = null

  get isActive(): boolean {
    return this.active || this.unlock !== null || this.downloadPercent !== null
  }

  state(): TabState {
    if (this.error) return { status: "error", message: this.error }
    if (this.downloadPercent !== null) return { status: "downloading", percent: this.downloadPercent }
    if (this.unlock) return { status: "needsClick", language: this.unlock.language }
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
    if (this.active || this.starting || this.unlock || this.downloadPercent !== null || this.retired) return
    this.starting = true
    this.error = null
    this.warning = undefined
    if (googleTranslated()) {
      this.starting = false
      this.error = GOOGLE_TRANSLATE_MESSAGE
      this.reportState()
      return
    }
    // Claim the page before anything else, so Chrome's own translator doesn't start on it too.
    this.keepGoogleTranslateAway()
    try {
      const choice = await this.chooseEngine()
      if (choice === "needsClick") {
        this.waitForClick()
        return
      }
      if (typeof choice !== "string") {
        // Not translating here after all: Chrome's own translator may.
        this.letGoogleTranslateBack()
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
    this.send({ type: "preload", host: hostOf(topUrl()), url: pageContext().url, onDevice: this.engine === "chrome" })
    // Translation starts at once; writes wait until a framework has taken over the page.
    this.writesOpen = false
    void waitForHydration(() => this.active).then(() => this.openWrites())
    this.observer = new MutationObserver((records) => this.onMutations(records))
    this.observe(document)
    this.add(this.dom.collect(document.body ?? document.documentElement))
    this.housekeeping = setInterval(() => this.tidy(), 20_000)
    this.reportState()
  }

  /**
   * Chrome creates its translator for a site only during a click or key press on that site, so
   * the next one on the page sets it up, downloading the language pack if needed, and translation
   * starts. Each site needs this once.
   */
  private waitForClick(): void {
    const source = this.source
    const target = this.target
    const onInput = (event: Event) => {
      // Touch pointerdown and keys like Escape don't count as a click for Chrome: wait for one that does.
      if (!event.isTrusted || navigator.userActivation?.isActive === false) return
      cancel()
      this.downloadPercent = 0
      this.reportState()
      unlockChromeTranslator(source, target, (percent) => {
        if (this.downloadPercent === null) return
        this.downloadPercent = percent
        this.reportState()
      }).then(
        () => {
          if (this.downloadPercent === null) return
          this.downloadPercent = null
          this.unlocked = `${source}>${target}`
          void this.start()
        },
        (error: unknown) => {
          if (this.downloadPercent === null) return
          this.downloadPercent = null
          if (error instanceof DOMException && error.name === "NotAllowedError") return this.waitForClick()
          this.error = `Chrome couldn't set up its translator: ${error instanceof Error ? error.message : String(error)}`
          this.reportState()
        },
      )
    }
    const cancel = () => {
      for (const type of UNLOCK_EVENTS) window.removeEventListener(type, onInput, true)
      this.unlock = null
    }
    for (const type of UNLOCK_EVENTS) window.addEventListener(type, onInput, true)
    this.unlock = { language: source, cancel }
    this.reportState()
  }

  /** Chrome's on-device translator when it supports the language pair, otherwise Claude if a key is set. */
  private async chooseEngine(): Promise<EngineInUse | "needsClick" | { error: string }> {
    const [settings, apiKey] = await Promise.all([getSettings(), getApiKey()])
    this.target = settings.targetLanguage
    this.source = await detectLanguage()
    if (document.documentElement.classList.contains("translated-ltr") || document.documentElement.classList.contains("translated-rtl")) {
      return { error: "Chrome's own translation is on for this page. Select Show original in the translate icon in the address bar, then try again." }
    }
    let availability = await chromeTranslatorAvailability(this.source, settings.targetLanguage)
    // This site hasn't used Chrome's translator yet and would need a click: use the extension's
    // own translator page instead, which serves every site once it is set up.
    // Some browsers (Brave, for one) hide the translator from pages, but its extension page may still have it.
    const pageLacksTranslator = typeof Translator === "undefined"
    if ((pageLacksTranslator || availability === "downloadable" || availability === "downloading" || availability === "unavailable") && this.unlocked !== `${this.source}>${settings.targetLanguage}`) {
      if ((await extensionTranslatorAvailability(this.source, settings.targetLanguage)) === "available") {
        useExtensionTranslator(this.source, settings.targetLanguage)
        availability = "available"
      }
    }
    // Load the language model while the page is being read, not when the first text is ready.
    if (availability === "available") prepareChromeTranslator(this.source, settings.targetLanguage)
    if (settings.engine === "claude") {
      this.preview = settings.instantPreview && availability === "available"
      return apiKey ? "claude" : { error: "Add your Claude API key in Settings to translate with Claude." }
    }
    this.preview = false
    const target = languageName(settings.targetLanguage)
    if (this.source === settings.targetLanguage) {
      return apiKey ? "claude" : { error: `This page says it's already in ${target}.` }
    }
    if (availability === "available" || this.unlocked === `${this.source}>${settings.targetLanguage}`) return "chrome"
    if (availability === "downloadable" || availability === "downloading") return "needsClick"
    if (apiKey) return "claude"
    const source = this.source ? languageName(this.source) : "this page's language"
    // Say what the browser reported, so a browser that lacks the translator can be told apart from one missing its language pack.
    const reported = typeof Translator === "undefined" ? "the Translator API is missing" : `the translator reports "${availability}" for ${primaryTag(this.source) || "?"} → ${settings.targetLanguage}`
    return {
      error: `Chrome's built-in translator can't translate ${source} into ${target} here (${reported}; it needs Chrome 138 or later on a desktop computer). Add a Claude API key in Settings to use Claude instead.`,
    }
  }

  /**
   * Chrome's own translator (Google Translate) wraps text in new elements, which would fight over
   * the same text. While this extension translates, the page root says translate="no", which
   * Chrome's translator respects. If it translates anyway, this extension steps back.
   */
  private keepGoogleTranslateAway(): void {
    if (this.googleWatch) return
    const root = document.documentElement
    claimPage()
    this.googleWatch = new MutationObserver(() => {
      if (!googleTranslated()) return
      this.stop()
      this.letGoogleTranslateBack()
      this.error = GOOGLE_TRANSLATE_MESSAGE
      this.reportState()
    })
    this.googleWatch.observe(root, { attributes: true, attributeFilter: ["class"] })
  }

  private letGoogleTranslateBack(): void {
    this.googleWatch?.disconnect()
    this.googleWatch = null
    releasePage()
  }

  stop(): void {
    if (!this.active && !this.error && !this.unlock && this.downloadPercent === null) return
    this.unlock?.cancel()
    this.downloadPercent = null
    this.active = false
    this.letGoogleTranslateBack()
    for (const controller of this.localControllers) controller.abort()
    this.localControllers.clear()
    this.observer?.disconnect()
    this.observer = null
    this.onScreen.disconnect()
    this.nearScreen.disconnect()
    this.watched.clear()
    if (this.housekeeping) clearInterval(this.housekeeping)
    if (this.resumeTimer) clearTimeout(this.resumeTimer)
    if (this.placeTimer) clearTimeout(this.placeTimer)
    this.housekeeping = this.resumeTimer = this.placeTimer = null
    this.send({ type: "cancel" })
    this.port?.disconnect()
    this.port = null
    this.queues.quick = []
    this.queues.normal = []
    this.unplaced = []
    this.queued.clear()
    this.laneOf.clear()
    this.tier.clear()
    this.position.clear()
    this.order.clear()
    this.inflight.quick = this.inflight.normal = 0
    this.batches.clear()
    this.waiting.clear()
    this.sentLane.clear()
    this.pieceOf.clear()
    this.drafts.clear()
    for (const resolve of this.lookups.values()) resolve([])
    this.lookups.clear()
    this.held = []
    this.writesOpen = true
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
    if (!extensionAlive()) return this.retire()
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

  /** Writes now, or once the page's framework has taken over. */
  private write(id: number, text: string, provisional = false): void {
    if (this.writesOpen) this.dom.apply(id, text, provisional)
    else this.held.push(() => this.dom.apply(id, text, provisional))
  }

  private openWrites(): void {
    if (!this.active || this.writesOpen) return
    this.writesOpen = true
    const held = this.held
    this.held = []
    for (const write of held) write()
  }

  /** Applies known text at once; the rest waits for the observers to say where it is. */
  private add(units: Unit[]): void {
    let fresh = false
    for (const unit of units) {
      const known = this.knownFor(unit)
      if (known !== undefined) {
        this.write(unit.id, known)
        continue
      }
      this.total++
      this.watch(unit)
      const same = this.waiting.get(this.keyOf(unit))
      if (same) {
        same.push(unit.id)
        continue
      }
      this.waiting.set(this.keyOf(unit), [unit.id])
      this.queued.set(this.keyOf(unit), unit)
      this.laneOf.set(unit, "unplaced")
      this.order.set(unit, this.nextOrder++)
      this.unplaced.push(unit)
      fresh = true
    }
    if (fresh) {
      const wait = document.visibilityState === "hidden" ? PLACE_TIMEOUT_MS.hidden : PLACE_TIMEOUT_MS.visible
      this.placeTimer ??= setTimeout(() => this.placeRest(), wait)
    }
    this.reportState()
  }

  private watch(unit: Unit): void {
    let units = this.watched.get(unit.anchor)
    if (!units) {
      this.watched.set(unit.anchor, (units = new Set()))
      this.onScreen.observe(unit.anchor)
      this.nearScreen.observe(unit.anchor)
    }
    units.add(unit)
  }

  private unwatchId(id: number): void {
    const unit = this.dom.unit(id)
    if (unit) this.unwatch(unit)
  }

  private unwatch(unit: Unit): void {
    const units = this.watched.get(unit.anchor)
    if (!units) return
    units.delete(unit)
    if (units.size === 0) this.unwatchElement(unit.anchor)
  }

  private unwatchElement(el: Element): void {
    this.watched.delete(el)
    this.onScreen.unobserve(el)
    this.nearScreen.unobserve(el)
  }

  /**
   * Places units by what the observers report: on screen goes to the quick lane, the rest is
   * ranked in the normal lane. Text that scrolls into view, or a menu that opens, moves to the
   * quick lane the same way.
   */
  private onIntersect(entries: IntersectionObserverEntry[], near: boolean): void {
    if (!this.active) return
    const visible = new Set<Unit>()
    for (const entry of entries) {
      const units = this.watched.get(entry.target)
      if (!units) continue
      const rect = entry.boundingClientRect
      const hidden = rect.width === 0 && rect.height === 0
      const showing = entry.isIntersecting && !hidden
      // Either observer may report first; whichever does decides on-screen text goes first.
      const onScreen = showing && (!near || (rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth))
      for (const unit of units) {
        const key = this.keyOf(unit)
        const queued = this.queued.get(key)
        if (!queued) {
          const group = this.waiting.get(key)
          const at = group?.indexOf(unit.id) ?? -1
          // Similar text already went out in a background batch; text on screen doesn't wait for it.
          if (at > 0 && onScreen && this.sentLane.get(key) === "normal") {
            group!.splice(at, 1)
            this.requeueAlone(unit.id)
          }
          // Its own background batch is still waiting for Chrome's translator: move it up the line.
          if (at === 0 && onScreen && this.engine === "chrome" && this.sentLane.get(key) === "normal") this.hurry(unit)
          if (at <= 0 || onScreen) units.delete(unit)
          continue
        }
        if (onScreen) {
          // Text on screen is translated from the top down, the way it is read.
          this.position.set(queued, rect.top)
          this.quickUnsorted = true
          visible.add(queued)
          continue
        }
        if (near && !showing) continue
        const tier = near ? TIER.near : hidden ? TIER.hidden : rect.bottom <= 0 ? TIER.above : TIER.below
        const current = this.tier.get(queued)
        if (current === undefined || tier < current) {
          this.tier.set(queued, tier)
          this.normalUnsorted = true
        }
        if (!hidden) this.position.set(queued, Math.abs(rect.top))
      }
      if (units.size === 0) this.unwatchElement(entry.target)
    }

    let leaveNormal = false
    const placed: Record<Lane, Unit[]> = { quick: [], normal: [] }
    for (const unit of visible) {
      const lane = this.laneOf.get(unit)
      if (lane === "quick") continue
      if (lane === "normal") leaveNormal = true
      else placed.quick.push(unit)
      this.laneOf.set(unit, "quick")
      this.queues.quick.push(unit)
    }
    if (leaveNormal) this.queues.normal = this.queues.normal.filter((unit) => this.laneOf.get(unit) === "normal")
    if (this.unplaced.length) {
      this.unplaced = this.unplaced.filter((unit) => {
        if (this.laneOf.get(unit) !== "unplaced") return false
        if (!this.tier.has(unit)) return true
        this.laneOf.set(unit, "normal")
        this.queues.normal.push(unit)
        placed.normal.push(unit)
        return false
      })
    }
    this.queueDraft(placed.quick, "quick")
    this.queueDraft(placed.normal, "normal")
    this.schedulePump()
  }

  /** Asks Chrome's translator for text already sent in a background batch again, as text on screen. */
  private hurry(unit: Unit): void {
    const controller = new AbortController()
    this.localControllers.add(controller)
    void translateWithChrome([{ id: unit.id, text: unit.source }], this.source, this.target, controller.signal, () => undefined, 0)
      .catch(() => undefined)
      .finally(() => this.localControllers.delete(controller))
  }

  /** Puts units the observers haven't reported on into the normal lane, in page order. */
  private placeRest(): void {
    this.placeTimer = null
    const placed: Unit[] = []
    for (const unit of this.unplaced) {
      if (this.laneOf.get(unit) !== "unplaced") continue
      this.laneOf.set(unit, "normal")
      this.queues.normal.push(unit)
      placed.push(unit)
      this.normalUnsorted = true
    }
    this.unplaced = []
    this.queueDraft(placed, "normal")
    this.schedulePump()
  }

  private schedulePump(): void {
    if (this.scheduled) return
    this.scheduled = true
    queueMicrotask(() => {
      this.scheduled = false
      this.pump()
    })
  }

  private limit(lane: Lane): number {
    const base = lane === "quick" ? QUICK[this.engine].parallel : NORMAL_PARALLEL[this.engine]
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
    if (this.normalUnsorted) {
      this.normalUnsorted = false
      // Within a tier, text closer to the screen goes first; hidden text in page order.
      const rank = (unit: Unit) =>
        (this.tier.get(unit) ?? TIER.below) * 1e9 + (this.position.get(unit) ?? 0) * 1e3 + ((this.order.get(unit) ?? 0) % 1e3)
      this.queues.normal.sort((a, b) => rank(a) - rank(b))
    }
    if (this.engine === "claude" && this.queues.quick.length) {
      this.queues.quick = this.queues.quick.filter((unit) => !this.sendInPieces(unit))
    }
    if (this.quickUnsorted) {
      this.quickUnsorted = false
      this.queues.quick.sort((a, b) => (this.position.get(a) ?? 0) - (this.position.get(b) ?? 0))
    }
    // Claude: quick batches are kept small and spread over every free slot. Chrome: batches are
    // filled, so a menu that opens comes back in one call and changes language in one step.
    while (this.queues.quick.length && this.inflight.quick < this.limit("quick") && !this.paused()) {
      const free = this.limit("quick") - this.inflight.quick
      const quick = QUICK[this.engine]
      const spread = Math.ceil(this.queues.quick.length / free)
      const perBatch = Math.max(1, Math.min(quick.units, this.engine === "chrome" ? quick.units : spread))
      this.dispatch("quick", this.take(this.queues.quick, { units: perBatch, chars: quick.chars }))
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

  private sent(unit: Unit, lane: Lane): void {
    this.queued.delete(this.keyOf(unit))
    this.laneOf.delete(unit)
    this.tier.delete(unit)
    this.position.delete(unit)
    this.order.delete(unit)
    // Units with similar text stay watched, in case they show up on screen before it's back.
    this.unwatch(unit)
    this.sentLane.set(this.keyOf(unit), lane)
  }

  /** Sends a long paragraph on screen as several requests; false when it is short or can't be split. */
  private sendInPieces(unit: Unit): boolean {
    if (unit.source.length <= PIECE_CHARS * 1.5) return false
    const sources = pieces(unit.source, PIECE_CHARS)
    if (sources.length < 2) return false
    this.sent(unit, "quick")
    const group: Pieces = { unit, sources, texts: sources.map(() => undefined), ids: [] }
    const context = { ...pageContext(), paragraph: unit.source }
    for (const text of sources) {
      const id = this.nextPieceId--
      group.ids.push(id)
      this.pieceOf.set(id, group)
      const batchId = this.nextBatchId++
      this.batches.set(batchId, { lane: "quick", unitIds: [id], received: new Set(), retried: false })
      this.inflight.quick++
      this.send({
        type: "translate",
        batchId,
        lane: "quick",
        retry: false,
        segments: [{ id, text: text.trim(), ...(unit.hint ? { hint: unit.hint } : {}) }],
        context,
      })
    }
    return true
  }

  /** Records a piece; once all are in, the paragraph is translated like any other unit. */
  private pieceDone(id: number, text: string): void {
    const group = this.pieceOf.get(id)
    if (!group) return
    this.pieceOf.delete(id)
    const index = group.ids.indexOf(id)
    group.texts[index] = text
    if (group.texts.some((t) => t === undefined)) return
    // Each piece keeps the space that followed it in the original.
    const joined = group.texts.map((t, i) => t!.trim() + /\s*$/.exec(group.sources[i]!)![0]).join("").trim()
    this.send({ type: "store", host: hostOf(topUrl()), url: pageContext().url, entries: [[group.unit.source, joined]], claude: true })
    this.deliver(group.unit, joined)
  }

  /** A piece failed: the paragraph goes again as a whole, keeping any draft meanwhile. */
  private pieceFailed(id: number): void {
    const group = this.pieceOf.get(id)
    if (!group) return
    for (const other of group.ids) this.pieceOf.delete(other)
    const unit = group.unit
    if (!this.dom.unit(unit.id) || !this.waiting.has(this.keyOf(unit))) return
    this.queued.set(this.keyOf(unit), unit)
    this.laneOf.set(unit, "normal")
    this.tier.set(unit, TIER.near)
    this.order.set(unit, -1)
    this.queues.normal.unshift(unit)
    this.normalUnsorted = true
  }

  private dispatch(lane: Lane, units: Unit[]): void {
    if (units.length === 0) return
    for (const unit of units) this.sent(unit, lane)
    const batchId = this.nextBatchId++
    this.batches.set(batchId, { lane, unitIds: units.map((u) => u.id), received: new Set(), retried: false })
    this.inflight[lane]++
    this.sendBatch(batchId, units, false)
  }

  private sendBatch(batchId: number, units: Unit[], retry: boolean): void {
    const batch = this.batches.get(batchId)
    if (this.engine === "chrome") {
      void this.translateLocally(batchId, units, batch?.lane ?? "normal")
      return
    }
    this.send({
      type: "translate",
      batchId,
      lane: batch?.lane ?? "normal",
      retry,
      segments: units.map((u) => ({ id: u.id, text: u.source, ...(u.hint ? { hint: u.hint } : {}) })),
      context: pageContext(),
    })
  }

  /**
   * Runs a batch through Chrome's on-device translator, reporting like the Claude stream does.
   * Translations saved on an earlier visit are used first, and new ones are saved.
   */
  private async translateLocally(batchId: number, units: Unit[], lane: Lane): Promise<void> {
    const controller = new AbortController()
    this.localControllers.add(controller)
    const host = hostOf(topUrl())
    try {
      const saved = new Map(await this.lookup(batchId, host, units))
      if (controller.signal.aborted) return
      for (const [id, text] of saved) this.onResponse({ type: "segment", batchId, id, text, cached: true })
      const learned: [string, string][] = []
      const onSegment = (segment: Segment, text: string) => {
        learned.push([segment.text, text])
        this.onResponse({ type: "segment", batchId, id: segment.id, text, cached: false })
      }
      // Chrome's translator does one call at a time, so text nobody can see yet (closed menus,
      // consent dialogs) waits until no visible text is left: on shops it is most of the page.
      const rest = units.filter((u) => !saved.has(u.id))
      const shown = lane === "quick" ? rest : rest.filter((u) => isShown(u.anchor))
      const hidden = lane === "quick" ? [] : rest.filter((u) => !isShown(u.anchor))
      const segments = (list: Unit[]) => list.map((u) => ({ id: u.id, text: u.source }))
      await Promise.all([
        translateWithChrome(segments(shown), this.source, this.target, controller.signal, onSegment, lane === "quick" ? 0 : 1),
        hidden.length ? translateWithChrome(segments(hidden), this.source, this.target, controller.signal, onSegment, 2) : undefined,
      ])
      if (learned.length) this.send({ type: "store", host, url: pageContext().url, entries: learned })
      if (!controller.signal.aborted) this.onResponse({ type: "done", batchId })
    } catch (error) {
      if (controller.signal.aborted) return
      const message = `Chrome's translator failed: ${error instanceof Error ? error.message : String(error)}`
      this.onResponse({ type: "error", batchId, message, fatal: false, retryable: false })
    } finally {
      this.localControllers.delete(controller)
    }
  }

  /** Asks the service worker for saved translations, without waiting long for it. */
  private lookup(batchId: number, host: string, units: Unit[]): Promise<[number, string][]> {
    return new Promise((resolve) => {
      const timer = setTimeout(() => finish([]), LOOKUP_TIMEOUT_MS)
      const finish = (entries: [number, string][]) => {
        clearTimeout(timer)
        this.lookups.delete(batchId)
        resolve(entries)
      }
      this.lookups.set(batchId, finish)
      this.send({ type: "lookup", batchId, host, segments: units.map((u) => ({ id: u.id, text: u.source })) })
    })
  }

  /**
   * With Claude, every unit gets Chrome's on-device translation as a first draft as soon as it is
   * placed, text on screen first, so the whole page reads in the target language within moments
   * while Claude's translations replace the drafts as they stream in.
   */
  private queueDraft(units: Unit[], lane: Lane): void {
    if (!this.preview || this.engine !== "claude" || !units.length) return
    const controller = new AbortController()
    this.localControllers.add(controller)
    translateWithChrome(
      units.map((u) => ({ id: u.id, text: u.source })),
      this.source,
      this.target,
      controller.signal,
      (segment, text) => {
        // Claude's translation already arrived, or the text is gone.
        const unit = this.dom.unit(segment.id)
        const ids = unit && this.waiting.get(this.keyOf(unit))
        if (!unit || !ids) return
        const numbers = template(unit.source).numbers
        for (const id of ids) {
          const draft = this.textFor(id, unit, text, numbers)
          if (draft === null) continue
          this.drafts.set(id, draft)
          this.write(id, draft, true)
        }
      },
      lane === "quick" ? 0 : 1,
    )
      .catch(() => undefined)
      .finally(() => this.localControllers.delete(controller))
  }

  private connect(): chrome.runtime.Port {
    const port = chrome.runtime.connect({ name: "translate" })
    port.onMessage.addListener((message: PortResponse) => this.onResponse(message))
    port.onDisconnect.addListener(() => {
      void chrome.runtime.lastError
      if (this.port !== port) return
      this.port = null
      // The service worker restarted: send unfinished batches again.
      if (this.active) this.requeueOpenBatches()
    })
    return port
  }

  private send(request: PortRequest): void {
    if (!extensionAlive()) return this.retire()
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
    if (this.engine === "chrome") return
    for (const batchId of [...this.batches.keys()]) this.requeueBatch(batchId)
    this.schedulePump()
  }

  private requeueBatch(batchId: number): void {
    const batch = this.batches.get(batchId)
    if (!batch) return
    this.batches.delete(batchId)
    this.inflight[batch.lane] = Math.max(0, this.inflight[batch.lane] - 1)
    const missing = batch.unitIds.filter((id) => !batch.received.has(id))
    for (const id of missing) if (id < 0) this.pieceFailed(id)
    const units = missing.flatMap((id) => (id < 0 ? [] : (this.dom.unit(id) ?? [])))
    for (const unit of units) {
      this.queued.set(this.keyOf(unit), unit)
      this.laneOf.set(unit, batch.lane)
      this.tier.set(unit, TIER.near)
      this.order.set(unit, -1)
    }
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
    if (message.type === "found") {
      this.lookups.get(message.batchId)?.(message.entries)
      return
    }
    const batch = this.batches.get(message.batchId)
    if (!batch) return
    if (message.type === "partial") {
      // A draft already shows the whole text; a growing partial line would only flicker over it.
      if (this.writesOpen && message.id >= 0 && !this.drafts.has(message.id)) this.dom.applyPartial(message.id, message.text)
    } else if (message.type === "segment") {
      if (batch.received.has(message.id)) return
      batch.received.add(message.id)
      if (message.id < 0) {
        this.pieceDone(message.id, message.text)
        return
      }
      const unit = this.dom.unit(message.id)
      if (!unit) return
      this.deliver(unit, message.text)
    } else if (message.type === "done") {
      this.failures = 0
      this.parallelScale = Math.min(1, this.parallelScale * 2)
      const missing = batch.unitIds.filter((id) => !batch.received.has(id))
      for (const id of missing) if (id < 0) this.pieceFailed(id)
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

  /** Writes a translation into the unit and every unit waiting for the same or similar text. */
  private deliver(unit: Unit, translation: string): void {
    this.learn(unit, translation)
    const ids = this.waiting.get(this.keyOf(unit)) ?? [unit.id]
    this.waiting.delete(this.keyOf(unit))
    this.sentLane.delete(this.keyOf(unit))
    for (const id of ids) this.unwatchId(id)
    const numbers = template(unit.source).numbers
    for (const id of ids) {
      const text = this.textFor(id, unit, translation, numbers)
      if (text === null) {
        this.requeueAlone(id)
        continue
      }
      this.drafts.delete(id)
      this.write(id, text)
      this.done++
    }
    this.reportState()
  }

  private learn(source: Unit | string, text: string): void {
    const unit = typeof source === "string" ? undefined : source
    const parts = template(unit ? unit.source : (source as string))
    const key = unit ? this.keyOf(unit) : parts.key
    this.known.delete(key)
    this.known.set(key, { numbers: parts.numbers, text })
    if (this.known.size > KNOWN_LIMIT) this.known.delete(this.known.keys().next().value!)
  }

  private keyOf(unit: Unit): string {
    let key = this.keys.get(unit)
    if (key === undefined) this.keys.set(unit, (key = template(unit.source).key))
    return key
  }

  /** A known translation for this unit, with its own numbers put in. */
  private knownFor(unit: Unit): string | undefined {
    const known = this.known.get(this.keyOf(unit))
    if (!known) return undefined
    const text = adapt(known.text, known.numbers, template(unit.source).numbers)
    if (text !== null) return text
    // The numbers can't be swapped safely: this text is translated on its own.
    this.keys.set(unit, "\u0000" + unit.source)
    return this.known.get(this.keyOf(unit))?.text
  }

  /** The translation of `rep` (with `numbers`) for unit `id`, or null when its numbers can't be put in. */
  private textFor(id: number, rep: Unit, text: string, numbers: string[]): string | null {
    if (id === rep.id) return text
    const twin = this.dom.unit(id)
    if (!twin || twin.source === rep.source) return text
    return adapt(text, numbers, template(twin.source).numbers)
  }

  /** Sends text on its own after the translation of similar text couldn't take its numbers. */
  private requeueAlone(id: number): void {
    const twin = this.dom.unit(id)
    if (!twin) return
    const key = "\u0000" + twin.source
    this.keys.set(twin, key)
    const known = this.known.get(key)
    if (known) {
      this.drafts.delete(id)
      this.write(id, known.text)
      this.done++
      return
    }
    const same = this.waiting.get(key)
    if (same) {
      same.push(id)
      return
    }
    this.waiting.set(key, [id])
    this.queued.set(key, twin)
    this.laneOf.set(twin, "quick")
    this.tier.set(twin, TIER.near)
    this.order.set(twin, -1)
    this.queues.quick.unshift(twin)
    this.schedulePump()
  }

  /** Applies preloaded translations to text still waiting in the queues. */
  private applyKnownQueued(): void {
    const settle = (unit: Unit): boolean => {
      const known = this.known.get(this.keyOf(unit))
      if (!known) return false
      const ids = this.waiting.get(this.keyOf(unit)) ?? [unit.id]
      const texts = ids.map((id) => this.textFor(id, unit, known.text, known.numbers))
      if (texts.some((text) => text === null)) return false
      this.waiting.delete(this.keyOf(unit))
      this.sentLane.delete(this.keyOf(unit))
      for (const id of ids) this.unwatchId(id)
      this.queued.delete(this.keyOf(unit))
      this.laneOf.delete(unit)
      ids.forEach((id, i) => {
        const twin = this.dom.unit(id)
        if (twin) this.unwatch(twin)
        this.write(id, texts[i]!)
        this.done++
      })
      return true
    }
    this.queues.quick = this.queues.quick.filter((unit) => !settle(unit))
    this.queues.normal = this.queues.normal.filter((unit) => !settle(unit))
    this.unplaced = this.unplaced.filter((unit) => !settle(unit))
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
      if (id < 0) {
        this.pieceFailed(id)
        continue
      }
      const unit = this.dom.unit(id)
      if (unit) {
        const ids = this.waiting.get(this.keyOf(unit)) ?? [id]
        this.waiting.delete(this.keyOf(unit))
        this.sentLane.delete(this.keyOf(unit))
        for (const id of ids) this.unwatchId(id)
        for (const waitingId of ids) {
          // Keep the draft as the translation rather than going back to the original.
          const draft = this.drafts.get(waitingId)
          this.drafts.delete(waitingId)
          if (draft !== undefined) this.write(waitingId, draft)
          else this.dom.forget(waitingId)
        }
        this.done += ids.length
      }
    }
    this.reportState()
    this.pump()
  }

  /**
   * The extension was reloaded or removed: this copy of the script can no longer reach it, and a
   * new copy only runs after the tab reloads. Stops all work and leaves the page as it is.
   */
  private retire(): void {
    if (this.retired) return
    this.retired = true
    this.active = false
    this.unlock?.cancel()
    this.downloadPercent = null
    for (const controller of this.localControllers) controller.abort()
    this.localControllers.clear()
    this.observer?.disconnect()
    this.onScreen.disconnect()
    this.nearScreen.disconnect()
    for (const timer of [this.housekeeping, this.resumeTimer, this.placeTimer, this.stateTimer]) if (timer) clearTimeout(timer)
    this.housekeeping = this.resumeTimer = this.placeTimer = this.stateTimer = null
    this.port = null
  }

  /** The page went into the back/forward cache: Chrome closes its connection, so close it first. */
  suspend(): void {
    try {
      this.port?.disconnect()
    } catch {
      // Already closed, or the extension was reloaded.
    }
    this.port = null
  }

  /** The page came back from the back/forward cache: Claude's unfinished batches go again. */
  resume(): void {
    if (!this.active) return
    this.requeueOpenBatches()
    this.send({ type: "ping" })
  }

  /** Keeps the service worker awake while there is work, and drops references to removed nodes. */
  private tidy(): void {
    if (!this.active) return
    if (!extensionAlive()) return this.retire()
    if (this.batches.size || document.visibilityState === "visible") this.send({ type: "ping" })
    this.dom.prune()
    for (const el of this.watched.keys()) if (!el.isConnected) this.unwatchElement(el)
  }

  /** Sends progress to the toolbar badge and an open popup, at most every 150ms. */
  private reportState(): void {
    if (!extensionAlive()) return this.retire()
    if (!isTopFrame || this.stateTimer) return
    this.stateTimer = setTimeout(() => {
      this.stateTimer = null
      const message: RuntimeMessage = { type: "state", state: this.state() }
      // The extension may have been reloaded since this was scheduled.
      if (!extensionAlive()) return this.retire()
      chrome.runtime.sendMessage(message).catch(() => undefined)
    }, 150)
  }
}

/**
 * Resolves once the page's framework has taken over server-rendered HTML (see page-probe.ts), so
 * changed text doesn't make React throw the page away. Pages without one resolve at once.
 */
async function waitForHydration(stillWanted: () => boolean): Promise<void> {
  const started = Date.now()
  let loadedAt = document.readyState === "complete" ? started : 0
  const onLoad = () => (loadedAt = Date.now())
  if (!loadedAt) window.addEventListener("load", onLoad, { once: true })
  try {
    while (stillWanted()) {
      const state = probeHydration()
      const waited = Date.now() - started
      if (state === "ready" || waited > HYDRATION.maxMs) return
      // A server-rendered page whose framework hasn't started: wait for the page to load, not forever.
      if (state === "not started" && (waited > HYDRATION.notStartedMs || (loadedAt && Date.now() - loadedAt > 300))) return
      await new Promise((resolve) => setTimeout(resolve, HYDRATION.pollMs))
    }
  } finally {
    window.removeEventListener("load", onLoad)
  }
}

function probeHydration(): "ready" | "hydrating" | "not started" {
  let result: string = "ready"
  const listener = (event: Event) => (result = String((event as CustomEvent).detail))
  document.addEventListener("instant-translate:probe-result", listener)
  document.dispatchEvent(new CustomEvent("instant-translate:probe"))
  document.removeEventListener("instant-translate:probe-result", listener)
  return result === "hydrating" || result === "not started" ? result : "ready"
}

function topUrl(): string {
  try {
    return window.top?.location.href ?? location.href
  } catch {
    return document.referrer || location.href
  }
}

const GOOGLE_TRANSLATE_MESSAGE =
  "Chrome's Google Translate is translating this page. Choose Show original in Chrome's translate menu, then translate again here."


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

addEventListener("pagehide", (event) => {
  if (event.persisted) page.suspend()
})
addEventListener("pageshow", (event) => {
  if (event.persisted) page.resume()
})

void shouldTranslateAutomatically().then((yes) => {
  // The early script may have kept Chrome's translation off this page; give it back if not translating.
  if (!yes && !page.isActive) releasePage()
  if (yes) void page.start()
})

/** False once the extension is reloaded or removed while this page stays open. */
function extensionAlive(): boolean {
  try {
    return chrome.runtime?.id !== undefined
  } catch {
    return false
  }
}

/** Whether the element is rendered at all: closed menus and dialogs are not. */
function isShown(el: Element): boolean {
  return el.checkVisibility?.({ visibilityProperty: true }) ?? true
}
