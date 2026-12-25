/** The texts and dates that the search page derives from an answer. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { everyMonth, monthRange, reasonsOf } from "../components/search/describe-search";
import type { Why } from "./contract";

const why: Why = { words: [], wordPlace: null, meaningPlace: null, within: null, fusedBy: null, points: [], reranked: null };

test("the reasons for a place are whole sentences", () => {
  assert.deepEqual(reasonsOf({ ...why, words: ["pressure", "sensor"], wordPlace: 2, meaningPlace: 4, within: "2024", fusedBy: "reef" }), ["Contains pressure, sensor.", "Place 2 by words and 4 by similarity among the messages of 2024 that contain any of the words. Reef combined the two."]);
  // Only a neural model compares meaning, and with one Shoal combines the lists.
  assert.deepEqual(reasonsOf({ ...why, wordPlace: 2, meaningPlace: 4, fusedBy: "app" }), ["Place 2 by words and 4 by meaning. Shoal combined the two."]);
  assert.deepEqual(reasonsOf({ ...why, wordPlace: 2, meaningPlace: 4, fusedBy: "reef" }), ["Place 2 by words and 4 by similarity among the texts that contain any of the words. Reef combined the two."]);
  assert.deepEqual(reasonsOf({ ...why, wordPlace: 1, points: [{ label: "Match", points: 10 }, { label: "Decision", points: 6 }], reranked: { from: 3, score: 0.5 } }),
    ["Place 1 by words.", "Match 10 + Decision 6 = 16 points.", "Place 3 before reranking, which found 50% of the words in it."]);
  assert.deepEqual(reasonsOf(why), []);
});

test("the activity strip has every month, also the quiet ones", () => {
  const value = (month: string, count: number) => ({ value: month, label: month, count });
  assert.deepEqual(everyMonth([value("2025-02", 1), value("2024-11", 3)]), [{ month: "2024-11", count: 3 }, { month: "2024-12", count: 0 }, { month: "2025-01", count: 0 }, { month: "2025-02", count: 1 }]);
  assert.deepEqual(everyMonth([]), []);
  assert.deepEqual([monthRange("2024-02"), monthRange("2025-12")], [{ from: "2024-02-01", to: "2024-02-29" }, { from: "2025-12-01", to: "2025-12-31" }]);
});
