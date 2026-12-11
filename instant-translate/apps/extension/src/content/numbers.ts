/**
 * Text that differs only in its numbers ("Nur noch 3 Stück auf Lager", "Nur noch 7 Stück auf
 * Lager") is translated once. The others take that translation with their own numbers put in,
 * when each number can be found exactly once in it; otherwise they are translated on their own.
 * Dense shop pages, tables, lists and footnotes repeat such text hundreds of times.
 */

const TAG = /(<\/?g\d+>|<x\d+\s*\/?>)/
/** A number as written in running text: 3, 1.299, 4,5, 12:30. */
const NUMBER = /\d+(?:[.,:]\d+)*/g

export interface Template {
  /** The text with every number replaced by "#", outside placeholders. */
  key: string
  numbers: string[]
}

export function template(source: string): Template {
  const numbers: string[] = []
  const key = source
    .split(TAG)
    .map((part) => (TAG.test(part) ? part : part.replace(NUMBER, (n) => (numbers.push(n), "#"))))
    .join("")
  // A repeated number can't be told apart in a translation: such text only matches itself.
  if (new Set(numbers).size !== numbers.length) return { key: "\u0000" + source, numbers }
  return { key, numbers }
}

/**
 * Rewrites a translation made for text with `from` numbers for text with `to` numbers. Returns
 * null when that can't be done safely: a number appears in the translation other than exactly once,
 * or two of the source's numbers are the same.
 */
export function adapt(translation: string, from: string[], to: string[]): string | null {
  if (from.length !== to.length) return null
  if (from.every((n, i) => n === to[i])) return translation
  if (new Set(from).size !== from.length) return null
  const parts = translation.split(TAG)
  const found = new Map<string, number>()
  for (const part of parts) {
    if (TAG.test(part)) continue
    for (const n of part.match(NUMBER) ?? []) found.set(n, (found.get(n) ?? 0) + 1)
  }
  // Every number in the translation must be one of the source's, each exactly once.
  if (found.size !== from.length || from.some((n) => found.get(n) !== 1)) return null
  const swap = new Map(from.map((n, i) => [n, to[i]!]))
  return parts.map((part) => (TAG.test(part) ? part : part.replace(NUMBER, (n) => swap.get(n) ?? n))).join("")
}
