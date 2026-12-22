/** Posting a message: written to the app database first, then indexed, so it is searchable right away. */
import { randomUUID } from "node:crypto";
import type { DatabaseSync } from "node:sqlite";
import type { Id, Message, ReefCall } from "./contract";
import { transaction } from "./db";
import type { MarkedMessage } from "./extract";
import { indexPostedMessage } from "./indexer";
import { extractor } from "./model";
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
  const reef = await indexPostedMessage(db, message, extractor()).catch(error => {
    // The message is saved, so the post succeeded. The next `npm run index` adds it to Reef.
    console.error("Indexing a posted message failed", error);
    return [];
  });
  return { message: store.toMessage(store.message(db, message.id)!), reef };
}
