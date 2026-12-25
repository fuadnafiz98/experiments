import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { test } from "node:test";

/** Runs a file of tests that needs Reef, with a Python that has nothing installed. */
function runWithoutReef(required: string | undefined) {
  const { SHOAL_REQUIRE_REEF: _required, NODE_TEST_CONTEXT: _context, ...inherited } = process.env;
  const file = path.resolve(import.meta.dirname, "../search-hidden-rows.test.ts");
  return spawnSync(process.execPath, ["--disable-warning=ExperimentalWarning", "--import", "tsx", "--test", "--test-reporter=tap", file], { encoding: "utf8", env: { ...inherited, REEF_PYTHON: path.resolve("no-such-python"), ...(required ? { SHOAL_REQUIRE_REEF: required } : {}) } });
}

test("without Reef its tests are skipped, and fail where Reef is required", () => {
  const skipped = runWithoutReef(undefined);
  assert.equal(skipped.status, 0);
  assert.match(skipped.stdout, /# SKIP needs \.\.\/reef/);
  const failed = runWithoutReef("1");
  assert.notEqual(failed.status, 0);
  assert.match(failed.stdout, /SHOAL_REQUIRE_REEF is set, but there is no Reef to test with/);
  assert.doesNotMatch(failed.stdout, /# SKIP/);
});
