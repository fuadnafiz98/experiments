import { z } from "zod";
import { isCursor } from "./cursor";
import type { AgentQuestion, SearchRequest } from "./contract";
import { memoryKinds } from "./extract";

export const idSchema = z.string().regex(/^[A-Za-z0-9-]{1,64}$/, "is not a valid id");
const dateSchema = z.string().max(40).refine(value => /^\d{4}-\d{2}/.test(value) && !Number.isNaN(Date.parse(value)), "is not an ISO date");
const searchText = z.string().max(1_000, "A search can have at most 1,000 characters. Shorten the text and try again.");
const idList = z.array(idSchema).max(200);

const searchFields = {
  query: searchText,
  scope: z.enum(["messages", "threads", "memory", "documents"]),
  mode: z.enum(["hybrid", "text", "semantic"]),
  channelIds: idList.optional(),
  authorIds: idList.optional(),
  from: dateSchema.optional(),
  to: dateSchema.optional(),
  kinds: z.array(z.string().max(20)).max(10).optional(),
  sort: z.enum(["relevance", "recent", "decisions", "newest", "oldest"]),
  limit: z.number().int().min(1).max(100).optional(),
  offset: z.number().int().min(0).max(800).optional(),
  facets: z.boolean().optional(),
  cursor: z.string().max(400).refine(isCursor, "This page of results does not exist.").optional(),
  quick: z.boolean().optional(),
  onePerThread: z.boolean().optional(),
  threadId: idSchema.optional(),
  rerank: z.boolean().optional(),
  nearest: z.boolean().optional(),
};
/** The body of a search request. No schema in this file names the person who asks, because only the session decides that. */
export const searchSchema: z.ZodType<SearchRequest> = z.object(searchFields);
/** The body of a request for help with a search. `rewrite` lets a chat model put the query into other words. */
export const searchHelpSchema: z.ZodType<SearchRequest & { rewrite?: boolean }> = z.object({ ...searchFields, query: searchText.trim().min(1), rewrite: z.boolean().optional() });
export const searchExportSchema: z.ZodType<SearchRequest & { format: "csv" | "json" }> = z.object({ ...searchFields, format: z.enum(["csv", "json"]) });

export const postMessageSchema = z.object({ text: z.string().trim().min(1).max(8_000), threadId: idSchema.optional() });

export const agentSchema: z.ZodType<AgentQuestion> = z.object({
  question: z.string().trim().min(1).max(2_000),
  history: z.array(z.object({ role: z.enum(["user", "assistant"]), text: z.string().max(16_000) })).max(40).optional(),
});

export const signInSchema = z.object({ personId: idSchema, passphrase: z.string().min(1).max(200) });

export const messagePageSchema = z.object({ before: idSchema.optional(), around: idSchema.optional(), limit: z.coerce.number().int().min(1).max(200).default(50) });

export const memoryQuerySchema = z.object({
  kind: z.enum(memoryKinds).optional(), status: z.enum(["open", "resolved", "superseded"]).optional(), channelId: idSchema.optional(),
  ownerId: idSchema.optional(), from: dateSchema.optional(), to: dateSchema.optional(), q: searchText.optional(), nearest: z.literal("true").transform(() => true).optional(),
});

/** Returns the values of the query string as an object, without empty ones. */
export const queryOf = (request: Request) => Object.fromEntries([...new URL(request.url).searchParams].filter(([, value]) => value !== ""));
