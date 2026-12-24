/**
 * Where does "close" end? Compares how far texts are from the thing they describe with how far texts about nothing are from their nearest
 * row. It uses only the calibration half of evaluate-split.ts, and questions about other things than the evaluation half describes. It
 * writes the best limits to eval/closeness.json. They have to be copied to `closeDistance` in apps/web/lib/search.ts by hand.
 * Needs the neural index: npm run eval:closeness
 */
import { writeFileSync } from "node:fs";
import path from "node:path";
import { loadEnvironment } from "./environment";
import type { SearchScope } from "../apps/web/lib/contract";
import { database } from "../apps/web/lib/db";
import { embeddingModel } from "../apps/web/lib/namespaces";
import { viewerFor } from "../apps/web/lib/scoped";
import { measuresMeaning, search } from "../apps/web/lib/search";
import { message } from "../apps/web/lib/store";
import { bestLimit, descriptions, type Description, type Limits, recordOf, saveCalibration, splitDescriptions, splitSeed, unrelatedTexts } from "./evaluate-split";
import { groundTruth } from "./grading";

loadEnvironment();
if (!measuresMeaning()) throw new Error("The local model only counts words. Set an embedding model first.");
const db = database();
const viewer = viewerFor(db, "p1");
const split = splitDescriptions(descriptions(), unrelatedTexts, splitSeed);
writeFileSync(path.resolve(import.meta.dirname, "../eval/paraphrase-split.json"), `${JSON.stringify(recordOf(split), null, 1)}\n`);

/** The message or document that a description or a question is about. */
const sourceOf = ({ scope, id }: Pick<Description, "scope" | "id">) => scope === "documents" ? id.split("-")[0]! : id.replace(/^r-/, "");
const topicOf = (id: string) => (db.prepare("SELECT topic FROM memory WHERE source_message_id = ?").get(id) as { topic: string } | undefined)?.topic ?? id;
const heldBack = new Set(split.evaluation.descriptions.flatMap(item => [sourceOf(item), item.topic, message(db, sourceOf(item))?.threadId ?? ""]));
const questions = groundTruth(db).filter(({ category, sources }) => category !== "private fact" && sources.length && !sources.some(id => heldBack.has(id) || heldBack.has(topicOf(id)) || heldBack.has(message(db, id)?.threadId ?? "-")));

const closest = async (query: string, scope: SearchScope) => (await search(db, viewer, { query, scope, mode: "semantic", sort: "relevance", limit: 20 }, { facets: false, correct: false })).hits;
const at = (values: number[], share: number) => values.toSorted((a, b) => a - b)[Math.min(values.length - 1, Math.floor(values.length * share))]!.toFixed(3);

const limits = {} as Limits;
console.log(`Split with seed ${splitSeed}: ${split.calibration.descriptions.length} descriptions, ${questions.length} questions and ${split.calibration.unrelated.length} texts about nothing calibrate.`);
console.log("Distances: lowest, 10 %, median, 90 %, highest");
for (const scope of ["messages", "memory", "documents"] as const) {
  const about = [...split.calibration.descriptions.filter(item => item.scope === scope).map(item => ({ query: item.query, ids: [item.id.split("-")[0] === "r" || scope !== "documents" ? item.id : sourceOf(item)] })),
    ...questions.filter(({ category }) => (category === "document") === (scope === "documents")).map(({ question, sources }) => ({ query: question, ids: scope === "memory" ? sources.map(id => `r-${id}`) : sources }))];
  const wanted: number[] = [];
  for (const { query, ids } of about) {
    const distance = (await closest(query, scope)).find(hit => ids.includes(hit.id))?.distance;
    // Outside the first 20 counts as far, so that a limit cannot look good by losing its hard cases.
    wanted.push(distance ?? 2);
  }
  const unwanted: number[] = [];
  for (const query of split.calibration.unrelated) unwanted.push((await closest(query, scope))[0]?.distance ?? 2);
  limits[scope] = bestLimit(wanted, unwanted);
  for (const [name, values] of Object.entries({ "the thing meant": wanted, "texts about nothing": unwanted })) console.log(scope.padEnd(10), name.padEnd(20), String(values.length).padStart(4), ...[0, 0.1, 0.5, 0.9, 1].map(share => at(values, share)));
  console.log(scope.padEnd(10), "best limit", limits[scope].toFixed(2));
}
saveCalibration({ seed: splitSeed, embedding: embeddingModel(), limits });
console.log("Written to eval/closeness.json. Copy the limits to closeDistance in apps/web/lib/search.ts, then run npm run eval:help.");
db.close();
