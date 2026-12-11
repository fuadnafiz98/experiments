import type { PageContext, Segment } from "./messages"

/**
 * Wire format between the extension and the model.
 *
 * Request: one segment per line, `⟦n⟧ text`, numbered from 1 within the batch. Short interface text
 * carries its kind after a bar, `⟦n|button⟧ text`.
 * Response: the same markers in the same order, one translated segment per line.
 *
 * Segments never contain line breaks (whitespace is collapsed when they are read from the page),
 * so a finished line is a finished segment and can be written into the page while the rest
 * of the response is still streaming.
 */

export const MARKER_OPEN = "⟦"
export const MARKER_CLOSE = "⟧"

export function buildSystemPrompt(targetLanguage: string, customInstructions: string): string {
  const custom = customInstructions.trim()
  return [
    `You translate web pages into ${targetLanguage}. The text comes from a page a person is reading right now, so write the translation a fluent native speaker would expect to see on that page.`,
    "",
    "Input format: one segment per line, each starting with a marker such as ⟦1⟧. Segments appear in page order, so neighbouring segments give each other context (a heading and the paragraph under it, a label and its value, menu items). A marker may name the kind of text, such as ⟦4|button⟧ or ⟦5|tooltip⟧; use it to choose the wording, and leave it out of your output.",
    "",
    "Output format: for every input segment, one line with the same marker, a space, and the translation. Keep the order. Output nothing else: no preamble, notes, quotes or code fences. Never merge or split segments, and never put a line break inside a translation.",
    "",
    "Rules:",
    "- Keep the inline tags exactly as written: <g1>…</g1> wraps formatted text or a link, and <x1/> stands for an image or line break. Keep every tag, wrap the words that correspond to the original, and you may move a tag when word order changes.",
    "- Short segments are often buttons, menu items, labels or tooltips. Translate them as interface text, briefly, in the convention of the target language.",
    "- Use the page title and address to choose domain terms (government, banking, insurance, health, law, shopping, rental).",
    "- Keep names of people, companies, products and places as they are. Keep numbers, dates, prices, codes, email addresses and URLs unchanged.",
    `- If a segment is already in ${targetLanguage}, or has nothing to translate, repeat it unchanged.`,
    "",
    "Example (German to English):",
    "⟦1|button⟧ Termin buchen",
    "⟦2⟧ Sie müssen sich innerhalb von <g1>zwei Wochen</g1> beim <g2>Bürgeramt</g2> anmelden.",
    "⟦3|placeholder⟧ Postleitzahl eingeben",
    "Output:",
    "⟦1⟧ Book appointment",
    "⟦2⟧ You must register at the <g2>Bürgeramt</g2> within <g1>two weeks</g1>.",
    "⟦3⟧ Enter postcode",
    ...(custom ? ["", "Reader's instructions (follow them unless they conflict with the format):", custom] : []),
  ].join("\n")
}

export function buildPageContext(context: PageContext): string {
  const lines = [`Page title: ${context.title || "(none)"}`, `Address: ${context.url}`]
  if (context.description) lines.push(`Page description: ${context.description}`)
  if (context.sourceLanguage) lines.push(`Declared page language: ${context.sourceLanguage}`)
  if (context.paragraph) {
    lines.push(
      "",
      "The segments are sentences from this paragraph, sent on their own so they show sooner. Translate only the segments, so they read naturally where they sit in it:",
      context.paragraph,
    )
  }
  return lines.join("\n")
}

export function formatSegments(segments: Segment[]): string {
  return segments
    .map((s, i) => `${MARKER_OPEN}${i + 1}${s.hint ? `|${s.hint}` : ""}${MARKER_CLOSE} ${s.text}`)
    .join("\n")
}

const TAG = /<\/?g\d+>|<x\d+\s*\/?>/g

/** True when the translation keeps exactly the placeholders of the source. */
export function placeholdersMatch(source: string, translation: string): boolean {
  const tags = (text: string) => (text.match(TAG) ?? []).map((t) => t.replace(/\s+/g, "")).sort().join()
  return tags(source) === tags(translation)
}

const LINE = /^\s*⟦(\d+)(?:\|[^⟧]*)?⟧\s?(.*)$/

/**
 * Incremental parser for the streamed response. Feed it text deltas; it calls `onSegment`
 * with the batch-local index (1-based) as soon as a segment's line is complete.
 */
export class SegmentStreamParser {
  private buffer = ""
  private current: { index: number; text: string } | null = null

  constructor(
    private readonly onSegment: (index: number, text: string) => void,
    /** Called with the unfinished line of a segment as it grows. */
    private readonly onPartial: (index: number, text: string) => void = () => {},
  ) {}

  push(delta: string): void {
    this.buffer += delta
    let newline = this.buffer.indexOf("\n")
    while (newline !== -1) {
      this.line(this.buffer.slice(0, newline))
      this.buffer = this.buffer.slice(newline + 1)
      newline = this.buffer.indexOf("\n")
    }
    const partial = LINE.exec(this.buffer)
    if (partial && partial[2]) this.onPartial(Number(partial[1]), partial[2])
  }

  /** Drops an unfinished line, e.g. when a fallback model takes over mid-stream and starts again. */
  discardPartial(): void {
    this.buffer = ""
    this.current = null
  }

  /** Call when the stream ends to emit the last segment. */
  end(): void {
    if (this.buffer) this.line(this.buffer)
    this.buffer = ""
    this.flush()
  }

  private line(raw: string): void {
    const match = LINE.exec(raw)
    if (match) {
      this.flush()
      this.current = { index: Number(match[1]), text: match[2] ?? "" }
      // A segment is one line, so it is complete as soon as its line ends.
      this.flush()
    }
    // Text outside any marker (a stray preamble) is ignored.
  }

  private flush(): void {
    if (this.current) {
      this.onSegment(this.current.index, this.current.text.trim())
      this.current = null
    }
  }
}
