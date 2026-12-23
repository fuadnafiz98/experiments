/**
 * Compares Reef's counts and rankings with SQL over the app database, and with a second Reef that has no indexes:
 * node --import tsx scripts/reef-probes-correctness.ts [--other http://127.0.0.1:8788] [--out file]
 */
import { Turbopuffer } from "@turbopuffer/turbopuffer";
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import { reef } from "../apps/web/lib/reef";
import type { Query } from "../apps/web/lib/scoped";
import { and, database, describeError, finish, options, readable, viewerId } from "./reef-probes-shared";

interface Row { id: string; channel_id: string; author_id: string; ts: string; text: string; kind: string; reply_count: number; month: string; thread_id: string | null }
const ids = new Set((readable as [string, string, string[]])[2]);
const rows = (database.prepare("SELECT id, channel_id, author_id, ts, text, kind, reply_count, substr(ts, 1, 7) AS month, thread_id FROM messages").all() as unknown as Row[]);
const byYear = Map.groupBy(rows, row => row.ts.slice(0, 4));
const differences: string[] = [];
let compared = 0;
function same(what: string, actual: unknown, expected: unknown): void {
  compared++;
  const [a, b] = [JSON.stringify(actual), JSON.stringify(expected)];
  if (a === b) return;
  differences.push(`${what}: Reef ${a?.slice(0, 300)}, expected ${b?.slice(0, 300)}`);
  console.log(`DIFFERENT ${differences.at(-1)}`);
}

const word = (text: string) => new RegExp(`(?<![\\p{L}\\p{N}])${text}(?![\\p{L}\\p{N}])`, "iu");
const conditions: [string, Filter, (row: Row) => boolean][] = [
  ["In", readable, row => ids.has(row.channel_id)],
  ["In and range", and(readable, ["ts", "Gte", "2025-03-01T00:00:00Z"], ["ts", "Lt", "2025-06-01T00:00:00Z"]), row => ids.has(row.channel_id) && row.ts >= "2025-03-01" && row.ts < "2025-06-01"],
  ["In, Eq and Not", and(readable, ["author_id", "Eq", viewerId], ["Not", ["channel_id", "Eq", "c1"]]), row => ids.has(row.channel_id) && row.author_id === viewerId && row.channel_id !== "c1"],
  ["Or", ["Or", [["kind", "Eq", "decision"], ["reply_count", "Gte", 6]]], row => row.kind === "decision" || row.reply_count >= 6],
  ["NotIn", ["channel_id", "NotIn", ["c1", "c2", "c3"]], row => !["c1", "c2", "c3"].includes(row.channel_id)],
  ["null", ["thread_id", "Eq", null], row => row.thread_id === null],
  ["not null", ["thread_id", "NotEq", null], row => row.thread_id !== null],
  ["a word", ["text", "ContainsAllTokens", "turbidity"], row => word("turbidity").test(row.text)],
  ["two words", ["text", "ContainsAllTokens", "relay mast"], row => word("relay").test(row.text) && word("masts?").test(row.text)],
  ["a phrase", ["text", "ContainsTokenSequence", "relay mast"], row => word("relay masts?").test(row.text)],
  ["any word", ["text", "ContainsAnyToken", "otter Saltmere"], row => word("otters?").test(row.text) || word("Saltmere").test(row.text)],
];
for (const [year, all] of byYear) {
  const namespace = reef().namespace(`shoal-messages-${year}`);
  for (const [name, filters, test] of conditions) {
    const expected = all.filter(test);
    same(`${year} count, ${name}`, (await namespace.query({ aggregate_by: { n: ["Count"] }, filters })).aggregations?.n, expected.length);
    const groups = (await namespace.query({ aggregate_by: { n: ["Count"] }, group_by: ["month"], limit: 100, filters })).aggregation_groups ?? [];
    const counted = [...Map.groupBy(expected, row => row.month)].map(([month, items]) => [month, items.length]).sort();
    same(`${year} per month, ${name}`, groups.map(group => [group.month, group.n]).sort(), counted);
    const newest = (await namespace.query({ rank_by: ["ts", "desc"], limit: 50, filters, include_attributes: false })).rows?.map(row => row.id);
    same(`${year} newest, ${name}`, newest, expected.toSorted((a, b) => b.ts.localeCompare(a.ts)).slice(0, 50).map(row => row.id));
  }
  for (const [text, pattern] of [["Saltmere", word("Saltmere")], ["otter", word("otters?")], ["turbidity", word("turbidity")]] as const) {
    const expected = all.filter(row => ids.has(row.channel_id) && pattern.test(row.text)).map(row => row.id).sort();
    const { rows: found } = await namespace.query({ rank_by: ["text", "BM25", text], limit: 10_000, filters: readable, include_attributes: false });
    same(`${year} BM25 matches of ${text}`, found?.map(row => String(row.id)).sort(), expected);
  }
}

if (options.other) {
  const other = new Turbopuffer({ baseURL: options.other, apiKey: process.env.REEF_API_KEY, maxRetries: 0, timeout: 120_000 });
  const texts = ["photos", "photos customer", "Who should I ask about the bootloader?", "gateway customer photos today", "calibration rig", "the", "Köln 水位", "Saltmere relay mast after the update"];
  const queries: [string, Query][] = texts.flatMap((text): [string, Query][] => [
    [`BM25 "${text}"`, { rank_by: ["text", "BM25", text], limit: 50 }],
    [`BM25 "${text}" In`, { rank_by: ["text", "BM25", text], limit: 50, filters: readable }],
    [`BM25 "${text}" In, offset`, { rank_by: ["text", "BM25", text], limit: 20, offset: 40, filters: readable }],
    [`BM25 "${text}" one per thread`, { rank_by: ["text", "BM25", text], limit: { total: 20, per: { attributes: ["thread_id"], limit: 1 } } }],
    [`ANN "${text}" In`, { rank_by: ["text", "ANN", ["Embed", text]], limit: 20, filters: readable }],
  ]);
  for (const [, filters] of conditions) queries.push([`BM25 with ${JSON.stringify(filters).slice(0, 60)}`, { rank_by: ["text", "BM25", "photos customer"], limit: 50, filters }]);
  for (const namespace of ["shoal-messages-2025", "shoal-threads", "shoal-documents"]) {
    const field = namespace === "shoal-threads" ? "summary" : "text";
    for (const [name, query] of queries) {
      if (namespace !== "shoal-messages-2025" && (JSON.stringify(query).includes("thread_id") || JSON.stringify(query).includes("reply_count") || (query.filters && name.startsWith("BM25 with")))) continue;
      const request = JSON.parse(JSON.stringify(query).replaceAll('["text"', `["${field}"`)) as Query;
      const ask = (client: Turbopuffer) => client.namespace(namespace).query({ ...request, include_attributes: false }).then(({ rows: found }) => found?.map(row => [row.id, Number(row.$dist).toFixed(5)]), describeError);
      same(`${namespace} ${name} against scans`, await ask(reef()), await ask(other));
    }
  }
}
console.log(`${compared} comparisons, ${differences.length} different`);
finish({ compared, differences });
