/**
 * Copies the app database into Reef: npm run index -- [--rebuild | --without-downtime]. Without a flag it continues an unfinished run.
 * --rebuild deletes the index first. --without-downtime builds a second one while people search the first. While the
 * web app runs, use the button on its Index page instead, because only one process can keep the writes to a namespace in order.
 */
import { writeFileSync } from "node:fs";
import path from "node:path";
import { parseArgs } from "node:util";
import { databasePath, openDatabase } from "../apps/web/lib/db";
import { dropIndex, indexTarget, indexTargets } from "../apps/web/lib/indexer";
import { embeddingModel } from "../apps/web/lib/namespaces";
import { drainQueue } from "../apps/web/lib/queue";
import { rebuildIndex } from "../apps/web/lib/rebuild";
import { reefUrl } from "../apps/web/lib/reef";
import { loadEnvironment } from "./environment";

loadEnvironment();
const { values } = parseArgs({ options: { rebuild: { type: "boolean", default: false }, "without-downtime": { type: "boolean", default: false } } });
const db = openDatabase();
if (values["without-downtime"]) {
  let last = "";
  const result = await rebuildIndex(db, ({ stage }) => { if (stage && stage !== last) console.log(`  ${last = stage}`); });
  // The namespaces that were replaced are deleted by the web app, or by the next run of this script.
  console.log(`${result.rows} rows in ${result.namespaces} namespaces, ${result.vectorsKept} kept their vectors, ${result.removed} were outdated and removed.`);
  db.close();
  process.exit();
}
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
const waiting = await drainQueue(db, 60_000);
if (waiting) console.log(`${waiting} writes still wait for Reef. The web app sends them.`);
const seconds = (performance.now() - started) / 1000;
console.log(`${documents} documents in ${seconds.toFixed(1)} s (${Math.round(documents / seconds)}/s)`);
// The evaluation reports the speed of a complete run.
if (values.rebuild) writeFileSync(path.join(path.dirname(databasePath()), "index-run.json"), JSON.stringify({ documents, seconds }));
db.close();
