import assert from "node:assert/strict"
import { test } from "node:test"
import { worlds } from "../worlds/index.ts"
import { acme } from "../worlds/acme.ts"
import { canReadPage, snippetDomains } from "./access.ts"
import { markdownFolder } from "./connectors.ts"
import { handle, request } from "./mcp.ts"
import { queryTokens, search, tokens } from "./search.ts"
import { applyImport, createPage, editSourceFiles, initialState, promote, setPageState, sync } from "./store.ts"
import { exportTurtle, parseTurtle, planImport } from "./turtle.ts"

const [admin, curator, analyst, newcomer] = acme.personas

test("tokenizer splits compounds and drops dashed words from queries", () => {
  assert.deepEqual(tokens("acme.sales.orders"), ["acme.sales.orders", "acme", "sales", "orders"])
  assert.deepEqual(queryTokens("30-day readmission"), ["30", "day", "readmission"])
  assert.deepEqual(tokens("is_test"), ["is_test", "is", "test"])
})

for (const world of worlds) {
  test(`${world.name}: loads, syncs, imports and answers`, () => {
    const state = initialState(world)
    assert.ok(state.snippets.length > 8, "sources sync on load")
    assert.ok(state.runs.every((r) => r.state === "SUCCEEDED" && r.problems.length === 0), JSON.stringify(state.runs.map((r) => r.problems)))
    for (const p of state.pages) {
      for (const ref of [p.appliesTo, p.origin, p.destination]) if (ref) assert.ok(state.pages.some((x) => x.id === ref), `${p.id} refers to ${ref}`)
      if (p.dataMapping) assert.ok(state.tables.some((t) => t.fullName === p.dataMapping), `${p.id} maps to ${p.dataMapping}`)
      if (p.column) assert.ok(state.tables.find((t) => t.fullName === p.dataMapping)!.columns.some((c) => c.name === p.column), `${p.id} column ${p.column}`)
      for (const l of p.links) if (l.type === "table") assert.ok(state.tables.some((t) => t.fullName === l.id), `${p.id} links ${l.id}`)
    }
    for (const s of state.snippets) for (const l of s.links) if (l.type === "table") assert.ok(state.tables.some((t) => t.fullName === l.id), `${s.id} links ${l.id}`)
    for (const q of world.searches) assert.ok(search(state, world.personas[0], q).hits.length > 0, `admin finds "${q}"`)
    const report = planImport(world.turtle, state)
    assert.ok(report.pages.length > 3)
    const imported = applyImport(state, world.personas[0], report, false)
    assert.equal(imported.error, undefined)
    const exported = exportTurtle(imported.state)
    assert.ok(parseTurtle(exported).triples.length > 20, "export parses back")
    const tables = Object.fromEntries(state.tables.map((t) => [t.fullName, t.rows]))
    for (const s of world.scenarios) {
      const naive = s.naive.compute(tables)
      const governed = s.governed.compute(tables)
      assert.notEqual(String(naive), String(governed), `${s.id}: the two answers differ`)
      let st = state
      for (const step of s.steps) {
        const out = handle(st, world.personas[0], request("tools/call", { name: step.tool, arguments: step.arguments }))
        assert.ok(!("error" in out.response), `${s.id} ${step.tool}: ${JSON.stringify(out.response)}`)
        assert.ok(!out.isError, `${s.id} ${step.tool} ${JSON.stringify(step.arguments)}: ${JSON.stringify(out.result)}`)
        st = out.state
      }
      if (s.draft) {
        const out = handle(st, world.personas[2], request("tools/call", { name: "ontology_create_page", arguments: s.draft }))
        assert.ok(!out.isError, JSON.stringify(out.result))
        assert.equal((out.result as { state: string }).state, "DRAFT")
      }
    }
  })
}

test("ranking: an exact table name beats title matches", () => {
  const state = initialState(acme)
  const r = search(state, admin, "acme_enterprise.sales.refunds")
  assert.ok(r.hits.every((h) => h.exactAssetName))
  assert.ok(r.hits[0].score >= 1000)
})

test("snippets that link an unreadable table are hidden from search", () => {
  const state = initialState(acme)
  const asAdmin = search(state, admin, "net revenue").hits.map((h) => h.kind)
  const asAnalyst = search(state, analyst, "net revenue")
  assert.ok(asAdmin.includes("snippet"))
  assert.ok(!asAnalyst.hits.some((h) => h.kind === "snippet" && h.title === "Net revenue"))
  assert.ok(asAnalyst.rejected.some((r) => r.title === "Net revenue"))
})

test("drafts are visible to owner and curators only; draft domains to admins only", () => {
  const state = initialState(acme)
  const draft = state.pages.find((p) => p.id === "gross-margin")!
  assert.ok(canReadPage(analyst, draft, state))
  assert.ok(!canReadPage(newcomer, draft, state))
  const hidden = state.pages.find((p) => p.domain === "pricing-lab")!
  assert.ok(canReadPage(admin, hidden, state))
  assert.ok(!canReadPage(curator, hidden, state))
})

test("only a curator publishes", () => {
  const state = initialState(acme)
  const made = createPage(state, newcomer, { title: "Loyalty tier", domain: "customers", body: "Gold after 10 orders." })
  assert.ok(made.page)
  assert.ok(setPageState(made.state, newcomer, made.page!.id, "PUBLISHED").error)
  assert.ok(setPageState(made.state, analyst, made.page!.id, "PUBLISHED").error)
  const ok = setPageState(made.state, curator, made.page!.id, "PUBLISHED")
  assert.equal(ok.error, undefined)
})

test("sync fail-safe refuses a mass removal until forced", () => {
  const state = initialState(acme)
  const src = state.sources[0]
  const trimmed = editSourceFiles(state, admin, src.id, src.files.slice(0, 1)).state
  const refused = sync(trimmed, admin, src.id, false)
  assert.equal(refused.run!.state, "FAILED_SAFE")
  assert.equal(refused.state.snippets.length, state.snippets.length)
  const forced = sync(refused.state, admin, src.id, true)
  assert.equal(forced.run!.state, "SUCCEEDED")
  assert.ok(forced.state.snippets.length < state.snippets.length)
  assert.ok(sync(state, analyst, src.id, false).error)
})

test("promotion makes a draft page with the snippet's links", () => {
  const state = initialState(acme)
  const snippet = state.snippets.find((s) => s.title === "Amounts in cents")!
  assert.deepEqual(snippetDomains(snippet, state), ["customers", "finance"])
  const r = promote(state, admin, snippet.id, "finance")
  assert.equal(r.page!.state, "DRAFT")
  assert.deepEqual(r.page!.links, snippet.links)
  assert.ok(promote(state, curator, snippet.id, "finance").error)
})

test("markdown sections become snippets", () => {
  const out = markdownFolder({ id: "s", name: "s", connector: "markdown_folder", baseUrl: "", files: [{ path: "a.md", text: "+++\ntitle = \"A\"\n+++\n\nIntro.\n\n## One\n\nFirst.\n\n```\n## not a heading\n```\n\n## Two\n\nSecond." }] })
  assert.deepEqual(out.items.map((i) => i.externalId), ["a", "a#One", "a#Two"])
})

test("MCP validation matches the server's wording", () => {
  const state = initialState(acme)
  const bad = (args: unknown) => (handle(state, admin, request("tools/call", { name: "ontology_search", arguments: args })).response as { error: { message: string } }).error.message
  assert.equal(bad({}), "Invalid params: search_query is required and must be a string of at most 1000 characters")
  assert.equal(bad({ search_query: "x", max_results: 11 }), "Invalid params: max_results must be an integer from 1 to 10")
  assert.equal(bad({ search_query: "x", foo: 1 }), "Invalid params: foo is not an allowed field")
})

test("the Turtle import maps cardinality and reports the restriction", () => {
  const state = initialState(acme)
  const r = planImport(acme.turtle, state)
  const by = (t: string) => r.pages.find((p) => p.title === t)!
  assert.equal(by("placed by").cardinality, "MANY_TO_ONE")
  assert.equal(by("supplies").cardinality, "ONE_TO_MANY")
  assert.equal(by("featured on").cardinality, "MANY_TO_ONE")
  assert.match(by("bought by").axioms ?? "", /equivalentProperty/)
  assert.ok(r.problems.some((p) => /Restriction/.test(p.detail)))
  assert.equal(by("Customer").action, "update")
})
