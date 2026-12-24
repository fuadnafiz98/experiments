/** Reef namespaces: names, schemas and how app rows become documents. */
import type { AttributeSchema, Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { MemoryRecord, SearchScope, SharedDocument } from "./contract";
import type { MarkedMessage } from "./extract";

export const localEmbeddingModel = "local/hash-v1";
export const embeddingModel = () => process.env.REEF_EMBED_MODEL?.trim() || localEmbeddingModel;

export const messageNamespace = (ts: string) => `shoal-messages-${ts.slice(0, 4)}`;
export const singleNamespace: Record<Exclude<SearchScope, "messages">, string> = {
  threads: "shoal-threads", memory: "shoal-decisions", documents: "shoal-documents",
};

export function scopeOf(namespace: string): SearchScope {
  const found = (Object.keys(singleNamespace) as (keyof typeof singleNamespace)[]).find(scope => singleNamespace[scope] === namespace);
  if (!found && !namespace.startsWith("shoal-messages-")) throw new Error(`${namespace} is not a namespace of Shoal.`);
  return found ?? "messages";
}

/** The text attribute of each scope. It has a BM25 index and an embedding. */
export const textAttribute: Record<SearchScope, string> = { messages: "text", threads: "summary", memory: "statement", documents: "text" };
/** The datetime attribute that date filters and sorting use. */
export const timeAttribute: Record<SearchScope, string> = { messages: "ts", threads: "last_ts", memory: "ts", documents: "ts" };

type Schema = Record<string, AttributeSchema>;

const searchable = (): AttributeSchema => ({
  type: "string", filterable: false, embed: { model: embeddingModel() }, fuzzy: true,
  full_text_search: { language: "english", stemming: true, remove_stopwords: true, ascii_folding: true },
});
const key: AttributeSchema = { type: "string", filterable: true };
const time: AttributeSchema = { type: "datetime", filterable: true };
const count: AttributeSchema = { type: "uint", filterable: true };
const flag: AttributeSchema = { type: "bool", filterable: true };

export const schemas: Record<SearchScope, () => Schema> = {
  messages: () => ({
    text: searchable(), channel_id: key, author_id: key, thread_id: key, ts: time, month: key, kind: key, is_root: flag, has_document: flag, reply_count: count,
  }),
  threads: () => ({
    summary: searchable(), channel_id: key, author_id: key, started_ts: time, last_ts: time, month: key, message_count: count,
    participants: { type: "[]string", filterable: true }, status: key,
  }),
  memory: () => ({
    statement: searchable(), kind: key, status: key, channel_id: key, thread_id: key, owner_id: key, ts: time, month: key, topic: key, source_message_id: { type: "string", filterable: false },
  }),
  documents: () => ({
    text: searchable(), document_id: key, channel_id: key, author_id: key, ts: time, month: key, title: { type: "string", filterable: false }, chunk: count,
  }),
};

export interface StoredThread { id: string; channelId: string; rootAuthorId: string; startedTs: string; lastTs: string; messageCount: number; participants: string[]; summary: string; status: "open" | "resolved" }

/** The API truncates dates to days at most, so counting by month or year needs a stored month. */
const month = (ts: string) => ts.slice(0, 7);

export const messageRow = (m: MarkedMessage): Row => ({
  id: m.id, text: m.text, channel_id: m.channelId, author_id: m.authorId, thread_id: m.threadId, ts: m.ts, month: month(m.ts), kind: m.kind,
  is_root: m.isRoot, has_document: m.documentId !== null, reply_count: m.replyCount,
});

export const threadRow = (t: StoredThread): Row => ({
  id: t.id, summary: t.summary, channel_id: t.channelId, author_id: t.rootAuthorId, started_ts: t.startedTs, last_ts: t.lastTs, month: month(t.lastTs),
  message_count: t.messageCount, participants: t.participants, status: t.status,
});

/** The topic is part of the indexed text, because statements often leave out what they are about. */
export const memoryRow = (r: MemoryRecord): Row => ({
  id: r.id, statement: `${r.topic}: ${r.statement}`, kind: r.kind, status: r.status, channel_id: r.channelId, thread_id: r.threadId, owner_id: r.ownerId, ts: r.ts,
  month: month(r.ts), topic: r.topic, source_message_id: r.sourceMessageId,
});

/**
 * Of twelve documents described in other words, passages of 600 characters put eleven among the first five, passages of 1,400
 * characters nine. A long passage says many things, and its vector says none of them clearly.
 */
const chunkLength = 600;

/** Splits a document on paragraphs into chunks of about 600 characters. A heading stays with the paragraph below it. */
export function documentChunks(body: string): string[] {
  const chunks: string[] = [];
  let current: string[] = [];
  for (const paragraph of body.split(/\n{2,}/)) {
    const full = current.join("\n\n").length + paragraph.length > chunkLength;
    const text = current.findLastIndex(part => !part.startsWith("#")) + 1;
    if (full && text) chunks.push(current.splice(0, text).join("\n\n"));
    current.push(paragraph);
  }
  if (current.length) chunks.push(current.join("\n\n"));
  return chunks;
}

/** Each chunk starts with the document title so that it can be found by name. */
export const documentRows = (d: SharedDocument): Row[] =>
  documentChunks(d.body).map((text, chunk) => ({
    id: `${d.id}-${chunk}`, text: `${d.title}\n\n${text}`, document_id: d.id, channel_id: d.channelId, author_id: d.authorId, ts: d.ts, month: month(d.ts), title: d.title, chunk,
  }));
