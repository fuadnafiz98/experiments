// Keyword search, ported from KnowledgeTokenizer, KeywordRanker and ServerKnowledgeAccess.search.
import { canReadPage, canReadTable, canSeeSnippetInSearch, snippetDomains } from "./access.ts"
import type { Page, Persona, Snippet, State } from "./types.ts"

const WORD = /[\p{L}\p{N}]+(?:[._'\-\u2010-\u2015][\p{L}\p{N}]+)*/gu
const DASH = /[\-\u2010-\u2015]/
const PARTS = /[._\-\u2010-\u2015]+/

function tokenize(text: string, query: boolean): string[] {
  const normalized = text.normalize("NFKC").toLowerCase()
  const result: string[] = []
  for (const match of normalized.matchAll(WORD)) {
    const word = match[0]
    const hasDash = DASH.test(word)
    const compound = hasDash || word.includes(".") || word.includes("_")
    if (!query || !hasDash) result.push(word)
    if (compound) for (const part of word.split(PARTS)) if (part) result.push(part)
  }
  return result.filter((t) => t.length <= 128)
}

/** Index terms in first-appearance order. */
export const tokens = (text: string) => tokenize(text, false)
/** Query terms; dashed compounds contribute only their parts. */
export const queryTokens = (text: string) => tokenize(text, true)

export type Field = "title" | "synonyms" | "description" | "asset" | "body"
export type Tier = "TITLE" | "DESCRIPTION" | "BODY"
const tierOf: Record<Field, Tier> = { title: "TITLE", synonyms: "TITLE", description: "DESCRIPTION", asset: "DESCRIPTION", body: "BODY" }
const tierOrder: Tier[] = ["TITLE", "DESCRIPTION", "BODY"]

export interface Record_ {
  kind: "snippet" | "page"
  id: string
  title: string
  createdAt: number
  fields: Partial<Record<Field, string>>
  /** Table full names the record is grounded to (links, and a property's mapping). */
  assets: { table: string; column?: string }[]
}

export function pageRecord(page: Page): Record_ {
  const assets: { table: string; column?: string }[] = page.links.filter((l) => l.type === "table").map((l) => ({ table: l.id }))
  if (page.dataMapping) assets.push({ table: page.dataMapping, column: page.column })
  return {
    kind: "page",
    id: page.id,
    title: page.title,
    createdAt: page.createdAt,
    fields: { title: page.title, synonyms: page.synonyms.join(" "), description: page.description, body: page.body },
    assets,
  }
}

export function snippetRecord(snippet: Snippet): Record_ {
  return {
    kind: "snippet",
    id: snippet.id,
    title: snippet.title,
    createdAt: snippet.createdAt,
    fields: { title: snippet.title, synonyms: snippet.synonyms.join(" "), body: snippet.body },
    assets: snippet.links.filter((l) => l.type === "table").map((l) => ({ table: l.id })),
  }
}

export interface Match {
  term: string
  field: Field
  tier: Tier
}

export interface Hit {
  kind: "snippet" | "page"
  id: string
  title: string
  rank: number
  score: number
  exactAssetName: boolean
  titleTerms: number
  descriptionTerms: number
  bodyTerms: number
  matches: Match[]
  domains: string[]
  state?: string
  pageType?: string
}

export interface Rejected {
  kind: "snippet" | "page"
  id: string
  title: string
  reason: string
}

export interface SearchResult {
  terms: string[]
  hits: Hit[]
  /** Records that matched every term but the caller may not see, or that missed a term. */
  rejected: Rejected[]
  partial: boolean
  examined: number
}

function titlePriority(title: string, query: string): number {
  const t = title.trim().toLowerCase()
  const q = query.trim().toLowerCase()
  if (t === q) return 0
  if (t.startsWith(q)) return 1
  return 2
}

export function search(state: State, persona: Persona, query: string, max = 5): SearchResult {
  const terms = [...new Set(queryTokens(query))]
  const lower = query.toLowerCase()
  const records: Record_[] = [...state.snippets.map(snippetRecord), ...state.pages.map(pageRecord)]
  const rejected: Rejected[] = []
  if (terms.length === 0) return { terms, hits: [], rejected, partial: false, examined: 0 }

  // Postings: every term of every field, and the asset field from grounded table names and columns.
  const scored: { rec: Record_; matches: Match[]; exact: boolean }[] = []
  let snippetCandidates = 0
  let pageCandidates = 0
  for (const rec of records) {
    const snippet = rec.kind === "snippet" ? state.snippets.find((s) => s.id === rec.id)! : undefined
    const page = rec.kind === "page" ? state.pages.find((p) => p.id === rec.id)! : undefined
    // Unreadable tables do not contribute asset terms, and do not count for an exact name match.
    const readableAssets = rec.assets.filter((a) => canReadTable(persona, a.table, state))
    const fieldTerms = new Map<Field, Set<string>>()
    for (const [field, text] of Object.entries(rec.fields) as [Field, string][]) fieldTerms.set(field, new Set(tokens(text ?? "")))
    const assetTerms = new Set<string>()
    for (const a of readableAssets) {
      tokens(a.table).forEach((t) => assetTerms.add(t))
      if (a.column) tokens(a.column).forEach((t) => assetTerms.add(t))
    }
    fieldTerms.set("asset", assetTerms)
    const allTerms = new Set<string>()
    for (const set of fieldTerms.values()) set.forEach((t) => allTerms.add(t))
    // Candidates are found from the full index, before permissions.
    const unfiltered = new Set(allTerms)
    for (const a of rec.assets) {
      tokens(a.table).forEach((t) => unfiltered.add(t))
      if (a.column) tokens(a.column).forEach((t) => unfiltered.add(t))
    }
    const missing = terms.filter((t) => !unfiltered.has(t))
    if (missing.length) continue
    if (rec.kind === "snippet") snippetCandidates++
    else pageCandidates++

    if (snippet && !canSeeSnippetInSearch(persona, snippet, state)) {
      rejected.push({ kind: rec.kind, id: rec.id, title: rec.title, reason: "Links a table the caller cannot read, so the snippet is hidden." })
      continue
    }
    if (page && !canReadPage(persona, page, state)) {
      rejected.push({ kind: rec.kind, id: rec.id, title: rec.title, reason: page.state === "DRAFT" ? "A draft the caller does not own or curate." : "The page's domain is hidden from the caller." })
      continue
    }
    const visibleMissing = terms.filter((t) => !allTerms.has(t))
    if (visibleMissing.length) {
      rejected.push({ kind: rec.kind, id: rec.id, title: rec.title, reason: `"${visibleMissing.join('", "')}" only matched an unreadable table name.` })
      continue
    }
    const matches: Match[] = []
    for (const term of terms) {
      let best: { field: Field; tier: Tier } | undefined
      for (const [field, set] of fieldTerms) {
        if (!set.has(term)) continue
        const tier = tierOf[field]
        if (!best || tierOrder.indexOf(tier) < tierOrder.indexOf(best.tier)) best = { field, tier }
      }
      matches.push({ term, field: best!.field, tier: best!.tier })
    }
    const exact = readableAssets.some((a) => lower.includes(a.table.toLowerCase()))
    scored.push({ rec, matches, exact })
  }

  const cap = state.settings.candidateCap
  const partial = snippetCandidates >= cap || pageCandidates >= cap
  // Ties keep the order of the postings: newest first, then by ID.
  scored.sort((a, b) => b.rec.createdAt - a.rec.createdAt || a.rec.id.localeCompare(b.rec.id))
  const ranked = scored.map(({ rec, matches, exact }) => {
    const count = (tier: Tier) => matches.filter((m) => m.tier === tier).length
    const titleTerms = count("TITLE")
    const descriptionTerms = count("DESCRIPTION")
    const bodyTerms = count("BODY")
    return { rec, matches, exact, titleTerms, descriptionTerms, bodyTerms, score: (exact ? 1000 : 0) + 100 * titleTerms + 10 * descriptionTerms + bodyTerms }
  })
  ranked.sort((a, b) => Number(b.exact) - Number(a.exact) || b.titleTerms - a.titleTerms || b.descriptionTerms - a.descriptionTerms || b.bodyTerms - a.bodyTerms)
  // Within an equal score, an exact title match comes first.
  const ordered: typeof ranked = []
  for (let i = 0; i < ranked.length; ) {
    let j = i + 1
    while (j < ranked.length && ranked[j].score === ranked[i].score) j++
    ordered.push(...ranked.slice(i, j).sort((a, b) => titlePriority(a.rec.title, query) - titlePriority(b.rec.title, query)))
    i = j
  }
  const hits: Hit[] = ordered.slice(0, Math.min(cap, ordered.length)).slice(0, max).map((r, i) => {
    const page = r.rec.kind === "page" ? state.pages.find((p) => p.id === r.rec.id) : undefined
    const snippet = r.rec.kind === "snippet" ? state.snippets.find((s) => s.id === r.rec.id) : undefined
    return {
      kind: r.rec.kind,
      id: r.rec.id,
      title: r.rec.title,
      rank: i + 1,
      score: r.score,
      exactAssetName: r.exact,
      titleTerms: r.titleTerms,
      descriptionTerms: r.descriptionTerms,
      bodyTerms: r.bodyTerms,
      matches: r.matches,
      domains: page ? [page.domain] : snippet ? snippetDomains(snippet, state) : [],
      state: page?.state,
      pageType: page?.pageType,
    }
  })
  return { terms, hits, rejected, partial, examined: snippetCandidates + pageCandidates }
}
