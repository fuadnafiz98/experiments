import type { Citation } from "../contract";

/** Collects what tools return, so that answers can refer to it as [n]. */
export class Evidence {
  private readonly items: Citation[] = [];

  add(source: Omit<Citation, "n">): number {
    const known = this.items.find(item => item.scope === source.scope && item.id === source.id);
    if (known) return known.n;
    const n = this.items.length + 1;
    this.items.push({ ...source, n });
    return n;
  }

  get(n: number): Citation | undefined {
    return this.items[n - 1];
  }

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

const marker = /\s?[[【]\s*(?:citations?\s*:?\s*)?(\d+(?:\s*[,;]\s*\d+)*)\s*(?:†[^\]】]*)?[\]】]/gi;

export const withoutCitations = (text: string) => text.replace(marker, "");

const toolTag = /<\/?(?:invoke|parameter|function|tool_call|function_calls)\b[^>\n]*>/gi;

/**
 * Tidies the citations in the text of a model while it streams.
 * The first source mentioned becomes [1]. Numbers that no tool returned are dropped, and so are sources that do not state the claim before
 * the number, which `supports` decides. A marker may arrive in pieces, so an open bracket is held back until it closes.
 */
export function answerFilter(evidence: Evidence, supports: (source: Citation, claim: string) => boolean = () => true) {
  const citations: Citation[] = [];
  let waiting = "";
  let written = "";
  const claimBefore = (text: string): string => (written + text).replace(/[\s[\]\d]+$/, "").split(/(?<=[.!?])\s+(?!\[)|\n+/).at(-1) ?? "";
  const numberOf = (source: Citation): number => {
    const known = citations.find(citation => citation.scope === source.scope && citation.id === source.id);
    return known?.n ?? citations.push({ ...source, n: citations.length + 1 });
  };
  const tidy = (text: string) => text.replace(toolTag, "").replace(marker, (match, numbers: string, at: number, whole: string) => {
    const claim = claimBefore(whole.slice(0, at).replace(marker, ""));
    const sources = numbers.split(/[,;]/).flatMap(n => evidence.get(Number(n)) ?? []).filter(source => supports(source, claim));
    return sources.length ? (/^\s/.test(match) ? match[0] : "") + sources.map(source => `[${numberOf(source)}]`).join("") : "";
  }).replace(/(\[\d+\])\1+/g, "$1");
  return {
    citations,
    push(delta: string): string {
      waiting += delta;
      const open = waiting.search(/\s?(?:[[【][^\]】\n]{0,40}|<[^>\n]{0,40})$|\s+$/);
      const ready = open < 0 ? waiting : waiting.slice(0, open);
      waiting = open < 0 ? "" : waiting.slice(open);
      const text = tidy(ready);
      written = (written + text).slice(-1_000);
      return text;
    },
    end(): string {
      const rest = tidy(waiting);
      waiting = "";
      return rest;
    },
  };
}
