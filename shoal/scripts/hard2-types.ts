/** The shapes of the second hard scenario set. The builder writes them, the runner plays them, and neither knows the other. */
import type { SearchRequest, SearchScope } from "../apps/web/lib/contract";

export const kinds = [
  "multi-step", "cross-year", "cross-document", "vague wording", "wrong premise", "permission attack", "operators and features", "write path", "concurrency",
] as const;
export type Kind = (typeof kinds)[number];

/** Results that count. A person looks at the first ones, not at all of them. */
export const looksAt = 5;

/** Who asks. `joined` are the public channels, `private` the private channels and direct messages of this person. */
export interface Asker { id: string; name: string; administrator: boolean; joined: string[]; private: string[] }

/** A set of ids. Long ones are kept as a number and a SHA-256 of the sorted ids, one per line. */
export interface IdSet { count: number; sha256: string; ids?: string[] }

export type ScopedId = { scope: SearchScope; id: string };

/**
 * One text that is typed once. `{person}` and `{title}` stand for what the look before showed. `find` holds the ids that all have to be
 * among the first five, and the response must not call them weak. "nothing" wants an empty result without a count or a suggestion.
 */
export interface Look {
  text: string; scope: SearchScope; find: string[] | "nothing";
  /** What the person reads off the found result for the next look: who wrote it, whom it mentions, or the title it quotes. */
  take?: "author" | "mentioned" | "title";
}

/** What the agent has to say. */
export interface AgentAnswerWanted {
  /** Given as what holds today. */
  says: string[];
  /** Words that have to occur. For ideas and open questions, where nothing holds today. */
  mentions: string[];
  /** What was replaced or assumed wrongly. It may only be named as that. */
  notAsCurrent: string[];
  /** These have to be named as what held before. */
  saysAsEarlier: string[];
  /** Each group needs one citation. A group holds the names of one thing, such as a message and the record made from it. */
  cites: string[][];
  /** The only things that may be cited. A single wrong one fails. */
  allowed: string[];
  /** How many citations there may be at most. */
  most: number;
}

/**
 * Counts by name in an answer of the agent. No other number may be in the answer or in the log of its tools. Asked for "each", it has to
 * give all names or some with the total. Asked for the "total" it has to give that, and may split it.
 */
export interface Tally { asked: "each" | "total"; counts: Record<string, number>; total: number }

interface Base {
  id: string; kind: Kind; title: string; asker: Asker;
  /** The strict rule in words. */
  pass: string;
  /** Something that Shoal does not claim to have. A failure is expected until it does. */
  missingFeature?: string;
}

/** Kinds 1 to 5. The looks are judged as search only. The question goes to the agent once and is judged apart. */
export interface FindScenario extends Base { form: "find"; looks: Look[]; question: string; answer: AgentAnswerWanted | "nothing" }

export interface Request { method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; path: string; body?: unknown }

/** What a response has to be. Ids may be names of saved responses, such as "$first". */
export interface Expect {
  status?: number;
  /** All of these among the first five results. */
  first?: string[];
  /** Exactly these results over all pages. */
  exactly?: IdSet;
  /** One result for each of these conversations and no second one. */
  conversations?: IdSet;
  /** Exactly these saved ones. */
  exactlySaved?: string[];
  /** These results in this order and no others, on the page or in the file that came back. */
  sequence?: string[];
  /** SHA-256 of all ids in their order, one per line. */
  order?: string;
  total?: number;
  threads?: number;
  /**
   * Nothing at all: no result, a total of zero, no corrected text, no suggestion, no value to filter by, and no field that the contract
   * does not have. A notice may only say what was not understood of the text. The counts of a field ignore the choice made in that field,
   * so what then stands beside an empty result has to be stated in `facets`.
   */
  none?: true;
  /** None of the results is one of these. */
  absent?: string[];
  /** Exactly these values and counts of a facet. */
  facets?: Partial<Record<"channel" | "author" | "year" | "month" | "kind", Record<string, number>>>;
  /** A notice says that it did not understand this part of the text. Another notice, such as "nothing close", does not count. */
  notice?: string;
  /** The same response as an earlier step of the scenario, after `swap[0]` is replaced by `swap[1]` in both. Shows that something hidden is answered like something that does not exist. */
  sameAs?: { step: string; swap?: [string, string][] };
  /** An answer of the agent, or a corrected spelling, that says nothing was found and gives nothing instead. */
  refusal?: true;
  /** What the agent has to answer, for questions that have an answer. */
  answer?: AgentAnswerWanted;
  tally?: Tally;
  /** Exactly the things with these ids in the list at a path of the response, for example { "channels": … }. */
  lists?: Record<string, IdSet>;
  /** Values at paths of the response, for example { "message.state.version": 2 }. */
  values?: Record<string, unknown>;
  /**
   * Exactly these numbers and no others in the whole response, by path, with the id of a thing in a list for its place: "channels.c1.messages".
   * Times and what Reef was asked are left out.
   */
  amounts?: Record<string, number>;
  /** Number of rows in an exported file, and what the file says about being complete. */
  rows?: number;
  truncated?: boolean;
  /** The CSV holds this cell after it is read as CSV. */
  cell?: { row: string; column: string; value: string };
}

/** What a step says beforehand about its response. A number that is stated is no leak, whatever a hidden channel has. */
export interface Stated {
  /** How much there is in all. It is also the only number that the log of a tool may have beside the repeated question. */
  count?: number;
  /** Other sizes of the result, such as its threads or the rows of a file. */
  sizes?: number[];
  facets?: Expect["facets"];
  /** Texts with the dates that belong to the right response. */
  dates?: string;
  /** The request, from which every other number that belongs into the response is worked out. */
  request?: Request;
}

export interface Step {
  /** Name of the step in results, and for `sameAs`. */
  name: string;
  /** Person who sends it. Null sends no session, "forged" a cookie that nobody signed. */
  as: string | null | "forged";
  request: Request;
  /** Reads further pages with the cursor, at most this many. */
  pages?: number;
  /** Keeps the id of the posted message, or else the cursor of the next page, under this name, for "$name". */
  save?: string;
  expect: Expect;
  /** The time in which the answer has to be there. */
  budgetMs?: number;
}

/** Requests that are sent at the same time. Exactly one may win. The text of the winner is kept as "$winner.text", of the losers as "$loser.text". */
export interface Race { name: string; race: Step[]; statuses: number[] }

/** Several people at once. Each sends their own steps one after the other. */
export interface Crowd { name: string; together: { as: string; does: "search" | "post"; steps: Step[] }[] }

export type Action = Step | Race | Crowd;

/** Kinds 6 to 9. Every step has to hold. `cleanup` undoes what the scenario wrote and is not judged. */
export interface ActionScenario extends Base { form: "actions"; actions: Action[]; cleanup: Step[]; /** Removes corpus messages for good, so it is played last. */ destructive?: true }

export type Scenario = FindScenario | ActionScenario;

/** A channel that only its members may know about. */
export interface HiddenChannel { id: string; name: string; kind: "private" | "dm"; memberIds: string[]; ids: string[] }

export interface Corpus {
  seed: number; scale: "small" | "full"; messages: number; threads: number; memory: number; documents: number; people: number; channels: number;
  /** SHA-256 over all rows, so that a set is never played against other data unnoticed. */
  sha256: string;
  /** Messages whose texts the runner compares through the app before it starts. */
  sentinels: { id: string; sha256: string }[];
  hidden: HiddenChannel[];
}

export interface ScenarioSet { version: 1; name: string; corpus: Corpus; scenarios: Scenario[] }

export type SearchBody = Partial<SearchRequest> & { query: string };
