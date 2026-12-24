/**
 * What may leave for a provider of models. Live mode sends channel text to a chat model, and a neural embedding model gets the text
 * of everything that is indexed. Private channels and direct messages stay out of both unless the setting allows it.
 */
import type { DatabaseSync } from "node:sqlite";
import type { Id } from "./contract";
import { embeddingModel, localEmbeddingModel } from "./namespaces";
import type { Viewer } from "./scoped";
import { publicChannelIds } from "./store";

export const sendsPrivateText = (): boolean => process.env.SHOAL_PRIVATE_TEXT_TO_PROVIDERS?.trim() === "1";

/**
 * Whether the meaning of private text can be compared. The local model of Reef sends nothing anywhere. Shoal's own setting decides,
 * because Reef embeds with the model that each write names (`namespaces.ts`), whichever others it has.
 */
export const embedsPrivateText = (): boolean => embeddingModel() === localEmbeddingModel || sendsPrivateText();

export const mayGoToProvider = (db: DatabaseSync, channelId: Id): boolean => sendsPrivateText() || publicChannelIds(db).has(channelId);

const publicOnly = (viewer: Viewer): Viewer => {
  const open = publicChannelIds(viewer.db);
  return { ...viewer, channelIds: viewer.channelIds.filter(id => open.has(id)) };
};

/** The same person, reading only what a chat model may see. */
export const readingForChatModel = (viewer: Viewer): Viewer => sendsPrivateText() ? viewer : publicOnly(viewer);

/** The same person, reading only the channels whose texts have a real vector. */
export const readingWithVectors = (viewer: Viewer): Viewer => embedsPrivateText() ? viewer : publicOnly(viewer);
