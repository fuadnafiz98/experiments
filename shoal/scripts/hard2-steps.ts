/** Small pieces that the scenarios of kinds 6 to 9 are made of. */
import type { SearchRequest } from "../apps/web/lib/contract";
import { type Corpus, lastDay } from "./hard2-corpus";
import type { Expect, Request, Step } from "./hard2-types";

type SearchOptions = Partial<SearchRequest> & { /** Also finds what was written after the corpus ended. */ open?: boolean };

/** A search as the page sends it. Words only, so that a set of results is exact with every embedding model. */
export function searching(query: string, { open, ...options }: SearchOptions = {}): Request {
  return { method: "POST", path: "/api/search", body: { query, scope: "messages", mode: "text", sort: "relevance", limit: 20, facets: false, ...(open ? {} : { to: lastDay }), ...options } };
}
export const exporting = (query: string, format: "csv" | "json", { open, ...options }: SearchOptions = {}): Request =>
  ({ method: "POST", path: "/api/search/export", body: { query, scope: "messages", mode: "text", sort: "relevance", ...(open ? {} : { to: lastDay }), ...options, format } });
export const asking = (question: string): Request => ({ method: "POST", path: "/api/agent", body: { question } });
export const reading = (path: string): Request => ({ method: "GET", path });
export const sending = (method: Request["method"], path: string, body?: unknown): Request => ({ method, path, ...(body === undefined ? {} : { body }) });

export const step = (name: string, as: Step["as"], request: Request, expect: Expect, more: Partial<Step> = {}): Step => ({ name, as, request, expect, ...more });
export const posting = (name: string, as: string, channelId: string, text: string, save: string, threadId?: string): Step =>
  step(name, as, sending("POST", `/api/channels/${channelId}/messages`, { text, ...(threadId ? { threadId } : {}) }), { status: 200 }, { save });
export const removing = (as: string, ...saved: string[]): Step[] => saved.map(name => step(`remove ${name}`, as, sending("DELETE", `/api/messages/${name}`), {}));

/** Words that nobody has written, so that a search for one can only find what the scenario posted. */
export class InventedWords {
  private readonly used = new Set<string>();
  constructor(private readonly corpus: Corpus, private readonly syllables: string[]) {}
  next(): string {
    for (;;) {
      const word = `${this.corpus.random.sample(this.syllables, 3).join("")}o`;
      // No two begin alike, so that no spelling correction leads from one to another.
      if (this.used.has(word.slice(0, 5)) || !this.corpus.neverWritten([word])) continue;
      this.used.add(word.slice(0, 5));
      return word;
    }
  }
}

/** Phrases for the smoke set, so that it never types what the frozen set types. */
export const smokePhrases = ["next delivery", "quick update", "units checked", "second pair", "alert page", "before lunch", "took minutes", "good catch"];

/** A phrase in a channel and a year that fits on one page. */
export function smallSearch(corpus: Corpus, personId: string, from: string[], most = 60): { text: string; ids: string[] } {
  for (;;) {
    const phrase = corpus.random.pick(from);
    const channel = corpus.random.pick(corpus.company.channels.filter(({ kind }) => kind === "public")).name;
    const year = corpus.random.pick(["2024", "2025"]);
    const found = corpus.messages(personId, { phrase, channel, from: `${Number(year) + 1}-01-01` });
    if (found.length >= 2 && found.length <= most) return { text: `"${phrase}" in:${channel} after:${year}`, ids: found.map(({ id }) => id) };
  }
}
