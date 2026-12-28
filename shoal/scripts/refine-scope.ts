import { spawnSync } from "node:child_process";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { fileURLToPath } from "node:url";
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import { meets } from "../apps/web/lib/app-query";
import { moveThread } from "../apps/web/lib/changes";
import type { Id, SearchScope } from "../apps/web/lib/contract";
import { openDatabase, transaction } from "../apps/web/lib/db";
import { currentRows } from "../apps/web/lib/index-writes";
import { messageNamespace, scopeOf, singleNamespace, textAttribute } from "../apps/web/lib/namespaces";
import { type Waiting, waitingIn } from "../apps/web/lib/outdated";
import { mostRows, type Query, scopedChannelQueries, scopedFusion, scopedHighlights, scopedQuery, scopedRerank, scopedVectors, scopedWordQueries, type Viewer, viewerFilter, viewerFor, within } from "../apps/web/lib/scoped";
import { type CountGroup, countMessages, respelled, search } from "../apps/web/lib/search";
import * as store from "../apps/web/lib/store";
import { type RecordedQuery, startFakeReef } from "../apps/web/lib/testing/fake-reef";
import { Random } from "./company/random";

type Values = Record<string, unknown>;
type Encoded = unknown[];
type Mode = "honest" | "ignoring" | "lying";
interface Reply { rows: [string, string][] | null; groups: { fields: [string, unknown][]; count: number }[] | null; total: number | null }
interface Asked { recorded: RecordedQuery; reply: Reply; met: string[] }
interface Answer { sent: unknown; met: string[]; counted: unknown; rows: [string, unknown, string][] | null; groups: unknown; own: string[] }

const seed = Number(process.env.SHOAL_SCOPE_SEED ?? 1);
const worlds = Number(process.env.SHOAL_SCOPE_WORLDS ?? 160);
const casesPerWorld = 25;
const random = new Random(seed);

const scopes: SearchScope[] = ["messages", "threads", "memory", "documents"];
const years = ["2024", "2025"];
const allNamespaces = [...years.map(year => messageNamespace(year)), ...Object.values(singleNamespace)];
const commonWords = ["budget", "coffee", "office", "gateway", "sampling", "battery"];
const letters = "bcdfghjklmnpqrstvwxz";
const simple = new Set(["Eq", "NotEq", "In", "NotIn", "Gt", "Gte", "Lt", "Lte"]);

const counted = new Map<string, number>();
const count = (what: string, by = 1) => { counted.set(what, (counted.get(what) ?? 0) + by); };
const differences: string[] = [];
const differs = (what: string, detail: unknown) => { count("differences"); if (differences.length < 12) differences.push(`${what}: ${JSON.stringify(detail).slice(0, 1_500)}`); };
const sameSet = (a: Iterable<string>, b: Iterable<string>) => JSON.stringify([...new Set(a)].sort()) === JSON.stringify([...new Set(b)].sort());
function compare(what: string, real: unknown, model: unknown, context?: unknown): void {
  count("comparisons");
  if (JSON.stringify(real) !== JSON.stringify(model)) differs(what, { real, model, context });
}

const lines: string[] = [];
const readers: ((reply: never) => void)[] = [];
function ask<T>(request: object, read: (reply: T) => void = () => {}): void {
  lines.push(JSON.stringify(request));
  readers.push(read as (reply: never) => void);
}

let wordsMade = 0;
function ownWord(): string {
  let [n, word] = [wordsMade++, "quz"];
  for (let i = 0; i < 6; i++) { word += letters[n % letters.length]; n = Math.floor(n / letters.length); }
  return `${word}o`;
}

interface World { db: DatabaseSync; people: Id[]; channels: Id[]; index: Map<string, Row[]>; words: Map<string, { scope: SearchScope; id: Id }>; isFresh: boolean }

const time = () => `${random.pick(years)}-${String(random.int(1, 12)).padStart(2, "0")}-${String(random.int(1, 28)).padStart(2, "0")}T09:00:00.000Z`;
const kinds = ["message", "decision", "problem"] as const;

function newWorld(): World {
  const db = openDatabase(":memory:");
  const people = ["p1", "p2", "p3", "p4"];
  const channels = Array.from({ length: random.int(2, 8) }, (_, index) => `c${index + 1}`);
  const words = new Map<string, { scope: SearchScope; id: Id }>();
  const textOf = (scope: SearchScope, id: Id) => { const word = ownWord(); words.set(word, { scope, id }); return `${random.sample(commonWords, random.int(1, 3)).join(" ")} ${word}`; };
  transaction(db, () => {
    for (const id of people) db.prepare("INSERT INTO people (id, name, handle, title, team, is_admin) VALUES (?, ?, ?, '', '', ?)").run(id, `Person ${id}`, id, Number(random.chance(0.4)));
    for (const id of channels) {
      const kind = random.pick(["public", "private", "private", "dm"]);
      db.prepare("INSERT INTO channels (id, name, kind, topic) VALUES (?, ?, ?, '')").run(id, `name-${id}`, kind);
      for (const person of random.sample(people, kind === "dm" ? 2 : random.int(0, 4))) db.prepare("INSERT INTO memberships (channel_id, person_id) VALUES (?, ?)").run(id, person);
    }
    for (let i = 1; i <= random.int(8, 24); i++) {
      const [id, channelId, ts, authorId] = [`m${i}`, random.pick(channels), time(), random.pick(people)];
      const isRoot = random.chance(0.4);
      store.insertMessage(db, { id, channelId, authorId, ts, text: textOf("messages", id), threadId: isRoot ? id : null, isRoot, replyCount: 0, kind: random.pick(kinds), topic: null, documentId: random.chance(0.2) ? "d1" : null });
      if (isRoot) store.saveThread(db, { id, channelId, startedTs: ts, lastTs: ts, messageCount: 1, participants: [authorId], summary: textOf("threads", id), status: random.pick(["open", "resolved"]) });
    }
    for (let i = 1; i <= random.int(2, 7); i++) store.saveMemory(db, { id: `r${i}`, kind: random.pick(["decision", "problem"]), statement: textOf("memory", `r${i}`), status: random.pick(["open", "resolved", "superseded"]), channelId: random.pick(channels), threadId: null, ownerId: random.pick(people), ts: time(), topic: random.pick(commonWords), sourceMessageId: "m1" });
    for (let i = 1; i <= random.int(1, 5); i++) db.prepare("INSERT INTO documents (id, channel_id, author_id, ts, title, body) VALUES (?, ?, ?, ?, ?, ?)").run(`d${i}`, random.pick(channels), random.pick(people), time(), random.pick(commonWords), textOf("documents", `d${i}`));
  });
  const ids = (table: string) => (db.prepare(`SELECT id FROM ${table}`).all() as { id: Id }[]).map(({ id }) => id);
  const index = new Map(allNamespaces.map(namespace => {
    const scope = scopeOf(namespace);
    const listed = scope === "messages" ? (db.prepare("SELECT id FROM messages WHERE substr(ts, 1, 4) = ?").all(namespace.slice(-4)) as { id: Id }[]).map(({ id }) => id) : ids(scope);
    return [namespace, currentRows(db, namespace, listed)];
  }));
  return { db, people, channels, index, words, isFresh: true };
}

const waitFor = (db: DatabaseSync, lane: string, work: object) => db.prepare("INSERT INTO index_jobs (lane, priority, work, created) VALUES (?, 0, ?, 0)").run(lane, JSON.stringify(work));

function change(world: World, isLost: boolean): void {
  const { db, people, channels } = world;
  const what = random.int(0, 8);
  const [channel, person] = [random.pick(channels), random.pick(people)];
  const row = db.prepare("SELECT id, ts FROM messages ORDER BY id LIMIT 1 OFFSET ?").get(random.int(0, 7)) as { id: Id; ts: string };
  const wait = (lane: string, work: object) => { if (isLost) world.isFresh = false; else waitFor(db, lane, work); };
  if (what === 0) db.prepare("DELETE FROM memberships WHERE channel_id = ? AND person_id = ?").run(channel, person);
  else if (what === 1) db.prepare("INSERT OR IGNORE INTO memberships (channel_id, person_id) VALUES (?, ?)").run(channel, person);
  else if (what === 2) db.prepare("UPDATE channels SET archived_ts = ? WHERE id = ?").run("2026-01-01", channel);
  else if (what === 3) db.prepare("UPDATE channels SET kind = ? WHERE id = ?").run(random.pick(["public", "private"]), channel);
  else if (what === 4) { db.prepare("UPDATE messages SET removed_ts = '2026-01-01' WHERE id = ?").run(row.id); wait(messageNamespace(row.ts), { type: "rows", ids: [row.id] }); }
  else if (what === 5 || what === 6) {
    const { documentIds } = moveThread(db, row.id, channel);
    wait(messageNamespace(row.ts), { type: "rows", ids: [row.id], moved: true });
    wait(singleNamespace.threads, { type: "rows", ids: [row.id], moved: true });
    if (documentIds.length) wait(singleNamespace.documents, { type: "documents moved", documentIds, moved: true });
  }
  else if (what === 7) { db.prepare("UPDATE memory SET channel_id = ?, status = 'open' WHERE id = 'r1'").run(channel); wait(singleNamespace.memory, { type: "rows", ids: ["r1"], moved: true }); }
  else { db.prepare("UPDATE documents SET channel_id = ? WHERE id = 'd1'").run(channel); wait(singleNamespace.documents, { type: "documents moved", documentIds: ["d1"], moved: true }); }
}

const month = (ts: string) => ts.slice(0, 7);
const pairs = (values: Values): [string, unknown][] => Object.entries(values).filter(([name, value]) => name !== "id" && (value === null || ["string", "boolean"].includes(typeof value) || Number.isInteger(value))) as [string, unknown][];
const plain = (row: Row) => ({ id: String(row.id), fields: pairs(row) });

function tellModel({ db }: World): void {
  const all = (sql: string) => db.prepare(sql).all() as Record<string, string | null>[];
  const fact = (id: unknown, channel: unknown, body: string, fields: Values) => ({ id, channel, body, fields: pairs(fields) });
  ask({
    op: "app",
    channels: all("SELECT id, kind, archived_ts FROM channels ORDER BY rowid").map(({ id, kind, archived_ts: archived }) => ({ id, kind, archived: archived !== null })),
    members: all("SELECT channel_id, person_id FROM memberships").map(row => [row.channel_id, row.person_id]),
    administrators: all("SELECT id FROM people WHERE is_admin = 1").map(({ id }) => id),
    facts: [
      ["messages", all("SELECT * FROM messages WHERE removed_ts IS NULL").map(row => fact(row.id, row.channel_id, row.text!, { text: row.text, author_id: row.author_id, ts: row.ts, month: month(row.ts!), kind: row.kind, has_document: row.document_id !== null }))],
      ["threads", all("SELECT *, (SELECT author_id FROM messages WHERE messages.id = threads.id) AS author_id FROM threads").map(row => fact(row.id, row.channel_id, row.summary!, { summary: row.summary, author_id: row.author_id, last_ts: row.last_ts, month: month(row.last_ts!), status: row.status }))],
      ["memory", all("SELECT * FROM memory").map(row => fact(row.id, row.channel_id, `${row.topic}: ${row.statement}`, { statement: `${row.topic}: ${row.statement}`, owner_id: row.owner_id, ts: row.ts, month: month(row.ts!), kind: row.kind, status: row.status }))],
      ["documents", all("SELECT * FROM documents").map(row => fact(row.id, row.channel_id, `${row.title}\n\n${row.body}`, { text: `${row.title}\n\n${row.body}`, author_id: row.author_id, ts: row.ts, month: month(row.ts!) }))],
    ],
  });
}

function encode(filter: Filter, rows: Row[]): Encoded {
  const [first, second] = filter as unknown as [string, unknown];
  if (first === "And" || first === "Or") return [first, (second as Filter[]).map(part => encode(part, rows))];
  if (first === "Not") return ["Not", encode(second as Filter, rows)];
  if (simple.has(second as string)) return filter as unknown as Encoded;
  return [first, "Words", [...new Set(rows.filter(row => meets(row, filter)).map(row => row[first]))].sort()];
}

function condition(world: World, scope: SearchScope, depth: number): Filter {
  const text = textAttribute[scope];
  const stamp = scope === "threads" ? "last_ts" : "ts";
  const author = scope === "memory" ? "owner_id" : "author_id";
  if (depth > 0 && random.chance(0.45)) {
    const parts = Array.from({ length: random.int(1, 3) }, () => condition(world, scope, depth - 1));
    return random.pick<Filter>([["And", parts], ["Or", parts], ["Not", parts[0]!]]);
  }
  const some = world.index.get(random.pick(allNamespaces.filter(namespace => scopeOf(namespace) === scope)))!.map(({ id }) => String(id));
  return random.pick<() => Filter>([
    () => ["channel_id", "In", random.sample(world.channels, random.int(0, 4))],
    () => ["channel_id", "Eq", random.pick(world.channels)],
    () => ["channel_id", "NotEq", random.pick(world.channels)],
    () => ["channel_id", "NotIn", random.sample(world.channels, 2)],
    () => ["Not", ["channel_id", "Eq", random.pick(world.channels)]],
    () => ["Or", [["channel_id", "NotEq", "none"], ["channel_id", "Eq", null]]],
    () => [author, "In", random.sample(world.people, 2)],
    () => ["month", random.pick(["Gte", "Lt", "Gt", "Lte"] as const), `${random.pick(years)}-06`],
    () => [stamp, random.pick(["Gte", "Lt"] as const), time()],
    () => ["id", random.pick(["In", "NotIn"] as const), random.sample(some, 3)],
    () => ["status", "Eq", null],
    () => ["has_document", "Eq", random.chance(0.5)],
    () => [text, "ContainsAnyToken", random.sample(commonWords, 2).join(" ")],
    () => [text, "Glob", `*${random.pick(commonWords).slice(1, 4)}*`],
    () => [text, "Fuzzy", random.pick(commonWords), {}] as unknown as Filter,
  ])();
}

const callerFilter = (world: World, scope: SearchScope): Filter | undefined => random.chance(0.15) ? undefined : condition(world, scope, 2);

let current: World;
let mode: Mode = "honest";
let asked: Asked[] = [];
let duringRequest: (() => void) | undefined;
let vectorsOf: ((id: string) => number[]) | undefined;
let highlightOf: ((id: string) => Values) | undefined;

const grouped = (rows: Row[], fields: string[]) => [...Map.groupBy(rows, row => JSON.stringify(fields.map(field => row[field] ?? null))).values()].map(group => ({ ...Object.fromEntries(fields.map(field => [field, group[0]![field] ?? null])), count: group.length }));

const answering = (recorded: RecordedQuery): Asked => {
  const rows = current.index.get(recorded.namespace)!;
  const entry = { recorded, reply: { rows: null, groups: null, total: null }, met: rows.filter(row => meets(row, recorded.query.filters as Filter)).map(({ id }) => String(id)) };
  asked.push(entry);
  return entry;
};

function repliedRows({ namespace }: RecordedQuery): ({ id: string; $dist: number } & Values)[] {
  const entry = asked.at(-1)!;
  const scope = scopeOf(namespace);
  const rows = current.index.get(namespace)!;
  let ids = mode === "honest" ? entry.met : rows.map(({ id }) => String(id));
  if (mode === "lying") ids = [...ids, "unknown", ...(scope === "documents" ? ["d1-7", "d9-0"] : ["d1-0", "m99"]), ...random.sample((current.db.prepare(`SELECT id FROM ${scope}`).all() as { id: Id }[]).map(({ id }) => scope === "documents" ? `${id}-0` : id), 2)];
  ids = random.sample([...new Set(ids)], ids.length);
  if (mode === "honest" && random.chance(0.2)) ids = ids.slice(0, 3);
  const lies = mode === "lying" ? { channel_id: random.pick(current.channels), text: "quz", ts: "2031-01-01T00:00:00.000Z" } : {};
  entry.reply.rows = ids.map((id, index) => [id, String(index + 1)]);
  return ids.map((id, index) => ({ ...lies, id, $dist: index + 1, ...(vectorsOf ? { vector: vectorsOf(id) } : {}), ...highlightOf?.(id) }));
}

function repliedGroups({ namespace, query }: RecordedQuery): Values[] {
  const entry = asked.at(-1)!;
  const rows = current.index.get(namespace)!;
  const groups: Values[] = grouped(mode === "honest" ? rows.filter(({ id }) => entry.met.includes(String(id))) : rows, query.group_by!);
  if (mode === "lying") groups.push({ count: 7_777 }, { channel_id: null, count: 5_555 }, { channel_id: "nowhere", count: 6_666 }, ...groups.slice(0, 2).map(({ channel_id: _channel, ...rest }) => ({ ...rest, count: 9_999 })), ...current.channels.map(channel_id => ({ channel_id, count: 8_888 })));
  entry.reply.groups = groups.map(({ count: sum, ...fields }) => ({ fields: Object.entries(fields), count: Number(sum) }));
  return groups;
}

const indexIds = (scope: SearchScope, ids: Iterable<Id>): Id[] => [...new Set([...ids].map(id => scope === "documents" && !id.includes("-") ? `${id}-0` : id))].sort();
const encodedWaiting = (scope: SearchScope, { ids, without }: Waiting, known: Row[]) => ({ ids: [...ids], rows: indexIds(scope, ids), without: without.map(filter => encode(filter, known)) });
const noWaiting = { ids: [], rows: [], without: [] };
const hitsOf = (rows: Values[]) => rows.map(row => [String(row.id), row.channel_id, String(row.$dist)]);
const groupsOf = (groups: Values[]) => groups.map(({ count: sum, ...fields }) => ({ fields: Object.entries(fields), count: sum }));

function assertReadable(what: string, viewer: Viewer, scope: SearchScope, rows: { id: string; channel?: unknown }[]): void {
  const { db } = current;
  const of = new Map((db.prepare(`SELECT id, channel_id FROM ${scope}`).all() as { id: string; channel_id: string }[]).map(row => [row.id, row.channel_id]));
  const channels = rows.map(({ id }) => ({ id, channel: of.get(scope === "documents" ? id.split("-")[0]! : id) }));
  ask<string[]>({ op: "now", viewer: { person: viewer.personId, channels: viewer.channelIds } }, now => {
    count("rows checked for permission", channels.length);
    for (const { id, channel } of channels) {
      if (channel === undefined || !now.includes(channel)) differs(`${what} returned an unreadable row`, { id, channel, now, person: viewer.personId });
    }
  });
}

function assertNoHiddenWord(what: string, viewer: Viewer, answer: unknown): void {
  const text = JSON.stringify(answer);
  const said = [...text.matchAll(/quz[a-z]{6}o/g)].map(([word]) => word);
  const { db } = current;
  const sources = said.map(word => {
    const { scope, id } = current.words.get(word)!;
    return { word, channel: (db.prepare(`SELECT channel_id FROM ${scope} WHERE id = ?`).get(id) as { channel_id: string }).channel_id };
  });
  ask<string[]>({ op: "now", viewer: { person: viewer.personId, channels: viewer.channelIds } }, now => {
    count("words traced to their channel", sources.length);
    for (const { word, channel } of sources) if (!now.includes(channel)) differs(`${what} shows a word of a hidden channel`, { word, channel, now, person: viewer.personId });
  });
}

const modelViewer = (viewer: Viewer) => ({ person: viewer.personId, channels: viewer.channelIds });

interface Prepared { viewer: Viewer; namespace: string; scope: SearchScope; known: Row[]; waiting: Waiting }

function prepare(): Prepared {
  const { db, people, channels, index } = current;
  const personId = random.pick(people);
  const chosen = random.chance(0.3) ? random.sample(channels, random.int(0, 3)) : [];
  const viewer = within(viewerFor(db, personId), chosen);
  ask<{ channels: string[]; filter: unknown }>({ op: "viewer", person: personId, chosen }, model => {
    compare("the channels of a viewer", viewer.channelIds, model.channels);
    compare("the filter of a viewer", viewerFilter(viewer), model.filter);
  });
  const namespace = random.pick(allNamespaces);
  const waiting = waitingIn(db, namespace);
  asked = [];
  vectorsOf = highlightOf = undefined;
  return { viewer, namespace, scope: scopeOf(namespace), waiting, known: [...index.get(namespace)!, ...waiting.rows] };
}

function mayChangeMeanwhile(): boolean {
  if (!random.chance(0.25)) return false;
  duringRequest = () => { for (let i = 0; i < 2; i++) change(current, random.chance(0.5)); };
  return true;
}

const encodedRank = ({ rank_by: rank, group_by: fields }: Query): Encoded => {
  if (!rank) return ["groups", [fields ?? []].flat()];
  return Array.isArray(rank[0]) ? ["fields", (rank as unknown as [string, string][]).map(([field, direction]) => [field, direction === "asc"])] : ["score"];
};
const loadsAll = ({ rank_by: rank, limit }: Query) => Array.isArray(rank) && rank[1] === "BM25" && limit === mostRows;

function someQuery(world: World, scope: SearchScope): Query {
  const stamp = scope === "threads" ? "last_ts" : "ts";
  const filters = callerFilter(world, scope);
  const limit = random.pick([2, 5, 1_000]);
  const more = scope === "threads" ? "status" : "month";
  return random.pick<() => Query>([
    () => ({ rank_by: [[stamp, random.pick(["asc", "desc"])], ["id", "asc"]] as unknown as Query["rank_by"], limit, filters }),
    () => ({ rank_by: [textAttribute[scope], "BM25", random.sample(commonWords, 2).join(" ")], limit: random.pick([limit, mostRows]), filters }),
    () => ({ rank_by: [textAttribute[scope], "ANN", ["Embed", random.pick(commonWords)]], limit, filters }),
    () => ({ aggregate_by: { count: ["Count"] }, group_by: random.pick([["channel_id"], ["channel_id", more], ["channel_id", "month"]]), limit, filters }),
    () => ({ aggregate_by: { count: ["Count"] }, filters }),
  ])();
}

type Results = Awaited<ReturnType<typeof scopedQuery>>;

function compareQueries(what: string, { viewer, namespace, scope, known: before, waiting }: Prepared, queries: { query: Query; channels: Id[] }[], results: Results | null, usesQueue: boolean, isHidden: boolean | null): void {
  const requests = asked;
  const answered = mode;
  const waitingNow = currentRows(current.db, namespace, [...waiting.ids]);
  const known = [...before, ...waitingNow];
  const channelsBefore = new Map(waiting.rows.map(row => [row.id, row.channel_id]));
  if (usesQueue && results) count("waiting rows that moved during the request", waitingNow.filter(({ id, channel_id: channel }) => channelsBefore.has(id) && channelsBefore.get(id) !== channel).length);
  tellModel(current);
  ask<{ answers: Answer[]; hidden: boolean }>({
    op: "query", viewer: modelViewer(viewer), scope, namespace, waiting: usesQueue ? encodedWaiting(scope, waiting, known) : noWaiting, replies: requests.map(({ reply }) => reply),
    queries: queries.map(({ query, channels }, index) => ({
      channels, filter: query.filters ? encode(query.filters as Filter, known) : null, loadsAll: loadsAll(query), rank: encodedRank(query), limit: typeof query.limit === "number" ? query.limit : mostRows, reply: index,
    })),
  }, ({ answers, hidden }) => {
    count("requests compared", requests.length);
    compare(`${what}: number of queries`, requests.length, queries.length);
    answers.forEach((model, index) => {
      const { recorded, met } = requests[index]!;
      const context = { mode: answered, query: queries[index]!.query };
      compare(`${what}: the filter`, encode(recorded.query.filters as Filter, known), model.sent, context);
      if (!sameSet(met, model.met)) differs(`${what}: the rows that meet the filter`, { met, model: model.met });
      count("filters evaluated on an index");
      const real = results?.[index];
      if (!real) return;
      compare(`${what}: groups`, real.aggregation_groups ? groupsOf(real.aggregation_groups as Values[]) : null, model.groups, context);
      const rows = real.rows ? hitsOf(real.rows) : null;
      if (encodedRank(queries[index]!.query)[0] !== "score" || !waiting.ids.size || !usesQueue) { compare(`${what}: rows`, rows, model.rows, context); return; }
      count("answers in order of a score, compared as sets");
      const [got, kept] = [rows!.map(([id]) => id as string), model.rows!.map(([id]) => id)];
      const limit = queries[index]!.query.limit as number;
      const strangers = got.filter(id => !kept.includes(id) && !model.own.includes(id));
      if (strangers.length || (got.length < limit && kept.some(id => !got.includes(id)))) differs(`${what}: rows by score`, { got, kept, own: model.own });
    });
    if (isHidden !== null) compare(`${what}: word that something was hidden`, isHidden, hidden);
  });
}

async function plainQueries(world: World): Promise<void> {
  const prepared = prepare();
  const { viewer, namespace, scope } = prepared;
  const queries = Array.from({ length: random.int(1, 3) }, () => someQuery(world, scope));
  const perChannel = viewer.channelIds.length && random.chance(0.2) ? queries.map(() => random.pick(random.chance(0.8) ? viewer.channelIds : world.channels)) : undefined;
  mayChangeMeanwhile();
  let isHidden = false;
  const results = await scopedQuery([], viewer, namespace, queries, perChannel, () => { isHidden = true; });
  count("calls of scopedQuery");
  if (!viewer.channelIds.length) {
    if (asked.length || results.some(({ rows = [], aggregation_groups: groups = [] }) => rows.length || groups.length)) differs("a viewer without channels got something", results);
    return;
  }
  compareQueries("scopedQuery", prepared, queries.map((query, index) => ({ query, channels: perChannel ? [perChannel[index]!] : viewer.channelIds })), results, true, isHidden);
  assertReadable("scopedQuery", viewer, scope, results.flatMap(({ rows = [] }) => rows.map(({ id }) => ({ id: String(id) }))));
}

async function fused(world: World): Promise<void> {
  const prepared = prepare();
  const { viewer, namespace, scope, known, waiting } = prepared;
  const queries = [0, 1].map((): Query => ({ rank_by: [textAttribute[scope], "BM25", random.pick(commonWords)], limit: 1_000, filters: callerFilter(world, scope) }));
  mayChangeMeanwhile();
  const matches = await scopedFusion([], viewer, namespace, queries, { weights: [1, 1], limit: 1_000 });
  count("calls of scopedFusion");
  compareQueries("scopedFusion", prepared, queries.map(query => ({ query, channels: viewer.channelIds })), null, true, null);
  const ids = [...new Set(asked.flatMap(({ reply }) => reply.rows!.map(([id]) => id)))];
  ask<[string, string, string][]>({ op: "fusion", viewer: modelViewer(viewer), scope, waiting: encodedWaiting(scope, waiting, known), reply: { rows: ids.map(id => [id, "0"]), groups: null, total: null } }, hits => {
    compare("scopedFusion: rows", matches.map(({ id, row }) => `${id} ${row.channel_id}`).sort(), hits.map(([id, channel]) => `${id} ${channel}`).sort());
  });
  assertReadable("scopedFusion", viewer, scope, matches);
}

async function reranked(world: World): Promise<void> {
  const prepared = prepare();
  const { viewer, namespace, scope } = prepared;
  const query: Query = { rank_by: ["id", "asc"], limit: 1_000, filters: callerFilter(world, scope) };
  mayChangeMeanwhile();
  const matches = await scopedRerank([], viewer, namespace, query, { model: "none", query: "budget", attribute: textAttribute[scope] });
  count("calls of scopedRerank");
  compareQueries("scopedRerank", prepared, [{ query, channels: viewer.channelIds }], [{ rows: matches.map(({ row }) => row as Row) }], false, null);
  assertReadable("scopedRerank", viewer, scope, matches);
}

async function perWordAndChannel(world: World): Promise<void> {
  const prepared = prepare();
  const { viewer, namespace, scope } = prepared;
  const words = random.sample(commonWords, random.int(1, 3));
  const queryFor = (wanted: string[]): Query => ({ rank_by: [textAttribute[scope], "BM25", wanted.join(" ")], limit: mostRows, filters: callerFilter(world, scope) });
  const lists = await scopedWordQueries([], viewer, namespace, words, queryFor);
  count("calls of scopedWordQueries");
  if (viewer.channelIds.length) compareQueries("scopedWordQueries", prepared, words.map(word => ({ query: { ...queryFor([word]), filters: undefined }, channels: viewer.channelIds })), lists.map(({ found }) => ({ rows: found.map(({ row }) => row as Row) })), true, null);
  assertReadable("scopedWordQueries", viewer, scope, lists.flatMap(({ found }) => found));
  asked = [];
  const found = await scopedChannelQueries([], viewer, namespace, queryFor(words));
  count("calls of scopedChannelQueries");
  if (viewer.channelIds.length) compareQueries("scopedChannelQueries", prepared, viewer.channelIds.map(id => ({ query: { ...queryFor(words), filters: undefined }, channels: [id] })), null, true, null);
  assertReadable("scopedChannelQueries", viewer, scope, found);
}

async function marked(): Promise<void> {
  const prepared = prepare();
  const { viewer, namespace, scope } = prepared;
  const marks = new Map<string, { start: number; stop: number; sentence: string }[]>();
  const texts = new Map(current.index.get(namespace)!.map(row => [String(row.id), String(row[textAttribute[scope]])]));
  highlightOf = id => {
    const text = texts.get(id) ?? "nothing";
    marks.set(id, Array.from({ length: random.int(0, 2) }, () => {
      const [start, stop] = [random.int(0, 8), random.int(6, text.length + (random.chance(0.1) ? 2 : 0))];
      return { start, stop, sentence: random.chance(0.85) ? text.slice(start, stop) : [...texts.values()][0]! };
    }));
    return { words: marks.get(id)!.map(({ start, stop, sentence }) => ({ text: sentence, fragment_range: [start, stop], match_ranges: [[0, 1]] })) };
  };
  const query: Query = { rank_by: ["id", "asc"], limit: 1_000, filters: callerFilter(current, scope) };
  mayChangeMeanwhile();
  const found = await scopedHighlights([], viewer, namespace, query, { words: ["Highlight"] });
  count("calls of scopedHighlights");
  compareQueries("scopedHighlights", prepared, [{ query, channels: viewer.channelIds }], null, false, null);
  const listed = asked[0]!.reply.rows!.map(([id]) => id).filter(id => id !== "d1-7");
  ask<[string, string][]>({ op: "highlights", viewer: modelViewer(viewer), scope, marked: listed.map(id => [id, marks.get(id)]) }, shown => {
    compare("scopedHighlights: texts", [...found].filter(([id]) => id !== "d1-7").map(([id, { text }]) => [id, text]), shown);
  });
  assertReadable("scopedHighlights", viewer, scope, [...found.keys()].map(id => ({ id })));
  assertNoHiddenWord("scopedHighlights", viewer, [...found.values()]);
}

async function measuredVectors(): Promise<void> {
  const prepared = prepare();
  const { viewer, namespace, scope } = prepared;
  const numbers = new Map<string, number>();
  vectorsOf = id => { numbers.set(id, numbers.size + 1); return [numbers.get(id)!]; };
  mayChangeMeanwhile();
  const vectors = await scopedVectors([], viewer, namespace, "vector", 50);
  count("calls of scopedVectors");
  compareQueries("scopedVectors", prepared, [{ query: { rank_by: ["id", "desc"], limit: 50 }, channels: viewer.channelIds }], null, false, null);
  ask<number[]>({ op: "vectors", viewer: modelViewer(viewer), scope, found: asked[0]!.reply.rows!.map(([id]) => [id, numbers.get(id)]) }, passed => compare("scopedVectors", vectors.flat(), passed));
}

async function countedMessages(world: World): Promise<void> {
  const { viewer } = prepare();
  const by = random.pick<CountGroup>(["channel", "author", "month", "kind"]);
  const filters = { authorIds: random.chance(0.4) ? random.sample(world.people, 2) : undefined, kinds: random.chance(0.4) ? random.sample(kinds, 2) : undefined, from: random.chance(0.3) ? "2024-06-01" : undefined };
  const { counts } = await countMessages(world.db, viewer, by, filters);
  count("calls of countMessages");
  tellModel(world);
  const field = { channel: "channel_id", author: "author_id", month: "month", year: "month", kind: "kind" }[by];
  if (by === "channel") ask<string[]>({ op: "now", viewer: modelViewer(viewer) }, now => { for (const { value } of counts) if (!now.includes(value)) differs("a count of a hidden channel", { value, now }); });
  if (mode !== "honest" || !world.isFresh) return;
  const parts: Encoded[] = [...(filters.authorIds ? [["author_id", "In", filters.authorIds]] : []), ...(filters.kinds ? [["kind", "In", filters.kinds]] : []), ...(filters.from ? [["ts", "Gte", new Date(filters.from).toISOString()]] : [])];
  ask<Reply["groups"]>({ op: "count", viewer: modelViewer(viewer), field, filter: ["And", parts] }, groups => {
    count("counts compared with the readable rows");
    compare("countMessages", counts.map(({ value, count: sum }) => `${value} ${sum}`).sort(), groups!.map(({ fields, count: sum }) => `${fields[0]![1]} ${sum}`).sort(), { by, filters });
  });
}

async function suggested(world: World): Promise<void> {
  const { viewer } = prepare();
  const candidates = [...world.words].filter(([, { scope }]) => scope === "memory" || scope === "documents");
  const [word, { scope }] = random.pick(candidates);
  const typed = `${word.slice(0, -1)}u`;
  const isComplete = mode !== "honest";
  const corrected = await respelled([], viewer, typed);
  count("calls of respelled");
  tellModel(world);
  assertNoHiddenWord("respelled", viewer, corrected);
  const namespace = singleNamespace[scope as "memory" | "documents"];
  const listed = world.index.get(namespace)!.map(({ id }) => String(id));
  ask<string[]>({ op: "suggestions", viewer: modelViewer(viewer), scope, ids: listed }, texts => {
    const isKnown = texts.some(text => text.includes(word));
    if (corrected === word) { count("suggestions made"); if (!isKnown) differs("a suggestion from a hidden text", { word, texts }); }
    else if (isKnown && isComplete) differs("a readable word was not suggested", { word, corrected });
    else if (!isKnown) count("suggestions withheld");
  });
}

async function wholeSearch(world: World): Promise<void> {
  const { viewer } = prepare();
  const request = { query: random.pick(["", random.pick(commonWords), random.sample(commonWords, 2).join(" ")]), scope: random.pick(scopes), mode: random.pick(["hybrid", "text", "semantic"] as const), sort: random.pick(["relevance", "newest", "recent", "decisions"] as const), channelIds: random.chance(0.3) ? random.sample(world.channels, 2) : undefined };
  const answer = await search(world.db, viewer, request, { facets: true, correct: true, wordsInstead: true, forPage: true });
  count("calls of search");
  tellModel(world);
  assertReadable("search", viewer, request.scope, answer.hits);
  assertNoHiddenWord("search", viewer, answer);
  const facets = answer.facets.find(({ field }) => field === "channel")?.values.map(({ value }) => value) ?? [];
  ask<string[]>({ op: "now", viewer: modelViewer(viewer) }, now => { count("channel facets checked", facets.length); for (const value of facets) if (!now.includes(value)) differs("a facet of a hidden channel", { value, now }); });
}

async function lostMeanwhile(world: World): Promise<void> {
  const { db, people } = world;
  const lost = random.sample(people, people.length).flatMap(personId => {
    const viewer = viewerFor(db, personId);
    const rows = db.prepare("SELECT id, ts, channel_id FROM messages WHERE removed_ts IS NULL ORDER BY id").all() as { id: Id; ts: string; channel_id: Id }[];
    const readable = rows.filter(({ channel_id: channel }) => viewer.channelIds.includes(channel));
    return readable.length ? [{ viewer, row: random.pick(readable) }] : [];
  })[0];
  if (!lost) return;
  const { viewer, row: { id, ts, channel_id: channel } } = lost;
  const namespace = messageNamespace(ts);
  waitFor(db, namespace, { type: "rows", ids: [id] });
  const { kind } = db.prepare("SELECT kind FROM channels WHERE id = ?").get(channel) as { kind: string };
  const isLeft = kind !== "public" && random.chance(0.7);
  mode = random.pick(["honest", "ignoring"]);
  asked = [];
  vectorsOf = highlightOf = undefined;
  tellModel(world);
  duringRequest = () => {
    if (isLeft) db.prepare("DELETE FROM memberships WHERE channel_id = ? AND person_id = ?").run(channel, viewer.personId);
    else db.prepare("UPDATE channels SET archived_ts = ? WHERE id = ?").run("2026-01-01", channel);
  };
  const waiting = waitingIn(db, namespace);
  const prepared: Prepared = { viewer, namespace, scope: "messages", waiting, known: [...world.index.get(namespace)!, ...waiting.rows] };
  const queries: Query[] = [
    { rank_by: [["ts", "asc"], ["id", "asc"]] as unknown as Query["rank_by"], limit: 1_000 },
    { rank_by: ["text", "BM25", commonWords.join(" ")], limit: mostRows },
    { aggregate_by: { count: ["Count"] }, group_by: ["channel_id"], limit: 1_000 },
  ];
  let isHidden = false;
  const results = await scopedQuery([], viewer, namespace, queries, undefined, () => { isHidden = true; });
  if (waiting.rows.some(row => row.id === id && row.channel_id === channel)) count(`waiting rows whose channel was ${isLeft ? "left" : "archived"} during the request`);
  compareQueries("scopedQuery after a loss", prepared, queries.map(query => ({ query, channels: viewer.channelIds })), results, true, isHidden);
  assertReadable("scopedQuery after a loss", viewer, "messages", results.flatMap(({ rows = [] }) => rows.map(({ id: found }) => ({ id: String(found) }))));
  const counted = results.flatMap(({ aggregation_groups: groups = [] }) => (groups as Values[]).map(({ channel_id: name }) => String(name)));
  ask<string[]>({ op: "now", viewer: modelViewer(viewer) }, now => { for (const name of counted) if (!now.includes(name)) differs("a count of a channel lost during the request", { name, now }); });
}

function readModel(): void {
  const lean = process.env.LEAN ?? "lean";
  const file = path.join(path.dirname(fileURLToPath(import.meta.url)), "../proofs/Scope.lean");
  const run = spawnSync(lean, ["--run", file], { input: `${lines.join("\n")}\n`, encoding: "utf8", maxBuffer: 2 ** 30 });
  if (run.status !== 0) throw new Error(`The model did not run: ${run.error?.message ?? run.stderr}`);
  const replies = run.stdout.trimEnd().split("\n");
  if (replies.length !== readers.length) throw new Error(`The model gave ${replies.length} answers to ${readers.length} questions.`);
  replies.forEach((reply, index) => readers[index]!(JSON.parse(reply) as never));
}

async function main(): Promise<number> {
  const fake = await startFakeReef({
    rows: repliedRows, groups: repliedGroups,
    failure: recorded => {
      const entry = answering(recorded);
      if (recorded.query.aggregate_by && !recorded.query.group_by) entry.reply.total = 1;
      const run = duringRequest;
      duringRequest = undefined;
      run?.();
      return undefined;
    },
  });
  try {
    for (let i = 0; i < worlds; i++) {
      current = newWorld();
      for (let changes = random.int(0, 5); changes > 0; changes--) change(current, random.chance(0.05));
      ask({ op: "index", index: [...current.index].map(([namespace, rows]) => [namespace, rows.map(plain)]) });
      for (let step = 0; step < casesPerWorld; step++) {
        mode = random.pick(["honest", "honest", "ignoring", "lying"]);
        tellModel(current);
        count(`cases with an index that is ${mode}`);
        const work = random.weighted([plainQueries, fused, reranked, perWordAndChannel, marked, measuredVectors, countedMessages, suggested, wholeSearch], one => one === plainQueries ? 8 : one === countedMessages ? 2 : 1);
        await work(current);
        duringRequest = undefined;
      }
      await lostMeanwhile(current);
      duringRequest = undefined;
      current.db.close();
    }
  } finally { fake.stop(); }
  readModel();
  console.log(`seed ${seed}, ${worlds} databases, ${worlds * casesPerWorld} cases`);
  for (const [what, times] of [...counted].sort(([a], [b]) => a.localeCompare(b))) console.log(`${String(times).padStart(9)}  ${what}`);
  for (const found of differences) console.error(found);
  const never = ["counts compared with the readable rows", "suggestions made", "suggestions withheld", "channel facets checked", "calls of scopedVectors", "calls of scopedHighlights", "waiting rows whose channel was left during the request", "waiting rows whose channel was archived during the request", "waiting rows that moved during the request"].filter(what => !counted.get(what));
  for (const what of never) console.error(`This never happened, so nothing was compared: ${what}.`);
  return counted.get("differences") || never.length ? 1 : 0;
}

process.exitCode = await main();
