/** Sends requests that a developer gets wrong, or that turbopuffer documents and Shoal wanted, and prints what Reef answers. */
import type { Query } from "../apps/web/lib/scoped";
import { reef } from "../apps/web/lib/reef";
import { describeError, finish, messages, oneTypo, readable } from "./reef-probes-shared";

const base = { rank_by: ["text", "BM25", "gateway"], limit: 5, include_attributes: false } as Query;
const newest = { rank_by: ["ts", "desc"], limit: 5, include_attributes: false } as Query;
const requests: Record<string, object> = {
  "unknown attribute in a filter": { ...base, filters: ["chanel_id", "Eq", "c1"] },
  "unknown attribute in rank_by": { ...base, rank_by: ["body", "BM25", "gateway"] },
  "unknown attribute in include_attributes": { ...base, include_attributes: ["body"] },
  "unknown attribute in group_by": { aggregate_by: { n: ["Count"] }, group_by: ["body"], limit: 10 },
  "misspelled operator": { ...base, filters: ["channel_id", "Equals", "c1"] },
  "empty In": { ...base, filters: ["channel_id", "In", []] },
  "number for a string attribute": { ...base, filters: ["channel_id", "Eq", 7] },
  "text that is no date": { ...newest, filters: ["ts", "Gte", "last week"] },
  "filter on an attribute that is not filterable": { ...newest, filters: ["text", "Eq", "On it."] },
  "BM25 on an attribute without full text search": { ...base, rank_by: ["channel_id", "BM25", "c1"] },
  "BM25 with an empty query": { ...base, rank_by: ["text", "BM25", ""] },
  "BM25 with 9,000 characters": { ...base, rank_by: ["text", "BM25", "gateway ".repeat(1_125)] },
  "limit of 20,000": { ...base, limit: 20_000 },
  "no rank_by": { limit: 5 },
  "Highlight with a filter only": { ...newest, filters: ["text", "ContainsAllTokens", "gateway"], compute_attributes: { snippet: ["Highlight", "text"] } },
  "Fuzzy without a fuzzy index": { ...newest, filters: ["text", "Fuzzy", "gatway", oneTypo] },
  "Fuzzy with a plain number of edits": { ...newest, filters: ["text", "Fuzzy", "gatway", { max_edit_distance: 1 }] },
  "Regex without a regex index": { ...newest, filters: ["text", "Regex", "gatew.y"] },
  "IGlob on text": { ...newest, filters: ["text", "IGlob", "*gatew*"] },
  "facets next to results in one query": { ...base, aggregate_by: { n: ["Count"] }, group_by: ["channel_id"] },
  "sort by two attributes": { ...newest, rank_by: [["reply_count", "desc"], ["ts", "desc"]] },
  "DateTrunc month": { aggregate_by: { n: ["Count"] }, group_by: [{ month: ["DateTrunc", "month", "ts"] }], limit: 12 },
  "sorted groups (busiest channels first)": { aggregate_by: { n: ["Count"] }, group_by: ["channel_id"], limit: 5, order_by: ["n", "desc"] },
  "more groups than the limit": { aggregate_by: { n: ["Count"] }, group_by: ["channel_id", "kind"], limit: 5 },
  "count with BM25 as rank_by": { ...base, aggregate_by: { n: ["Count"] } },
  "a misspelled parameter": { ...base, filter: readable },
};
const results: { what: string; answer: string }[] = [];
for (const [what, request] of Object.entries(requests)) {
  const answer = await reef().namespace(messages).query(request as Query).then(
    ({ rows, aggregation_groups, aggregations }) => `accepted: ${JSON.stringify(aggregations ?? aggregation_groups?.slice(0, 3) ?? `${rows?.length} rows`)}`, describeError);
  results.push({ what, answer });
  console.log(`${what.padEnd(48)} ${answer.slice(0, 260)}`);
}
finish(results);
