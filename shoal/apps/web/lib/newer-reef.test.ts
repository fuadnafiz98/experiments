/** What Shoal asks a newer Reef for next to a neural model, and what it reads out of its metrics. */
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import type { SearchRequest } from "./contract";
import { viewerFor } from "./scoped";
import { search } from "./search";
import { searchHelp } from "./search-help";
import { recallFrom } from "./status";
import { testDatabase } from "./testing/company";
import { startFakeReef } from "./testing/fake-reef";

const { db, company } = testDatabase();
let fake: Awaited<ReturnType<typeof startFakeReef>>;
before(async () => {
  fake = await startFakeReef({ rows: () => [], fromIndex: true, namespaces: ["shoal-decisions"] });
  process.env.REEF_EMBED_MODEL = "openai/text-embedding-3-small";
});
after(() => { delete process.env.REEF_EMBED_MODEL; fake.stop(); });

const request: SearchRequest = { query: "something about passwords", scope: "messages", mode: "hybrid", sort: "relevance" };
const limits = () => fake.queries.filter(({ query }) => query.rank_by?.[1] === "ANN").map(({ namespace, query }) => [namespace, query.max_distance]);

test("related results are limited by Reef, and other searches by meaning are not", async () => {
  const viewer = viewerFor(db, company.people[0]!.id);
  await searchHelp(db, viewer, request, { rewriter: null, rewrite: false });
  assert.deepEqual(limits(), [["shoal-decisions", 0.6], ["shoal-documents", 0.5]]);
  fake.queries.length = 0;
  await search(db, viewer, { ...request, scope: "memory" }, { facets: false, correct: false });
  assert.deepEqual(limits(), [["shoal-decisions", undefined]]);
});

test("recall is shown only when Reef measured some, over all columns", () => {
  assert.equal(recallFrom(""), null);
  assert.equal(recallFrom("# TYPE reef_ann_recall_samples_total counter\nreef_ann_recall_samples_total 0\nreef_ann_recall_low_total 0\n"), null);
  const metrics = [
    'reef_ann_recall_bucket{le="0.9"} 1', "reef_ann_recall_count 4", "reef_ann_recall_sum 3.8", "reef_ann_recall_low_total 1", 'reef_ann_exact_by_recall{namespace="a"} 1', 'reef_ann_exact_by_recall{namespace="b"} 0',
  ].join("\n");
  assert.deepEqual(recallFrom(metrics), { samples: 4, mean: 0.95, low: 1, scanned: 1 });
});
