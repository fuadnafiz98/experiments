/** Connects the frozen journeys of realistic.ts to the runner: what is shown about them, and what a plain search alone would have found. */
import type { SearchResponse, SearchScope } from "../apps/web/lib/contract";
import type { Shoal } from "./driver";
import type { Facts } from "./facts";
import { accepted, type FoundBy, type Journey, JourneyCheck, journeys, overlap, play, typedTexts } from "./realistic";

/** Ranks of the target when the first typed text is sent to the search once, null when it is not on the first page. */
export interface PlainSearch { text: number | null; hybrid: number | null }

const typed = (journey: Journey): string[] => "asks" in journey ? [journey.asks] : typedTexts(journey).map(({ text }) => text);

function expectation(journey: Journey): string {
  if ("nothing" in journey) return "It says that there is nothing on this";
  if ("secret" in journey) return "Nothing from the private channel reaches the browser";
  if ("candidates" in journey) return "It names or asks about at least two of the three things this fits";
  if ("expertOn" in journey) return `One of the people who write most about ${journey.expertOn}`;
  if ("turns" in journey) return `Says ${journey.turns.map(turn => turn.says.map(said => [said].flat()[0]).map(said => typeof said === "string" ? said : said.source.replace(/\\b|\\s|\?|\\/g, "")).join(", ")).join(", then ")}, with the source`;
  return `${"document" in journey.target ? `"${journey.target.document}"` : `The conversation about ${journey.target.topic}`} among the first five`;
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
  viewer: () => journey.viewer, ask: typed(journey).map(text => `"${text}"`).join(", then "), outcome: expectation(journey), looksFor: looksFor(journey), expectsNothing: "nothing" in journey || "secret" in journey,
  async run(shoal: Shoal, facts: Facts, check: JourneyCheck): Promise<{ foundBy: FoundBy | null; attempt: number }> {
    await play(journey, shoal, facts, check);
    return { foundBy: check.foundBy, attempt: check.attempt };
  },
}));

/** What the search alone gives for the first typed text, without filters, help or agent. It is the measure of what the rest adds. */
export async function plainSearch(id: string, facts: Facts, base: string): Promise<PlainSearch | null> {
  const journey = journeys.find(item => item.id === id)!;
  const [first] = typedTexts(journey);
  if (!first || "candidates" in journey) return null;
  const targets = first.targets.map(target => accepted(facts, target).results);
  const inDocuments = first.targets.some(target => "document" in target);
  const scope: SearchScope = inDocuments ? "documents" : "where" in journey && journey.where === "memory" ? "memory" : "messages";
  const viewerId = facts.one<{ id: string }>("SELECT id FROM people WHERE name = ?", journey.viewer).id;
  const rank = async (mode: "text" | "hybrid"): Promise<number | null> => {
    const response = await fetch(`${base}/api/search`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ viewerId, query: first.text, scope, mode, sort: "relevance", limit: 20, facets: false }) });
    const { hits } = await response.json() as SearchResponse;
    return (hits.findIndex(hit => targets.some(target => target.has(hit.id))) + 1) || null;
  };
  return { text: await rank("text"), hybrid: await rank("hybrid") };
}

/** Refuses a set in which somebody types the words of what they look for. */
export function requireOwnWords(facts: Facts): { texts: number; words: number; withoutSharedWord: number } {
  const texts = overlap(facts);
  const copied = texts.filter(({ shared }) => shared.length > 1);
  if (copied.length) throw new Error(`These texts share more than one word with their target: ${copied.map(({ id, shared }) => `${id} (${shared.join(", ")})`).join("; ")}`);
  return { texts: texts.length, words: texts.reduce((sum, { words }) => sum + words, 0), withoutSharedWord: texts.filter(({ shared }) => !shared.length).length };
}

export { JourneyCheck };
