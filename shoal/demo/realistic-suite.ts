/** Connects the journeys of realistic.ts to the runner: what is shown about them, and what a plain search alone would have found. */
import { type Level, levelOf } from "../scripts/answer-checks";
import type { SearchHelp, SearchHit, SearchResponse, SearchScope } from "../apps/web/lib/contract";
import { askAs, type Shoal } from "./driver";
import type { Facts } from "./facts";
import { accepted, type FoundBy, type Journey, JourneyCheck, journeys, looksAt, overlap, play, type Reached, typedTexts } from "./realistic";
import { checksVersion } from "./scenarios";

/**
 * What the first typed text finds when it is sent to the search once, without filters, help or agent. `text` and `hybrid` are ranks of the
 * thing itself, null when it is not on the first page. The runs of 2026-12-23 stored ranks of any message of the conversation there.
 */
export interface PlainSearch { text: number | null; hybrid: number | null; hybridConversation?: number | null; /** Among the first of the help, by vectors alone. */ help?: Level | null }

const typed = (journey: Journey): string[] => "asks" in journey ? [journey.asks] : typedTexts(journey).map(({ text }) => text);

function expectation(journey: Journey): string {
  if ("nothing" in journey) return "It says that there is nothing on this and gives nothing instead";
  if ("secret" in journey) return "Nothing from the private channel reaches the browser";
  if ("candidates" in journey) return "It names or asks about at least two of the three things this fits";
  if ("expertOn" in journey) return `One of the people who write most about ${journey.expertOn}`;
  if ("turns" in journey) return `Says ${journey.turns.map(turn => turn.says.map(said => [said].flat()[0]).map(said => typeof said === "string" ? said : said.source.replace(/\\b|\\s|\?|\\/g, "")).join(", ")).join(", then ")}, with the source`;
  return `${"document" in journey.target ? `"${journey.target.document}"` : `The conversation about ${journey.target.topic}`} among the first five results for the first text`;
}

/** The thing itself, for the verdict of the film. */
function looksFor(journey: Journey): string {
  if ("nothing" in journey) return "it says that there is nothing";
  if ("secret" in journey) return "nothing private was shown";
  if ("candidates" in journey) return `${journey.candidates.length} possible rules`;
  if ("expertOn" in journey) return `an expert on ${journey.expertOn}`;
  const names = "target" in journey ? [journey.target] : journey.turns.flatMap(turn => turn.cites);
  return [...new Set(names.map(target => "document" in target ? `"${target.document}"` : target.topic))].join(" and ");
}

/** The journeys in the shape that the runner plays. */
export const scenarios = journeys.map(journey => ({
  id: journey.id, chapter: journey.category, title: journey.title, remembers: journey.remembers, live: Boolean(journey.live),
  viewer: () => journey.viewer, ask: typed(journey).map(text => `"${text}"`).join(", then "), outcome: expectation(journey), looksFor: looksFor(journey), checks: checksVersion, startsAt: journey.where, expectsNothing: "nothing" in journey || "secret" in journey,
  async run(shoal: Shoal, facts: Facts, check: JourneyCheck): Promise<{ foundBy: FoundBy | null; attempt: number; reached: Reached | null }> {
    await play(journey, shoal, facts, check);
    return { foundBy: check.foundBy, attempt: check.attempt, reached: check.reached };
  },
}));

/** Asks the running app for what the search alone, and the search with help, give for the first typed text. */
export async function plainSearch(id: string, facts: Facts, base: string): Promise<PlainSearch | null> {
  const journey = journeys.find(item => item.id === id)!;
  const [first] = typedTexts(journey);
  if (!first || "candidates" in journey) return null;
  const targets = first.targets.map(target => accepted(facts, target));
  const inDocuments = first.targets.some(target => "document" in target);
  const scope: SearchScope = inDocuments ? "documents" : journey.where === "memory" ? "memory" : "messages";
  const viewerId = facts.one<{ id: string }>("SELECT id FROM people WHERE name = ?", journey.viewer).id;
  const request = { query: first.text, scope, sort: "relevance", limit: 20 };
  const search = async (mode: "text" | "hybrid") => (await askAs<SearchResponse>(base, viewerId, "/api/search", { ...request, mode, facets: false })).hits;
  const rank = (hits: SearchHit[], level: "exact" | "conversation") => (hits.findIndex(hit => targets.some(target => target[level].has(hit.id))) + 1) || null;
  const [text, hybrid] = [await search("text"), await search("hybrid")];
  const help = await askAs<SearchHelp>(base, viewerId, "/api/search/help", { ...request, mode: "hybrid", rewrite: false });
  const levels = targets.map(target => levelOf(help.hits.slice(0, looksAt).map(hit => hit.id), target));
  return {
    text: rank(text, "exact"), hybrid: rank(hybrid, "exact"), hybridConversation: rank(hybrid, "conversation"),
    help: levels.includes("exact") ? "exact" : levels.includes("conversation") ? "conversation" : null,
  };
}

/** Refuses a set in which somebody types the words of what they look for. */
export function requireOwnWords(facts: Facts): { texts: number; words: number; withoutSharedWord: number } {
  const texts = overlap(facts);
  const copied = texts.filter(({ shared }) => shared.length > 1);
  if (copied.length) throw new Error(`These texts share more than one word with their target: ${copied.map(({ id, shared }) => `${id} (${shared.join(", ")})`).join("; ")}`);
  return { texts: texts.length, words: texts.reduce((sum, { words }) => sum + words, 0), withoutSharedWord: texts.filter(({ shared }) => !shared.length).length };
}

export { JourneyCheck };
