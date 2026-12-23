/**
 * Writes, edits, deletes and changes the schema of a copy of one year of messages, and searches at the same time:
 * node --import tsx scripts/reef-probes-writes.ts [--out file]. The copy is deleted at the end.
 */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { AttributeSchema, AttributeSchemaConfig } from "@turbopuffer/turbopuffer/resources/namespaces";
import { messageRow, schemas } from "../apps/web/lib/namespaces";
import { reef } from "../apps/web/lib/reef";
import type { Query } from "../apps/web/lib/scoped";
import { pages } from "../apps/web/lib/store";
import { and, database, describeError, finish, messages, oneTypo, percentile, readable, round, scratch } from "./reef-probes-shared";

const client = reef().namespace(scratch);
const elsewhere = reef().namespace(`${scratch}-other`);
const once = { maxRetries: 0 };
const results: Record<string, unknown>[] = [];
const note = (id: string, what: string, numbers: Record<string, unknown>) => {
  results.push({ id, what, ...numbers });
  console.log(`${id.padEnd(24)} ${what.padEnd(70)} ${JSON.stringify(numbers)}`);
};
async function timed<T>(run: () => Promise<T>): Promise<[number, T | string]> {
  const started = performance.now();
  const result = await run().catch(describeError);
  return [round(performance.now() - started), result];
}
/** Runs a query until the condition holds and says how long that took and how often it asked. */
async function until(query: Query, holds: (rows: number) => boolean): Promise<{ ms: number; asked: number }> {
  const started = performance.now();
  for (let asked = 1; ; asked++) {
    const { rows, aggregations } = await client.query(query);
    if (holds(Number(aggregations?.count ?? rows?.length ?? 0))) return { ms: round(performance.now() - started), asked };
    if (performance.now() - started > 30_000) return { ms: Infinity, asked };
  }
}
/** Keeps searching, and keeps posting to another namespace, until it is called again. Says how long the slowest took. */
function meanwhile(): () => Promise<object> {
  let busy = true;
  const slowest = { slowestSearchMeanwhile: 0, slowestPostMeanwhile: 0, failedPosts: "" };
  const searching = (async () => { while (busy) slowest.slowestSearchMeanwhile = Math.max(slowest.slowestSearchMeanwhile, (await timed(() => client.query(search("Saltmere"))))[0]); })();
  const posting = (async () => {
    while (busy) {
      const [ms, answer] = await timed(() => elsewhere.write({ upsert_rows: [{ id: 1, text: "hello" }] }, once));
      slowest.slowestPostMeanwhile = Math.max(slowest.slowestPostMeanwhile, ms);
      if (typeof answer === "string") slowest.failedPosts = answer;
    }
  })();
  return async () => { busy = false; await Promise.all([searching, posting]); return slowest; };
}
const search = (text: string, filters: Filter = readable): Query => ({ rank_by: ["text", "BM25", text], limit: 20, filters, include_attributes: ["text"] });
const count = (filters: Filter): Query => ({ aggregate_by: { count: ["Count"] }, filters });

await client.deleteAll().catch(() => {});
const [copyMs, copied] = await timed(() => client.write({ copy_from_namespace: messages }, once));
note("copy", "copy a year of messages to work on", { ms: copyMs, error: typeof copied === "string" ? copied : null });
const total = Number((await client.query({ aggregate_by: { count: ["Count"] } })).aggregations?.count);

// --- One message at a time, as people post ---
const [sample] = pages.messages(database, "2025", 0, 1);
const base = messageRow(sample!.item);
const posts: number[] = [];
const visible: number[] = [];
for (let i = 0; i < 20; i++) {
  const word = `quokka${i}x`;
  const [ms] = await timed(() => client.write({ upsert_rows: [{ ...base, id: `probe-${i}`, text: `The ${word} crate is ready.` }], schema: schemas.messages(), distance_metric: "cosine_distance" }, once));
  posts.push(ms);
  visible.push((await until(search(word), rows => rows === 1)).ms);
}
note("post", "write one message, then find it by a new word", { writeP50: percentile(posts, 0.5), writeMax: Math.max(...posts), findP50: percentile(visible, 0.5), findMax: Math.max(...visible) });

// --- A burst of writes while somebody searches ---
const rows = pages.messages(database, "2025", 0, 5_120).map(({ item }, index) => ({ ...messageRow(item), id: `burst-${index}` }));
const query = search("photos customer");
const idle: number[] = [];
for (let i = 0; i < 10; i++) idle.push((await timed(() => client.query(query)))[0]);
let writing = true;
const during: number[] = [];
const failures: string[] = [];
const reader = (async () => {
  while (writing) {
    const [ms, answer] = await timed(() => client.query(query));
    during.push(ms);
    if (typeof answer === "string") failures.push(answer);
  }
})();
const batches: number[] = [];
const started = performance.now();
for (let i = 0; i < rows.length; i += 256) batches.push((await timed(() => client.write({ upsert_rows: rows.slice(i, i + 256), schema: schemas.messages(), distance_metric: "cosine_distance" }, once)))[0]);
const seconds = (performance.now() - started) / 1000;
writing = false;
await reader;
note("burst", "search while 5,120 messages are written in batches of 256", {
  idleP50: percentile(idle, 0.5), duringP50: percentile(during, 0.5), duringP95: percentile(during, 0.95), duringMax: Math.max(...during), failures: failures.length,
  rowsPerSecond: Math.round(rows.length / seconds), batchP50: percentile(batches, 0.5), batchMax: Math.max(...batches),
});

// --- Editing and removing ---
const [editMs, edited] = await timed(() => client.write({ patch_rows: [{ id: "probe-1", text: "This message was removed by its author." }] }, once));
note("patch-text", "change the text of one message with patch_rows", { ms: editMs, error: typeof edited === "string" ? edited : null, oldTextFound: (await client.query(search("quokka1x"))).rows?.length });
const [patchMs, patched] = await timed(() => client.write({ patch_rows: [{ id: "probe-2", kind: "decision" }] }, once));
note("patch-kind", "change the kind of one message with patch_rows", { ms: patchMs, error: typeof patched === "string" ? patched : null });
const [replaceMs] = await timed(() => client.write({ upsert_rows: [{ ...base, id: "probe-1", text: "This message was removed by its author." }], schema: schemas.messages(), distance_metric: "cosine_distance" }, once));
note("redact", "replace the row of one message instead", { ms: replaceMs, goneAfter: (await until(search("quokka1x"), found => found === 0)).ms });

const channels = (database.prepare("SELECT channel_id AS id, COUNT(*) AS n FROM messages WHERE ts >= '2025' AND ts < '2026' GROUP BY 1 ORDER BY 2 DESC").all() as { id: string }[]);
const [first, second, third] = [channels[0]!, channels[1]!, channels[2]!];
async function whole(id: string, what: string, channel: string, write: object, gone: Filter) {
  const before = Number((await client.query(count(["channel_id", "Eq", channel]))).aggregations?.count);
  const during = meanwhile();
  let calls = 0;
  let affected = 0;
  let error: string | null = null;
  const begun = performance.now();
  for (let more = true; more; calls++) {
    const [, answer] = await timed(() => client.write(write as Parameters<typeof client.write>[0], once));
    if (typeof answer === "string") { error = answer; break; }
    affected += answer.rows_affected;
    more = Boolean((answer as { rows_remaining?: boolean }).rows_remaining);
  }
  const ms = round(performance.now() - begun);
  const slowest = await during();
  note(id, what, { rows: before, affected, calls, ms, remainingAfterwards: Number((await client.query(count(gone))).aggregations?.count), ...slowest, error });
}
await whole("rename-channel", "move a channel's messages with patch_by_filter", first.id, { patch_by_filter: { filters: ["channel_id", "Eq", first.id], patch: { channel_id: "c-merged" } }, patch_by_filter_allow_partial: true }, ["channel_id", "Eq", first.id]);
await whole("delete-channel", "delete a channel's messages with delete_by_filter", second.id, { delete_by_filter: ["channel_id", "Eq", second.id], delete_by_filter_allow_partial: true }, ["channel_id", "Eq", second.id]);
await whole("delete-old", "delete everything before June (retention)", third.id, { delete_by_filter: ["ts", "Lt", "2025-06-01T00:00:00Z"], delete_by_filter_allow_partial: true }, ["ts", "Lt", "2025-06-01T00:00:00Z"]);

// --- Changing the schema of a namespace in use ---
const probe = async (id: string, what: string, schema: Record<string, AttributeSchema>, query: Query) => {
  const [before] = await timed(() => client.query(search("Saltmere")));
  const during = meanwhile();
  const [ms, changed] = await timed(() => client.updateSchema({ schema }, once));
  const slowest = await during();
  const [queryMs, answer] = await timed(() => client.query(query));
  note(id, what, { changeMs: ms, error: typeof changed === "string" ? changed : null, searchBefore: before, ...slowest, firstQueryMs: queryMs, rows: typeof answer === "string" ? answer : answer.rows?.length, examined: typeof answer === "string" ? null : answer.performance.exhaustive_search_count });
};
const text = schemas.messages().text as AttributeSchemaConfig;
const newest = (filter: Filter): Query => ({ rank_by: ["ts", "desc"], limit: 20, include_attributes: ["text"], filters: and(readable, filter) });
await probe("schema-fuzzy", "add a fuzzy index, then find a misspelled word", { text: { ...text, fuzzy: true } }, newest(["text", "Fuzzy", "barometr", oneTypo]));
await probe("schema-regex", "add a regex index, then search part of a word", { text: { ...text, fuzzy: true, regex: true } }, newest(["text", "Regex", "barom[a-z]+"]));
await probe("schema-glob", "search part of a word with IGlob", { text: { ...text, fuzzy: true, regex: true, glob: true } }, newest(["text", "IGlob", "*barom*"]));
await probe("schema-folding", "switch on ascii_folding, then search", { text: { ...text, fuzzy: true, regex: true, glob: true, full_text_search: { language: "english", stemming: true, remove_stopwords: true, ascii_folding: true } } }, search("barometer"));
const [phraseMs, phrases] = await timed(() => client.query({ rank_by: ["Sum", [["text", "BM25", "barometr"], ["text", "Fuzzy", "barometr", oneTypo]]], limit: 20, filters: readable }));
note("fuzzy-rank", "BM25 plus Fuzzy as one ranking", { ms: phraseMs, rows: typeof phrases === "string" ? phrases : phrases.rows?.length });

const [deleteMs] = await timed(() => client.deleteAll());
note("delete-namespace", "delete the copy", { ms: deleteMs, rows: total });
await elsewhere.deleteAll();
finish(results);
