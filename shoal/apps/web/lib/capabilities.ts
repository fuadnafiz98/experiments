import { reefUrl } from "./reef-url";

export interface Capabilities {
  fromIndex: boolean;
  maxDistance: boolean;
  patterns: boolean;
}

const released: Capabilities = { fromIndex: false, maxDistance: false, patterns: false };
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

const queryPath = (namespace: string) => `/v2/namespaces/${encodeURIComponent(namespace)}/query`;

async function knowsMaxDistance(namespace: string): Promise<boolean | null> {
  const answer = await ask(queryPath(namespace), { rank_by: ["id", "asc"], filters: ["id", "In", []], limit: 1, include_attributes: false, max_distance: 1 });
  if (answer.status === 404) return null;
  return !/unsupported query option/i.test(await answer.text());
}

async function findsPatterns(namespace: string): Promise<boolean | null> {
  const metadata = await ask(`/v2/namespaces/${encodeURIComponent(namespace)}/metadata`);
  if (!metadata.ok) return null;
  const { schema, index } = await metadata.json() as { schema: Record<string, { regex?: boolean }>; index?: { status: string } };
  const attribute = Object.keys(schema).find(name => schema[name]!.regex);
  if (!attribute) return false;
  const answer = await ask(queryPath(namespace), { rank_by: ["id", "asc"], filters: [attribute, "Regex", "qzxqzx"], limit: 1, include_attributes: false });
  await answer.arrayBuffer();
  if (answer.ok && !answer.headers.get("x-reef-plan")?.includes("scan")) return true;
  return index?.status === "updating" ? null : false;
}

async function probe(): Promise<Record<"maxDistance" | "patterns", boolean | null>> {
  const list = await ask("/v1/namespaces?prefix=shoal-&page_size=1");
  const [first] = list.ok ? (await list.json() as { namespaces: { id: string }[] }).namespaces : [];
  return first ? { maxDistance: await knowsMaxDistance(first.id), patterns: await findsPatterns(first.id).catch(() => false) } : { maxDistance: null, patterns: null };
}

/**
 * Finds out what the running Reef can do.
 * `patterns` says whether it finds similar words and patterns in its index instead of reading every text.
 * The answer is remembered until Reef goes away, because another version may come back, but not while Reef still builds that index. SHOAL_REEF_FEATURES=released makes Shoal treat any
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
      const { maxDistance, patterns } = fromIndex ? await probe() : released;
      if (maxDistance === null || patterns === null) forget();
      return entry.known = { fromIndex, maxDistance: maxDistance ?? false, patterns: patterns ?? false };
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
