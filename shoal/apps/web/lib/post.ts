/**
 * Posting a message: written to the app database first, then indexed, so it is searchable right away. Rules read it while
 * the author waits. A model takes seconds, so `readWithModel` runs after the answer was sent.
 */
import { randomUUID } from "node:crypto";
import type { DatabaseSync } from "node:sqlite";
import type { Id, Message, ReefCall } from "./contract";
import { transaction } from "./db";
import { type MarkedMessage, ruleExtractor } from "./extract";
import { indexPostedMessage } from "./indexer";
import { extractor } from "./model";
import { mayGoToProvider } from "./providers";
import { RequestError } from "./route";
import * as store from "./store";

export async function postMessage(db: DatabaseSync, input: { channelId: Id; authorId: Id; text: string; threadId: Id | null }): Promise<{ message: Message; reef: ReefCall[] }> {
  const root = input.threadId ? store.message(db, input.threadId) : undefined;
  if (input.threadId && (!root || root.channelId !== input.channelId || (root.threadId && !root.isRoot))) throw new RequestError(404, "This thread does not exist in the channel.");
  const message: MarkedMessage = {
    id: `m-${randomUUID()}`, ...input, ts: new Date().toISOString(), isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null,
  };
  transaction(db, () => {
    store.insertMessage(db, message);
    if (root) store.countReply(db, root.id);
  });
  const reef = await indexPostedMessage(db, message, ruleExtractor).catch(error => {
    // The message is saved, so the post succeeded. The next `npm run index` adds it to Reef.
    console.error("Indexing a posted message failed", error);
    return [];
  });
  return { message: store.toMessage(store.message(db, message.id)!), reef };
}

/**
 * Lets the chat model find decisions that carry no marker, and summarize the thread. Does nothing in demo mode, and nothing for
 * channels whose text must not go to a provider.
 */
export async function readWithModel(db: DatabaseSync, id: Id): Promise<void> {
  const reader = extractor();
  const message = store.message(db, id);
  if (reader === ruleExtractor || !message || !mayGoToProvider(db, message.channelId)) return;
  await indexPostedMessage(db, message, reader).catch(error => console.error("The model could not update the memory for a posted message", error));
}
