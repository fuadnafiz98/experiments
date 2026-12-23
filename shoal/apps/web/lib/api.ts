import type {
  AgentAnswer, AgentRequest, Channel, Facet, Id, IndexStatus, MemoryRecord, Message, Person, ReefCall, SearchHelp, SearchRequest,
  SearchResponse, SharedDocument, Thread,
} from "./contract";

export const usesFixtures = process.env.NEXT_PUBLIC_SHOAL_FIXTURES === "1";

export interface Session { viewer: Person; people: Person[]; channels: Channel[] }
/** Both are message ids: the page before one, or the page with one in the middle. */
export interface MessageQuery { before?: Id; around?: Id; limit: number }
export interface MessagePage { messages: Message[]; hasMore: boolean; hasNewer?: boolean }
export interface MemoryQuery { viewerId: Id; kind?: string; status?: string; channelId?: Id; ownerId?: Id; from?: string; to?: string; q?: string }
export interface MemoryResponse { records: MemoryRecord[]; facets: Facet[]; reef: ReefCall[]; total?: number }

const fixtures = async () => (await import("./fixtures")).fixtureApi;

async function request<T>(path: string, params: Record<string, string | number | null | undefined>, init?: RequestInit): Promise<T> {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) if (value !== undefined && value !== null && value !== "") query.set(name, String(value));
  const response = await fetch(query.size ? `${path}?${query}` : path, { cache: "no-store", ...init });
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const reason = body && typeof body === "object" && "error" in body && typeof body.error === "string" ? body.error : null;
    throw new Error(reason ?? `The server answered with status ${response.status}.`);
  }
  return body as T;
}

const post = (body: unknown, signal?: AbortSignal): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });

export async function getSession(viewerId: Id | null, signal?: AbortSignal): Promise<Session> {
  return usesFixtures ? (await fixtures()).session(viewerId) : request("/api/me", { viewer: viewerId }, { signal });
}

export async function getMessages(channelId: Id, viewerId: Id, query: MessageQuery, signal?: AbortSignal): Promise<MessagePage> {
  return usesFixtures ? (await fixtures()).messages(channelId, query)
    : request(`/api/channels/${encodeURIComponent(channelId)}/messages`, { viewer: viewerId, ...query }, { signal });
}

export async function getThread(id: Id, viewerId: Id, signal?: AbortSignal): Promise<Thread> {
  return usesFixtures ? (await fixtures()).thread(id) : request(`/api/threads/${encodeURIComponent(id)}`, { viewer: viewerId }, { signal });
}

export async function postMessage(channelId: Id, body: { authorId: Id; text: string; threadId?: Id }): Promise<{ message: Message; reef: ReefCall[] }> {
  return usesFixtures ? (await fixtures()).post(channelId, body) : request(`/api/channels/${encodeURIComponent(channelId)}/messages`, {}, post(body));
}

export async function getDocument(id: Id, viewerId: Id, signal?: AbortSignal): Promise<SharedDocument> {
  return usesFixtures ? (await fixtures()).document(id) : request(`/api/documents/${encodeURIComponent(id)}`, { viewer: viewerId }, { signal });
}

export async function search(body: SearchRequest & { viewerId: Id }, signal?: AbortSignal): Promise<SearchResponse> {
  return usesFixtures ? (await fixtures()).search(body) : request("/api/search", {}, post(body, signal));
}

export async function searchHelp(body: SearchRequest & { viewerId: Id; rewrite?: boolean }, signal?: AbortSignal): Promise<SearchHelp> {
  return usesFixtures ? (await fixtures()).searchHelp() : request("/api/search/help", {}, post(body, signal));
}

export async function getMemory({ viewerId, ...query }: MemoryQuery, signal?: AbortSignal): Promise<MemoryResponse> {
  return usesFixtures ? (await fixtures()).memory({ viewerId, ...query }) : request("/api/memory", { viewer: viewerId, ...query }, { signal });
}

export async function askAgent(body: AgentRequest, signal?: AbortSignal): Promise<AgentAnswer> {
  return usesFixtures ? (await fixtures()).answer(body) : request("/api/agent", {}, post(body, signal));
}

export async function getIndexStatus(signal?: AbortSignal): Promise<IndexStatus> {
  return usesFixtures ? (await fixtures()).indexStatus() : request("/api/index/status", {}, { signal });
}
