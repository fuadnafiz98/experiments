// Who can read what. Mirrors "How access works" in docs/usage/ontology.md.
import type { Domain, Link, Page, Persona, Snippet, State, Table } from "./types.ts"

export function canReadTable(persona: Persona, table: string, state?: State): boolean {
  if (state && !state.settings.authorization) return true
  if (persona.admin || persona.tables === "*") return true
  return persona.tables.includes(table)
}

export function canSeeDomain(persona: Persona, domain: Domain | undefined, state: State): boolean {
  if (!domain) return false
  if (!state.settings.authorization) return true
  return !domain.draft || persona.admin
}

export function isCurator(persona: Persona, domainId: string, state: State): boolean {
  if (!state.settings.authorization) return true
  return persona.admin || persona.curates.includes(domainId)
}

/** A page's read rule depends only on its domain and its state. */
export function canReadPage(persona: Persona, page: Page, state: State): boolean {
  if (!state.settings.authorization) return true
  const domain = state.domains.find((d) => d.id === page.domain)
  if (persona.admin) return true
  if (!canSeeDomain(persona, domain, state)) return false
  if (page.state === "PUBLISHED") return true
  return page.owners.includes(persona.id) || isCurator(persona, page.domain, state)
}

/** Why a page is or is not visible, for the access explainer. */
export function pageReadReason(persona: Persona, page: Page, state: State): string {
  if (!state.settings.authorization) return "Authorization is off, so every call is allowed."
  const domain = state.domains.find((d) => d.id === page.domain)
  if (persona.admin) return "Metastore admins can read every page."
  if (domain?.draft) return "The domain is a draft, so only metastore admins see it."
  if (page.state === "PUBLISHED") return "Published pages are readable by any signed-in user who can see the domain."
  if (page.owners.includes(persona.id)) return "Drafts are visible to their owner."
  if (isCurator(persona, page.domain, state)) return "Drafts are visible to the domain's curators."
  return "Drafts are visible only to their owner, the domain's curators and metastore admins."
}

/** Each link is filtered for the reader. Table links need SELECT, page links follow the page rule. */
export function visibleLinks(persona: Persona, links: Link[], state: State): { shown: Link[]; hidden: Link[] } {
  const shown: Link[] = []
  const hidden: Link[] = []
  for (const link of links) {
    let ok = true
    if (link.type === "table") ok = canReadTable(persona, link.id, state)
    if (link.type === "page") {
      const page = state.pages.find((p) => p.id === link.id)
      ok = !!page && canReadPage(persona, page, state)
    }
    ;(ok ? shown : hidden).push(link)
  }
  return { shown, hidden }
}

export function snippetTables(snippet: Snippet): string[] {
  return snippet.links.filter((l) => l.type === "table").map((l) => l.id)
}

/** Through MCP search, a snippet shows only to a caller who can read every table it links. */
export function canSeeSnippetInSearch(persona: Persona, snippet: Snippet, state: State): boolean {
  if (!state.settings.authorization) return true
  if (persona.admin) return true
  return snippetTables(snippet).every((t) => canReadTable(persona, t, state))
}

/** Only metastore admins can list or read snippets directly. */
export function canListSnippets(persona: Persona, state: State): boolean {
  return !state.settings.authorization || persona.admin
}

export function canCreateDomain(persona: Persona, state: State): boolean {
  return !state.settings.authorization || persona.admin || persona.canCreateDomain
}

/** An asset belongs to a domain when it, or its schema, carries the domain's tag key. */
export function tableDomains(table: Table, state: State): string[] {
  const schemaName = table.fullName.split(".").slice(0, 2).join(".")
  const schema = state.schemas.find((s) => s.fullName === schemaName)
  return state.domains
    .filter((d) => d.tagKey in table.tags || (schema ? d.tagKey in schema.tags : false))
    .map((d) => d.id)
}

export function domainTables(domainId: string, state: State): Table[] {
  return state.tables.filter((t) => tableDomains(t, state).includes(domainId))
}

/** A snippet's domains come from the tables it links. */
export function snippetDomains(snippet: Snippet, state: State): string[] {
  const ids = new Set<string>()
  for (const name of snippetTables(snippet)) {
    const table = state.tables.find((t) => t.fullName === name)
    if (table) tableDomains(table, state).forEach((d) => ids.add(d))
  }
  return [...ids].sort()
}
