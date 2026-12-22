/** Numbered sources. Tools register what they return, answers refer to it as [n]. */
import type { Citation } from "../contract";

export class Evidence {
  private readonly items: Citation[] = [];

  add(source: Omit<Citation, "n">): number {
    const known = this.items.find(item => item.scope === source.scope && item.id === source.id);
    if (known) return known.n;
    const n = this.items.length + 1;
    this.items.push({ ...source, n });
    return n;
  }

  /** The sources an answer refers to, in order of first mention. */
  citedIn(answer: string): Citation[] {
    const numbers = [...answer.matchAll(/\[(\d+(?:\s*,\s*\d+)*)\]/g)].flatMap(match => match[1].split(",").map(Number));
    return [...new Set(numbers)].flatMap(n => this.items.find(item => item.n === n) ?? []);
  }
}

/** Renumbers citations so that the first source mentioned is [1]. */
export function renumber(answer: string, citations: Citation[]): { answer: string; citations: Citation[] } {
  const next = new Map(citations.map((citation, index) => [citation.n, index + 1]));
  return {
    answer: answer.replace(/\[(\d+)\]/g, (match, n: string) => next.has(Number(n)) ? `[${next.get(Number(n))}]` : match),
    citations: citations.map((citation, index) => ({ ...citation, n: index + 1 })),
  };
}
