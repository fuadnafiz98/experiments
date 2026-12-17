import type { Cardinality, Column, Datatype, Link, Page, Persona, Row } from "../engine/types.ts"

/** A seeded random generator, so every reload builds the same rows. */
export function rng(seed: number) {
  let s = seed >>> 0
  const next = () => {
    s = (s + 0x6d2b79f5) >>> 0
    let t = s
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
  return {
    next,
    int: (min: number, max: number) => min + Math.floor(next() * (max - min + 1)),
    pick: <T,>(items: readonly T[]) => items[Math.floor(next() * items.length)],
    chance: (p: number) => next() < p,
  }
}

export const DAY = 86_400_000
export const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10)
export const isoTs = (ms: number) => new Date(ms).toISOString().slice(0, 19) + "Z"
export const at = (date: string) => Date.parse(date.length === 10 ? date + "T00:00:00Z" : date)

export function cols(spec: string): Column[] {
  // "name type comment | name type comment"
  return spec.split("|").map((part) => {
    const [name, type, ...rest] = part.trim().split(/\s+/)
    return { name, type, comment: rest.join(" ") || undefined }
  })
}

let order = 0
const created = () => ++order

type Base = { synonyms?: string[]; links?: Link[]; state?: Page["state"]; owners?: string[]; externalId?: string; body?: string }

function make(id: string, domain: string, title: string, description: string, extra: Partial<Page> & Base): Page {
  return {
    id,
    domain,
    title,
    description,
    body: extra.body ?? "",
    synonyms: extra.synonyms ?? [],
    owners: extra.owners ?? ["admin"],
    state: extra.state ?? "PUBLISHED",
    pageType: extra.pageType ?? "DEFAULT",
    links: extra.links ?? [],
    createdAt: created(),
    madeBy: extra.madeBy ?? (extra.externalId ? "rdf" : "curated"),
    ...extra,
  } as Page
}

export const page = (id: string, domain: string, title: string, description: string, extra: Base = {}) => make(id, domain, title, description, { ...extra, pageType: "DEFAULT" })

export const cls = (id: string, domain: string, title: string, description: string, table: string | undefined, extra: Base & { subClassOf?: string } = {}) =>
  make(id, domain, title, description, { ...extra, pageType: "CLASS", dataMapping: table })

export const prop = (id: string, domain: string, title: string, description: string, appliesTo: string, table: string, column: string, datatype: Datatype, extra: Base = {}) =>
  make(id, domain, title, description, { ...extra, pageType: "PROPERTY", appliesTo, dataMapping: table, column, datatype })

export const rel = (id: string, domain: string, title: string, description: string, origin: string, destination: string, cardinality: Cardinality, extra: Base = {}) =>
  make(id, domain, title, description, { ...extra, pageType: "RELATIONSHIP", origin, destination, cardinality })

export const table = (id: string): Link => ({ category: "RELATED_ASSETS", type: "table", id })
export const url = (id: string): Link => ({ category: "SOURCE", type: "url", id })
export const pageLink = (id: string): Link => ({ category: "RELATED_ASSETS", type: "page", id })

export function personas(opts: { curatorName: string; curatorDomain: string; analystName: string; analystTables: string[]; analystNote: string }): Persona[] {
  return [
    { id: "admin", name: "Metastore admin", summary: "Reads everything, runs syncs, promotes snippets, imports and exports.", admin: true, curates: [], tables: "*", canCreateDomain: true },
    { id: "curator", name: opts.curatorName, summary: `Curator of the ${opts.curatorDomain} domain (MODIFY on it). Reviews and publishes its drafts.`, admin: false, curates: [opts.curatorDomain], tables: "*", canCreateDomain: false },
    { id: "analyst", name: opts.analystName, summary: opts.analystNote, admin: false, curates: [], tables: opts.analystTables, canCreateDomain: false },
    { id: "newcomer", name: "New hire", summary: "Signed in, with no table grants yet. Sees published pages and unlinked snippets only.", admin: false, curates: [], tables: [], canCreateDomain: false },
  ]
}

export type Rows = Record<string, Row[]>
