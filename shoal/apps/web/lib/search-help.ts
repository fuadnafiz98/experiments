/**
 * Help for a search whose words match nothing well. It looks for the closest records and documents by meaning, in every channel
 * the person can read and without their filters, because an unsure person is often wrong about those too. What they left out with a
 * minus stays out: that is no guess.
 */
import type { DatabaseSync } from "node:sqlite";
import type { FurtherSearch, SearchHelp, SearchHit, SearchRequest, SearchScope } from "./contract";
import { leavesOut, type TextConditions } from "./query-syntax";
import type { Rewriter, Rewriting } from "./rewrite";
import type { Viewer } from "./scoped";
import { farness, measuresMeaning, respelled, search } from "./search";

const shown = 5;
/** Enough of each kind to choose from. */
const perScope = 6;

const hasFilters = ({ channelIds, authorIds, kinds, from, to }: SearchRequest) => Boolean(channelIds?.length || authorIds?.length || kinds?.length || from || to);

/** Records come from messages, so a message that is also a record would be shown twice. */
const sourceOf = (hit: SearchHit) => hit.id.replace(/^r-/, "");

/**
 * The closest hits of all searches, each thing once. Records and documents come first, because small talk is near every casual
 * text. A record stands for the message it came from. A hit of a search that the model wrote counts the same as one of the typed
 * text: its distance already says how well it fits. A Reef with the extension `max-distance` leaves out what is too far already.
 */
export function closest(lists: SearchHit[][], limit = shown): SearchHit[] {
  const best = new Map<string, { hit: SearchHit; far: number }>();
  for (const hit of lists.flat()) {
    const far = farness(hit);
    if (far === null || far > 0) continue;
    const key = sourceOf(hit);
    const known = best.get(key);
    if (!known) best.set(key, { hit, far });
    else best.set(key, { hit: hit.scope === "memory" ? hit : known.hit, far: Math.min(far, known.far) });
  }
  const hits = [...best.values()].sort((a, b) => Number(a.hit.scope === "messages") - Number(b.hit.scope === "messages") || a.far - b.far).map(({ hit }) => hit);
  return currentFirst(hits).slice(0, limit);
}

/** Two versions of a decision read alike, so distance says little about which one to show first. The one that holds today takes the better place. */
function currentFirst(hits: SearchHit[]): SearchHit[] {
  const ordered = [...hits];
  for (const [index, hit] of ordered.entries()) {
    if (hit.scope !== "memory" || !hit.replaced) continue;
    const current = ordered.findIndex((other, place) => place > index && other.scope === "memory" && other.kind === hit.kind && other.title === hit.title && !other.replaced);
    if (current > 0) [ordered[index], ordered[current]] = [ordered[current]!, hit];
  }
  return ordered;
}

export async function searchHelp(db: DatabaseSync, viewer: Viewer, request: SearchRequest & { conditions?: TextConditions }, { rewriter, rewrite }: { rewriter: Rewriter | null; rewrite: boolean }): Promise<SearchHelp> {
  const started = performance.now();
  const text = request.query.trim();
  const withoutFilters = hasFilters(request);
  const help: SearchHelp = { hits: [], searches: [], withoutFilters, modelAvailable: rewriter !== null, model: null, modelMs: 0, reef: [], tookMs: 0 };
  // Without a neural model nothing tells close from far.
  if (!text || !measuresMeaning()) return help;

  const conditions = leavesOut(request.conditions) ? { without: request.conditions.without } : undefined;
  const near = async (query: string, scope: SearchScope): Promise<SearchHit[]> => {
    const { hits, reef } = await search(db, viewer, { query, scope, mode: "semantic", sort: "relevance", limit: perScope, conditions, onlyClose: true }, { facets: false, correct: false });
    help.reef.push(...reef);
    return hits;
  };
  // The page already shows what the typed text finds in its own scope, unless filters hide it.
  const scopes = new Set<SearchScope>(["memory", "documents", ...(withoutFilters ? [request.scope] : [])]);
  const lists: SearchHit[][] = [];
  for (const scope of scopes) lists.push(await near(text, scope));

  const corrected = await respelled(help.reef, viewer, text);
  if (corrected) {
    const again: SearchHit[][] = [];
    for (const scope of scopes) again.push(await near(corrected, scope));
    // Every rare word resembles some other word. It was a mistake only if the correction leads closer to something.
    if (nearest(again) < nearest(lists)) {
      help.searches.push({ query: corrected, by: "spelling" });
      lists.push(...again);
    }
  }

  if (rewrite && rewriter) {
    const written = await rewriter(text).catch((error: unknown): Rewriting => {
      if (viewer.signal?.aborted) throw error;
      // The page goes on with what vectors found.
      console.error("No model rewrote a search", error instanceof Error ? error.message : error);
      return { searches: [], model: null, modelMs: 0 };
    });
    Object.assign(help, { model: written.model, modelMs: written.modelMs });
    help.searches.push(...written.searches.map((query): FurtherSearch => ({ query, by: "model" })));
    // One after the other: side by side the same searches took half as long again, because Reef slows down under several requests.
    for (const query of written.searches) for (const scope of new Set<SearchScope>([...scopes, request.scope])) lists.push(await near(query, scope));
  }
  help.hits = closest(lists);
  help.tookMs = Math.round(performance.now() - started);
  return help;
}

const nearest = (lists: SearchHit[][]): number => Math.min(...lists.flat().map(hit => farness(hit) ?? Infinity));
