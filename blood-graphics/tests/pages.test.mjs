import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { test } from "node:test"
import { HOME, PAGES, pathOf } from "../src/scenes/pages.ts"

const catalog = await readFile(new URL("../src/scenes/catalog.ts", import.meta.url), "utf8")
const ids = [...catalog.matchAll(/^    id: "(\w+)"/gm)].map((match) => match[1])

test("every scene has its own page, title and description", () => {
  assert.deepEqual(Object.keys(PAGES).sort(), [...ids].sort())
  assert.equal(ids[0], HOME)
  for (const key of ["title", "description", "picture"]) assert.equal(new Set(ids.map((id) => PAGES[id][key])).size, ids.length)
  assert.equal(new Set(ids.map(pathOf)).size, ids.length)
})

test("titles and descriptions fit in search results", () => {
  for (const id of ids) {
    assert.ok(PAGES[id].title.length <= 60, `${id}: ${PAGES[id].title.length}`)
    assert.ok(PAGES[id].description.length >= 90 && PAGES[id].description.length <= 160, `${id}: ${PAGES[id].description.length}`)
  }
})

test("every page has a share picture and a gallery picture", async () => {
  for (const id of ids) {
    const share = await readFile(new URL(`../public/share/${id}.jpg`, import.meta.url))
    assert.ok(share.length > 8_000 && share.length < 150_000, `${id}: ${share.length}`)
    assert.ok((await readFile(new URL(`../src/previews/${id}.webp`, import.meta.url))).length < 20_000, id)
  }
})
