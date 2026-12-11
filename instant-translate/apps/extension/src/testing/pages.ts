/**
 * Generators of small German pages and of the many ways a translation can come back, for the
 * property and model tests. Pages mix what real sites have: paragraphs with links and bold text,
 * numbers a framework updates in place, inline code, buttons, tooltips, placeholders, select
 * options with and without values, and form buttons with and without names.
 */
import { gen, type Gen } from "@anomaly/tear/pbt"

const WORDS = ["Warenkorb", "Lieferung", "morgen", "kostenlos", "Konto", "Anmelden", "Hilfe", "über", "Straße", "Größe", "Angebot", "Bewertungen"]

export type Inline =
  | { kind: "words"; words: string[] }
  | { kind: "number"; value: number }
  | { kind: "element"; tag: "a" | "b" | "span" | "em"; words: string[]; title?: string }
  | { kind: "code"; text: string }
  | { kind: "br" }
  | { kind: "img"; alt: string }

export type Block =
  | { kind: "text"; tag: "p" | "li" | "h2" | "td" | "button" | "label" | "div"; parts: Inline[] }
  | { kind: "select"; options: { label: string; value?: string }[] }
  | { kind: "submit"; name?: string; value: string }
  | { kind: "input"; placeholder: string }

const words = gen.array(gen.constantFrom(...WORDS), { minLength: 1, maxLength: 3 })
const phrase = words.map((w) => w.join(" "))

const inline: Gen<Inline> = gen.frequency<Inline>([
  [4, words.map((w): Inline => ({ kind: "words", words: w }))],
  [2, gen.int({ min: 0, max: 99 }).map((value): Inline => ({ kind: "number", value }))],
  [3, gen.record({ tag: gen.constantFrom("a", "b", "span", "em"), words, title: gen.option(phrase) })
    .map((e): Inline => ({ kind: "element", tag: e.tag, words: e.words, ...(e.title ? { title: e.title } : {}) }))],
  [1, gen.constantFrom("npm", "x=1").map((text): Inline => ({ kind: "code", text }))],
  [1, gen.constant<Inline>({ kind: "br" })],
  [1, phrase.map((alt): Inline => ({ kind: "img", alt }))],
])

export const block: Gen<Block> = gen.frequency<Block>([
  [8, gen.record({ tag: gen.constantFrom("p", "li", "h2", "td", "button", "label", "div"), parts: gen.array(inline, { minLength: 1, maxLength: 5 }) })
    .map((b): Block => ({ kind: "text", tag: b.tag, parts: b.parts }))],
  [1, gen.array(gen.record({ label: phrase, value: gen.option(gen.constantFrom("a", "b")) }), { minLength: 1, maxLength: 3 })
    .map((options): Block => ({ kind: "select", options: options.map((o) => ({ label: o.label, ...(o.value ? { value: o.value } : {}) })) }))],
  [1, gen.record({ name: gen.option(gen.constantFrom("aktion")), value: phrase })
    .map((s): Block => ({ kind: "submit", value: s.value, ...(s.name ? { name: s.name } : {}) }))],
  [1, phrase.map((placeholder): Block => ({ kind: "input", placeholder }))],
])

export const pageGen = gen.array(block, { minLength: 1, maxLength: 6 })

function renderInline(part: Inline, previous: Inline | undefined): string {
  // Adjacent text nodes are separated by comments, as React renders them, so they stay apart.
  const sep = previous && (previous.kind === "words" || previous.kind === "number") && (part.kind === "words" || part.kind === "number") ? "<!-- -->" : ""
  switch (part.kind) {
    case "words":
      return `${sep}${part.words.join(" ")} `
    case "number":
      return `${sep}${part.value}`
    case "element":
      return `<${part.tag}${part.title ? ` title="${part.title}"` : ""}>${part.words.join(" ")}</${part.tag}> `
    case "code":
      return `<code>${part.text}</code>`
    case "br":
      return "<br>"
    case "img":
      return `<img alt="${part.alt}">`
  }
}

export function renderBlock(b: Block): string {
  switch (b.kind) {
    case "text": {
      const inner = b.parts.map((p, i) => renderInline(p, b.parts[i - 1])).join("")
      if (b.tag === "li") return `<ul><li>${inner}</li></ul>`
      if (b.tag === "td") return `<table><tbody><tr><td>${inner}</td></tr></tbody></table>`
      return `<${b.tag}>${inner}</${b.tag}>`
    }
    case "select":
      return `<select>${b.options.map((o) => `<option${o.value ? ` value="${o.value}"` : ""}>${o.label}</option>`).join("")}</select>`
    case "submit":
      return `<input type="submit"${b.name ? ` name="${b.name}"` : ""} value="${b.value}">`
    case "input":
      return `<input placeholder="${b.placeholder}">`
  }
}

export const renderPage = (blocks: Block[]) => blocks.map(renderBlock).join("")

/** How a translation comes back: well formed, or broken in the ways models and translators break it. */
export type Mangle = "mark" | "reverse" | "drop tags" | "unknown tag" | "empty" | "unbalanced" | "extra text"
export const mangleGen: Gen<Mangle> = gen.frequency<Mangle>([
  [6, gen.constant<Mangle>("mark")],
  [2, gen.constant<Mangle>("reverse")],
  [1, gen.constant<Mangle>("drop tags")],
  [1, gen.constant<Mangle>("unknown tag")],
  [1, gen.constant<Mangle>("empty")],
  [1, gen.constant<Mangle>("unbalanced")],
  [1, gen.constant<Mangle>("extra text")],
])

const TAG = /(<\/?g\d+>|<x\d+\s*\/?>)/

/** Turns a unit's source into a translation of the given shape. Text gets "EN " in front. */
export function translate(source: string, mangle: Mangle): string {
  const marked = source.split(TAG).map((part) => (TAG.test(part) || !/\p{L}/u.test(part) ? part : part.replace(/(\S)/u, "EN $1"))).join("")
  switch (mangle) {
    case "mark":
      return marked
    case "reverse": {
      // Top-level pieces in reverse order, as when word order changes.
      const pieces = topLevel(marked)
      return pieces.reverse().join(" ")
    }
    case "drop tags":
      return marked.replace(new RegExp(TAG.source, "g"), "")
    case "unknown tag":
      return `${marked} <g99>x</g99><x42/>`
    case "empty":
      return ""
    case "unbalanced":
      return marked.replace(/<\/g\d+>/, "")
    case "extra text":
      return `${marked} EN extra`
  }
}

function topLevel(text: string): string[] {
  const pieces: string[] = []
  let depth = 0
  let current = ""
  for (const part of text.split(TAG)) {
    if (!part) continue
    current += part
    if (/^<g\d+>$/.test(part)) depth++
    else if (/^<\/g\d+>$/.test(part)) depth--
    if (depth === 0 && current.trim()) {
      pieces.push(current.trim())
      current = ""
    }
  }
  if (current.trim()) pieces.push(current.trim())
  return pieces
}
