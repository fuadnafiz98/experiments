/**
 * Records that the agent proposes. It writes them into a branch of the memory in Reef, so they can be compared with everything
 * that is known already, while search and the agent's answers go on reading the memory itself. A person accepts or discards each.
 * The branch goes away with the last draft.
 */
import { randomUUID } from "node:crypto";
import type { DatabaseSync } from "node:sqlite";
import { record } from "./audit";
import { refreshTopics, updateThread, withState } from "./changes";
import type { Changed } from "./post";
import type { Draft, DraftList, Id, MemoryRecord, ReefCall } from "./contract";
import { transaction } from "./db";
import { classifyByRules, type Extractor, type MarkedMessage, type MemoryKind, ruleExtractor, topicOf } from "./extract";
import { rowsToFollow } from "./indexer";
import { byYear } from "./index-writes";
import { extractor } from "./model";
import { sandboxNamespace, singleNamespace } from "./namespaces";
import { readableMessage, requireOpenChannel, shownMessage } from "./post";
import { mayGoToProvider } from "./providers";
import { enqueue, flush } from "./queue";
import { RequestError } from "./route";
import { storedRoute } from "./routing";
import { closeSandboxIfEmpty, draftIds, openSandbox } from "./sandbox";
import { matchesOf, scopedQuery, viewerFor } from "./scoped";
import * as store from "./store";

/** What people say when they decide or solve something without marking it. Without a chat model the agent looks for these. */
const cues: [RegExp, MemoryKind][] = [
  [/\b(let['’]s|let us|we will|we['’]ll|I would) (go with|use|keep|switch to|stick with|stay with)\b|\bagreed to\b|\bgoing with\b/i, "decision"],
  [/\b(was enough|fixed it|solved it|that was it|works again|did the trick|the fix (is|was)|it works now)\b/i, "solution"],
  [/\b(is|are) (broken|down|failing)\b|\bdoes not work\b|\bdrops off\b|\bstopped working\b/i, "problem"],
  [/\b(we could|how about|what if we|it would help to)\b/i, "idea"],
];

const cueExtractor: Pick<Extractor, "classify"> = {
  classify: async (text, threadTopic) => {
    const kind = cues.find(([pattern]) => pattern.test(text))?.[1];
    return kind ? { kind, topic: threadTopic ?? topicOf(text) } : null;
  },
};

/** The agent reads a thread and drafts a record for every message that states something and is not in the memory yet. */
export async function draftFromThread(db: DatabaseSync, personId: Id, threadId: Id): Promise<{ drafted: number; reef: ReefCall[] }> {
  const root = readableMessage(db, personId, threadId);
  requireOpenChannel(db, root.channelId);
  const reader = extractor();
  // The same rule as everywhere: text of private channels goes to no model unless that is allowed.
  const reading = reader !== ruleExtractor && mayGoToProvider(db, root.channelId) ? reader : cueExtractor;
  const thread = store.threadMessages(db, threadId);
  const messages: MarkedMessage[] = thread.length ? thread : [root];
  const topic = messages.find(message => message.topic)?.topic ?? topicOf(root.text);
  const state = new Map(withState(db, messages.map(store.toMessage)).map(message => [message.id, message.state!]));
  const found: MemoryRecord[] = [];
  for (const message of messages) {
    if (message.kind !== "message" || state.get(message.id)!.removed) continue;
    const read = classifyByRules(message.text, topic) ?? await reading.classify(message.text, topic);
    if (!read) continue;
    found.push({
      id: `r-${message.id}`, kind: read.kind, statement: message.text, status: read.kind === "decision" || read.kind === "solution" ? "resolved" : "open", channelId: message.channelId,
      threadId: message.threadId, ownerId: message.authorId, ts: message.ts, topic, sourceMessageId: message.id,
    });
  }
  const fresh = found.filter(({ id }) => !store.memoryByIds(db, [id]).size);
  if (!fresh.length) return { drafted: 0, reef: [] };
  await openSandbox(db);
  const jobs = transaction(db, () => {
    const insert = db.prepare("INSERT OR IGNORE INTO memory (id, kind, statement, status, channel_id, thread_id, owner_id, ts, topic, source_message_id, drafted_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)");
    for (const r of fresh) insert.run(r.id, r.kind, r.statement, r.status, r.channelId, r.threadId, r.ownerId, r.ts, r.topic, r.sourceMessageId, personId);
    return enqueue(db, [{ lane: sandboxNamespace, work: { type: "rows", ids: fresh.map(({ id }) => id) }, asker: { id: personId, channelId: root.channelId } }]);
  });
  return { drafted: fresh.length, reef: await flush(db, jobs) };
}

/** Records to show beside a draft, so that a repetition or a contradiction is noticed. */
const similarShown = 2;
const draftsCompared = 16;

export async function listDrafts(db: DatabaseSync, personId: Id): Promise<DraftList> {
  const viewer = viewerFor(db, personId);
  const readable = new Set(viewer.channelIds);
  const records = [...store.memoryByIds(db, draftIds(db)).values()].filter(({ channelId }) => readable.has(channelId)).sort((a, b) => b.ts.localeCompare(a.ts));
  const author = db.prepare("SELECT drafted_by AS id FROM memory WHERE id = ?");
  const calls: ReefCall[] = [];
  const compared = storedRoute(db, sandboxNamespace) ? records.slice(0, draftsCompared) : [];
  // The branch holds the memory and the drafts together, so one query finds what is known and what is only proposed.
  const results = compared.length ? await scopedQuery(calls, viewer, sandboxNamespace, compared.map(({ id, topic, statement }) => ({
    rank_by: ["statement", "BM25", `${topic} ${statement}`.slice(0, 500)], limit: similarShown, filters: ["id", "NotEq", id], include_attributes: false,
  }))) : [];
  const similar = results.map(result => matchesOf([result]).map(({ id }) => id));
  const found = store.memoryByIds(db, similar.flat());
  return {
    reef: calls,
    drafts: records.map((draft, index): Draft => ({ record: draft, draftedBy: (author.get(draft.id) as { id: Id }).id, similar: (similar[index] ?? []).flatMap(id => found.get(id) ?? []) })),
  };
}

export async function decideDraft(db: DatabaseSync, personId: Id, id: Id, { accept, revision }: { accept: boolean; revision: number }): Promise<{ reef: ReefCall[] }> {
  const draft = draftIds(db, "id = ?", id).length ? store.memoryByIds(db, [id]).get(id) : undefined;
  if (!draft || !store.canRead(db, personId, draft.channelId)) throw new RequestError(404, "This draft does not exist any more. Somebody may have decided about it.");
  requireOpenChannel(db, draft.channelId);
  const asker = { id: personId, channelId: draft.channelId };
  const jobs = transaction(db, () => {
    const { changes } = accept ? db.prepare("UPDATE memory SET drafted_by = NULL, revision = revision + 1 WHERE id = ? AND revision = ? AND drafted_by IS NOT NULL").run(id, revision)
      : db.prepare("DELETE FROM memory WHERE id = ? AND revision = ? AND drafted_by IS NOT NULL").run(id, revision);
    if (!changes) throw new RequestError(409, "This draft was changed meanwhile. Look at it again.");
    record(db, personId, accept ? "draft accepted" : "draft discarded", draft.channelId, { kind: draft.kind });
    const ids = enqueue(db, [{ lane: sandboxNamespace, work: { type: "rows", ids: [id] }, asker }]);
    if (accept) {
      // The message now says what a marked one says, so the record stays when the topic is read again.
      store.markMessage(db, draft.sourceMessageId, draft.kind, draft.topic);
      if (draft.threadId) updateThread(db, draft.threadId);
      const changed = refreshTopics(db, [draft.topic]);
      ids.push(...enqueue(db, [
        ...rowsToFollow(db, { recordIds: [id, ...changed], threadIds: draft.threadId ? [draft.threadId] : [] }, asker),
        ...[...byYear(db, [draft.sourceMessageId]).keys()].map(lane => ({ lane, work: { type: "attributes" as const, ids: [draft.sourceMessageId], attributes: ["kind"] }, asker })),
      ]));
    }
    closeSandboxIfEmpty(db);
    return ids;
  });
  return { reef: await flush(db, jobs) };
}

/**
 * Replaces a decision with a new one, as a message in its conversation. `revision` is the one of the record that the person saw. Of
 * two people who replace the same decision at the same time, the second is told.
 */
export async function replaceDecision(db: DatabaseSync, personId: Id, id: Id, { text, revision }: { text: string; revision: number }): Promise<Changed> {
  const old = draftIds(db, "id = ?", id).length ? undefined : store.memoryByIds(db, [id]).get(id);
  if (!old || !store.canRead(db, personId, old.channelId)) throw new RequestError(404, "This decision does not exist or you cannot read it.");
  if (old.kind !== "decision") throw new RequestError(400, "Only a decision can be replaced.");
  requireOpenChannel(db, old.channelId);
  const asker = { id: personId, channelId: old.channelId };
  const messageId = `m-${randomUUID()}`;
  const threadId = old.threadId ?? old.sourceMessageId;
  const jobs = transaction(db, () => {
    const now = store.memoryByIds(db, [id]).get(id);
    if (!now || now.revision !== revision || now.status === "superseded") throw new RequestError(409, "This decision was changed or replaced meanwhile. Your text was not saved. Look at the current one first.");
    store.insertMessage(db, {
      id: messageId, channelId: old.channelId, authorId: personId, ts: new Date().toISOString(), text: classifyByRules(text, null)?.kind === "decision" ? text : `Decision: ${text}`,
      threadId, isRoot: false, replyCount: 0, kind: "decision", topic: old.topic, documentId: null,
    });
    store.countReply(db, threadId);
    updateThread(db, threadId);
    const changed = refreshTopics(db, [old.topic]);
    record(db, personId, "decision replaced", old.channelId, {});
    const added = `r-${messageId}`;
    const replaced = changed.filter(item => item !== added);
    return enqueue(db, [
      ...rowsToFollow(db, { messageIds: [messageId, threadId], threadIds: [threadId], recordIds: [added] }, asker),
      // Only the status of the older ones changed. Reef applies it if it has nothing newer, and keeps their vectors.
      ...replaced.length ? [{ lane: singleNamespace.memory, work: { type: "attributes" as const, ids: replaced, attributes: ["status"] }, asker }] : [],
    ]);
  });
  const calls = await flush(db, jobs);
  return { message: shownMessage(db, messageId), reef: calls };
}
