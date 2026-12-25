/** Types that cross the API boundary. API routes return these shapes and the UI imports them. */

export type Id = string;

export interface Person { id: Id; name: string; handle: string; title: string; team: string }
export interface Channel {
  id: Id; name: string; kind: "public" | "private" | "dm"; topic: string;
  memberCount: number; messageCount: number; lastTs: string;
  archivedTs?: string | null; retentionDays?: number | null;
}
export interface Message {
  id: Id; channelId: Id; authorId: Id; ts: string; text: string;
  threadId: Id | null; isRoot: boolean; replyCount: number;
  kind: "message" | "decision" | "problem" | "solution" | "question" | "idea";
  documentId: Id | null;
  state?: MessageState; // left out where only the text matters, for example in citations
}
export const reactionNames = ["agree", "love", "looking", "done"] as const;
export type ReactionName = typeof reactionNames[number];
export interface MessageState {
  version: number; // of the text. An edit names the one it started from
  editedTs: string | null; pinned: boolean; removed: boolean;
  reactions: { name: ReactionName; personIds: Id[] }[];
  indexing: boolean; // saved, but Reef does not have the latest change yet
}
export interface Thread { id: Id; channelId: Id; root: Message; replies: Message[]; summary: string; status: "open" | "resolved" }
export interface SharedDocument { id: Id; channelId: Id; authorId: Id; ts: string; title: string; body: string }
export interface MemoryRecord {
  id: Id; kind: "decision" | "problem" | "solution" | "question" | "idea";
  statement: string; status: "open" | "resolved" | "superseded";
  channelId: Id; threadId: Id | null; ownerId: Id | null; ts: string; topic: string; sourceMessageId: Id;
  revision?: number; // counts changes. Whoever replaces a decision names the one they saw
}

/** One request Shoal made to Reef, shown in the UI next to results. */
export interface ReefCall {
  namespace: string;
  operation: "query" | "multi_query" | "write" | "metadata";
  description: string; // e.g. "hybrid: BM25(text) + ANN(embed_text), filters channel_id In [12], ts >= 2024-01-01"
  rows: number;
  clientMs: number; // measured by Shoal around the SDK call
  serverMs: number | null; // Reef's performance.server_total_ms when present
  exhaustiveSearchCount: number | null; // shown to administrators only, because Reef can read rows that the person may not
  paths?: string[]; // how Reef found the rows of each query, also for administrators only. A newer Reef says it
  plans?: string[]; // the whole plan of each request, when somebody asked why a search was slow
  embeddingMs?: number; // the part of serverMs spent waiting for the embedding model, when one was asked
}

export type SearchScope = "messages" | "threads" | "memory" | "documents";
export interface SearchRequest {
  query: string;
  scope: SearchScope;
  mode: "hybrid" | "text" | "semantic";
  channelIds?: Id[]; authorIds?: Id[];
  from?: string; to?: string; // ISO dates
  /** "recent" and "decisions" still rank by how well a text matches, and lift new messages or decisions and pinned messages. */
  kinds?: string[]; sort: "relevance" | "recent" | "decisions" | "newest" | "oldest";
  limit?: number; offset?: number;
  cursor?: string; // `nextCursor` of the page before. It replaces `offset`
  facets?: boolean; // false leaves out the counts, which cost requests of their own
  onePerThread?: boolean; // messages: the best match of each thread, and how many more it has
  threadId?: Id; // messages: only this thread
  quick?: boolean; // for the quick search: only the results, without counts, marks from Reef and explanations
  rerank?: boolean; // orders the first results again with a reranking model
  nearest?: boolean; // also shows results that nothing speaks for. Without it such a search answers with none and says `withheld`
}
export interface SearchHit {
  scope: SearchScope; id: Id; score: number;
  title: string; snippet: string; // snippet may contain <mark> around matched terms
  channelId: Id; authorId: Id | null; ts: string; threadId: Id | null;
  kind: string | null;
  distance: number | null; // cosine distance between query and text, null when only words matched. Tells how close a hit is, score does not
  passage?: number; // which passage of a document matched
  weak?: true; // shares only common words with the query. Weak results are marked
  replaced?: true; // a decision that a later one on the same topic replaced
  moreInThread?: number; // further matches in the same thread that are not in the list
  why?: Why;
}
/** Why a result is where it is. Places count from 1. */
export interface Why {
  words: string[]; // words of the query that the text contains
  wordPlace: number | null; // among the matches by words, within `within`
  meaningPlace: number | null; // by vector distance. With Reef's own model, among the best matches by words
  within: string | null; // the year whose messages were ranked together. Null when everything was
  fusedBy: "reef" | "app" | null; // who combined the two places
  points: { label: string; points: number }[]; // what the match and each boost added, when the order has boosts
  reranked: { from: number; score: number } | null; // the place before reranking
}
export interface Facet { field: "channel" | "author" | "year" | "month" | "kind"; values: { value: string; label: string; count: number }[] }
/**
 * How well the best hits fit: "words" when one contains every word of the query, "meaning" when one says something close to it,
 * "weak" when none of the first ten has more than common words of the query: not most of its words, no number or name of it, no two of
 * its words side by side. Null when something speaks for them, and also without a query.
 */
export type Fit = "words" | "meaning" | "weak" | null;
/**
 * Set when a hybrid or semantic search matched words only: the embedding model failed or is busy, Reef had no free slot for the
 * vector search, or only private channels were searched and their text is not sent to the embedding model.
 */
export interface Degraded { reason: "embedding_failed" | "embedding_busy" | "index_busy" | "private_channels" }
/** `correctedQuery` is set when nothing matched the words as they were typed, and the hits are for similar ones. */
export interface SearchResponse {
  hits: SearchHit[]; total: number | null; facets: Facet[]; correctedQuery: string | null; fit: Fit; degraded: Degraded | null; reef: ReefCall[]; tookMs: number;
  threads?: number | null; // how many threads and single messages the total is in, when the list has one result for each
  nextCursor?: string | null;
  understood?: UnderstoodPart[]; // operators and names found in the text of the query
  notices?: string[]; // what could not be understood
  highlightedBy?: "reef" | "app" | null; // who marked the matches. "app" when Reef could not
  rerankMs?: number | null; // what reranking added
  withheld?: true; // nothing speaks for the nearest results, so there are none here. The same search with `nearest` has them
}
export interface UnderstoodPart { kind: "phrase" | "prefix" | "all" | "any" | "name" | "without" | "from" | "in" | "before" | "after" | "has"; text: string }
/** One line of an export. */
export interface ExportRow { type: SearchScope; id: Id; date: string; channel: string; author: string; kind: string; title: string; text: string; threadId: string }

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
export interface AgentQuestion { question: string; history?: { role: "user" | "assistant"; text: string }[] }
/** A question together with the person who asks. The routes take that person from the session. */
export interface AgentRequest extends AgentQuestion { viewerId: Id }

/** What the sign-in page shows to anybody. `samplePassphrase` is set while everybody shares the one of the generated company. */
export interface SignInOptions { people: Pick<Person, "id" | "name">[]; samplePassphrase: string | null }
export interface Session {
  viewer: Person; people: Person[]; channels: Channel[];
  isAdministrator: boolean;
  mode: "demo" | "live";
  agentReadsPrivate: boolean; // false when private channels and direct messages are kept from the chat model
  comparesPrivateMeaning: boolean; // false when they are kept from the embedding model
}

export interface NamespaceStatus { namespace: string; documents: number; bytes: number; indexStatus: string; lastWriteMs: number | null; waitingRows: number | null /* rows that are found by reading them until the index has them */ }
export interface IndexStatus { reefUrl: string; reachable: boolean; mode: "demo" | "live"; embedModel: string; namespaces: NamespaceStatus[]; recent: ReefCall[]; // the requests of the person who asks
  queue: { waiting: number; failed: number; oldestMs: number | null; nextAttemptMs: number | null; problem: string | null };
  warmedMs: number | null; lastBackupMs: number | null; canBackUp: boolean;
  canAddBackups: boolean; canExport: boolean; // what the Reef on this machine has commands for
  recall: RecallMetrics | null } // null unless Reef compares some of its searches with a full scan
/** How many of the nearest rows real vector searches found. Reef repeats a small share of them as a full scan. */
export interface RecallMetrics { samples: number; mean: number; low: number; scanned: number }

/** Something that removes many messages. "person" is everything one person wrote, "expired" what is older than the channel keeps. */
export type RemovalRule = { kind: "channel"; channelId: Id } | { kind: "expired"; channelId: Id; days: number } | { kind: "person"; personId: Id };
/** What a removal would delete. Nothing is deleted by asking, and nothing goes that is not counted. */
export interface RemovalPreview {
  messages: number; threads: number; records: number; documents: number;
  channels: { id: Id; name: string; messages: number }[]; // those that the asker can read. Own messages can be in others too
  indexed: number; // messages that Reef finds with the same conditions in these channels
  elsewhere: boolean; // messages in channels that the asker cannot read would stay. Said whether or not there are any
  reef: ReefCall[];
}
export interface AuditEntry {
  id: number; ts: string; personId: Id; action: string; channel: { id: Id; name: string } | null;
  hidden: boolean; // it happened in a private channel that the viewer cannot read
  detail: Record<string, string | number | boolean | null>;
}
/** A record that the agent proposes. It is in a copy of the memory until somebody accepts it. */
export interface Draft { record: MemoryRecord; draftedBy: Id; similar: MemoryRecord[] }
export interface DraftList { drafts: Draft[]; reef: ReefCall[] }
/** Long work for administrators. */
export interface Operation {
  id: number; kind: string; label: string; state: "running" | "done" | "failed" | "interrupted"; stage: string; done: number; total: number;
  startedMs: number; finishedMs: number | null; error: string | null; result: Record<string, unknown> | null;
}
export interface StoredNamespace extends NamespaceStatus {
  use: "live" | "live, encrypted" | "being built" | "sandbox" | "replaced" | "unknown";
  holds: string; // the namespace of Shoal that it is
  parent: string | null; // the namespace it was branched from
}
export interface NamespacePage { namespaces: StoredNamespace[]; nextCursor: string | null }
export interface AttributeView {
  scope: SearchScope; name: string; type: string;
  options: { filterable: boolean; fuzzy: boolean; regex: boolean; glob: boolean; search: boolean; language: string | null; stemming: boolean; precision: string | null };
  changeable: string[]; // the options that can be changed here
  needsRebuild: boolean; // chosen, but only a rebuild can apply it
}
export interface SchemaView { attributes: AttributeView[]; languages: string[]; encryption: { configured: boolean; active: boolean } }
export interface QueryExplanation { plans: { namespace: string; request: string; plan: string }[]; reef: ReefCall[]; tookMs: number }

/**
 * Routes (all JSON). The person is always the one of the session cookie. Every route but /api/session answers 401 without one.
 * GET  /api/session                         -> SignInOptions
 * POST /api/session  { personId, passphrase } -> { viewer: Person }, and sets the cookie
 * DELETE /api/session                       -> { signedOut: true }, and ends the session
 * GET  /api/me                              -> Session
 * GET  /api/channels/:id/messages?before=&limit= -> { messages: Message[]; hasMore: boolean }
 * GET  /api/threads/:id                     -> Thread
 * POST /api/channels/:id/messages  { text, threadId? } -> { message: Message; reef: ReefCall[] }
 * GET  /api/documents/:id                   -> SharedDocument
 * POST /api/search   SearchRequest           -> SearchResponse
 * POST /api/search/warm                     -> {}. Says that somebody opened the search
 * POST /api/search/export SearchRequest & { format } -> the results as a CSV or JSON file
 * POST /api/search/help  SearchRequest & { rewrite? } -> SearchHelp
 * GET  /api/memory?kind=&status=&channelId=&q=&nearest= -> { records: MemoryRecord[]; facets: Facet[]; reef: ReefCall[] }
 * POST /api/agent    AgentQuestion          -> AgentAnswer   (streaming variant: /api/agent/stream, AI SDK UI message stream)
 * GET  /api/index/status                    -> IndexStatus, for administrators
 *
 * PATCH  /api/messages/:id  { text, version } -> { message, reef }. 409 when somebody changed it since that version
 * DELETE /api/messages/:id                  -> { removed, reef }. GET answers the message with its state
 * PUT  /api/messages/:id/reaction { name, on }, /api/messages/:id/pin { pinned } -> { message, reef }
 * PATCH  /api/threads/:id  { status } or { channelId } -> { reef }
 * POST /api/threads/:id/drafts              -> { drafted, reef }: the agent proposes records from the thread
 * GET  /api/channels/:id/pins               -> { messages }
 * PATCH  /api/channels/:id  { name?, topic?, archived?, retentionDays? } -> { reef }
 * GET  /api/drafts                          -> DraftList;   POST /api/drafts/:id { accept, revision } -> { reef }
 * POST /api/memory/:id/replacement { text, revision } -> { message, reef }. 409 when it was replaced meanwhile
 * POST /api/removals/preview rule           -> RemovalPreview, where { kind: "person" } is oneself and administrators can add ofPersonId;   POST /api/removals { rule, messages } -> { messages, reef }
 * For administrators: GET /api/audit, GET /api/index/namespaces?prefix=&cursor=,
 * GET|POST /api/index/schema, POST /api/index/explain { query, scope }, GET|POST /api/index/operations
 */
