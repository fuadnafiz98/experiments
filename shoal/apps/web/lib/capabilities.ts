import { reefUrl } from "./reef-url";

export interface Capabilities {
  fromIndex: boolean;
  maxDistance: boolean;
}

const released: Capabilities = { fromIndex: false, maxDistance: false };
const mark = "reef_query_plans_total";
const patienceMs = 2_000;

const shared = globalThis as { shoalReefCan?: { url: string; asked: Promise<Capabilities>; known?: Capabilities } };

const ask = (path: string, body?: object) => fetch(`${reefUrl()}${path}`, {
  method: body ? "POST" : "GET", headers: { Authorization: `Bearer ${process.env.REEF_API_KEY?.trim() || "missing-key"}`, ...body ? { "Content-Type": "application/json" } : {} },
  body: body && JSON.stringify(body), signal: AbortSignal.timeout(patienceMs),
});

/** Reads the numbers that Reef counts about itself, or null when it does not show them to this key. */
export async function reefMetrics(): Promise<string | null> {
  const answer = await ask("/metrics");
  return answer.ok ? answer.text() : null;
}

async function knowsMaxDistance(): Promise<boolean | null> {
  const list = await ask("/v1/namespaces?prefix=shoal-&page_size=1");
  const [first] = list.ok ? (await list.json() as { namespaces: { id: string }[] }).namespaces : [];
  if (!first) return null;
  const answer = await ask(`/v2/namespaces/${encodeURIComponent(first.id)}/query`, { rank_by: ["id", "asc"], filters: ["id", "In", []], limit: 1, include_attributes: false, max_distance: 1 });
  if (answer.status === 404) return null;
  return !/unsupported query option/i.test(await answer.text());
}

/**
 * Finds out what the running Reef can do.
 * The answer is remembered until Reef goes away, because another version may come back. SHOAL_REEF_FEATURES=released makes Shoal treat any
 * Reef like the released version, for comparisons.
 */
export async function capabilities(): Promise<Capabilities> {
  if (process.env.SHOAL_REEF_FEATURES?.trim() === "released") return released;
  const url = reefUrl();
  if (shared.shoalReefCan?.url === url) return shared.shoalReefCan.asked;
  const entry: NonNullable<typeof shared.shoalReefCan> = { url, asked: Promise.resolve(released) };
  entry.asked = (async () => {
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

/**
 * Returns the capabilities known so far, for places that must not wait.
 * Until Reef has answered, it is the least that every version can do.
 */
export const knownCapabilities = (): Capabilities => process.env.SHOAL_REEF_FEATURES?.trim() === "released" ? released : shared.shoalReefCan?.known ?? released;

/** Forgets the capabilities, because another Reef may answer after this one stopped. */
export const forgetCapabilities = (): void => { shared.shoalReefCan = undefined; };
