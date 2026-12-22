import assert from "node:assert/strict";
import { test } from "node:test";
import { queryBackoff, withBackoff } from "./reef";

const failing = (status: number, failures: number) => {
  let calls = 0;
  return { run: async () => { calls += 1; if (calls <= failures) throw Object.assign(new Error("no"), { status }); return "done"; }, calls: () => calls };
};
const fast = { ...queryBackoff, baseMs: 1 };

test("a busy Reef is asked again", async () => {
  const work = failing(429, 2);
  assert.equal(await withBackoff(work.run, fast), "done");
  assert.equal(work.calls(), 3);
});

test("a query that timed out or is invalid is not repeated", async () => {
  for (const status of [503, 400]) {
    const work = failing(status, 1);
    await assert.rejects(withBackoff(work.run, fast));
    assert.equal(work.calls(), 1);
  }
});

test("retries end", async () => {
  const work = failing(429, 99);
  await assert.rejects(withBackoff(work.run, fast));
  assert.equal(work.calls(), fast.attempts);
});
