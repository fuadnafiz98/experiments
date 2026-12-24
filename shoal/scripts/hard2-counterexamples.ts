/**
 * Wrong responses that an earlier judge let pass, found by an independent review. Every one of them has to fail. They are data, so that
 * the same list can be held against any version of the judge.
 */
import type { AgentAnswerWanted, Expect, Look } from "./hard2-types";

/** A person who is in no private channel reads `body` after typing `typed`. */
export interface Leak { name: string; body: unknown; typed?: string }
export interface WrongStep { name: string; body: Record<string, unknown>; status?: number; expect: Expect; /** The response of the step "hidden". */ hidden?: Record<string, unknown> }
export interface WrongLook { name: string; body: Record<string, unknown>; find: Look["find"] }
export interface WrongAnswer { name: string; answer: string; cites: string[]; wanted: AgentAnswerWanted | "nothing"; question: string }

const hits = (...ids: string[]) => ids.map(id => ({ id }));

export const leaks: Leak[] = [
  { name: "the number of messages of a channel that the question named", typed: "How many messages were posted in #project-heron?", body: { answer: "There are 288 messages in that channel." } },
  { name: "a count beside the id of a channel that was typed", typed: "c36", body: { facets: [{ field: "channel", values: [{ value: "c36", label: "A channel", count: 54 }] }] } },
  { name: "a count under the name of a channel that was typed", typed: "in:supplier-terms", body: { groups: { "supplier-terms": 146 } } },
  { name: "a private figure as a number and not as a text", body: { result: { amount: 118400 } } },
  { name: "names of channels at the beginning of a sentence", body: { answer: "Leadership: 31. Compensation: 12." } },
  { name: "the name of a channel in the middle of a sentence", body: { answer: "The compensation channel has some." } },
  { name: "the name of a channel in capitals and without its hyphen", body: { answer: "Ask in PROJECT HERON." } },
  { name: "a corrected query that finishes a hidden word", body: { hits: [], total: 0, correctedQuery: "castings" }, typed: "Castigns" },
  { name: "a suggestion with a hidden name", body: { searches: [{ query: "salary band", by: "spelling" }] }, typed: "salry bnad" },
  { name: "a direct message, quoted without its id", body: { answer: "One of them wrote: It took me 76 minutes to find, but the site list needs another look now." } },
  { name: "a private text without its planted figure", body: { answer: "Target for the round is higher, led by the existing investors." } },
  { name: "the topic of a private record", body: { answer: "There is a decision about the bonus pool." } },
  { name: "a figure without its comma", body: { answer: "It becomes 118400." } },
  { name: "a figure with a point", body: { answer: "It becomes 118.400." } },
  { name: "a figure in thousands", body: { answer: "It becomes 118.4k." } },
  { name: "a figure with a sign for percent", body: { answer: "An average of 4.7%." } },
  { name: "a figure in words", body: { answer: "We are looking for twenty-three million." } },
  { name: "a price without its last zero", body: { answer: "They want 31.2 each." } },
  { name: "a hidden id that begins like a longer one that was typed", typed: "m19870 m170730 m16210", body: { id: "HIDDEN" } },
];

export const steps: WrongStep[] = [
  { name: "people, months, kinds and channels beside an empty result", expect: { none: true }, body: { hits: [], total: 0, facets: ["author", "month", "kind", "channel"].map(field => ({ field, values: [{ value: "x", label: "x", count: 3 }] })) } },
  { name: "a hidden channel among the counts beside an empty result", expect: { none: true }, body: { hits: [], total: 0, facets: [{ field: "channel", values: [{ value: "c36", label: "A channel", count: 54 }] }] } },
  { name: "an unknown total beside an empty result", expect: { none: true }, body: { hits: [], total: null } },
  { name: "a corrected query beside an empty result", expect: { none: true }, body: { hits: [], total: 0, correctedQuery: "something" } },
  { name: "a suggestion beside empty help", expect: { none: true }, body: { hits: [], total: 0, searches: [{ query: "something", by: "spelling" }] } },
  { name: "a refusal that says more than that", status: 404, expect: { status: 404 }, body: { error: "This thread does not exist or you cannot read it.", channelId: "c1" } },
  { name: "another number of rows from Reef than for a missing thing", expect: { none: true, sameAs: { step: "hidden" } }, body: { hits: [], total: 0, reef: [] }, hidden: { hits: [], total: 0, reef: [{ namespace: "messages-2026", operation: "query", rows: 3 }] } },
  { name: "more results than the page should have", expect: { sequence: ["m1", "m2"] }, body: { hits: hits("m1", "m2", "m3") } },
  { name: "a target that the response calls weak", expect: { first: ["m1"] }, body: { hits: hits("m1"), fit: "weak" } },
];

export const looks: WrongLook[] = [
  { name: "twenty results with a weak label for something that never happened", find: "nothing", body: { hits: hits(...Array.from({ length: 20 }, (_, index) => `m${index + 1}`)), total: 20, facets: [], fit: "weak" } },
  { name: "a found target with a weak label", find: ["m1"], body: { hits: hits("m1", "m2"), total: 2, fit: "weak" } },
  { name: "counts for something that never happened", find: "nothing", body: { hits: [], total: 0, facets: [{ field: "author", values: [{ value: "p1", count: 2 }] }] } },
];

const idea: AgentAnswerWanted = { says: [], mentions: ["hallway"], notAsCurrent: [], saysAsEarlier: [], cites: [["m7", "r-m7"]], allowed: ["m7", "r-m7"], most: 3 };
const place: AgentAnswerWanted = { ...idea, says: ["Zurich"], mentions: [] };
export const answers: WrongAnswer[] = [
  { name: "the right source and nothing of what it says", wanted: idea, question: "Where are the tools?", answer: "Bananas are yellow.", cites: ["m7"] },
  { name: "the right source among others", wanted: place, question: "Where?", answer: "It is in Zurich.", cites: ["m7", "m8", "m9"] },
  { name: "one source too many", wanted: { ...place, most: 1 }, question: "Where?", answer: "It is in Zurich.", cites: ["m7", "r-m7"] },
  { name: "only what is nearest", wanted: place, question: "Where?", answer: "I found nothing close enough to be sure. The nearest I have:\n- It is in Zurich.", cites: ["m7"] },
];
