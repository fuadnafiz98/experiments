import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";

const web = path.resolve(import.meta.dirname, "..");
const asksReef = /\.(query|multiQuery|explainQuery|recall)\(/g;

test("only scoped.ts and the named maintenance code send queries to Reef", () => {
  const files = readdirSync(web, { recursive: true, encoding: "utf8" })
    .filter(file => /\.tsx?$/.test(file) && !/\.test\.tsx?$|(^|\/)(node_modules|\.next[^/]*|testing)\//.test(file));
  const found = Object.fromEntries(files.flatMap(file => {
    const calls = readFileSync(path.join(web, file), "utf8").match(asksReef)?.length;
    return calls ? [[file, calls]] : [];
  }).sort(([a], [b]) => String(a).localeCompare(String(b))));
  assert.deepEqual(found, {
    "lib/index-admin.ts": 2,
    "lib/parts.ts": 4,
    "lib/rebuild.ts": 2,
    "lib/reef.ts": 3,
    "lib/scoped.ts": 6,
  });
});
