// Every write the playground can make, with the permission check the server applies to it.
import { canCreateDomain, canListSnippets, canReadPage, isCurator } from "./access.ts"
import { runConnector, type SnippetItem } from "./connectors.ts"
import type { ImportReport } from "./turtle.ts"
import type { Domain, Link, Page, Persona, Snippet, SourceFile, State, SyncRun, World } from "./types.ts"

export function initialState(world: World): State {
  const state: State = {
    world,
    schemas: structuredClone(world.schemas),
    tables: structuredClone(world.tables),
    domains: structuredClone(world.domains),
    pages: structuredClone(world.pages),
    sources: structuredClone(world.sources),
    snippets: [],
    runs: [],
    feedback: [],
    audit: [],
    clock: 1_000,
    settings: { failSafeShare: 0.75, candidateCap: 2000, authorization: true },
  }
  // Load every source once, as the demo's `sync` step does.
  const admin = world.personas.find((p) => p.admin)!
  let next = state
  for (const source of state.sources) next = sync(next, admin, source.id, false).state
  return { ...next, audit: [] }
}

export interface Result {
  state: State
  error?: string
  message?: string
}

const tick = (state: State) => state.clock + 1

function log(state: State, persona: Persona, action: string, detail: string, allowed: boolean): State {
  return { ...state, clock: tick(state), audit: [{ at: tick(state), actor: persona.name, action, detail, allowed }, ...state.audit].slice(0, 200) }
}

function deny(state: State, persona: Persona, action: string, reason: string): Result {
  return { state: log(state, persona, action, reason, false), error: reason }
}

export function slug(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 60) || "page"
}

function uniqueId(state: State, base: string): string {
  let id = slug(base)
  let n = 2
  while (state.pages.some((p) => p.id === id)) id = `${slug(base)}-${n++}`
  return id
}

// ---- Domains -------------------------------------------------------------

export function createDomain(state: State, persona: Persona, input: Omit<Domain, "id"> & { id?: string }): Result {
  if (!canCreateDomain(persona, state)) return deny(state, persona, "create domain", "Creating a domain needs CREATE DOMAIN on the metastore, or the admin role.")
  const id = input.id?.trim() || `d${state.clock.toString(36)}`
  if (!/^[a-z][a-z0-9_-]*$/.test(id)) return deny(state, persona, "create domain", "A domain ID is a lowercase name, such as finance.")
  if (state.domains.some((d) => d.id === id)) return deny(state, persona, "create domain", `Domain ${id} already exists.`)
  if (!input.name.trim()) return deny(state, persona, "create domain", "A domain needs a name.")
  if (!input.tagKey.trim()) return deny(state, persona, "create domain", "A domain needs a tag key.")
  const domain: Domain = { ...input, id }
  const next = { ...state, domains: [...state.domains, domain] }
  return { state: log(next, persona, "create domain", id, true), message: `Created domain ${input.name}.` }
}

export function updateDomain(state: State, persona: Persona, id: string, patch: Partial<Domain>): Result {
  if (state.settings.authorization && !persona.admin && !persona.curates.includes(id)) return deny(state, persona, "update domain", "Changing a domain needs MANAGE on it.")
  const next = { ...state, domains: state.domains.map((d) => (d.id === id ? { ...d, ...patch, id } : d)) }
  return { state: log(next, persona, "update domain", id, true) }
}

export function deleteDomain(state: State, persona: Persona, id: string): Result {
  if (state.settings.authorization && !persona.admin) return deny(state, persona, "delete domain", "Deleting a domain needs MANAGE on it.")
  if (state.pages.some((p) => p.domain === id)) return deny(state, persona, "delete domain", "Move or delete the domain's pages first. Every page belongs to exactly one domain.")
  return { state: log({ ...state, domains: state.domains.filter((d) => d.id !== id) }, persona, "delete domain", id, true) }
}

/** Adds or removes a tag key on a table or schema, which changes domain membership. */
export function setTag(state: State, persona: Persona, target: string, key: string, on: boolean): Result {
  if (state.settings.authorization && !persona.admin) return deny(state, persona, "set tag", "Tagging an asset needs MANAGE on it. In the playground, only the metastore admin tags assets.")
  const edit = <T extends { fullName: string; tags: Record<string, string> }>(list: T[]) =>
    list.map((x) => {
      if (x.fullName !== target) return x
      const tags = { ...x.tags }
      if (on) tags[key] = tags[key] ?? ""
      else delete tags[key]
      return { ...x, tags }
    })
  const next = { ...state, tables: edit(state.tables), schemas: edit(state.schemas) }
  return { state: log(next, persona, on ? "add tag" : "remove tag", `${key} on ${target}`, true) }
}

// ---- Pages ---------------------------------------------------------------

export type PageInput = Partial<Omit<Page, "id" | "createdAt" | "owners" | "state">> & { title: string; domain: string }

function validatePage(state: State, input: PageInput): string | undefined {
  if (!input.title.trim() || input.title.length > 200) return "Title: 1 to 200 characters."
  if ((input.description ?? "").length > 4096) return "Description: at most 4096 characters."
  if (!state.domains.some((d) => d.id === input.domain)) return `Domain ${input.domain} does not exist.`
  if (input.pageType === "PROPERTY" && input.column && input.dataMapping) {
    const table = state.tables.find((t) => t.fullName === input.dataMapping)
    if (!table?.columns.some((c) => c.name === input.column)) return `Column ${input.column} is not in ${input.dataMapping}.`
  }
  if (input.pageType === "RELATIONSHIP" && (!input.origin || !input.destination)) return "A relationship needs an origin class and a destination class."
  return undefined
}

export function createPage(state: State, persona: Persona, input: PageInput, madeBy: Page["madeBy"] = "curated"): Result & { page?: Page } {
  const error = validatePage(state, input)
  if (error) return deny(state, persona, "create page", error)
  const domain = state.domains.find((d) => d.id === input.domain)!
  if (state.settings.authorization && domain.draft && !persona.admin) return deny(state, persona, "create page", "The domain is a draft, visible only to metastore admins.")
  const page: Page = {
    pageType: "DEFAULT",
    description: "",
    body: "",
    synonyms: [],
    links: [],
    madeBy,
    ...input,
    id: uniqueId(state, input.title),
    owners: [persona.id],
    state: "DRAFT",
    createdAt: tick(state),
  }
  const next = { ...state, pages: [...state.pages, page] }
  return { state: log(next, persona, "create page", `${page.title} (draft)`, true), page, message: `Saved "${page.title}" as a draft for a curator to review.` }
}

function canEdit(state: State, persona: Persona, page: Page): boolean {
  if (!state.settings.authorization || persona.admin) return true
  if (isCurator(persona, page.domain, state)) return true
  return page.state === "DRAFT" && page.owners.includes(persona.id)
}

export function updatePage(state: State, persona: Persona, id: string, patch: Partial<Page>): Result {
  const page = state.pages.find((p) => p.id === id)
  if (!page) return deny(state, persona, "update page", "No such page.")
  if (!canEdit(state, persona, page)) return deny(state, persona, "update page", page.state === "PUBLISHED" ? "Only the domain's curators edit a published page." : "Only the owner or a curator edits a draft.")
  const merged = { ...page, ...patch, id, owners: page.owners, state: page.state }
  const error = validatePage(state, merged)
  if (error) return deny(state, persona, "update page", error)
  return { state: log({ ...state, pages: state.pages.map((p) => (p.id === id ? merged : p)) }, persona, "update page", page.title, true) }
}

export function setPageState(state: State, persona: Persona, id: string, next: Page["state"]): Result {
  const page = state.pages.find((p) => p.id === id)
  if (!page) return deny(state, persona, "publish page", "No such page.")
  if (!isCurator(persona, page.domain, state)) return deny(state, persona, next === "PUBLISHED" ? "publish page" : "unpublish page", `Publishing needs MODIFY or MANAGE on the ${page.domain} domain. ${persona.name} is not a curator there.`)
  const updated = { ...state, pages: state.pages.map((p) => (p.id === id ? { ...p, state: next } : p)) }
  return { state: log(updated, persona, next === "PUBLISHED" ? "publish page" : "return to draft", page.title, true), message: next === "PUBLISHED" ? `Published "${page.title}".` : `"${page.title}" is a draft again.` }
}

export function deletePage(state: State, persona: Persona, id: string): Result {
  const page = state.pages.find((p) => p.id === id)
  if (!page) return deny(state, persona, "delete page", "No such page.")
  if (!canEdit(state, persona, page)) return deny(state, persona, "delete page", "Only the owner of a draft or a curator deletes a page.")
  const pages = state.pages
    .filter((p) => p.id !== id)
    .map((p) => ({ ...p, links: p.links.filter((l) => !(l.type === "page" && l.id === id)) }))
  return { state: log({ ...state, pages }, persona, "delete page", page.title, true) }
}

export function setLinks(state: State, persona: Persona, id: string, links: Link[]): Result {
  return updatePage(state, persona, id, { links })
}

// ---- Sources, syncs and promotion ----------------------------------------

export function editSourceFiles(state: State, persona: Persona, sourceId: string, files: SourceFile[]): Result {
  // Editing the files stands in for editing the wiki itself; anyone may do that.
  return { state: { ...state, sources: state.sources.map((s) => (s.id === sourceId ? { ...s, files } : s)) } }
}

export interface SyncPreview {
  items: SnippetItem[]
  skipped: { id: string; reason: string }[]
  added: string[]
  updated: string[]
  unchanged: number
  removed: string[]
  existing: number
  failSafe: boolean
}

export function previewSync(state: State, sourceId: string): SyncPreview {
  const source = state.sources.find((s) => s.id === sourceId)!
  const { items, skipped } = runConnector(source)
  const old = state.snippets.filter((s) => s.sourceId === sourceId)
  const oldById = new Map(old.map((s) => [s.externalId, s]))
  const newIds = new Set(items.map((i) => i.externalId))
  const added: string[] = []
  const updated: string[] = []
  let unchanged = 0
  for (const item of items) {
    const prev = oldById.get(item.externalId)
    if (!prev) added.push(item.externalId)
    else if (prev.body !== item.body || prev.title !== item.title || JSON.stringify(prev.links) !== JSON.stringify(item.links) || JSON.stringify(prev.synonyms) !== JSON.stringify(item.synonyms)) updated.push(item.externalId)
    else unchanged++
  }
  const removed = old.filter((s) => !newIds.has(s.externalId)).map((s) => s.externalId)
  const failSafe = removed.length > 10 && removed.length > state.settings.failSafeShare * old.length
  return { items, skipped, added, updated, unchanged, removed, existing: old.length, failSafe }
}

export function sync(state: State, persona: Persona, sourceId: string, force: boolean): Result & { run?: SyncRun } {
  if (state.settings.authorization && !persona.admin) return deny(state, persona, "sync", "Sources, syncs and export need a metastore admin.")
  const source = state.sources.find((s) => s.id === sourceId)
  if (!source) return deny(state, persona, "sync", "No such source.")
  const preview = previewSync(state, sourceId)
  const at = tick(state)
  const run: SyncRun = {
    id: `run-${at}`,
    sourceId,
    at,
    state: preview.failSafe && !force ? "FAILED_SAFE" : "SUCCEEDED",
    forced: force,
    added: preview.added,
    updated: preview.updated,
    unchanged: preview.unchanged,
    removed: preview.removed,
    problems: preview.skipped.map((s) => `${s.id}: ${s.reason}`),
  }
  if (run.state === "FAILED_SAFE") {
    const next = { ...state, runs: [run, ...state.runs] }
    return {
      state: log(next, persona, "sync", `${source.name}: FAILED_SAFE, would remove ${preview.removed.length} of ${preview.existing}`, true),
      run,
      error: `The sync would remove ${preview.removed.length} of ${preview.existing} snippets, more than 10 and more than ${Math.round(state.settings.failSafeShare * 100)}%. Nothing was removed. Check the change, then rerun with force.`,
    }
  }
  const old = new Map(state.snippets.filter((s) => s.sourceId === sourceId).map((s) => [s.externalId, s]))
  const fresh: Snippet[] = preview.items.map((item, i) => {
    const prev = old.get(item.externalId)
    const same = prev && !preview.updated.includes(item.externalId)
    return {
      id: prev?.id ?? `${sourceId}:${item.externalId}`,
      sourceId,
      externalId: item.externalId,
      title: item.title,
      body: item.body,
      synonyms: item.synonyms,
      kind: item.kind,
      links: item.links,
      updated: item.updated,
      createdAt: same ? prev!.createdAt : at + i / 1000,
    }
  })
  const next = { ...state, snippets: [...state.snippets.filter((s) => s.sourceId !== sourceId), ...fresh], runs: [run, ...state.runs] }
  return {
    state: log(next, persona, "sync", `${source.name}: +${run.added.length} ~${run.updated.length} -${run.removed.length}${force ? " (forced)" : ""}`, true),
    run,
    message: `Synced ${source.name}: ${run.added.length} added, ${run.updated.length} updated, ${run.removed.length} removed.`,
  }
}

export function promote(state: State, persona: Persona, snippetId: string, domain: string): Result & { page?: Page } {
  if (!canListSnippets(persona, state)) return deny(state, persona, "promote snippet", "Only a metastore admin promotes a snippet.")
  const snippet = state.snippets.find((s) => s.id === snippetId)
  if (!snippet) return deny(state, persona, "promote snippet", "No such snippet.")
  const result = createPage(
    state,
    persona,
    {
      title: snippet.title,
      domain,
      description: snippet.body.split(/(?<=\.)\s/)[0].slice(0, 400),
      body: snippet.body,
      synonyms: snippet.synonyms,
      links: snippet.links,
    },
    "promoted",
  )
  if (result.error) return result
  return { ...result, message: `Promoted "${snippet.title}" to a draft page in ${domain}. A curator reviews it before it is published.` }
}

// ---- RDF import ----------------------------------------------------------

export function applyImport(state: State, persona: Persona, report: ImportReport, publish: boolean): Result {
  if (state.settings.authorization && !persona.admin) return deny(state, persona, "import RDF", "Importing pages needs a metastore admin in the playground.")
  let next = state
  const idOf = new Map<string, string>()
  for (const p of state.pages) if (p.externalId) idOf.set(p.externalId, p.id)
  // First pass: create or update pages without references.
  for (const plan of report.pages) {
    const base: Partial<Page> = {
      title: plan.title,
      description: plan.description,
      body: plan.body,
      synonyms: plan.synonyms,
      domain: plan.domain,
      pageType: plan.pageType,
      externalId: plan.externalId,
      dataMapping: plan.dataMapping,
      column: plan.column,
      datatype: plan.datatype,
      cardinality: plan.cardinality,
      axioms: plan.axioms,
    }
    const existing = idOf.get(plan.externalId)
    if (existing) {
      next = { ...next, pages: next.pages.map((p) => (p.id === existing ? { ...p, ...base } : p)) }
    } else {
      const id = uniqueId(next, plan.title)
      const page: Page = {
        id,
        owners: [persona.id],
        state: "DRAFT",
        links: [],
        createdAt: tick(next),
        madeBy: "rdf",
        ...(base as Required<Pick<Page, "title" | "domain" | "description" | "body" | "synonyms" | "pageType">>),
        externalId: plan.externalId,
        dataMapping: plan.dataMapping,
        column: plan.column,
        datatype: plan.datatype,
        cardinality: plan.cardinality,
        axioms: plan.axioms,
      }
      next = { ...next, clock: tick(next), pages: [...next.pages, page] }
      idOf.set(plan.externalId, id)
    }
  }
  // Second pass: references between pages.
  next = {
    ...next,
    pages: next.pages.map((p) => {
      const plan = report.pages.find((x) => x.externalId === p.externalId)
      if (!plan) return p
      return {
        ...p,
        appliesTo: plan.appliesTo ? idOf.get(plan.appliesTo) : undefined,
        origin: plan.origin ? idOf.get(plan.origin) : undefined,
        destination: plan.destination ? idOf.get(plan.destination) : undefined,
        subClassOf: plan.subClassOf ? idOf.get(plan.subClassOf) : undefined,
        state: publish ? "PUBLISHED" : p.state,
      }
    }),
  }
  const created = report.pages.filter((p) => p.action === "create").length
  return {
    state: log(next, persona, "import RDF", `${created} created, ${report.pages.length - created} updated${publish ? ", published" : ""}`, true),
    message: `Imported ${report.pages.length} pages (${created} new)${publish ? " and published them" : " as drafts"}.`,
  }
}

export function readablePages(state: State, persona: Persona): Page[] {
  return state.pages.filter((p) => canReadPage(persona, p, state))
}
