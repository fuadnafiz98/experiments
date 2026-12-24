/** Copies app rows into Reef: in bulk with resumable progress, and what belongs to one message when somebody posts or changes it. */
import type { Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import { messageFacts, refreshTopics, updateThread } from "./changes";
import type { Id, ReefCall, SearchScope } from "./contract";
import { transaction } from "./db";
import type { Extractor } from "./extract";
import { type Asker, batchRows, byYear, createEmpty, namespaceExists, upsertRows } from "./index-writes";
import { documentRows, memoryRow, messageNamespace, messageRow, singleNamespace, threadRow } from "./namespaces";
import { enqueue, flush, type Request } from "./queue";
import { bulkBackoff, reef, reefUrl, withBackoff } from "./reef";
import { routeOf } from "./routing";
import * as store from "./store";

export interface IndexTarget { namespace: string; scope: SearchScope; total: number; page: (after: number) => { position: number; rows: Row[] }[] }

export function indexTargets(db: DatabaseSync): IndexTarget[] {
  const count = (table: keyof typeof store.searchable, condition = "1", ...values: string[]) => (db.prepare(`SELECT COUNT(*) AS n FROM ${table} WHERE ${condition} AND ${store.searchable[table]}`).get(...values) as { n: number }).n;
  const target = <T>(scope: SearchScope, namespace: string, total: number, page: (after: number) => { position: number; item: T }[], toRows: (items: T[]) => Row[][]): IndexTarget =>
    ({ scope, namespace, total, page: after => { const found = page(after); const rows = toRows(found.map(({ item }) => item)); return found.map(({ position }, index) => ({ position, rows: rows[index]! })); } });
  return [
    ...store.pages.years(db).map(year => target("messages", messageNamespace(year), count("messages", "ts >= ? AND ts < ?", year, String(Number(year) + 1)),
      after => store.pages.messages(db, year, after, batchRows), items => { const facts = messageFacts(db, items.map(({ id }) => id)); return items.map(item => [messageRow(item, facts.get(item.id))]); })),
    target("threads", singleNamespace.threads, count("threads"), after => store.pages.threads(db, after, batchRows), items => items.map(item => [threadRow(item)])),
    target("memory", singleNamespace.memory, count("memory"), after => store.pages.memory(db, after, batchRows), items => items.map(item => [memoryRow(item)])),
    target("documents", singleNamespace.documents, count("documents"), after => store.pages.documents(db, after, 16), items => items.map(documentRows)),
  ];
}

/** Indexes one namespace. Progress is saved after every batch, so an interrupted run continues where it stopped. */
export async function indexTarget(db: DatabaseSync, target: IndexTarget, onProgress: (done: number, documents: number) => void): Promise<number> {
  // Progress belongs to one Reef. A namespace that is gone there starts over.
  const { open } = routeOf(db, target.namespace);
  const key = `${reefUrl()} ${open}`;
  const saved = await namespaceExists(open)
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
    for (let i = 0; i < rows.length; i += batchRows) await withBackoff(() => upsertRows(db, target.namespace, rows.slice(i, i + batchRows)), bulkBackoff);
    after = page[page.length - 1]!.position;
    done += page.length;
    documents += rows.length;
    save.run(key, after, done);
    onProgress(done, documents);
  }
  if (!done) await createEmpty(db, target.namespace);
  return documents;
}

/** Deletes Shoal's namespaces, including years that are no longer in the app database. */
export async function dropIndex(db: DatabaseSync): Promise<void> {
  const names: string[] = [];
  for await (const namespace of reef().namespaces({ prefix: "shoal-" })) names.push(namespace.id);
  for (const name of names) await reef().namespace(name).deleteAll();
  // Everything is written from the app database again, so nothing that waited is needed.
  db.exec("DELETE FROM index_progress; DELETE FROM index_namespaces; DELETE FROM index_builds; DELETE FROM index_jobs");
}

/** The jobs that bring the rows of these messages, threads and records in line with the app. `known` has the time of messages that are gone. */
export function rowsToFollow(db: DatabaseSync, { messageIds = [], threadIds = [], recordIds = [] }: { messageIds?: Id[]; threadIds?: Id[]; recordIds?: Id[] }, asker?: Asker, known?: ReadonlyMap<Id, string>): Request[] {
  const rows = (lane: string, ids: Id[]): Request[] => ids.length ? [{ lane, work: { type: "rows", ids: [...new Set(ids)] }, asker }] : [];
  return [...[...byYear(db, messageIds, known)].flatMap(([lane, ids]) => rows(lane, ids)), ...rows(singleNamespace.threads, threadIds), ...rows(singleNamespace.memory, recordIds)];
}

/**
 * Reads what a message says and updates everything that follows from it: its kind, its thread and the memory. `before` is the topic
 * it had, when its text was edited. Returns the ids of the jobs.
 */
export async function followMessage(db: DatabaseSync, id: Id, extractor: Extractor, asker: Asker, before: string | null = null): Promise<number[]> {
  const message = store.message(db, id)!;
  const others = message.threadId ? store.threadMessages(db, message.threadId).filter(item => item.id !== id) : [];
  const found = await extractor.classify(message.text, others.find(item => item.topic)?.topic ?? null);
  const isMarked = found && (found.kind !== message.kind || found.topic !== message.topic);
  const summary = others.length ? await extractor.summarize(store.threadMessages(db, message.threadId!).map(item => item.id === id && found ? { ...item, ...found } : item)) : undefined;
  return transaction(db, () => {
    // It may have been removed while a model was reading it.
    if (!store.message(db, id)) return [];
    if (isMarked) store.markMessage(db, id, found.kind, found.topic);
    if (others.length) updateThread(db, message.threadId!, summary);
    const recordIds = refreshTopics(db, [found?.topic ?? message.topic, before]);
    // A reply changed the number of replies of the first message, which may be from an earlier year.
    return enqueue(db, rowsToFollow(db, { messageIds: [id, ...others.length ? [message.threadId!] : []], threadIds: others.length ? [message.threadId!] : [], recordIds }, asker));
  });
}

/** The same, sent to Reef while somebody waits. */
export async function indexMessage(db: DatabaseSync, id: Id, extractor: Extractor, asker: Asker, before: string | null = null): Promise<ReefCall[]> {
  return flush(db, await followMessage(db, id, extractor, asker, before));
}

