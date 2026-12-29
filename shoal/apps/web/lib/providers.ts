import type { DatabaseSync } from "node:sqlite";
import type { Id } from "./contract";
import { embeddingModel, localEmbeddingModel } from "./namespaces";
import type { Viewer } from "./scoped";
import { publicChannelIds } from "./store";

/** Whether the text of private channels and direct messages may go to the chat model and the embedding model. */
export const sendsPrivateText = (): boolean => process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS?.trim() === "1";

/**
 * Whether the meaning of private text can be compared.
 * The local model of Reef sends nothing anywhere. Shoal's own setting decides, because Reef embeds with the model that each write names
 * (`namespaces.ts`), whichever others it has.
 */
export const embedsPrivateText = (): boolean => embeddingModel() === localEmbeddingModel || sendsPrivateText();

export const mayGoToProvider = (db: DatabaseSync, channelId: Id): boolean => sendsPrivateText() || publicChannelIds(db).has(channelId);

const localRerankModel = "local/lexical-v1";

/** The model that compares the best results once more: the local one of Reef, which sends nothing anywhere, or one that Reef is set up with. */
export const rerankModel = (): string => process.env.SHOAL_RERANK_MODEL?.trim() || localRerankModel;

const publicOnly = (viewer: Viewer): Viewer => {
  const open = publicChannelIds(viewer.db);
  return { ...viewer, channelIds: viewer.channelIds.filter(id => open.has(id)) };
};

/** Returns the same person, limited to what a chat model may see. */
export const readingForChatModel = (viewer: Viewer): Viewer => sendsPrivateText() ? viewer : publicOnly(viewer);

/** Returns the same person, limited to the channels whose texts have a real vector. */
export const readingWithVectors = (viewer: Viewer): Viewer => embedsPrivateText() ? viewer : publicOnly(viewer);

/** Returns the same person, limited to the channels whose texts the reranking model may read. */
export const readingForReranking = (viewer: Viewer): Viewer => rerankModel() === localRerankModel || sendsPrivateText() ? viewer : publicOnly(viewer);
