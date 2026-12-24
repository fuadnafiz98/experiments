/**
 * Writing messages: posting, editing, reactions, pins and removal. Everything is written to the app database first, together with
 * the jobs that tell Reef (queue.ts). Normally Reef has it before the answer goes out, otherwise the message says that it is saved
 * and still being indexed. Rules read a message while the author waits. A model takes seconds, so `readWithModel` runs afterwards.
 */
import { randomUUID } from "node:crypto";
import type { DatabaseSync } from "node:sqlite";
import { record } from "./audit";
import { changeText, channelSettings, chooseStatus, moveThread, refreshTopics, type Removed, removeMessages, setPinned, setReaction, withState } from "./changes";
import type { Id, Message, ReactionName, ReefCall } from "./contract";
import { transaction } from "./db";
import { classifyByRules, type MarkedMessage, ruleExtractor } from "./extract";
import { followMessage, indexMessage, rowsToFollow } from "./indexer";
import { extractor } from "./model";
import { byYear } from "./index-writes";
import { singleNamespace } from "./namespaces";
import { mayGoToProvider } from "./providers";
import { enqueue, flush, type Request } from "./queue";
import { RequestError } from "./route";
import { closeSandboxIfEmpty } from "./sandbox";
import * as store from "./store";

export interface Changed { message: Message; reef: ReefCall[] }

export function requireOpenChannel(db: DatabaseSync, channelId: Id): void {
  if (channelSettings(db, channelId)?.archivedTs) throw new RequestError(409, "This channel is archived. Nothing in it can be changed.");
}

/** A message that the person may read. Everything else does not exist for them. */
export function readableMessage(db: DatabaseSync, personId: Id, id: Id): MarkedMessage {
  const message = store.message(db, id);
  if (!message || !store.canRead(db, personId, message.channelId)) throw new RequestError(404, "This message does not exist or you cannot read it.");
  return message;
}

function changeable(db: DatabaseSync, personId: Id, id: Id): MarkedMessage {
  const message = readableMessage(db, personId, id);
  requireOpenChannel(db, message.channelId);
  if (withState(db, [store.toMessage(message)])[0]!.state!.removed) throw new RequestError(409, "This message was removed meanwhile.");
  return message;
}

export const shownMessage = (db: DatabaseSync, id: Id): Message => withState(db, [store.toMessage(store.message(db, id)!)])[0]!;

export async function postMessage(db: DatabaseSync, input: { channelId: Id; authorId: Id; text: string; threadId: Id | null }): Promise<Changed> {
  requireOpenChannel(db, input.channelId);
  const root = input.threadId ? store.message(db, input.threadId) : undefined;
  if (input.threadId && (!root || root.channelId !== input.channelId || (root.threadId && !root.isRoot))) throw new RequestError(404, "This thread does not exist in the channel.");
  const message: MarkedMessage = {
    id: `m-${randomUUID()}`, ...input, ts: new Date().toISOString(), isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null,
  };
  const asker = { id: input.authorId, channelId: input.channelId };
  transaction(db, () => {
    store.insertMessage(db, message);
    if (root) store.countReply(db, root.id);
    enqueue(db, rowsToFollow(db, { messageIds: [message.id, ...root ? [root.id] : []] }, asker));
  });
  const reef = await indexMessage(db, message.id, ruleExtractor, asker);
  return { message: shownMessage(db, message.id), reef };
}

/** `version` is the one of the text that the person started from. If somebody changed it since, nothing happens and they are told. */
export async function editMessage(db: DatabaseSync, personId: Id, id: Id, { text, version }: { text: string; version: number }): Promise<Changed> {
  const message = changeable(db, personId, id);
  if (message.authorId !== personId) throw new RequestError(403, "Only the author can edit a message.");
  // A kind that no marker in the text explains came from a model or a person, and a corrected typing error does not change it.
  const keepsKind = !classifyByRules(message.text, message.topic) && !classifyByRules(text, message.topic);
  const asker = { id: personId, channelId: message.channelId };
  transaction(db, () => {
    if (!changeText(db, id, version, text)) throw new RequestError(409, "This message was changed meanwhile, for example in another window. Your text was not saved. Look at the new version and edit it again.");
    if (!keepsKind) store.markMessage(db, id, "message", null);
    enqueue(db, rowsToFollow(db, { messageIds: [id] }, asker));
  });
  const reef = await indexMessage(db, id, ruleExtractor, asker, message.topic);
  return { message: shownMessage(db, id), reef };
}

/** Changes single attributes. Reef gets a patch without the text, so nothing is embedded again. */
async function patchMessage(db: DatabaseSync, personId: Id, id: Id, attributes: string[], change: () => boolean): Promise<Changed> {
  const message = changeable(db, personId, id);
  const jobs = transaction(db, () => change()
    ? enqueue(db, [...byYear(db, [id]).keys()].map(lane => ({ lane, work: { type: "attributes", ids: [id], attributes }, asker: { id: personId, channelId: message.channelId } }))) : []);
  const reef = await flush(db, jobs);
  return { message: shownMessage(db, id), reef };
}

export const reactTo = (db: DatabaseSync, personId: Id, id: Id, name: ReactionName, on: boolean): Promise<Changed> =>
  patchMessage(db, personId, id, ["reactions", "reaction_count"], () => setReaction(db, id, personId, name, on));

export const pinMessage = (db: DatabaseSync, personId: Id, id: Id, pinned: boolean): Promise<Changed> =>
  patchMessage(db, personId, id, ["pinned"], () => setPinned(db, id, pinned));

/** Removes messages and enqueues what follows. `inBulk` says that a filter already deletes the messages from the index. */
export function removeAndFollow(db: DatabaseSync, ids: Id[], asker: { id: Id; channelId: Id | null }, inBulk = false): { removed: Removed; requests: Request[] } {
  const times = new Map([...store.messagesByIds(db, ids).values()].map(({ id, ts }) => [id, ts]));
  const removed = removeMessages(db, ids);
  const messageIds = inBulk ? removed.messageIds.filter(id => !times.has(id)) : removed.messageIds;
  return { removed, requests: rowsToFollow(db, { ...removed, messageIds }, asker, times) };
}

export async function removeMessage(db: DatabaseSync, personId: Id, id: Id): Promise<{ removed: boolean; reef: ReefCall[] }> {
  const message = changeable(db, personId, id);
  if (message.authorId !== personId && !store.isAdministrator(db, personId)) throw new RequestError(403, "Only the author or an administrator can remove a message.");
  const jobs = transaction(db, () => {
    const { requests } = removeAndFollow(db, [id], { id: personId, channelId: message.channelId });
    record(db, personId, "message removed", message.channelId, { messages: 1, own: message.authorId === personId });
    const ids = enqueue(db, requests);
    closeSandboxIfEmpty(db);
    return ids;
  });
  return { removed: true, reef: await flush(db, jobs) };
}

function threadRoot(db: DatabaseSync, personId: Id, threadId: Id): MarkedMessage {
  const root = changeable(db, personId, threadId);
  if (root.threadId && !root.isRoot) throw new RequestError(404, "This thread does not exist.");
  return root;
}

export async function markThread(db: DatabaseSync, personId: Id, threadId: Id, status: "open" | "resolved"): Promise<{ reef: ReefCall[] }> {
  const { channelId } = threadRoot(db, personId, threadId);
  const jobs = transaction(db, () => chooseStatus(db, threadId, status)
    ? enqueue(db, [{ lane: singleNamespace.threads, work: { type: "attributes", ids: [threadId], attributes: ["status"] }, asker: { id: personId, channelId } }]) : []);
  return { reef: await flush(db, jobs) };
}

/**
 * Moves a thread to another channel. Reef changes only the channel in the rows, unless private channels are encrypted and the thread
 * goes to one: its rows then move to the other namespace.
 */
export async function moveThreadTo(db: DatabaseSync, personId: Id, threadId: Id, channelId: Id): Promise<{ reef: ReefCall[] }> {
  const root = threadRoot(db, personId, threadId);
  const target = channelSettings(db, channelId);
  if (!target || target.kind === "dm" || !store.canRead(db, personId, channelId)) throw new RequestError(404, "This channel does not exist or you cannot read it.");
  if (root.authorId !== personId && !store.isAdministrator(db, personId)) throw new RequestError(403, "Only the person who started a thread or an administrator can move it.");
  const isPublic = store.publicChannelIds(db);
  // Whoever moves it could otherwise show everybody what others wrote in private.
  if (!isPublic.has(root.channelId)) throw new RequestError(403, "Threads of private channels and direct messages cannot be moved.");
  if (root.channelId === channelId) throw new RequestError(400, "The thread is in this channel already.");
  requireOpenChannel(db, channelId);
  const asker = { id: personId, channelId };
  const jobs = transaction(db, () => {
    const messages = store.threadMessages(db, threadId);
    // An administrator may have to take a thread out of sight. Nobody else takes away what other people wrote.
    if (!store.isAdministrator(db, personId) && messages.some(({ authorId }) => !store.canRead(db, authorId, channelId))) {
      throw new RequestError(403, "Somebody who wrote in this thread is not a member of that channel and could no longer read it. Ask an administrator to move it.");
    }
    const ids = messages.length ? messages.map(({ id }) => id) : [threadId];
    const topics = new Set(messages.length ? messages.map(({ topic }) => topic) : [root.topic]);
    const { documentIds, draftIds } = moveThread(db, threadId, channelId);
    const recordIds = [...refreshTopics(db, topics), ...draftIds];
    record(db, personId, "thread moved", channelId, { messages: ids.length });
    const lanes = [...byYear(db, ids)];
    const follow: Request[] = isPublic.has(channelId)
      ? [...lanes.map(([lane]): Request => ({ lane, work: { type: "thread channel", threadId }, asker })), { lane: singleNamespace.threads, work: { type: "thread channel", threadId }, asker }]
      : [...lanes.map(([lane, own]): Request => ({ lane, work: { type: "rows", ids: own, moved: true }, asker })), { lane: singleNamespace.threads, work: { type: "rows", ids: [threadId], moved: true }, asker }];
    if (documentIds.length) follow.push({ lane: singleNamespace.documents, work: { type: "documents moved", documentIds, moved: !isPublic.has(channelId) }, asker });
    return enqueue(db, [...follow, ...recordIds.length ? [{ lane: singleNamespace.memory, work: { type: "rows" as const, ids: recordIds, moved: true }, asker }] : []]);
  });
  return { reef: await flush(db, jobs) };
}

/**
 * Lets the chat model find decisions that carry no marker, and summarize the thread. Does nothing in demo mode, and nothing for
 * channels whose text must not go to a provider.
 */
export async function readWithModel(db: DatabaseSync, id: Id): Promise<void> {
  const reader = extractor();
  const message = store.message(db, id);
  if (reader === ruleExtractor || !message || !mayGoToProvider(db, message.channelId)) return;
  await followMessage(db, id, reader, { id: message.authorId, channelId: message.channelId }).then(jobs => flush(db, jobs))
    .catch(error => console.error("The model could not update the memory for a posted message", error));
}
