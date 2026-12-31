import assert from "node:assert/strict"
import { readdir, readFile } from "node:fs/promises"
import { test } from "node:test"

const read = (path) => readFile(new URL(path, import.meta.url), "utf8")
const uniforms = (source) => [...source.matchAll(/uniform (?:\w+ )?\w+ ([^;]+);/g)].flatMap((match) => match[1].split(",").map((name) => name.trim().replace(/\[.*/, "")))

test("no scene that uses the shared light declares one of its uniforms again", async () => {
  const light = new Set(uniforms((await read("../src/engine/light.ts")).match(/export const LIGHT = `([^`]*)`/)[1]))
  assert.ok(light.has("uReach"))
  const files = (await readdir(new URL("../src/scenes/", import.meta.url))).filter((name) => name.endsWith(".ts"))
  for (const name of files) {
    const source = await read(`../src/scenes/${name}`)
    for (const [part] of source.matchAll(/`\$\{HEAD\}[^`]*`/g)) {
      if (!part.includes("${LIGHT}")) continue
      assert.deepEqual(uniforms(part).filter((uniform) => light.has(uniform)), [], name)
    }
  }
})
