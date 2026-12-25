export type Id = string;

export interface Person { id: Id; name: string; handle: string; title: string; team: string }
export interface Channel {
  id: Id; name: string; kind: "public" | "private" | "dm"; topic: string;
  memberCount: number; messageCount: number; lastTs: string;
  archivedTs?: string | null; retentionDays?: number | null;
}
/** A message as the API returns it. `state` is left out where only the text matters, for example in citations. */
export interface Message {
  id: Id; channelId: Id; authorId: Id; ts: string; text: string;
  threadId: Id | null; isRoot: boolean; replyCount: number;
  kind: "message" | "decision" | "problem" | "solution" | "question" | "idea";
  documentId: Id | null;
  state?: MessageState;
}
export const reactionNames = ["agree", "love", "looking", "done"] as const;
export type ReactionName = typeof reactionNames[number];
/**
 * What can change about a message.
 * `version` counts edits of the text. An edit names the version it started from, and is answered with 409 when somebody changed the
 * message since. `indexing` says that Reef does not have the latest change yet.
 */
export interface MessageState {
  version: number;
  editedTs: string | null; pinned: boolean; removed: boolean;
  reactions: { name: ReactionName; personIds: Id[] }[];
  indexing: boolean;
}
export interface Thread { id: Id; channelId: Id; root: Message; replies: Message[]; summary: string; status: "open" | "resolved" }
export interface SharedDocument { id: Id; channelId: Id; authorId: Id; ts: string; title: string; body: string }
/** One record of the company memory. `revision` counts changes, and whoever replaces a decision names the one they saw. */
export interface MemoryRecord {
  id: Id; kind: "decision" | "problem" | "solution" | "question" | "idea";
  statement: string; status: "open" | "resolved" | "superseded";
  channelId: Id; threadId: Id | null; ownerId: Id | null; ts: string; topic: string; sourceMessageId: Id;
  revision?: number;
}

/**
 * One request that Shoal made to Reef, shown next to results.
 * `clientMs` is measured around the SDK call, and `embeddingMs` is the part of `serverMs` spent on the embedding model.
 * `exhaustiveSearchCount` and `paths` are for administrators only, because Reef can read rows that the person may not.
 */
export interface ReefCall {
  namespace: string;
  operation: "query" | "multi_query" | "write" | "metadata";
  description: string;
  rows: number;
  clientMs: number;
  serverMs: number | null;
  exhaustiveSearchCount: number | null;
  paths?: string[];
  plans?: string[];
  embeddingMs?: number;
}

export type SearchScope = "messages" | "threads" | "memory" | "documents";
/**
 * What to search for.
 * `from` and `to` are ISO dates. `cursor` is the `nextCursor` of the page before and replaces `offset`. `quick` leaves out counts, marks
 * from Reef and explanations. `nearest` also returns results that nothing speaks for, which are `withheld` otherwise.
 */
export interface SearchRequest {
  query: string;
  scope: SearchScope;
  mode: "hybrid" | "text" | "semantic";
  channelIds?: Id[]; authorIds?: Id[];
  from?: string; to?: string;
  kinds?: string[]; sort: "relevance" | "recent" | "decisions" | "newest" | "oldest";
  limit?: number; offset?: number;
  cursor?: string;
  facets?: boolean;
  onePerThread?: boolean;
  threadId?: Id;
  quick?: boolean;
  rerank?: boolean;
  nearest?: boolean;
}
/**
 * One result of a search.
 * `snippet` may contain <mark>. `distance` is the cosine distance to the query, or null when only words matched, and tells how close a hit
 * is, which `score` does not. A `weak` hit shares only common words with the query.
 */
export interface SearchHit {
  scope: SearchScope; id: Id; score: number;
  title: string; snippet: string;
  channelId: Id; authorId: Id | null; ts: string; threadId: Id | null;
  kind: string | null;
  distance: number | null;
  passage?: number;
  weak?: true;
  replaced?: true;
  moreInThread?: number;
  why?: Why;
}
/**
 * Why a result is where it is, with places that count from 1.
 * `wordPlace` is counted within `within`, the year whose messages were ranked together. With Reef's own model `meaningPlace` is a place
 * among the best matches by words.
 */
export interface Why {
  words: string[];
  wordPlace: number | null;
  meaningPlace: number | null;
  within: string | null;
  fusedBy: "reef" | "app" | null;
  points: { label: string; points: number }[];
  reranked: { from: number; score: number } | null;
}
export interface Facet { field: "channel" | "author" | "year" | "month" | "kind"; values: { value: string; label: string; count: number }[] }
/**
 * How well the best hits fit.
 * "words" means that one contains every word of the query, and "meaning" that one says something close to it. "weak" means that none of
 * the first ten has more than common words of the query. Null when something else speaks for them, and also without a query.
 */
export type Fit = "words" | "meaning" | "weak" | null;
/**
 * Why a hybrid or semantic search matched words only.
 * The embedding model failed or is busy, Reef had no free slot for the vector search, or only private channels were searched and their
 * text is not sent to the embedding model.
 */
export interface Degraded { reason: "embedding_failed" | "embedding_busy" | "index_busy" | "private_channels" }
/**
 * The answer to a search.
 * `correctedQuery` is set when nothing matched the words as typed, and the hits are for similar ones. `threads` is how many threads and
 * single messages the total is in. `withheld` says that nothing speaks for the nearest results, and the same search with `nearest` returns
 * them.
 */
export interface SearchResponse {
  hits: SearchHit[]; total: number | null; facets: Facet[]; correctedQuery: string | null; fit: Fit; degraded: Degraded | null; reef: ReefCall[]; tookMs: number;
  threads?: number | null;
  nextCursor?: string | null;
  understood?: UnderstoodPart[];
  notices?: string[];
  highlightedBy?: "reef" | "app" | null;
  rerankMs?: number | null;
  withheld?: true;
}
export interface UnderstoodPart { kind: "phrase" | "prefix" | "all" | "any" | "name" | "without" | "from" | "in" | "before" | "after" | "has"; text: string }
/** One line of an export. */
export interface ExportRow { type: SearchScope; id: Id; date: string; channel: string; author: string; kind: string; title: string; text: string; threadId: string }

/** A search that the help ran besides the one that was typed. */
export interface FurtherSearch { query: string; by: "spelling" | "model" }
/**
 * The closest records and documents for somebody whose words match nothing, wherever they are.
 * `withoutFilters` says that the search had filters and the help ignored them.
 */
export interface SearchHelp {
  hits: SearchHit[];
  searches: FurtherSearch[];
  withoutFilters: boolean;
  modelAvailable: boolean;
  model: string | null; modelMs: number;
  reef: ReefCall[]; tookMs: number;
}

export interface Citation { n: number; scope: SearchScope; id: Id; channelId: Id; threadId: Id | null; ts: string; label: string; quote: string }
export interface ToolStep { tool: string; input: unknown; summary: string; reef: ReefCall[]; ms: number }
/** One request to a chat model. Requests that failed before another model took over are listed too. */
export interface ModelCall { model: string; ms: number; inputTokens: number | null; outputTokens: number | null; error: string | null }
/** Where the time of an answer went. The rest is Shoal itself and pauses between failed model calls. */
export interface AnswerTiming { modelMs: number; reefMs: number; firstTextMs: number | null }
export interface AgentAnswer {
  answer: string; citations: Citation[]; steps: ToolStep[]; mode: "demo" | "live";
  model: string | null;
  modelCalls: ModelCall[]; timing: AnswerTiming; tookMs: number;
}
export interface AgentQuestion { question: string; history?: { role: "user" | "assistant"; text: string }[] }
/** A question together with the person who asks, whom the routes take from the session. */
export interface AgentRequest extends AgentQuestion { viewerId: Id }

/** What the sign-in page shows to anybody. `samplePassphrase` is set while everybody shares the one of the generated company. */
export interface SignInOptions { people: Pick<Person, "id" | "name">[]; samplePassphrase: string | null }
/**
 * The person who is signed in and what holds for them.
 * Every route but /api/session answers 401 without a session. `agentReadsPrivate` and `comparesPrivateMeaning` are false when private
 * channels and direct messages are kept from the chat model and from the embedding model.
 */
export interface Session {
  viewer: Person; people: Person[]; channels: Channel[];
  isAdministrator: boolean;
  mode: "demo" | "live";
  agentReadsPrivate: boolean;
  comparesPrivateMeaning: boolean;
}

/** The size and state of one namespace. `waitingRows` are not indexed yet, and searches find them by reading them. */
export interface NamespaceStatus { namespace: string; documents: number; bytes: number; indexStatus: string; lastWriteMs: number | null; waitingRows: number | null }
/**
 * The state of the index and of Reef.
 * `recent` has only the requests of the person who asks. `recall` is null unless Reef compares some of its searches with a full scan.
 */
export interface IndexStatus { reefUrl: string; reachable: boolean; mode: "demo" | "live"; embedModel: string; namespaces: NamespaceStatus[]; recent: ReefCall[];
  queue: { waiting: number; failed: number; oldestMs: number | null; nextAttemptMs: number | null; problem: string | null };
  warmedMs: number | null; lastBackupMs: number | null; canBackUp: boolean;
  canAddBackups: boolean; canExport: boolean;
  recall: RecallMetrics | null }
/** How many of the nearest rows real vector searches found. Reef repeats a small share of them as a full scan to measure it. */
export interface RecallMetrics { samples: number; mean: number; low: number; scanned: number }

/** A rule that removes many messages. "person" is everything one person wrote, "expired" what is older than the channel keeps. */
export type RemovalRule = { kind: "channel"; channelId: Id } | { kind: "expired"; channelId: Id; days: number } | { kind: "person"; personId: Id };
/**
 * What a removal would delete, counted without deleting anything.
 * Nothing is deleted later that is not counted here. `channels` are those that the asker can read, `indexed` is what Reef finds with the
 * same conditions, and `elsewhere` is said whether or not there are any.
 */
export interface RemovalPreview {
  messages: number; threads: number; records: number; documents: number;
  channels: { id: Id; name: string; messages: number }[];
  indexed: number;
  elsewhere: boolean;
  reef: ReefCall[];
}
/** One entry of the audit log. `hidden` says that it happened in a private channel that the viewer cannot read. */
export interface AuditEntry {
  id: number; ts: string; personId: Id; action: string; channel: { id: Id; name: string } | null;
  hidden: boolean;
  detail: Record<string, string | number | boolean | null>;
}
/** A record that the agent proposes. It stays in a copy of the memory until somebody accepts it. */
export interface Draft { record: MemoryRecord; draftedBy: Id; similar: MemoryRecord[] }
export interface DraftList { drafts: Draft[]; reef: ReefCall[] }
/** Long work that an administrator can follow. */
export interface Operation {
  id: number; kind: string; label: string; state: "running" | "done" | "failed" | "interrupted"; stage: string; done: number; total: number;
  startedMs: number; finishedMs: number | null; error: string | null; result: Record<string, unknown> | null;
}
/** A namespace as Reef has it. `holds` is the namespace of Shoal that it is, and `parent` the one it was branched from. */
export interface StoredNamespace extends NamespaceStatus {
  use: "live" | "live, encrypted" | "being built" | "sandbox" | "replaced" | "unknown";
  holds: string;
  parent: string | null;
}
export interface NamespacePage { namespaces: StoredNamespace[]; nextCursor: string | null }
/** One attribute of the index with its options. `needsRebuild` says that an option was chosen, but only a rebuild can apply it. */
export interface AttributeView {
  scope: SearchScope; name: string; type: string;
  options: { filterable: boolean; fuzzy: boolean; regex: boolean; glob: boolean; search: boolean; language: string | null; stemming: boolean; precision: string | null };
  changeable: string[];
  needsRebuild: boolean;
}
export interface SchemaView { attributes: AttributeView[]; languages: string[]; encryption: { configured: boolean; active: boolean } }
export interface QueryExplanation { plans: { namespace: string; request: string; plan: string }[]; reef: ReefCall[]; tookMs: number }
