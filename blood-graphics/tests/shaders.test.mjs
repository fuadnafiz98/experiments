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

test("no shader uses flat values, because browsers on Apple devices rebuild the triangles of every such draw", async () => {
  for (const folder of ["../src/scenes/", "../src/engine/"])
    for (const name of await readdir(new URL(folder, import.meta.url)))
      if (name.endsWith(".ts")) assert.doesNotMatch(await read(folder + name), /\bflat (in|out) /, name)
})
