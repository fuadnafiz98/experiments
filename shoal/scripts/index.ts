/** Copies the app database into Reef: npm run index -- [--rebuild]. Without --rebuild it continues an unfinished run. */
import { writeFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";
import { databasePath, openDatabase } from "../apps/web/lib/db";
import { dropIndex, indexTarget, indexTargets } from "../apps/web/lib/indexer";
import { embeddingModel } from "../apps/web/lib/namespaces";
import { reefUrl } from "../apps/web/lib/reef";
import { loadEnvironment } from "./environment";

loadEnvironment();
const { values } = parseArgs({ options: { rebuild: { type: "boolean", default: false } } });
const db = openDatabase();
if (values.rebuild) await dropIndex(db);

console.log(`Indexing into ${reefUrl()} with embeddings from ${embeddingModel()}`);
const started = performance.now();
let documents = 0;
for (const target of indexTargets(db)) {
  const begun = performance.now();
  let lastReport = begun;
  const written = await indexTarget(db, target, (done, count) => {
    if (performance.now() - lastReport < 10_000) return;
    lastReport = performance.now();
    console.log(`  ${target.namespace}: ${done}/${target.total} (${Math.round(count / ((performance.now() - begun) / 1000))} documents/s)`);
  });
  documents += written;
  const seconds = (performance.now() - begun) / 1000;
  console.log(written ? `  ${target.namespace}: done, ${written} documents in ${seconds.toFixed(1)} s` : `  ${target.namespace}: up to date`);
}
const seconds = (performance.now() - started) / 1000;
console.log(`${documents} documents in ${seconds.toFixed(1)} s (${Math.round(documents / seconds)}/s)`);
// The evaluation reports the speed of a complete run.
if (values.rebuild) writeFileSync(path.join(path.dirname(databasePath()), "index-run.json"), JSON.stringify({ documents, seconds }));
db.close();
