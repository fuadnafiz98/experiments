import assert from "node:assert/strict";
import { test } from "node:test";
import { channelsIn, mergeResults } from "./parts";

test("the channels of a filter are found inside a conjunction only", () => {
  assert.deepEqual(channelsIn(["And", [["kind", "Eq", "x"], ["channel_id", "In", ["c1", "c2"]]]]), ["c1", "c2"]);
  assert.equal(channelsIn(["Or", [["channel_id", "In", ["c1"]], ["kind", "Eq", "x"]]]), null);
  assert.equal(channelsIn(undefined), null);
});

test("rows of two parts are merged in the order of the query", () => {
  const merge = (query: object, ...rows: object[][]) => mergeResults(query as never, rows.map(part => ({ rows: part })) as never).rows!.map(({ id }) => id);
  assert.deepEqual(merge({ rank_by: ["text", "BM25", "x"], limit: 2 }, [{ id: "a", $dist: 1 }, { id: "b", $dist: 0.2 }], [{ id: "c", $dist: 3 }]), ["c", "a"]);
  assert.deepEqual(merge({ rank_by: ["text", "ANN", [1]], limit: 2 }, [{ id: "a", $dist: 1 }], [{ id: "c", $dist: 0.3 }]), ["c", "a"]);
  assert.deepEqual(merge({ rank_by: [["ts", "desc"], ["id", "asc"]], limit: 2, offset: 1 }, [{ id: "a", ts: "3" }, { id: "b", ts: "1" }], [{ id: "c", ts: "3" }]), ["c", "b"]);
});

test("counts of two parts are added, and groups are kept side by side", () => {
  assert.deepEqual(mergeResults({ aggregate_by: { n: ["Count"] } } as never, [{ aggregations: { n: 2 } }, { aggregations: { n: 3 } }] as never), { aggregations: { n: 5 } });
  assert.equal(mergeResults({ group_by: ["channel_id"] } as never, [{ aggregation_groups: [{ channel_id: "a" }] }, { aggregation_groups: [{ channel_id: "b" }] }] as never).aggregation_groups!.length, 2);
});
