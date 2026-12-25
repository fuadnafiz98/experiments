/** Settings of channels, and the removal of many messages at once. Every removal is counted first and recorded in the audit. */
import type { Filter } from "@turbopuffer/turbopuffer/resources/custom";
import type { DatabaseSync } from "node:sqlite";
import { record } from "./audit";
import { type ChannelSettings, channelSettings, renameChannel } from "./changes";
import type { Id, ReefCall, RemovalPreview, RemovalRule } from "./contract";
import { transaction } from "./db";
import { rowsToFollow } from "./indexer";
import { messageNamespace, singleNamespace } from "./namespaces";
import { removeAndFollow, requireOpenChannel } from "./post";
import { enqueue, flush, type Request } from "./queue";
import { RequestError } from "./route";
import { closeSandboxIfEmpty } from "./sandbox";
import { scopedQuery, viewerFor, within } from "./scoped";
import { canRead, isAdministrator, publicChannelIds, readableChannelIds } from "./store";

/** Administrators manage the channels that they can read. A direct message belongs to the people in it. */
export function managedChannel(db: DatabaseSync, personId: Id, channelId: Id): ChannelSettings {
  const channel = channelSettings(db, channelId);
  if (!channel || !canRead(db, personId, channelId)) throw new RequestError(404, "This channel does not exist or you cannot read it.");
  if (!isAdministrator(db, personId) || channel.kind === "dm") throw new RequestError(403, "Only administrators who can read a channel can manage it, and nobody can manage direct messages.");
  return channel;
}

const all = <T>(db: DatabaseSync, sql: string, ...values: (string | number)[]) => db.prepare(sql).all(...values) as T[];
/** Deletes and patches go month by month, so that messages people post meanwhile get in between. */
const monthsOf = (db: DatabaseSync, condition: string, ...values: (string | number)[]) => all<{ month: string }>(db, `SELECT DISTINCT substr(ts, 1, 7) AS month FROM messages WHERE ${condition} ORDER BY month DESC`, ...values).map(({ month }) => month);

export interface ChannelChange { name?: string; topic?: string; archived?: boolean; retentionDays?: number | null }

export async function changeChannel(db: DatabaseSync, personId: Id, channelId: Id, { name, topic, archived, retentionDays }: ChannelChange): Promise<{ reef: ReefCall[] }> {
  const channel = managedChannel(db, personId, channelId);
  if (archived !== false) requireOpenChannel(db, channelId);
  const asker = { id: personId, channelId };
  const jobs = transaction(db, () => {
    const requests: Request[] = [];
    if (name !== undefined && name !== channel.name) {
      // Only with names that the asker can see, because the answer would tell them that a private channel exists.
      if (all<{ id: Id }>(db, "SELECT id FROM channels WHERE name = ? AND id <> ?", name, channelId).some(({ id }) => canRead(db, personId, id))) throw new RequestError(409, "Another channel has this name.");
      record(db, personId, "channel renamed", channelId, publicChannelIds(db).has(channelId) ? { to: name } : {});
      renameChannel(db, channelId, name);
      requests.push(...monthsOf(db, "channel_id = ?", channelId).map((month): Request => ({ lane: messageNamespace(month), work: { type: "channel name", channelId, month }, asker, background: true })));
    }
    if (topic !== undefined) db.prepare("UPDATE channels SET topic = ? WHERE id = ?").run(topic, channelId);
    if (retentionDays !== undefined && retentionDays !== channel.retentionDays) {
      db.prepare("UPDATE channels SET retention_days = ? WHERE id = ?").run(retentionDays, channelId);
      record(db, personId, "retention changed", channelId, { days: retentionDays });
    }
    if (archived !== undefined && archived !== (channel.archivedTs !== null)) {
      db.prepare("UPDATE channels SET archived_ts = ? WHERE id = ?").run(archived ? new Date().toISOString() : null, channelId);
      record(db, personId, archived ? "channel archived" : "channel restored", channelId, {});
      requests.push(...archived ? wholeChannel(db, channelId, asker) : everythingOf(db, channelId, asker));
    }
    return enqueue(db, requests);
  });
  return { reef: await flush(db, jobs) };
}

/**
 * Messages that one request may delete. Each takes Reef half a second, however few rows it is about, so a small channel leaves with one
 * request per year. A large one goes month by month, because no other write gets through while Reef deletes.
 */
const deletedTogether = 1_000;

/** Takes a channel out of the index with filters. */
function wholeChannel(db: DatabaseSync, channelId: Id, asker: Request["asker"]): Request[] {
  const own: Filter = ["channel_id", "Eq", channelId];
  return [
    ...[...Map.groupBy(monthsOf(db, "channel_id = ?", channelId), month => month.slice(0, 4))].flatMap(([year, months]): Request[] => {
      const { n } = all<{ n: number }>(db, "SELECT COUNT(*) AS n FROM messages WHERE channel_id = ? AND ts >= ? AND ts < ?", channelId, year, String(Number(year) + 1))[0]!;
      const filters: Filter[] = n <= deletedTogether ? [own] : months.map(month => ["And", [own, ["month", "Eq", month]]]);
      return filters.map(filter => ({ lane: messageNamespace(year), work: { type: "delete", filter, channelId }, asker, background: true }));
    }),
    ...Object.values(singleNamespace).map((lane): Request => ({ lane, work: { type: "delete", filter: own, channelId }, asker, background: true })),
  ];
}

function everythingOf(db: DatabaseSync, channelId: Id, asker: { id: Id; channelId: Id | null }): Request[] {
  const ids = (table: string) => all<{ id: Id }>(db, `SELECT id FROM ${table} WHERE channel_id = ?`, channelId).map(({ id }) => id);
  return [...rowsToFollow(db, { messageIds: ids("messages"), threadIds: ids("threads"), recordIds: ids("memory") }, asker), { lane: singleNamespace.documents, work: { type: "rows" as const, ids: ids("documents") }, asker }]
    .map(request => ({ ...request, background: true }));
}

const cutoffOf = (days: number) => new Date(Date.now() - days * 86_400_000).toISOString();

interface Selection { messages: { id: Id; channelId: Id }[]; cutoff: string }

/**
 * Everybody can remove all that they wrote themselves, wherever it is now. Of others only what the asker can read goes, so that the
 * count they confirm has all of it.
 */
const onlyReadable = (personId: Id, rule: RemovalRule): boolean => rule.kind === "person" && rule.personId !== personId;

/**
 * What a rule covers in the app when this person applies it. A thread expires as a whole, once its last reply is old enough, because
 * an answer without its question helps nobody.
 */
function select(db: DatabaseSync, personId: Id, rule: RemovalRule): Selection {
  const columns = "SELECT id, channel_id AS channelId FROM messages WHERE";
  if (rule.kind === "channel") return { messages: all(db, `${columns} channel_id = ?`, rule.channelId), cutoff: "" };
  if (rule.kind === "person") {
    const written = all<Selection["messages"][number]>(db, `${columns} author_id = ? AND removed_ts IS NULL`, rule.personId);
    const readable = new Set(readableChannelIds(db, personId));
    return { messages: onlyReadable(personId, rule) ? written.filter(({ channelId }) => readable.has(channelId)) : written, cutoff: new Date().toISOString() };
  }
  const cutoff = cutoffOf(rule.days);
  return { cutoff, messages: all(db, `${columns} channel_id = ? AND ((thread_id IS NULL AND ts < ?) OR thread_id IN (SELECT id FROM threads WHERE channel_id = ? AND last_ts < ?))`, rule.channelId, cutoff, rule.channelId, cutoff) };
}

function requireMayRemove(db: DatabaseSync, personId: Id, rule: RemovalRule): void {
  if (rule.kind !== "person") managedChannel(db, personId, rule.channelId);
  else if (rule.personId !== personId && !isAdministrator(db, personId)) throw new RequestError(403, "You can remove your own messages. Only an administrator can remove those of others.");
}

const single: Filter = ["thread_id", "Eq", null];
const allOf = (...filters: Filter[]): Filter => filters.length === 1 ? filters[0]! : ["And", filters];
/** Ids in one filter. */
const idsPerFilter = 500;

/** Counts what a rule would remove, in the app and with the same conditions in Reef. Nothing changes. */
export async function previewRemoval(db: DatabaseSync, personId: Id, rule: RemovalRule): Promise<RemovalPreview> {
  requireMayRemove(db, personId, rule);
  const viewer = rule.kind === "person" ? viewerFor(db, personId) : within(viewerFor(db, personId), [rule.channelId]);
  const readable = new Set(readableChannelIds(db, personId));
  const { messages, cutoff } = select(db, personId, rule);
  const ids = JSON.stringify(messages.map(({ id }) => id));
  const count = (sql: string, ...values: (string | number)[]) => all<{ n: number }>(db, sql, ...values)[0]!.n;

  const reef: ReefCall[] = [];
  const years = [...new Set(all<{ year: string }>(db, "SELECT DISTINCT substr(ts, 1, 4) AS year FROM messages WHERE id IN (SELECT value FROM json_each(?))", ids).map(({ year }) => year))];
  const indexedIn = async (namespace: string, filters: Filter | undefined, attribute?: string): Promise<number> => {
    const [found] = await scopedQuery(reef, viewer, namespace, [{ aggregate_by: { count: attribute ? ["Sum", attribute] : ["Count"] }, group_by: ["channel_id"], limit: 10_000, filters }]);
    return (found!.aggregation_groups ?? []).reduce((sum, group) => sum + Number(group.count), 0);
  };
  let indexed = 0;
  for (const year of years) {
    indexed += await indexedIn(messageNamespace(year), rule.kind === "channel" ? undefined : rule.kind === "person" ? allOf(["author_id", "Eq", rule.personId], ["ts", "Lte", cutoff]) : allOf(single, ["ts", "Lt", cutoff]));
  }
  // The threads know how many messages they have, so their replies need no list of ids here.
  if (rule.kind === "expired" && messages.length) indexed += await indexedIn(singleNamespace.threads, ["last_ts", "Lt", cutoff], "message_count");

  const perChannel = new Map<Id, number>();
  for (const { channelId } of messages) if (readable.has(channelId)) perChannel.set(channelId, (perChannel.get(channelId) ?? 0) + 1);
  return {
    messages: messages.length, indexed, reef,
    threads: count("SELECT COUNT(*) AS n FROM threads WHERE id IN (SELECT value FROM json_each(?))", ids),
    records: count("SELECT COUNT(*) AS n FROM memory WHERE drafted_by IS NULL AND source_message_id IN (SELECT value FROM json_each(?))", ids),
    documents: rule.kind === "channel" ? count("SELECT COUNT(*) AS n FROM documents WHERE channel_id = ?", rule.channelId) : 0,
    channels: [...perChannel].map(([id, found]) => ({ id, name: channelSettings(db, id)!.name, messages: found })).sort((a, b) => b.messages - a.messages),
    // Said whether or not there are any, because the difference would tell.
    elsewhere: onlyReadable(personId, rule),
  };
}

/** Removes what the preview counted. `expected` is its number of messages, so nobody deletes more than they were shown. */
export async function applyRemoval(db: DatabaseSync, personId: Id, rule: RemovalRule, expected: number): Promise<{ messages: number; reef: ReefCall[] }> {
  requireMayRemove(db, personId, rule);
  return removeSelected(db, personId, rule, expected);
}

async function removeSelected(db: DatabaseSync, personId: Id, rule: RemovalRule, expected?: number): Promise<{ messages: number; reef: ReefCall[] }> {
  const asker = { id: personId, channelId: rule.kind === "person" ? null : rule.channelId };
  let count = 0;
  const jobs = transaction(db, () => {
    const { messages, cutoff } = select(db, personId, rule);
    count = messages.length;
    if (expected !== undefined && count !== expected) throw new RequestError(409, `There are ${count} messages now instead of ${expected}. Nothing was removed. Look at the count again.`);
    const requests = removalFilters(db, personId, rule, messages, cutoff, asker);
    const kept = rule.kind === "channel" ? channelSettings(db, rule.channelId) : undefined;
    record(db, personId, rule.kind === "channel" ? "channel deleted" : rule.kind === "expired" ? "retention applied" : "person's messages removed", rule.kind === "person" ? null : rule.channelId,
      { messages: count, ...(rule.kind === "expired" ? { days: rule.days } : rule.kind === "person" ? { of: rule.personId, onlyReadable: onlyReadable(personId, rule) } : {}) });
    const { requests: follow } = removeAndFollow(db, messages.map(({ id }) => id), asker, true);
    if (kept) {
      db.prepare("DELETE FROM documents WHERE channel_id = ?").run(kept.id);
      db.prepare("DELETE FROM memberships WHERE channel_id = ?").run(kept.id);
      db.prepare("DELETE FROM channels WHERE id = ?").run(kept.id);
    }
    const ids = enqueue(db, [...requests, ...follow.map(request => ({ ...request, background: true }))]);
    closeSandboxIfEmpty(db);
    return ids;
  });
  return { messages: count, reef: await flush(db, jobs) };
}

/** The filters that delete the messages of a rule from the index. They have to be made before the app forgets the messages. */
function removalFilters(db: DatabaseSync, personId: Id, rule: RemovalRule, messages: Selection["messages"], cutoff: string, asker: Request["asker"]): Request[] {
  if (rule.kind === "channel") return wholeChannel(db, rule.channelId, asker);
  const perMonth = (months: string[], filter: Filter) => months.map((month): Request => ({ lane: messageNamespace(month), work: { type: "delete", filter: allOf(["month", "Eq", month], filter) }, asker, background: true }));
  if (rule.kind === "person") {
    const readable: Filter[] = onlyReadable(personId, rule) ? [["channel_id", "In", readableChannelIds(db, personId)]] : [];
    return perMonth(monthsOf(db, "id IN (SELECT value FROM json_each(?))", JSON.stringify(messages.map(({ id }) => id))), allOf(["author_id", "Eq", rule.personId], ["ts", "Lte", cutoff], ...readable));
  }
  const own: Filter = ["channel_id", "Eq", rule.channelId];
  const threads = all<{ id: Id; first: string; last: string }>(db, "SELECT id, started_ts AS first, last_ts AS last FROM threads WHERE channel_id = ? AND last_ts < ?", rule.channelId, cutoff);
  const requests = perMonth(monthsOf(db, "channel_id = ? AND thread_id IS NULL AND ts < ?", rule.channelId, cutoff), allOf(own, single, ["ts", "Lt", cutoff]));
  const byNamespace = new Map<string, Id[]>();
  for (const { id, first, last } of threads) for (let year = Number(first.slice(0, 4)); year <= Number(last.slice(0, 4)); year++) byNamespace.set(messageNamespace(String(year)), [...byNamespace.get(messageNamespace(String(year))) ?? [], id]);
  for (const [lane, ids] of byNamespace) for (let i = 0; i < ids.length; i += idsPerFilter) requests.push({ lane, work: { type: "delete", filter: allOf(own, ["thread_id", "In", ids.slice(i, i + idsPerFilter)]) }, asker, background: true });
  if (threads.length) requests.push({ lane: singleNamespace.threads, work: { type: "delete", filter: allOf(own, ["last_ts", "Lt", cutoff]) }, asker, background: true });
  return requests;
}

/** Applies the retention rule of every channel that has one. The audit names the person who set the rule. */
export async function applyRetention(db: DatabaseSync): Promise<number> {
  let removed = 0;
  for (const { id, days } of all<{ id: Id; days: number }>(db, "SELECT id, retention_days AS days FROM channels WHERE retention_days IS NOT NULL AND archived_ts IS NULL")) {
    const rule: RemovalRule = { kind: "expired", channelId: id, days };
    const [setter] = all<{ personId: Id }>(db, "SELECT person_id AS personId FROM audit WHERE action = 'retention changed' AND channel_id = ? ORDER BY id DESC LIMIT 1", id);
    if (setter && select(db, setter.personId, rule).messages.length) removed += (await removeSelected(db, setter.personId, rule)).messages;
  }
  return removed;
}
