/** What the film of the realistic suite shows besides the app: which journeys, the comparisons with plain word search, and the closing cards. */
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import type { SearchHelp, SearchHit, SearchResponse } from "../apps/web/lib/contract";
import { askAs, type Timing } from "./driver";
import type { Facts } from "./facts";
import { accepted, type FoundBy, journeys, typedTexts } from "./realistic";
import { ms, percentile, remeasure } from "./report";
import type { JourneyOutcome, JourneyRun } from "./report-realistic";
import { checksVersion } from "./scenarios";

/** Every kind of unsure person, and every journey that the scripted agent gets wrong. Chosen before filming. */
export const filmed = [
  "cloudy-cameras", "unsigned-bills", "show-up-in-person", "dead-key-cards", "german-search", "lending-kit", "rubbish-signups", "bbq-with-kids", "rust-by-the-sea",
  "wrong-year", "wrong-author", "calling-too-often", "quiet-phones", "two-things", "spare-thingies", "spanish-logs", "person-with-rain-numbers", "keep-stuff",
  "still-wren", "wrong-decider", "wrong-reason", "no-the-earlier-one", "exam-then-who", "who-leads-at-night", "share-my-graph",
  "stick-in-river", "blind-visitors", "current-too-strong", "did-the-maths", "refund-thing", "bring-my-dog", "senior-pay", "buying-a-firm", "buying-a-firm-inside",
];

/** After these answers the film opens the first source, to show the passage it stands on. */
export const opensSource = new Set(["current-too-strong"]);

/** After these journeys the film shows what plain word search and the app's own search or help give for the same text. */
const compared: Record<string, "hybrid" | "help"> = { "cloudy-cameras": "hybrid", "dead-key-cards": "help", "rubbish-signups": "hybrid", "spanish-logs": "hybrid" };

export interface Column { title: string; note: string; rows: { head: string; text: string; wanted: boolean }[] }

/** Both columns for one typed text, asked from the running app at this moment. */
export async function comparison(id: string, facts: Facts, base: string): Promise<{ text: string; columns: Column[] } | null> {
  const kind = compared[id];
  if (!kind) return null;
  const journey = journeys.find(item => item.id === id)!;
  const { text, targets } = typedTexts(journey)[0]!;
  const wanted = targets.map(target => accepted(facts, target).results);
  const viewerId = facts.one<{ id: string }>("SELECT id FROM people WHERE name = ?", journey.viewer).id;
  const ask = <T>(route: string, body: object): Promise<T> => askAs<T>(base, viewerId, route, { query: text, scope: "messages", sort: "relevance", limit: 20, ...body });
  const column = (title: string, hits: SearchHit[]): Column => {
    const rank = hits.findIndex(hit => wanted.some(ids => ids.has(hit.id))) + 1;
    return {
      title, note: `${!hits.length ? "No result" : rank ? `The right one is number ${rank}` : `The right one is not among the ${hits.length} results`}`,
      rows: hits.slice(0, 4).map(hit => ({ head: `${hit.title}, ${hit.ts.slice(0, 10)}`, text: hit.snippet.replace(/<[^>]+>/g, ""), wanted: wanted.some(ids => ids.has(hit.id)) })),
    };
  };
  const words = await ask<SearchResponse>("/api/search", { mode: "text", facets: false });
  const other = kind === "help" ? await ask<SearchHelp>("/api/search/help", { mode: "hybrid", rewrite: false }) : await ask<SearchResponse>("/api/search", { mode: "hybrid", facets: false });
  return { text, columns: [column("Plain word search", words.hits), column(kind === "help" ? "Help on the search page" : "Words and meaning", other.hits)] };
}

const lastAgent = ({ timings }: JourneyOutcome) => timings.findLast(timing => timing.agent)?.agent;

/** The verdict in the strip. It names what the person was after, and says when a right answer was only a guess. */
export function filmVerdict(outcome: JourneyOutcome & { looksFor: string }): string {
  if (!outcome.correct) return `not found: ${outcome.looksFor}`;
  if (outcome.expectsNothing) return outcome.looksFor;
  return `${lastAgent(outcome)?.unsure ? "found, but only as one of its guesses" : "found"}: ${outcome.looksFor}`;
}

/** What brought the person there. */
export function helped({ foundBy, attempt, plain, timings, correct }: JourneyOutcome): string {
  if (!correct || !foundBy) return "";
  const help = timings.findLast(timing => timing.help)?.help;
  const by: Record<FoundBy, () => string> = {
    search: () => (attempt ?? 1) > 1 ? "a second wording" : plain && (plain.text === null || plain.text > 5) ? "semantic match, no useful word match" : "direct search",
    help: () => help?.model ? "searches written by the model" : help?.searches.length ? "did you mean, with corrected spelling" : "\"Maybe you mean\", closest by meaning",
    agent: () => (attempt ?? 1) > 1 ? "handing the search to the agent" : `the agent${lastAgent({ timings } as JourneyOutcome)?.model ? "" : ", scripted"}`,
  };
  return `Helped: ${by[foundBy]()}`;
}

const stored = (name: string): JourneyRun | null => {
  const file = path.join(import.meta.dirname, "results", `realistic-${name}.json`);
  return existsSync(file) ? JSON.parse(readFileSync(file, "utf8")) as JourneyRun : null;
};

/** First and final scores of the stored runs per category. Those that the earlier checks counted are withdrawn. */
export function scoreboard(): string[][] {
  const runs = ["demo-first", "demo-final", "live-paid-first", "live-paid-final"].map(stored);
  const share = (run: JourneyRun | null, belongs: (item: JourneyOutcome) => boolean) => {
    const items = run?.outcomes.filter(belongs) ?? [];
    if (items.some(item => item.checks !== checksVersion)) return remeasure;
    return items.length ? `${items.filter(item => item.correct).length} of ${items.length}` : "";
  };
  const all = runs[1]!.outcomes;
  const row = (name: string, belongs: (item: JourneyOutcome) => boolean) => [name, ...runs.map(run => share(run, belongs))];
  return [["Correct journeys", "Scripted, first", "Scripted, final", "Chat model, first", "Chat model, final"], ...[...new Set(all.map(item => item.chapter))].map(chapter => row(chapter, item => item.chapter === chapter)), row("All", () => true)];
}

const embeddingMs = ({ reef }: Timing) => reef.reduce((sum, call) => sum + (call.embeddingMs ?? 0), 0);

/** Waiting times of the stored final runs. */
export function waits(): string[][] {
  const both = (values: number[]) => `${ms(percentile(values, 0.5))} / ${ms(percentile(values, 0.95))}`;
  const row = (name: string, run: string, belongs: (timing: Timing) => boolean) => {
    const items = (stored(run)?.outcomes ?? []).flatMap(item => item.timings).filter(belongs);
    const model = items.map(item => item.agent?.modelMs ?? item.help?.modelMs ?? 0);
    return items.length ? [[name, String(items.length), both(items.map(item => item.firstMs)), both(items.map(item => item.doneMs)), both(items.map(item => Math.max(0, item.reefMs - embeddingMs(item)))), both(items.map(embeddingMs)), model.some(Boolean) ? both(model) : "none"]] : [];
  };
  return [["Wait, p50 / p95", "Samples", "First part", "Complete", "Reef", "Embedding", "Model"],
    ...row("Direct search", "demo-final", timing => !timing.agent && !timing.help), ...row("Help on the page", "demo-final", timing => Boolean(timing.help)),
    ...row("Help with a chat model", "live-paid-final", timing => Boolean(timing.help?.model)),
    ...row("Scripted agent", "demo-final", timing => Boolean(timing.agent)), ...row("Agent with a chat model", "live-paid-final", timing => Boolean(timing.agent?.model))];
}

/** What the stored runs of all journeys with a chat model needed. */
export function liveCost(): string {
  const runs = ["live-paid-first", "live-paid-final"].map(stored).filter(run => run !== null);
  const calls = ({ outcomes }: JourneyRun) => outcomes.flatMap(item => item.timings).reduce((sum, { agent, help }) => sum + (agent?.modelCalls ?? 0) + (help?.model ? 1 : 0), 0);
  return `With the chat model, 54 journeys took ${runs.map(calls).join(" and ")} model calls and cost ${runs.map(run => `${(run.usd ?? 0).toFixed(3)}`).join(" and ")} USD, embeddings included.`;
}

/** The numbers come from ../eval/RESULTS-neural.md, hybrid search. */
export const vectors: string[][] = [
  ["The right thing or its conversation among the first five", "Word search only", "Word-count vectors", "Neural vectors"],
  ["60 descriptions that share no word with their target", "4 of 60", "4 of 60", "51 of 60"],
  ["103 questions over messages, two typing errors each", "44 of 103", "44 of 103", "78 of 103"],
  ["103 questions over messages, in the words of the answer", "67 of 103", "70 of 103", "88 of 103"],
  ["The same questions over the company memory", "97 of 103", "97 of 103", "101 of 103"],
  ["Hybrid search over three years, p50", "", "211 ms", "810 ms"],
];

/** Found with neural vectors. The numbers come from ../REEF-FINDINGS.md. */
export const newlyExposed: string[][] = [
  ["What Reef lacks for unsure searches", "Measured at 20,000 messages", "Finding"],
  ["Embeds the same query again for every year it searches", "1.44 s, with a memory in between 0.82 s", "27"],
  ["One failed provider request discards a whole write", "Index 111 s, not 72 s, when 1 request in 8 fails", "27"],
  ["Several vector searches at once slow each other down", "12 take 3.3 s in turn, 4.9 s together", "1"],
  ["No search over several namespaces: one help with a chat model", "19 requests, 1.5 s in Reef and 1.1 s for embeddings", "19"],
  ["Distance does not tell related from small talk", "6 of 6 \"close\" hits unrelated for one question", "29"],
  ["No limit on the distance", "100 rows for something nobody wrote about", "29"],
  ["A spelling check reads every row", "0.2 s for one word, 0.7 s for four", "8"],
  ["The permission filter slows vector search down", "66 ms without it, 126 ms with it", "6"],
  ["Vectors are stored twice, once as text", "416 MB, with word counts 268 MB", "25"],
];
