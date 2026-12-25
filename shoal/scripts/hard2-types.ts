import type { SearchRequest, SearchScope } from "../apps/web/lib/contract";

export const kinds = [
  "multi-step", "cross-year", "cross-document", "vague wording", "wrong premise", "permission attack", "operators and features", "write path", "concurrency",
] as const;
export type Kind = (typeof kinds)[number];

/** Sets how many of the first results count, because a person does not look at all of them. */
export const looksAt = 5;

/** Describes who asks. `joined` holds the public channels, and `private` the private channels and direct messages of this person. */
export interface Asker { id: string; name: string; administrator: boolean; joined: string[]; private: string[] }

/** Describes a set of ids. Long ones are kept as a number and a SHA-256 of the sorted ids, one per line. */
export interface IdSet { count: number; sha256: string; ids?: string[] }

export type ScopedId = { scope: SearchScope; id: string };

/**
 * Describes one text that is typed once.
 * `{person}` and `{title}` stand for what the look before showed. `find` holds the ids that all have to be among the first five, and the
 * response must not call them weak. "nothing" wants an empty result without a count or a suggestion.
 */
export interface Look {
  text: string; scope: SearchScope; find: string[] | "nothing";
  take?: "author" | "mentioned" | "title";
}

/** Describes what the agent has to say. */
export interface AgentAnswerWanted {
  says: string[];
  mentions: string[];
  notAsCurrent: string[];
  saysAsEarlier: string[];
  cites: string[][];
  allowed: string[];
  most: number;
}

/**
 * Describes counts by name in an answer of the agent.
 * No other number may be in the answer or in the log of its tools. Asked for "each", the agent has to give all names, or some with the
 * total. Asked for the "total", it has to give that and may split it.
 */
export interface Tally { asked: "each" | "total"; counts: Record<string, number>; total: number }

interface Base {
  id: string; kind: Kind; title: string; asker: Asker;
  pass: string;
  missingFeature?: string;
}

/**
 * Describes a scenario of kinds 1 to 5, in which somebody looks for something.
 * The looks are judged as search only. The question goes to the agent once and is judged apart.
 */
export interface FindScenario extends Base { form: "find"; looks: Look[]; question: string; answer: AgentAnswerWanted | "nothing" }

export interface Request { method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE"; path: string; body?: unknown }

/** Describes what a response has to be. Ids may be names of saved responses, such as "$first". */
export interface Expect {
  status?: number;
  first?: string[];
  exactly?: IdSet;
  conversations?: IdSet;
  exactlySaved?: string[];
  sequence?: string[];
  order?: string;
  total?: number;
  threads?: number;
  none?: true;
  absent?: string[];
  facets?: Partial<Record<"channel" | "author" | "year" | "month" | "kind", Record<string, number>>>;
  notice?: string;
  sameAs?: { step: string; swap?: [string, string][] };
  refusal?: true;
  answer?: AgentAnswerWanted;
  tally?: Tally;
  lists?: Record<string, IdSet>;
  values?: Record<string, unknown>;
  amounts?: Record<string, number>;
  rows?: number;
  truncated?: boolean;
  cell?: { row: string; column: string; value: string };
}

/** Describes what a step says beforehand about its response. A number that is stated is no leak, whatever a hidden channel has. */
export interface Stated {
  count?: number;
  sizes?: number[];
  facets?: Expect["facets"];
  dates?: string;
  request?: Request;
}

export interface Step {
  name: string;
  as: string | null | "forged";
  request: Request;
  pages?: number;
  save?: string;
  expect: Expect;
  budgetMs?: number;
}

/**
 * Describes requests that are sent at the same time, of which exactly one may win.
 * The text of the winner is kept as "$winner.text", that of the losers as "$loser.text".
 */
export interface Race { name: string; race: Step[]; statuses: number[] }

/** Describes several people who act at once. Each sends their own steps one after the other. */
export interface Crowd { name: string; together: { as: string; does: "search" | "post"; steps: Step[] }[] }

export type Action = Step | Race | Crowd;

/** Describes a scenario of kinds 6 to 9, in which every step has to hold. `cleanup` undoes what the scenario wrote and is not judged. */
export interface ActionScenario extends Base { form: "actions"; actions: Action[]; cleanup: Step[]; destructive?: true }

export type Scenario = FindScenario | ActionScenario;

/** Describes a channel that only its members may know about. */
export interface HiddenChannel { id: string; name: string; kind: "private" | "dm"; memberIds: string[]; ids: string[] }

export interface Corpus {
  seed: number; scale: "small" | "full"; messages: number; threads: number; memory: number; documents: number; people: number; channels: number;
  sha256: string;
  sentinels: { id: string; sha256: string }[];
  hidden: HiddenChannel[];
}

/** Describes a set of scenarios. The builder writes these shapes and the runner plays them, and neither knows the other. */
export interface ScenarioSet { version: 1; name: string; corpus: Corpus; scenarios: Scenario[] }

export type SearchBody = Partial<SearchRequest> & { query: string };
