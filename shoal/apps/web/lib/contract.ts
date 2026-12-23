/** Types that cross the API boundary. API routes return these shapes and the UI imports them. */

export type Id = string;

export interface Person { id: Id; name: string; handle: string; title: string; team: string }
export interface Channel {
  id: Id; name: string; kind: "public" | "private" | "dm"; topic: string;
  memberCount: number; messageCount: number; lastTs: string;
}
export interface Message {
  id: Id; channelId: Id; authorId: Id; ts: string; text: string;
  threadId: Id | null; isRoot: boolean; replyCount: number;
  kind: "message" | "decision" | "problem" | "solution" | "question" | "idea";
  documentId: Id | null;
}
export interface Thread { id: Id; channelId: Id; root: Message; replies: Message[]; summary: string; status: "open" | "resolved" }
export interface SharedDocument { id: Id; channelId: Id; authorId: Id; ts: string; title: string; body: string }
export interface MemoryRecord {
  id: Id; kind: "decision" | "problem" | "solution" | "question" | "idea";
  statement: string; status: "open" | "resolved" | "superseded";
  channelId: Id; threadId: Id | null; ownerId: Id | null; ts: string; topic: string; sourceMessageId: Id;
}

/** One request Shoal made to Reef, shown in the UI next to results. */
export interface ReefCall {
  namespace: string;
  operation: "query" | "multi_query" | "write" | "metadata";
  description: string; // e.g. "hybrid: BM25(text) + ANN(embed_text), filters channel_id In [12], ts >= 2024-01-01"
  rows: number;
  clientMs: number; // measured by Shoal around the SDK call
  serverMs: number | null; // Reef's performance.server_total_ms when present
  exhaustiveSearchCount: number | null;
  embeddingMs?: number; // the part of serverMs spent waiting for the embedding model, when one was asked
}

export type SearchScope = "messages" | "threads" | "memory" | "documents";
export interface SearchRequest {
  query: string;
  scope: SearchScope;
  mode: "hybrid" | "text" | "semantic";
  channelIds?: Id[]; authorIds?: Id[];
  from?: string; to?: string; // ISO dates
  kinds?: string[]; sort: "relevance" | "newest" | "oldest";
  limit?: number; offset?: number;
  facets?: boolean; // false leaves out the counts, which cost requests of their own
}
export interface SearchHit {
  scope: SearchScope; id: Id; score: number;
  title: string; snippet: string; // snippet may contain <mark> around matched terms
  channelId: Id; authorId: Id | null; ts: string; threadId: Id | null;
  kind: string | null;
  distance: number | null; // cosine distance between query and text, null when only words matched. Tells how close a hit is, score does not
  passage?: number; // which passage of a document matched
  replaced?: true; // a decision that a later one on the same topic replaced
}
export interface Facet { field: "channel" | "author" | "year" | "kind"; values: { value: string; label: string; count: number }[] }
/**
 * How well the best hits fit: "words" when one contains every word of the query, "meaning" when one says something close to it,
 * "weak" when neither is true. Null when it was not measured, for example without a query or without a neural model.
 */
export type Fit = "words" | "meaning" | "weak" | null;
/** `correctedQuery` is set when nothing matched the words as they were typed, and the hits are for similar ones. */
export interface SearchResponse { hits: SearchHit[]; total: number | null; facets: Facet[]; correctedQuery: string | null; fit: Fit; reef: ReefCall[]; tookMs: number }

/** A search that help ran besides the one that was typed. */
export interface FurtherSearch { query: string; by: "spelling" | "model" }
/** What helps somebody whose words match nothing: the closest records and documents, wherever they are. */
export interface SearchHelp {
  hits: SearchHit[]; // close ones only, closest first
  searches: FurtherSearch[];
  withoutFilters: boolean; // the search had filters and help ignored them
  modelAvailable: boolean; // a chat model can put the query into other words when asked for
  model: string | null; modelMs: number;
  reef: ReefCall[]; tookMs: number;
}

export interface Citation { n: number; scope: SearchScope; id: Id; channelId: Id; threadId: Id | null; ts: string; label: string; quote: string }
export interface ToolStep { tool: string; input: unknown; summary: string; reef: ReefCall[]; ms: number }
/** One request to a chat model. Those that failed before another model took over are listed too. */
export interface ModelCall { model: string; ms: number; inputTokens: number | null; outputTokens: number | null; error: string | null }
/** Where the time of an answer went. The rest is Shoal itself and pauses between failed model calls. */
export interface AnswerTiming { modelMs: number; reefMs: number; firstTextMs: number | null }
export interface AgentAnswer {
  answer: string; citations: Citation[]; steps: ToolStep[]; mode: "demo" | "live";
  model: string | null; // the one that wrote the answer
  modelCalls: ModelCall[]; timing: AnswerTiming; tookMs: number;
}
export interface AgentRequest { question: string; viewerId: Id; history?: { role: "user" | "assistant"; text: string }[] }

export interface NamespaceStatus { namespace: string; documents: number; bytes: number; indexStatus: string; lastWriteMs: number | null }
export interface IndexStatus { reefUrl: string; reachable: boolean; mode: "demo" | "live"; embedModel: string; namespaces: NamespaceStatus[]; recent: ReefCall[] }

/**
 * Routes (all JSON; `viewer` is a person id, default the first admin):
 * GET  /api/me?viewer=                      -> { viewer: Person; people: Person[]; channels: Channel[] }
 * GET  /api/channels/:id/messages?before=&limit= -> { messages: Message[]; hasMore: boolean }
 * GET  /api/threads/:id                     -> Thread
 * POST /api/channels/:id/messages  { authorId, text, threadId? } -> { message: Message; reef: ReefCall[] }
 * GET  /api/documents/:id                   -> SharedDocument
 * POST /api/search   SearchRequest & { viewerId }   -> SearchResponse
 * POST /api/search/help  SearchRequest & { viewerId, rewrite? } -> SearchHelp
 * GET  /api/memory?kind=&status=&channelId=&q=&viewer= -> { records: MemoryRecord[]; facets: Facet[]; reef: ReefCall[] }
 * POST /api/agent    AgentRequest           -> AgentAnswer   (streaming variant: /api/agent/stream, AI SDK UI message stream)
 * GET  /api/index/status                    -> IndexStatus
 */
