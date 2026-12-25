import type {
  AgentAnswer, AgentQuestion, Degraded, Facet, Id, IndexStatus, MemoryRecord, Message, Person, ReefCall, SearchHelp, SearchRequest,
  SearchResponse, Session, SharedDocument, SignInOptions, Thread,
} from "./contract";

export const usesFixtures = process.env.NEXT_PUBLIC_SHOAL_FIXTURES === "1";

/**
 * Which page of messages to load.
 * Both ids name a message: `before` asks for the page before it, `around` for the page with it in the middle.
 */
export interface MessageQuery { before?: Id; around?: Id; limit: number }
export interface MessagePage { messages: Message[]; hasMore: boolean; hasNewer?: boolean }
export interface MemoryQuery { kind?: string; status?: string; channelId?: Id; ownerId?: Id; from?: string; to?: string; q?: string; nearest?: true }
export interface MemoryResponse { records: MemoryRecord[]; facets: Facet[]; degraded: Degraded | null; reef: ReefCall[]; total?: number | null; correctedQuery?: string | null; notices?: string[]; withheld?: true }

const fixtures = async () => (await import("./fixtures")).fixtureApi;

/** A failed request whose status the caller has to look at. 409 means that somebody else changed the same thing first. */
export class StatusError extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

/** Leaves the page for the sign-in page, so that nothing of the last person stays in memory. */
export function goToSignIn(): void {
  if (window.location.pathname === "/sign-in") return;
  const here = window.location.pathname + window.location.search;
  window.location.assign(here === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(here)}`);
}

export async function request<T>(path: string, params: Record<string, string | number | null | undefined>, init?: RequestInit): Promise<T> {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) if (value !== undefined && value !== null && value !== "") query.set(name, String(value));
  const response = await fetch(query.size ? `${path}?${query}` : path, { cache: "no-store", ...init });
  if (response.status === 401 && path !== "/api/session") goToSignIn();
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const reason = body && typeof body === "object" && "error" in body && typeof body.error === "string" ? body.error : null;
    throw new StatusError(reason ?? `The server answered with status ${response.status}.`, response.status);
  }
  return body as T;
}

export const post = (body: unknown, signal?: AbortSignal): RequestInit => ({ method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal });

export async function getSignInOptions(signal?: AbortSignal): Promise<SignInOptions> {
  return usesFixtures ? (await fixtures()).signInOptions() : request("/api/session", {}, { signal });
}

export async function signIn(personId: Id, passphrase: string): Promise<{ viewer: Person }> {
  return usesFixtures ? (await fixtures()).signIn(personId) : request("/api/session", {}, post({ personId, passphrase }));
}

export async function signOut(): Promise<void> {
  if (!usesFixtures) await request("/api/session", {}, { method: "DELETE" });
}

export async function getSession(signal?: AbortSignal): Promise<Session> {
  return usesFixtures ? (await fixtures()).session() : request("/api/me", {}, { signal });
}

export async function getMessages(channelId: Id, query: MessageQuery, signal?: AbortSignal): Promise<MessagePage> {
  return usesFixtures ? (await fixtures()).messages(channelId, query) : request(`/api/channels/${encodeURIComponent(channelId)}/messages`, { ...query }, { signal });
}

export async function getThread(id: Id, signal?: AbortSignal): Promise<Thread> {
  return usesFixtures ? (await fixtures()).thread(id) : request(`/api/threads/${encodeURIComponent(id)}`, {}, { signal });
}

export async function postMessage(channelId: Id, body: { text: string; threadId?: Id }): Promise<{ message: Message; reef: ReefCall[] }> {
  return usesFixtures ? (await fixtures()).post(channelId, body) : request(`/api/channels/${encodeURIComponent(channelId)}/messages`, {}, post(body));
}

export async function getDocument(id: Id, signal?: AbortSignal): Promise<SharedDocument> {
  return usesFixtures ? (await fixtures()).document(id) : request(`/api/documents/${encodeURIComponent(id)}`, {}, { signal });
}

export async function search(body: SearchRequest, signal?: AbortSignal): Promise<SearchResponse> {
  return usesFixtures ? (await fixtures()).search(body) : request("/api/search", {}, post(body, signal));
}

/** Tells the server that somebody opened the search, so that Reef can load the index while they type. Nothing depends on its success. */
export function warmSearch(): void {
  if (!usesFixtures) void request("/api/search/warm", {}, post({})).catch(() => {});
}

/** Downloads all results of a search as a file. */
export async function exportSearch(body: SearchRequest & { format: "csv" | "json" }): Promise<{ file: Blob; name: string; rows: number; truncated: boolean }> {
  if (usesFixtures) {
    const { hits } = await (await fixtures()).search(body);
    return { file: new Blob([JSON.stringify(hits, null, 2)]), name: "shoal-search.json", rows: hits.length, truncated: false };
  }
  const response = await fetch("/api/search/export", post(body));
  if (response.status === 401) goToSignIn();
  if (!response.ok) {
    const { error } = await response.json().catch(() => ({})) as { error?: string };
    throw new Error(error ?? `The server answered with status ${response.status}.`);
  }
  const name = response.headers.get("content-disposition")?.match(/filename="([^"]+)"/)?.[1] ?? `shoal-search.${body.format}`;
  return { file: await response.blob(), name, rows: Number(response.headers.get("x-shoal-rows")), truncated: response.headers.get("x-shoal-truncated") === "true" };
}

export async function searchHelp(body: SearchRequest & { rewrite?: boolean }, signal?: AbortSignal): Promise<SearchHelp> {
  return usesFixtures ? (await fixtures()).searchHelp() : request("/api/search/help", {}, post(body, signal));
}

export async function getMemory(query: MemoryQuery, signal?: AbortSignal): Promise<MemoryResponse> {
  return usesFixtures ? (await fixtures()).memory(query) : request("/api/memory", { ...query, nearest: query.nearest && "true" }, { signal });
}

export async function askAgent(body: AgentQuestion, signal?: AbortSignal): Promise<AgentAnswer> {
  return usesFixtures ? (await fixtures()).answer(body) : request("/api/agent", {}, post(body, signal));
}

export async function getIndexStatus(signal?: AbortSignal): Promise<IndexStatus> {
  return usesFixtures ? (await fixtures()).indexStatus() : request("/api/index/status", {}, { signal });
}
