import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { plainText, Screen, shortened } from "./screen";
import { chapters, closing, lacking, revealing, type Session, setupScenes } from "./setup";
import { terminalScenes } from "./setup-session";
import type { Take } from "./shell";

const take = (output: string, exit: number | null = 0): Take => ({ terminal: "Terminal 2", text: "npm test", folder: "shoal", exit, ms: 5, output: [[1, output]] });
const lines = (screen: Screen) => screen.shown().map(line => line.map(({ text }) => text).join(""));

test("the screen follows line breaks, overwritten lines, wrapping and cursor movements", () => {
  const screen = new Screen(10, 3);
  screen.print("one\r\n50%\r100%\r\n");
  screen.print("abcdefghijkl\r\n");
  assert.deepEqual(lines(screen), ["abcdefghij", "kl", ""]);
  const spinner = new Screen(20, 5);
  spinner.print("⠙\x1b[1G\x1b[0Kdone\r\nfirst\r\nsecond\x1b[1A\x1b[2K\rnew");
  assert.deepEqual(lines(spinner), ["done", "new", "second"]);
});

test("colours become styles, also when a sequence arrives in two pieces", () => {
  const screen = new Screen(40, 5);
  screen.print("\x1b[3");
  screen.print("2mok\x1b[39m plain \x1b[1mbold\x1b[0m\x1b]133;A\x07!");
  assert.deepEqual(screen.shown()[0], [{ text: "ok", style: "text-success" }, { text: " plain ", style: "" }, { text: "bold", style: "font-semibold" }, { text: "!", style: "" }]);
});

test("waits are cut to the gap, and the whole to the most", () => {
  assert.deepEqual(shortened([0, 100, 9_000], 350, 5_000), [0, 100, 450]);
  assert.deepEqual(shortened([0, 300, 600], 350, 300), [0, 150, 300]);
});

test("a command that failed or printed something else fails its scene", () => {
  assert.deepEqual(lacking({ shows: ["pass \\d+"] }, [take("\x1b[32mpass 3\x1b[39m"), take("", null)]), []);
  assert.equal(lacking({ shows: [] }, [take("", 1)]).length, 1);
  assert.equal(lacking({ shows: ["pass \\d+"] }, [take("fail")]).length, 1);
});

test("absolute paths, addresses and keys are found before they reach a film", () => {
  const address = ["somebody", "example.org"].join("@"), key = `sk-${"a".repeat(12)}`;
  for (const secret of ["/home/somebody/work", "/tmp/place", address, key]) assert.equal(revealing({ scene: [take(`Wrote ${secret} now`)] }).length, 1, secret);
  assert.deepEqual(revealing({ scene: [take("Wrote data/shoal.db, 100% in 0.2 s, http://127.0.0.1:8787/healthz")] }), []);
});

test("every scene belongs to a chapter, and the terminal scenes keep their order", () => {
  const scenes = setupScenes({});
  assert.deepEqual([...new Set(scenes.map(({ chapter }) => chapter))], chapters.map(({ title }) => title.slice(3)));
  for (const { title } of chapters) assert.deepEqual(scenes.filter(({ isTerminal, chapter }) => isTerminal && chapter === title.slice(3)).map(({ id }) => id), terminalScenes.filter(({ chapter }) => title.startsWith(`${chapter}. `)).map(({ id }) => id));
  assert.equal(new Set(scenes.map(({ id }) => id)).size, scenes.length);
});

test("the numbers of the last cards come from the documents and the session", () => {
  const session: Session = { "generate-and-index": [take("  shoal-documents: done, 1324 documents in 2.3 s\n24729 documents in 19.9 s (1242/s)")], "reef-tests": [take("30 passed in 2 s")], compatibility: [take("489 cases, 0 not as recorded, 0 pending")], "shoal-tests": [take("ℹ pass 3\nℹ fail 0\nℹ skipped 0\nℹ pass 40\nℹ fail 0\nℹ skipped 1")] };
  const { checks, changes } = closing(session, readFileSync(path.resolve(import.meta.dirname, "../../../reef/docs/HANDOFF-GPU.md"), "utf8"));
  const result = new Map(checks.map(([name, value]) => [name, value]));
  assert.equal(result.get("All tests of Shoal, components included"), "43 pass, 0 fail, 1 skipped");
  assert.match(result.get("All tests of Reef")!, /^[\d,]+ passed, \d+ skipped, 0 failed$/);
  assert.ok(changes.rows.every(row => row.length === 3));
  assert.equal(plainText([[0, "a\r\n"]]), "a\n");
});
