const TAG = /(<\/?g\d+>|<x\d+\s*\/?>)/
const SENTENCE_END = /(?<=[.!?…][)"»“]?\s+)(?=[\p{Lu}\d„"»(<])/u

/**
 * Splits text into sentences, keeping the space between them: ["Eins. ", "Zwei."]. Inline
 * placeholders stay whole: text is only split outside them.
 */
export function sentences(text: string): string[] {
  if (text.length < 80) return [text]
  const out: string[] = []
  let current = ""
  let depth = 0
  for (const part of text.split(TAG)) {
    if (/^<\/g\d+>$/.test(part)) depth--
    else if (/^<g\d+>$/.test(part)) depth++
    if (TAG.test(part) || depth > 0) {
      current += part
      continue
    }
    const pieces = part.split(SENTENCE_END)
    current += pieces[0]
    for (const piece of pieces.slice(1)) {
      out.push(current)
      current = piece
    }
  }
  out.push(current)
  return out.filter((piece) => piece !== "")
}

/**
 * Splits long text into runs of whole sentences of about `size` characters, for sending a long
 * paragraph on screen as several requests. Returns one piece when it can't be split.
 */
export function pieces(text: string, size: number): string[] {
  const out: string[] = []
  for (const sentence of sentences(text)) {
    const last = out.length - 1
    if (last >= 0 && out[last]!.length + sentence.length <= size) out[last] += sentence
    else out.push(sentence)
  }
  return out
}
