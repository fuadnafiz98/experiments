/** Requests that change something, and those of the administrator pages. */
import { post, request, usesFixtures } from "./api";
import type {
  AuditEntry, DraftList, Id, Message, NamespacePage, Operation, QueryExplanation, ReactionName, ReefCall, RemovalPreview, SchemaView, SearchScope,
} from "./contract";

const send = (method: string, body?: unknown): RequestInit => body === undefined ? { method } : { ...post(body), method };
const at = (path: string, id: Id, rest = "") => `/api/${path}/${encodeURIComponent(id)}${rest}`;
/** The sample data of the interface checks is for reading only. */
async function change<T>(path: string, init: RequestInit): Promise<T> {
  if (usesFixtures) throw new Error("The sample data cannot be changed.");
  return request<T>(path, {}, init);
}
const read = async <T>(path: string, empty: T, signal?: AbortSignal, params = {}): Promise<T> => usesFixtures ? empty : request<T>(path, params, { signal });

interface Done { reef: ReefCall[] }
export type MessageAnswer = Done & { message: Message };
export const getMessage = (id: Id): Promise<{ message: Message }> => request(at("messages", id), {});
export const editMessage = (id: Id, body: { text: string; version: number }): Promise<MessageAnswer> => change(at("messages", id), send("PATCH", body));
export const removeMessage = (id: Id): Promise<Done> => change(at("messages", id), send("DELETE"));
export const reactTo = (id: Id, name: ReactionName, on: boolean): Promise<MessageAnswer> => change(at("messages", id, "/reaction"), send("PUT", { name, on }));
export const pinMessage = (id: Id, pinned: boolean): Promise<MessageAnswer> => change(at("messages", id, "/pin"), send("PUT", { pinned }));
export const getPins = (channelId: Id, signal?: AbortSignal): Promise<{ messages: Message[] }> => read(at("channels", channelId, "/pins"), { messages: [] }, signal);

export const changeThread = (id: Id, body: { status: "open" | "resolved" } | { channelId: Id }): Promise<Done> => change(at("threads", id), send("PATCH", body));
export const draftFromThread = (id: Id): Promise<Done & { drafted: number }> => change(at("threads", id, "/drafts"), send("POST"));
export const getDrafts = (signal?: AbortSignal): Promise<DraftList> => read("/api/drafts", { drafts: [], reef: [] }, signal);
export const decideDraft = (id: Id, body: { accept: boolean; revision: number }): Promise<Done> => change(at("drafts", id), send("POST", body));
export const replaceDecision = (id: Id, body: { text: string; revision: number }): Promise<MessageAnswer> => change(at("memory", id, "/replacement"), send("POST", body));

export interface ChannelChange { name?: string; topic?: string; archived?: boolean; retentionDays?: number | null }
export const changeChannel = (id: Id, body: ChannelChange): Promise<Done> => change(at("channels", id), send("PATCH", body));
export type RemovalRequest = { kind: "channel"; channelId: Id } | { kind: "expired"; channelId: Id; days: number } | { kind: "person"; ofPersonId?: Id };
export const previewRemoval = (rule: RemovalRequest): Promise<RemovalPreview> => change("/api/removals/preview", post(rule));
export const applyRemoval = (rule: RemovalRequest, messages: number): Promise<Done & { messages: number }> => change("/api/removals", post({ rule, messages }));
export const getAudit = (signal?: AbortSignal): Promise<{ entries: AuditEntry[] }> => read("/api/audit", { entries: [] }, signal);

export const getNamespaces = (params: { prefix: string; cursor?: string }, signal?: AbortSignal): Promise<NamespacePage> => read("/api/index/namespaces", { namespaces: [], nextCursor: null }, signal, params);
export const getSchema = (signal?: AbortSignal): Promise<SchemaView> => read("/api/index/schema", { attributes: [], languages: [], encryption: { configured: false, active: false } }, signal);
export const changeOption = (body: { scope: SearchScope; attribute: string; option: string; value: boolean | string }): Promise<{ operation: number | null }> => change("/api/index/schema", post(body));
export const explainQuery = (body: { query: string; scope: SearchScope }): Promise<QueryExplanation> => change("/api/index/explain", post(body));
export const getOperations = (signal?: AbortSignal): Promise<{ operations: Operation[] }> => read("/api/index/operations", { operations: [] }, signal);
export const startOperation = (kind: "rebuild" | "backup" | "incremental" | "export" | "recall" | "warm" | "retry"): Promise<{ operation: number | null }> => change("/api/index/operations", post({ kind }));
