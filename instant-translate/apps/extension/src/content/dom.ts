/**
 * Finds translatable text on a page and writes translations back.
 *
 * A unit is a run of inline content inside one block (a paragraph, a list item, a button label),
 * or one translatable attribute (title, placeholder, aria-label, alt …). Inline elements inside a
 * run are sent to the model as numbered placeholders (`<g1>…</g1>`, `<x2/>`) so links and bold
 * text keep their place in the translated sentence.
 *
 * Translations are written by changing the value of existing text nodes. Elements are never
 * created or removed, so event listeners survive and pages built with React, Vue and similar
 * frameworks keep working. When a translation changes word order ("within two weeks at the office"),
 * the existing inline elements of a sentence are moved among their own siblings to match.
 *
 * Numbers in their own text node next to other content ("Warenkorb (", "3", " Artikel)") are kept as
 * placeholders too: frameworks update such numbers in place later, and they must land in the
 * translated sentence instead of being appended to it. Writes never change what a form submits.
 */

/** Attributes holding visible text or tooltips. Tooltip libraries read the data-* ones (Bootstrap, Tippy). */
export const TRANSLATED_ATTRIBUTES = [
  "title", "placeholder", "aria-label", "aria-description", "alt", "data-tooltip", "data-title",
  "data-original-title", "data-bs-title", "data-tippy-content",
] as const
const BUTTON_INPUT_TYPES = new Set(["button", "submit", "reset"])

const SKIP_TAGS = new Set([
  "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "CODE", "PRE", "KBD", "SAMP", "VAR", "TEXTAREA",
  "MATH", "CANVAS", "IFRAME", "OBJECT", "EMBED", "VIDEO", "AUDIO", "HEAD", "TITLE",
])

const INLINE_TAGS = new Set([
  "A", "ABBR", "B", "BDI", "BDO", "BIG", "CITE", "DATA", "DEL", "DFN", "EM", "FONT", "I", "INS",
  "LABEL", "MARK", "NOBR", "Q", "S", "SMALL", "SPAN", "STRIKE", "STRONG", "SUB", "SUP", "TIME",
  "TT", "U",
])

/** Inline elements that hold no text of their own. */
const VOID_INLINE_TAGS = new Set(["BR", "IMG", "WBR", "INPUT", "PICTURE", "SVG", "svg"])

/** Inline elements whose content is never translated but stays in place as a placeholder. */
const INLINE_SKIP_TAGS = new Set(["CODE", "KBD", "SAMP", "VAR"])

const BLOCK_SELECTOR = [
  "address", "article", "aside", "blockquote", "button", "dd", "details", "div", "dl", "dt",
  "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4", "h5", "h6",
  "header", "hr", "li", "main", "nav", "ol", "p", "pre", "section", "summary", "table", "td",
  "th", "tr", "ul", "select",
].join(",")

const LETTER = /\p{L}/u

/** What kind of interface text a unit is, sent to the model as a hint. */
export type UnitHint = "button" | "link" | "heading" | "label" | "menu item" | "tooltip" | "placeholder" | "image text" | "option" | ""

export interface TextUnit {
  kind: "text"
  id: number
  source: string
  hint: UnitHint
  /** The element whose box locates this unit on screen. */
  anchor: Element
  /** Text nodes per placeholder: 0 is the run itself, N is <gN>. */
  containers: Text[][]
  /** The node for each placeholder: [0] holds the run, N is <gN> or <xN/> (an element, or a text node holding a number). */
  elements: (Element | Text)[]
  /** Text node values when the unit was read; a translation is dropped if the page changed them since. */
  snapshot: Map<Text, string>
  /** Values a draft of this unit wrote, which its final translation may replace. */
  drafted?: Map<Text, string>
}

export interface AttributeUnit {
  kind: "attribute"
  id: number
  source: string
  hint: UnitHint
  anchor: Element
  attribute: string
  snapshot: string
  /** The value a draft of this unit wrote. */
  drafted?: string
}

export type Unit = TextUnit | AttributeUnit

interface TranslatedText {
  original: string
  translated: string
}

export class DomTranslator {
  private nextId = 1
  private readonly pending = new Map<number, Unit>()
  /** Text nodes waiting for a translation, with the value they had when read. */
  private readonly pendingTexts = new Map<Text, string>()
  /** Text nodes this translator has written to, with their original value. */
  private readonly texts = new Map<Text, TranslatedText>()
  /** Attributes this translator has written to: element -> attribute -> values. */
  private readonly attributes = new Map<Element, Map<string, TranslatedText>>()
  /** Sibling orders this translator changed, in their original order, to put back on restore. */
  private readonly moved: Node[][] = []

  /** Text values written while a translation was still streaming in. */
  private readonly partials = new Map<Text, string>()
  /** Options given a value attribute holding their original text, so the form still submits it. */
  private readonly optionValues = new Map<HTMLOptionElement, string>()

  constructor(
    private readonly onShadowRoot: (root: ShadowRoot) => void = () => {},
    /** Finds open and closed shadow roots; content scripts pass chrome.dom.openOrClosedShadowRoot. */
    private readonly shadowRootOf: (el: Element) => ShadowRoot | null = (el) => el.shadowRoot,
  ) {}

  get translatedCount(): number {
    return this.texts.size
  }

  /**
   * Reads units under `root` in document order. With `deep` false, only the runs directly inside
   * `root` are read, not those of nested blocks (used when a mutation touched inline content).
   */
  collect(root: Node, deep = true): Unit[] {
    const units: Unit[] = []
    if (root.nodeType === Node.TEXT_NODE) {
      const parent = root.parentElement
      if (parent) this.visit(blockAncestor(parent), units, false)
    } else if (root.nodeType === Node.ELEMENT_NODE) {
      const el = root as Element
      if (isInlineContent(el)) this.visit(blockAncestor(el), units, false)
      else this.visit(el, units, deep)
    } else if (root.nodeType === Node.DOCUMENT_FRAGMENT_NODE || root.nodeType === Node.DOCUMENT_NODE) {
      for (const child of Array.from(root.childNodes)) {
        if (child.nodeType === Node.ELEMENT_NODE) this.visit(child as Element, units, deep)
      }
    }
    return units
  }

  /** Reads one attribute again after the page changed it. */
  collectAttribute(el: Element, attribute: string): Unit[] {
    const units: Unit[] = []
    // A value is translated only on button-type inputs; anything else may be what a person typed.
    if (attribute === "value" && !isButtonInput(el)) return units
    if (!isSkipped(el)) this.readAttribute(el, attribute, units)
    return units
  }

  unit(id: number): Unit | undefined {
    return this.pending.get(id)
  }

  /** Drops a unit that will not be translated (request failed or was cancelled). */
  forget(id: number): void {
    const unit = this.pending.get(id)
    if (!unit) return
    if (unit.kind === "text") this.restorePartial(unit)
    this.release(unit)
  }

  private release(unit: Unit): void {
    this.pending.delete(unit.id)
    if (unit.kind === "text") {
      for (const node of unit.snapshot.keys()) this.pendingTexts.delete(node)
    }
  }

  /** Returns true when the mutation on `node` was caused by this translator. */
  isOwnTextChange(node: Text): boolean {
    const entry = this.texts.get(node)
    return entry !== undefined && entry.translated === node.data
  }

  isOwnAttributeChange(el: Element, attribute: string): boolean {
    const entry = this.attributes.get(el)?.get(attribute)
    return entry !== undefined && entry.translated === el.getAttribute(attribute)
  }

  /**
   * Writes a translation into the page. Returns false if the page changed the text meanwhile.
   * A `provisional` translation (a quick first draft) keeps the unit pending, so a better
   * translation can replace it later.
   */
  apply(id: number, translation: string, provisional = false): boolean {
    const unit = this.pending.get(id)
    if (!unit) return false
    if (!provisional) this.release(unit)
    // An empty answer would blank the text: keep the original instead.
    if (!translation.replace(/<[^>]*>/g, "").trim()) {
      if (!provisional && unit.kind === "text") this.restorePartial(unit)
      return false
    }
    if (unit.kind === "attribute") return this.applyAttribute(unit, translation, provisional)

    for (const [node, value] of unit.snapshot) {
      const streamed = this.partials.get(node)
      const unchanged = node.data === value || node.data === streamed || unit.drafted?.get(node) === node.data
      // Numbers the page changed meanwhile are fine: they are never written.
      if (!node.isConnected || (!unchanged && !unit.elements.includes(node))) {
        if (!provisional) this.restorePartial(unit)
        return false
      }
    }
    this.keepOptionValue(unit.anchor)
    const tree = parseTranslation(translation, unit.containers.length)
    unit.containers.forEach((nodes, container) => {
      const items = tree[container]
      // The translation dropped this placeholder: its text stays as it was, recorded as handled so
      // it isn't sent again.
      if (items === undefined) {
        for (const node of nodes) if (!this.texts.has(node)) this.texts.set(node, { original: node.data, translated: node.data })
        return
      }
      const parent = unit.elements[container]!
      // A number keeps the page's own value, which may have changed since it was read.
      if (parent.nodeType === Node.TEXT_NODE) return
      const pieces = items.flatMap((item) => ("text" in item ? [item.text] : []))
      nodes.forEach((node, i) => {
        let piece = pieces[i] ?? ""
        if (i === nodes.length - 1 && pieces.length > nodes.length) {
          piece = [piece, ...pieces.slice(nodes.length)].join(" ")
        }
        this.writeText(node, piece)
        if (provisional) (unit.drafted ??= new Map()).set(node, node.data)
      })
      this.reorder(parent as Element, nodes, items, unit.elements)
    })
    return true
  }

  /** An option without a value submits its text; it keeps submitting the original once translated. */
  private keepOptionValue(anchor: Element): void {
    const option = anchor.closest("option")
    if (!option || option.hasAttribute("value") || this.optionValues.has(option)) return
    const original = this.originalText(option)
    this.optionValues.set(option, original)
    option.setAttribute("value", original)
  }

  /** When the page rewrites a translated option's text, the value it submits follows. */
  private followOptionValue(anchor: Element): void {
    const option = anchor.closest("option")
    const pinned = option && this.optionValues.get(option)
    if (!option || pinned === undefined || option.getAttribute("value") !== pinned) return
    const original = this.originalText(option)
    if (original === pinned) return
    this.optionValues.set(option, original)
    option.setAttribute("value", original)
  }

  /** An element's text as the page wrote it, whitespace collapsed (what option.value returns). */
  private originalText(el: Element): string {
    let text = ""
    const walk = (node: Node) => {
      if (node.nodeType === Node.TEXT_NODE) {
        const entry = this.texts.get(node as Text)
        const data = (node as Text).data
        text += entry && (entry.translated === data || this.partials.get(node as Text) === data) ? entry.original : data
      } else for (const child of Array.from(node.childNodes)) walk(child)
    }
    walk(el)
    return text.replace(/\s+/g, " ").trim()
  }

  /** Moves a container's text nodes and inline elements into the order the translation uses. */
  private reorder(parent: Element, texts: Text[], items: TranslationItem[], elements: (Element | Text)[]): void {
    const order: Node[] = []
    let nextText = 0
    for (const item of items) {
      const node = "text" in item ? texts[nextText++] : elements[item.child]
      if (node && node.parentNode === parent && !order.includes(node)) order.push(node)
    }
    for (const text of texts.slice(nextText)) if (!order.includes(text)) order.push(text)
    const current = Array.from(parent.childNodes).filter((node) => order.includes(node))
    if (current.length !== order.length || current.every((node, i) => node === order[i])) return
    // Form controls keep their place: which one a person clicks or fills in must not change.
    if (current.some(holdsFormControl)) return
    this.moved.push(current)
    placeInSlots(current, order)
  }

  /**
   * Shows a translation while it is still streaming. Only plain units (one text node, no inline
   * elements) are written early; the unit stays pending until `apply` delivers the final text.
   */
  applyPartial(id: number, partial: string): void {
    const unit = this.pending.get(id)
    if (!unit || unit.kind !== "text" || unit.containers.length !== 1) return
    const node = unit.containers[0]?.[0]
    if (!node || unit.containers[0]!.length !== 1 || !node.isConnected) return
    const snapshot = unit.snapshot.get(node)
    const shown = this.partials.get(node)
    if (node.data !== snapshot && node.data !== shown) return
    const text = partial.trim()
    if (!text || /<[gx]\d/.test(text)) return
    const read = snapshot ?? node.data
    // While this unit's own partial line shows, the original is the one recorded with it; otherwise
    // it is the text as read now (the page may have replaced an earlier translation).
    const previous = this.texts.get(node)
    const original = previous && shown !== undefined && shown === node.data ? previous.original : read
    const lead = /^\s+/.exec(read)?.[0] ?? ""
    const trail = /\s+$/.exec(read)?.[0] ?? ""
    const value = lead + text + trail
    this.keepOptionValue(unit.anchor)
    this.partials.set(node, value)
    this.texts.set(node, { original, translated: value })
    node.data = value
  }

  private restorePartial(unit: TextUnit): void {
    for (const [node, value] of unit.snapshot) {
      const shown = this.partials.get(node)
      this.partials.delete(node)
      if (shown === undefined || shown !== node.data) continue
      // Recorded as this translator's own change, so the page watcher doesn't queue it again.
      this.texts.set(node, { original: value, translated: value })
      node.data = value
    }
  }

  /** Drops references to nodes the page has removed, so long-lived single-page apps don't leak. */
  prune(): void {
    for (const node of this.texts.keys()) if (!node.isConnected) this.texts.delete(node)
    for (const node of this.partials.keys()) if (!node.isConnected) this.partials.delete(node)
    for (const el of this.attributes.keys()) if (!el.isConnected) this.attributes.delete(el)
    for (const option of this.optionValues.keys()) if (!option.isConnected) this.optionValues.delete(option)
    for (let i = this.moved.length - 1; i >= 0; i--) {
      if (!this.moved[i]!.some((node) => node.isConnected)) this.moved.splice(i, 1)
    }
    for (const [id, unit] of this.pending) if (!unit.anchor.isConnected) this.forget(id)
  }

  /** Puts every original text and attribute back. */
  restore(): void {
    for (const [node, entry] of this.texts) {
      if (node.data === entry.translated) node.data = entry.original
    }
    this.texts.clear()
    for (const [el, attributes] of this.attributes) {
      for (const [attribute, entry] of attributes) {
        if (el.getAttribute(attribute) === entry.translated) {
          if (attribute === "value" && el instanceof HTMLInputElement) el.value = entry.original
          el.setAttribute(attribute, entry.original)
        }
      }
    }
    this.attributes.clear()
    for (const original of this.moved.reverse()) {
      const parent = original[0]?.parentNode
      if (parent && original.every((node) => node.parentNode === parent)) {
        const current = Array.from(parent.childNodes).filter((node) => original.includes(node))
        placeInSlots(current, original)
      }
    }
    this.moved.length = 0
    for (const [option, value] of this.optionValues) {
      if (option.getAttribute("value") === value) option.removeAttribute("value")
    }
    this.optionValues.clear()
    this.pending.clear()
    this.pendingTexts.clear()
    this.partials.clear()
  }

  private writeText(node: Text, piece: string): void {
    // Keep the first original only while the node still shows our text; if the page has replaced
    // the text since, the page's new text is the original now.
    const previous = this.texts.get(node)
    const partial = this.partials.get(node)
    this.partials.delete(node)
    const original =
      previous && (previous.translated === node.data || partial === node.data) ? previous.original : node.data
    const trimmed = piece.trim()
    // Spacing between a piece and its neighbouring placeholders follows the translation, since word
    // order and spacing can change. The original's own whitespace (a line break, say) is reused.
    const lead = /^\s/.test(piece) ? (/^\s+/.exec(original)?.[0] ?? " ") : ""
    const trail = /\s$/.test(piece) ? (/\s+$/.exec(original)?.[0] ?? " ") : ""
    const value = trimmed ? lead + trimmed + trail : ""
    this.texts.set(node, { original, translated: value })
    if (node.data !== value) node.data = value
  }

  private applyAttribute(unit: AttributeUnit, translation: string, provisional: boolean): boolean {
    const el = unit.anchor
    const current = this.currentAttribute(el, unit.attribute)
    if (!el.isConnected || (current !== unit.snapshot && current !== unit.drafted)) return false
    const value = translation.trim()
    if (!value) return false
    let entries = this.attributes.get(el)
    if (!entries) this.attributes.set(el, (entries = new Map()))
    // The recorded original holds only when this unit replaces its own draft; any other value
    // showing now is the page's own, and the original is what was read.
    const previous = entries.get(unit.attribute)
    const replacingDraft = current === unit.drafted && current !== unit.snapshot
    const original = previous && replacingDraft ? previous.original : unit.snapshot
    entries.set(unit.attribute, { original, translated: value })
    if (unit.attribute === "value" && el instanceof HTMLInputElement) el.value = value
    el.setAttribute(unit.attribute, value)
    if (provisional) unit.drafted = value
    return true
  }

  private currentAttribute(el: Element, attribute: string): string | null {
    return el.getAttribute(attribute)
  }

  private visit(el: Element, units: Unit[], deep: boolean): void {
    if (isSkipped(el)) return
    this.readAttributes(el, units)
    const shadow = el.tagName.includes("-") || el.shadowRoot ? this.shadowRootOf(el) : null
    if (shadow) {
      this.onShadowRoot(shadow)
      if (deep) {
        for (const child of Array.from(shadow.children)) this.visit(child, units, deep)
      }
    }

    let run: Node[] = []
    const closeRun = () => {
      if (run.length) this.readRun(el, run, units)
      run = []
    }
    for (const child of Array.from(el.childNodes)) {
      if (child.nodeType === Node.TEXT_NODE) {
        run.push(child)
      } else if (child.nodeType === Node.ELEMENT_NODE) {
        const childEl = child as Element
        if (isInlineContent(childEl)) {
          run.push(childEl)
        } else {
          closeRun()
          if (deep) this.visit(childEl, units, deep)
        }
      }
    }
    closeRun()
  }

  private readRun(parent: Element, nodes: Node[], units: Unit[]): void {
    // Unwrap runs that are one inline element (li > a > span > text) so the model sees plain text.
    let anchor = parent
    let content = nodes
    for (;;) {
      const meaningful = content.filter((n) => n.nodeType === Node.ELEMENT_NODE || hasText(n))
      const only = meaningful[0]
      if (
        meaningful.length !== 1 ||
        only === undefined ||
        only.nodeType !== Node.ELEMENT_NODE ||
        VOID_INLINE_TAGS.has((only as Element).tagName) ||
        isSkipped(only as Element)
      ) {
        break
      }
      anchor = only as Element
      this.readAttributes(anchor, units)
      content = Array.from(anchor.childNodes)
    }

    this.followOptionValue(anchor)
    const containers: Text[][] = [[]]
    const elements: (Element | Text)[] = [anchor]
    const snapshot = new Map<Text, string>()
    let source = ""
    let hasLetters = false
    let nothingNew = true

    const serialize = (node: Node, container: number): string => {
      if (node.nodeType === Node.TEXT_NODE) {
        const text = node as Text
        if (!hasText(text)) return /\s/.test(text.data) ? " " : ""
        if (isLoneNumber(text)) {
          // A number the page updates in place: a placeholder of its own, which doesn't make the
          // run new when it changes.
          containers.push([text])
          elements.push(text)
          snapshot.set(text, text.data)
          const id = containers.length - 1
          return `<g${id}>${text.data.trim()}</g${id}>`
        }
        const entry = this.texts.get(text)
        const isOurs = entry !== undefined && entry.translated === text.data
        if (!isOurs && this.pendingTexts.get(text) !== text.data) nothingNew = false
        const value = isOurs ? entry.original : text.data
        if (LETTER.test(value)) hasLetters = true
        containers[container]!.push(text)
        snapshot.set(text, text.data)
        return value.replace(/\s+/g, " ")
      }
      if (node.nodeType !== Node.ELEMENT_NODE) return ""
      const el = node as Element
      this.readAttributes(el, units)
      containers.push([])
      elements.push(el)
      const id = containers.length - 1
      if (VOID_INLINE_TAGS.has(el.tagName) || isSkipped(el) || !hasTextDescendant(el)) return `<x${id}/>`
      const inner = Array.from(el.childNodes).map((c) => serialize(c, id)).join("")
      return `<g${id}>${inner}</g${id}>`
    }

    for (const node of content) source += serialize(node, 0)
    source = source.replace(/\s+/g, " ").trim()
    if (!hasLetters || nothingNew || !source) return

    const hint = source.length <= 60 ? hintFor(anchor) : ""
    const unit: TextUnit = { kind: "text", id: this.nextId++, source, hint, anchor, containers, elements, snapshot }
    this.pending.set(unit.id, unit)
    for (const [node, value] of snapshot) this.pendingTexts.set(node, value)
    units.push(unit)
  }

  private readAttributes(el: Element, units: Unit[]): void {
    for (const attribute of TRANSLATED_ATTRIBUTES) {
      if (el.hasAttribute(attribute)) this.readAttribute(el, attribute, units)
    }
    if (isButtonInput(el) && el.hasAttribute("value")) this.readAttribute(el, "value", units)
  }

  private readAttribute(el: Element, attribute: string, units: Unit[]): void {
    const value = el.getAttribute(attribute)
    if (!value || !LETTER.test(value) || this.isOwnAttributeChange(el, attribute)) return
    const source = value.replace(/\s+/g, " ").trim()
    const unit: AttributeUnit = {
      kind: "attribute",
      id: this.nextId++,
      source,
      hint: attributeHint(el, attribute),
      anchor: el,
      attribute,
      snapshot: value,
    }
    this.pending.set(unit.id, unit)
    units.push(unit)
  }
}

export type TranslationItem = { text: string } | { child: number }

/**
 * Parses a translated unit into the direct content of each placeholder: index 0 is the run itself,
 * index N is <gN>. Each entry lists text and child placeholders in the translation's order.
 * Placeholders missing from the translation are undefined, so their original text is kept.
 * Unknown or unbalanced tags are tolerated.
 */
export function parseTranslation(translation: string, containerCount: number): (TranslationItem[] | undefined)[] {
  const result: (TranslationItem[] | undefined)[] = new Array(containerCount).fill(undefined)
  result[0] = []
  const stack = [0]
  const seen = new Set<number>()
  const addText = (text: string) => {
    if (!text) return
    const items = result[stack[stack.length - 1]!]!
    const last = items[items.length - 1]
    if (last && "text" in last) last.text += text
    else items.push({ text })
  }
  const tag = /<g(\d+)>|<\/g(\d+)>|<x(\d+)\s*\/?>/g
  let last = 0
  for (let match = tag.exec(translation); match; match = tag.exec(translation)) {
    addText(translation.slice(last, match.index))
    last = tag.lastIndex
    const top = result[stack[stack.length - 1]!]!
    const open = match[1] !== undefined ? Number(match[1]) : undefined
    const close = match[2] !== undefined ? Number(match[2]) : undefined
    const single = match[3] !== undefined ? Number(match[3]) : undefined
    if (open !== undefined && open > 0 && open < containerCount && !seen.has(open)) {
      seen.add(open)
      top.push({ child: open })
      result[open] = []
      stack.push(open)
    } else if (close !== undefined && close !== 0 && stack.includes(close)) {
      while (stack.length > 1 && stack.pop() !== close) {
        // Close placeholders the model left open.
      }
    } else if (single !== undefined && single > 0 && single < containerCount && !seen.has(single)) {
      seen.add(single)
      top.push({ child: single })
    } else {
      // An unknown placeholder still separates text, like the line break it probably stood for.
      top.push({ text: "" })
    }
  }
  addText(translation.slice(last))
  for (const items of result) {
    if (!items) continue
    // Whitespace-only text between placeholders lives in nodes this translator doesn't touch.
    for (let i = items.length - 1; i >= 0; i--) {
      const item = items[i]!
      if ("text" in item && !item.text.trim()) items.splice(i, 1)
    }
  }
  return result
}

/** Puts `order` into the positions `current` occupies now (the same nodes, under one parent). */
function placeInSlots(current: Node[], order: Node[]): void {
  const document = current[0]?.ownerDocument
  if (!document) return
  const slots = current.map((node) => {
    const slot = document.createComment("")
    node.parentNode!.replaceChild(slot, node)
    return slot
  })
  slots.forEach((slot, i) => slot.parentNode!.replaceChild(order[i]!, slot))
}

const FORM_CONTROLS = "input,select,textarea,button"

function holdsFormControl(node: Node): boolean {
  if (node.nodeType !== Node.ELEMENT_NODE) return false
  const el = node as Element
  return el.matches(FORM_CONTROLS) || el.querySelector(FORM_CONTROLS) !== null
}

/** A button-type input whose value is only its label: one with a name sends its value with the form. */
function isButtonInput(el: Element): boolean {
  return (
    el.tagName === "INPUT" &&
    BUTTON_INPUT_TYPES.has((el.getAttribute("type") ?? "").toLowerCase()) &&
    !el.hasAttribute("name")
  )
}

/** A number ("3", "1.299,00 €", "02") in its own text node beside other text or elements. */
function isLoneNumber(text: Text): boolean {
  if (LETTER.test(text.data) || !/\d/.test(text.data)) return false
  for (const step of ["previousSibling", "nextSibling"] as const) {
    let sibling = text[step]
    while (sibling && (sibling.nodeType === Node.COMMENT_NODE || (sibling.nodeType === Node.TEXT_NODE && !hasText(sibling)))) {
      sibling = sibling[step]
    }
    if (sibling && (sibling.nodeType === Node.ELEMENT_NODE || hasText(sibling))) return true
  }
  return false
}

function hintFor(el: Element): UnitHint {
  const tag = el.tagName.toUpperCase()
  const role = el.getAttribute("role") ?? ""
  if (role === "menuitem" || role === "tab" || el.closest("[role=menu],[role=menubar],[role=listbox],nav")) {
    if (tag === "A" || tag === "BUTTON" || role) return "menu item"
  }
  if (tag === "BUTTON" || role === "button" || el.closest("button,[role=button]")) return "button"
  if (/^H[1-6]$/.test(tag) || role === "heading") return "heading"
  if (tag === "LABEL" || tag === "LEGEND" || tag === "TH" || tag === "DT") return "label"
  if (tag === "OPTION") return "option"
  if (role === "tooltip" || el.closest("[role=tooltip]")) return "tooltip"
  if (tag === "A" || el.closest("a")) return "link"
  return ""
}

function attributeHint(el: Element, attribute: string): UnitHint {
  if (attribute === "placeholder") return "placeholder"
  if (attribute === "alt") return "image text"
  if (attribute === "value") return "button"
  if (attribute === "aria-label") return hintFor(el) || "label"
  return "tooltip"
}

function hasText(node: Node): boolean {
  return node.nodeType === Node.TEXT_NODE && (node as Text).data.trim() !== ""
}

function hasTextDescendant(el: Element): boolean {
  return (el.textContent ?? "").trim() !== ""
}

/** Marks the translate="no" this extension put on the page root. */
export const OWN_NO_TRANSLATE = "data-instant-translate"

/**
 * Buttons keep their translation even when marked translate="no": shops such as MediaMarkt mark
 * every button that way to keep Google Translate from breaking their scripts, not because the
 * label is a name. The notranslate class still counts (icon fonts use it), as does text inside a
 * button that is marked itself, like a price.
 */
function isButton(el: Element): boolean {
  return el.tagName.toUpperCase() === "BUTTON" || el.getAttribute("role") === "button"
}

function isSkipped(el: Element): boolean {
  if (SKIP_TAGS.has(el.tagName.toUpperCase())) return true
  if (el.classList.contains("notranslate")) return true
  // The page root carries translate="no" while this extension translates it, to keep Chrome's own
  // translator away; that one doesn't mean the page asked not to be translated.
  if (el.getAttribute("translate") === "no" && !isButton(el) && !el.hasAttribute(OWN_NO_TRANSLATE)) return true
  const editable = el.getAttribute("contenteditable")
  if (editable !== null && editable !== "false") return true
  return false
}

function isInlineContent(el: Element): boolean {
  const tag = el.tagName.toUpperCase()
  if (VOID_INLINE_TAGS.has(tag) || INLINE_SKIP_TAGS.has(tag)) return true
  if (!INLINE_TAGS.has(tag)) return false
  return el.querySelector(BLOCK_SELECTOR) === null
}

function blockAncestor(el: Element): Element {
  let current: Element = el
  while (isInlineContent(current) && current.parentElement) current = current.parentElement
  return current
}
