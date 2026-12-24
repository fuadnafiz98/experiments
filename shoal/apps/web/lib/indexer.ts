/** Copies app rows into Reef: in bulk with resumable progress, and one message at a time when somebody posts. */
import type { Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import type { Id, ReefCall, SearchScope } from "./contract";
import { type Extractor, type MarkedMessage, recordsForTopic, threadStatus } from "./extract";
import { documentRows, memoryRow, messageNamespace, messageRow, schemas, singleNamespace, type StoredThread, textAttribute, threadRow } from "./namespaces";
import { bulkBackoff, measured, queryBackoff, reef, reefUrl, withBackoff } from "./reef";
import * as store from "./store";
import { transaction } from "./db";
import { embedsPrivateText } from "./providers";

/** Reef embeds at most 256 texts per write by default. */
const batchRows = 256;

/**
 * Reef embeds every text that comes without a vector. Text that must not reach the embedding model therefore gets this one, which
 * means nothing. Vector searches leave those channels out (`readingWithVectors`), words find their text as before.
 */
const placeholder = (): number[] => Array.from({ length: Number(process.env.REEF_EMBED_DIMS) || 512 }, (_, index) => index ? 0 : 1);

function withheld(db: DatabaseSync, scope: SearchScope, rows: Row[]): Row[] {
  if (embedsPrivateText()) return rows;
  const open = store.publicChannelIds(db);
  return rows.map(row => open.has(String(row.channel_id)) ? row : { ...row, [`embed_${textAttribute[scope]}`]: placeholder() });
}

/** `write` has six retries of its own, whatever the client says, so they are turned off here again. */
async function upsert(db: DatabaseSync, namespace: string, scope: SearchScope, rows: Row[], calls: ReefCall[] = [], backoff = bulkBackoff, author?: { id: Id; channelId: Id }): Promise<void> {
  if (!rows.length) return;
  // A new record can change the status of others on its topic, in channels that the author may not read. Those are not counted for them.
  const counted = author ? rows.filter(row => row.channel_id === author.channelId).length : rows.length;
  await withBackoff(() => measured(calls, { namespace, operation: "write", description: `upsert ${counted} ${scope}` },
    ns => ns.write({ distance_metric: "cosine_distance", schema: schemas[scope](), upsert_rows: withheld(db, scope, rows) }, { maxRetries: 0 }), () => ({ value: undefined, rows: counted }), author && { id: author.id, showsWork: false }), backoff);
}

export interface IndexTarget { namespace: string; scope: SearchScope; total: number; page: (after: number) => { position: number; rows: Row[] }[] }

export function indexTargets(db: DatabaseSync): IndexTarget[] {
  const count = (sql: string, ...values: string[]) => (db.prepare(sql).get(...values) as { n: number }).n;
  const target = <T>(scope: SearchScope, namespace: string, total: number, page: (after: number) => { position: number; item: T }[], toRows: (item: T) => Row[]): IndexTarget =>
    ({ scope, namespace, total, page: after => page(after).map(({ position, item }) => ({ position, rows: toRows(item) })) });
  return [
    ...store.pages.years(db).map(year => target("messages", messageNamespace(year),
      count("SELECT COUNT(*) AS n FROM messages WHERE ts >= ? AND ts < ?", year, String(Number(year) + 1)),
      after => store.pages.messages(db, year, after, batchRows), item => [messageRow(item)])),
    target("threads", singleNamespace.threads, count("SELECT COUNT(*) AS n FROM threads"), after => store.pages.threads(db, after, batchRows), item => [threadRow(item)]),
    target("memory", singleNamespace.memory, count("SELECT COUNT(*) AS n FROM memory"), after => store.pages.memory(db, after, batchRows), item => [memoryRow(item)]),
    target("documents", singleNamespace.documents, count("SELECT COUNT(*) AS n FROM documents"), after => store.pages.documents(db, after, 16), documentRows),
  ];
}

/** Indexes one namespace. Progress is saved after every batch, so an interrupted run continues where it stopped. */
export async function indexTarget(db: DatabaseSync, target: IndexTarget, onProgress: (done: number, documents: number) => void): Promise<number> {
  // Progress belongs to one Reef. A namespace that is gone there starts over.
  const key = `${reefUrl()} ${target.namespace}`;
  const saved = await namespaceExists(target.namespace)
    ? db.prepare("SELECT last_position AS position, rows FROM index_progress WHERE target = ?").get(key) as { position: number; rows: number } | undefined
    : undefined;
  let after = saved?.position ?? 0;
  let done = saved?.rows ?? 0;
  let documents = 0;
  const save = db.prepare("INSERT OR REPLACE INTO index_progress (target, last_position, rows) VALUES (?, ?, ?)");
  for (;;) {
    const page = target.page(after);
    if (!page.length) break;
    const rows = page.flatMap(entry => entry.rows);
    for (let i = 0; i < rows.length; i += batchRows) await upsert(db, target.namespace, target.scope, rows.slice(i, i + batchRows));
    after = page[page.length - 1].position;
    done += page.length;
    documents += rows.length;
    save.run(key, after, done);
    onProgress(done, documents);
  }
  return documents;
}

async function namespaceExists(name: string): Promise<boolean> {
  return (await reef().namespaces({ prefix: name })).namespaces.some(namespace => namespace.id === name);
}

/** Deletes Shoal's namespaces, including years that are no longer in the app database. */
export async function dropIndex(db: DatabaseSync): Promise<void> {
  const names: string[] = [];
  for await (const namespace of reef().namespaces({ prefix: "shoal-" })) names.push(namespace.id);
  for (const name of names) await reef().namespace(name).deleteAll();
  db.exec("DELETE FROM index_progress");
}

/**
 * Updates the app database and Reef after a message was inserted: the message, its thread and related memory.
 * Somebody waits for the answer, so these writes give up quickly when Reef is gone.
 */
export async function indexPostedMessage(db: DatabaseSync, message: MarkedMessage, extractor: Extractor): Promise<ReefCall[]> {
  const calls: ReefCall[] = [];
  const thread = message.threadId ? store.threadMessages(db, message.threadId) : [];
  const threadTopic = thread.find(item => item.topic)?.topic ?? null;
  const found = await extractor.classify(message.text, threadTopic);
  if (found) store.markMessage(db, message.id, found.kind, found.topic);
  const current = store.message(db, message.id)!;

  const write = (namespace: string, scope: SearchScope, rows: Row[]) => upsert(db, namespace, scope, rows, calls, queryBackoff, { id: message.authorId, channelId: message.channelId });
  const writes = [write(messageNamespace(message.ts), "messages", [messageRow(current)])];
  if (thread.length > 1) {
    const updated = store.threadMessages(db, message.threadId!);
    const [root] = updated;
    // The reply changed the root's reply count, and the root may be from an earlier year.
    writes.push(write(messageNamespace(root.ts), "messages", [messageRow(root)]));
    const record: StoredThread = {
      id: root.id, channelId: root.channelId, rootAuthorId: root.authorId, startedTs: root.ts, lastTs: message.ts, messageCount: updated.length,
      participants: [...new Set(updated.map(item => item.authorId))], summary: await extractor.summarize(updated), status: threadStatus(updated),
    };
    store.saveThread(db, record);
    writes.push(write(singleNamespace.threads, "threads", [threadRow(record)]));
  }
  if (found) {
    const records = recordsForTopic(store.topicMessages(db, found.topic), store.directory(db));
    transaction(db, () => records.forEach(record => store.saveMemory(db, record)));
    writes.push(write(singleNamespace.memory, "memory", records.map(memoryRow)));
  }
  await Promise.all(writes);
  return calls;
}
