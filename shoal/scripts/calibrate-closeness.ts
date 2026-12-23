/**
 * Where does "close" end? Compares the vector distances of texts that describe something in the company's history with those of
 * texts about things nobody ever wrote about. Needs the neural index: npm run eval:closeness
 */
import { readFileSync } from "node:fs";
import path from "node:path";
import { loadEnvironment } from "./environment";
import type { SearchScope } from "../apps/web/lib/contract";
import { database } from "../apps/web/lib/db";
import { viewerFor } from "../apps/web/lib/scoped";
import { search } from "../apps/web/lib/search";

const unrelated = [
  "swimming lessons for toddlers", "visa for a trip to japan", "who won the football on saturday", "guitar strings", "can i pay with bitcoin", "gym membership discount",
  "how do i renew my passport", "the elevator music is too loud", "dentist recommendation", "stock options vesting", "wedding speech ideas", "quantum computing course",
  "how to train a neural network to paint", "lost my cat yesterday", "horoscope for leo", "is the canteen serving sushi", "company yacht", "tax on inherited houses",
  "new logo for the baseball team", "opera tickets", "sick note for the school", "electric car charging tariff", "movie night popcorn", "translate the contract into greek",
];

loadEnvironment();
const db = database();
const viewer = viewerFor(db, "p1");
const paraphrases = JSON.parse(readFileSync(path.join(import.meta.dirname, "../eval/paraphrases.json"), "utf8")) as { scope: SearchScope; id: string; query: string }[];
const described = paraphrases.map(item => item.query);
const asked = (db.prepare("SELECT question FROM ground_truth WHERE sources <> '[]' AND forbidden = '[]'").all() as { question: string }[]).map(item => item.question);
const nearest = async (query: string, scope: SearchScope) => (await search(db, viewer, { query, scope, mode: "semantic", sort: "relevance", limit: 1 }, { facets: false, correct: false })).hits[0]?.distance ?? 2;
const at = (values: number[], share: number) => values.toSorted((a, b) => a - b)[Math.min(values.length - 1, Math.floor(values.length * share))]!.toFixed(3);

const scopes: SearchScope[] = ["memory", "documents", "messages"];
const groups = { described, asked, unrelated };
const best = new Map<string, number[]>();
console.log("Distance of the nearest row: lowest, 10 %, median, 90 %, highest");
for (const scope of scopes) for (const [name, queries] of Object.entries(groups)) {
  const values: number[] = [];
  for (const query of queries) values.push(await nearest(query, scope));
  best.set(name, values.map((value, index) => Math.min(value, best.get(name)?.[index] ?? 2)));
  console.log(scope.padEnd(10), name.padEnd(10), String(values.length).padStart(4), at(values, 0), at(values, 0.1), at(values, 0.5), at(values, 0.9), at(values, 1));
}
console.log("\nNearest row of all three. Share of texts called close at a limit:");
for (const limit of [0.5, 0.52, 0.54, 0.56, 0.58, 0.6, 0.62, 0.64, 0.66, 0.68, 0.7]) {
  console.log(limit.toFixed(2), Object.keys(groups).map(name => `${name} ${(best.get(name)!.filter(value => value <= limit).length / best.get(name)!.length * 100).toFixed(0)}%`).join(", "));
}

// A passage about nothing in particular is near every casual text. A limit has to keep it out and let the described thing in.
const documentIds = new Set((db.prepare("SELECT id FROM documents").all() as { id: string }[]).map(item => item.id));
const documentQuestions = (db.prepare("SELECT question AS query, sources FROM ground_truth WHERE forbidden = '[]' AND sources <> '[]'").all() as { query: string; sources: string }[])
  .map(item => ({ query: item.query, id: (JSON.parse(item.sources) as string[]).find(id => documentIds.has(id)) }));
const cases: { query: string; id?: string }[] = [...paraphrases.map(item => ({ query: item.query, id: item.scope === "documents" ? item.id.split("-")[0] : undefined })), ...documentQuestions];
const [target, other]: number[][] = [[], []];
for (const { query, id } of cases) {
  const { hits } = await search(db, viewer, { query, scope: "documents", mode: "semantic", sort: "relevance", limit: 20 }, { facets: false, correct: false });
  const wanted = hits.find(hit => hit.id === id)?.distance;
  if (wanted != null) target!.push(wanted);
  const wrong = hits.find(hit => hit.id !== id)?.distance;
  if (wrong != null) other!.push(wrong);
}
console.log("\nDocuments: the one that is meant, and the nearest other one (lowest, 10 %, median, 90 %, highest)");
for (const [name, values] of Object.entries({ meant: target!, other: other! })) console.log(name.padEnd(6), String(values.length).padStart(4), ...[0, 0.1, 0.5, 0.9, 1].map(share => at(values, share)));
