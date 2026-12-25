/**
 * What the Reef that Shoal talks to can do. Newer versions answer from their index what older ones read every row for, and Shoal asks
 * them differently. It finds out once and remembers the answer until Reef goes away, because another version may come back.
 */
import { reefUrl } from "./reef-url";

export interface Capabilities {
  /**
   * Conditions on words, counts, one row per thread and marks come from the index, whatever the other conditions. Queries are let in
   * in the order they came, every answer says how it was found, and a hint to warm up returns at once.
   */
  fromIndex: boolean;
  /** The extension `max-distance` is on: a vector search can leave out what is too far away. */
  maxDistance: boolean;
}

const released: Capabilities = { fromIndex: false, maxDistance: false };
/** A counter that Reef has since it chooses between paths. */
const mark = "reef_query_plans_total";
const patienceMs = 2_000;

/** On the global object, because Next.js loads this module once per bundle. */
const shared = globalThis as { shoalReefCan?: { url: string; asked: Promise<Capabilities>; known?: Capabilities } };

const ask = (path: string, body?: object) => fetch(`${reefUrl()}${path}`, {
  method: body ? "POST" : "GET", headers: { Authorization: `Bearer ${process.env.REEF_API_KEY?.trim() || "missing-key"}`, ...body ? { "Content-Type": "application/json" } : {} },
  body: body && JSON.stringify(body), signal: AbortSignal.timeout(patienceMs),
});

/** The numbers that Reef counts about itself, or null when it does not show them to this key. */
export async function reefMetrics(): Promise<string | null> {
  const answer = await ask("/metrics");
  return answer.ok ? answer.text() : null;
}

/**
 * Reef refuses a field that it does not know before it looks at the value. Null while there is no namespace to ask. This query does not
 * go through `scoped.ts`, so its condition is one that no row meets: whatever Reef makes of it, no content comes back.
 */
async function knowsMaxDistance(): Promise<boolean | null> {
  const list = await ask("/v1/namespaces?prefix=shoal-&page_size=1");
  const [first] = list.ok ? (await list.json() as { namespaces: { id: string }[] }).namespaces : [];
  if (!first) return null;
  const answer = await ask(`/v2/namespaces/${encodeURIComponent(first.id)}/query`, { rank_by: ["id", "asc"], filters: ["id", "In", []], limit: 1, include_attributes: false, max_distance: 1 });
  if (answer.status === 404) return null;
  return !/unsupported query option/i.test(await answer.text());
}

/** SHOAL_REEF_FEATURES=released makes Shoal treat any Reef like the released one, for comparisons. */
export async function capabilities(): Promise<Capabilities> {
  if (process.env.SHOAL_REEF_FEATURES?.trim() === "released") return released;
  const url = reefUrl();
  if (shared.shoalReefCan?.url === url) return shared.shoalReefCan.asked;
  const entry: NonNullable<typeof shared.shoalReefCan> = { url, asked: Promise.resolve(released) };
  entry.asked = (async () => {
    // What is not known yet is asked again next time.
    const forget = () => { if (shared.shoalReefCan === entry) shared.shoalReefCan = undefined; };
    try {
      const fromIndex = (await reefMetrics())?.includes(mark) ?? false;
      const maxDistance = fromIndex ? await knowsMaxDistance() : false;
      if (maxDistance === null) forget();
      return entry.known = { fromIndex, maxDistance: maxDistance ?? false };
    } catch {
      forget();
      return released;
    }
  })();
  shared.shoalReefCan = entry;
  return entry.asked;
}

/** What is known already, for places that must not wait. The least that every Reef can do until then. */
export const knownCapabilities = (): Capabilities => process.env.SHOAL_REEF_FEATURES?.trim() === "released" ? released : shared.shoalReefCan?.known ?? released;

/** Another Reef may answer after this one stopped. */
export const forgetCapabilities = (): void => { shared.shoalReefCan = undefined; };
