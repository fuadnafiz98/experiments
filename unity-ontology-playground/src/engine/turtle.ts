// A Turtle reader, the RDF/OWL import plan (after ai/knowledge connectors/rdf.py) and the Turtle export.
import type { Cardinality, Datatype, Page, PageType, State } from "./types.ts"

export const NS = {
  rdf: "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
  rdfs: "http://www.w3.org/2000/01/rdf-schema#",
  owl: "http://www.w3.org/2002/07/owl#",
  skos: "http://www.w3.org/2004/02/skos/core#",
  dcterms: "http://purl.org/dc/terms/",
  xsd: "http://www.w3.org/2001/XMLSchema#",
  sh: "http://www.w3.org/ns/shacl#",
  uc: "https://unitycatalog.io/ns/knowledge#",
}

export type Term = { kind: "iri"; value: string } | { kind: "blank"; value: string } | { kind: "literal"; value: string; lang?: string; datatype?: string }
export interface Triple {
  s: Term
  p: string
  o: Term
}

export class TurtleError extends Error {
  line: number
  constructor(message: string, line: number) {
    super(`line ${line}: ${message}`)
    this.line = line
  }
}

export function parseTurtle(text: string): { triples: Triple[]; prefixes: Record<string, string> } {
  const prefixes: Record<string, string> = {}
  const triples: Triple[] = []
  let i = 0
  let blank = 0
  const line = () => text.slice(0, i).split("\n").length
  const fail = (msg: string): never => {
    throw new TurtleError(msg, line())
  }
  function ws() {
    while (i < text.length) {
      if (/\s/.test(text[i])) i++
      else if (text[i] === "#") while (i < text.length && text[i] !== "\n") i++
      else break
    }
  }
  function peek(s: string) {
    return text.startsWith(s, i)
  }
  function expect(s: string) {
    ws()
    if (!peek(s)) fail(`expected "${s}"`)
    i += s.length
  }
  function iriRef(): string {
    const end = text.indexOf(">", i)
    if (end < 0) fail("unterminated IRI")
    const v = text.slice(i + 1, end)
    i = end + 1
    return v
  }
  function pname(): string {
    const m = text.slice(i).match(/^([A-Za-z][\w-]*)?:([\w.-]*[\w-]|)/)
    if (!m) fail(`unexpected "${text.slice(i, i + 12)}"`)
    const prefix = m![1] ?? ""
    if (!(prefix in prefixes)) fail(`unknown prefix "${prefix}:"`)
    i += m![0].length
    return prefixes[prefix] + m![2]
  }
  function literal(): Term {
    let value: string
    if (peek('"""')) {
      const end = text.indexOf('"""', i + 3)
      if (end < 0) fail("unterminated long string")
      value = text.slice(i + 3, end)
      i = end + 3
    } else {
      const q = text[i]
      let j = i + 1
      let out = ""
      while (j < text.length && text[j] !== q) {
        if (text[j] === "\\") {
          const n = text[j + 1]
          out += n === "n" ? "\n" : n === "t" ? "\t" : n
          j += 2
        } else if (text[j] === "\n") fail("newline in a string")
        else out += text[j++]
      }
      if (j >= text.length) fail("unterminated string")
      value = out
      i = j + 1
    }
    if (peek("@")) {
      const m = text.slice(i).match(/^@([a-zA-Z-]+)/)!
      i += m[0].length
      return { kind: "literal", value, lang: m[1] }
    }
    if (peek("^^")) {
      i += 2
      const dt = peek("<") ? iriRef() : pname()
      return { kind: "literal", value, datatype: dt }
    }
    return { kind: "literal", value }
  }
  function object(): Term {
    ws()
    if (peek("<")) return { kind: "iri", value: iriRef() }
    if (peek('"') || peek("'")) return literal()
    if (peek("[")) return blankNode()
    if (peek("(")) fail("RDF collections are not supported in this playground")
    const num = text.slice(i).match(/^[+-]?\d+(\.\d+)?/)
    if (num) {
      i += num[0].length
      return { kind: "literal", value: num[0], datatype: NS.xsd + (num[1] ? "decimal" : "integer") }
    }
    const bool = text.slice(i).match(/^(true|false)\b/)
    if (bool) {
      i += bool[0].length
      return { kind: "literal", value: bool[1], datatype: NS.xsd + "boolean" }
    }
    if (peek("_:")) {
      const m = text.slice(i).match(/^_:([\w-]+)/)!
      i += m[0].length
      return { kind: "blank", value: m[1] }
    }
    return { kind: "iri", value: pname() }
  }
  function verb(): string {
    ws()
    if (text[i] === "a" && /[\s<"[]/.test(text[i + 1] ?? "")) {
      i++
      return NS.rdf + "type"
    }
    return peek("<") ? iriRef() : pname()
  }
  function predicateObjectList(subject: Term) {
    for (;;) {
      const p = verb()
      for (;;) {
        triples.push({ s: subject, p, o: object() })
        ws()
        if (peek(",")) {
          i++
          continue
        }
        break
      }
      ws()
      if (peek(";")) {
        while (peek(";")) {
          i++
          ws()
        }
        if (peek(".") || peek("]")) return
        continue
      }
      return
    }
  }
  function blankNode(): Term {
    i++
    const node: Term = { kind: "blank", value: `b${++blank}` }
    ws()
    if (!peek("]")) predicateObjectList(node)
    expect("]")
    return node
  }
  for (;;) {
    ws()
    if (i >= text.length) break
    const directive = text.slice(i).match(/^(@prefix|PREFIX)\s+([A-Za-z][\w-]*)?:\s*<([^>]*)>\s*/i)
    if (directive) {
      i += directive[0].length
      prefixes[directive[2] ?? ""] = directive[3]
      if (directive[1].startsWith("@")) expect(".")
      continue
    }
    if (/^(@base|BASE)\b/i.test(text.slice(i))) fail("@base is not supported in this playground")
    const subject = object()
    if (subject.kind === "literal") fail("a subject cannot be a literal")
    ws()
    if (subject.kind === "blank" && peek(".")) {
      i++
      continue
    }
    predicateObjectList(subject)
    expect(".")
  }
  return { triples, prefixes }
}

// ---- Import plan ---------------------------------------------------------

export interface PlannedPage {
  externalId: string
  pageType: PageType
  title: string
  description: string
  body: string
  synonyms: string[]
  domain: string
  dataMapping?: string
  column?: string
  datatype?: Datatype
  appliesTo?: string
  origin?: string
  destination?: string
  cardinality?: Cardinality
  subClassOf?: string
  axioms?: string
  action: "create" | "update"
}

export interface ImportReport {
  pages: PlannedPage[]
  problems: { kind: string; detail: string }[]
  dropped: string[]
  domains: string[]
  triples: number
}

const XSD_TYPES: Record<string, Datatype> = {
  string: "STRING",
  integer: "INTEGER",
  int: "INTEGER",
  long: "INTEGER",
  decimal: "DECIMAL",
  double: "FLOAT",
  float: "FLOAT",
  boolean: "BOOLEAN",
  date: "DATE",
  dateTime: "TIMESTAMP",
}

export function short(iri: string): string {
  for (const [p, ns] of Object.entries(NS)) if (iri.startsWith(ns)) return `${p}:${iri.slice(ns.length)}`
  return `<${iri}>`
}

export function planImport(text: string, state: State, targetDomain?: string): ImportReport {
  const { triples } = parseTurtle(text)
  const report: ImportReport = { pages: [], problems: [], dropped: [], domains: [], triples: triples.length }
  const key = (t: Term) => `${t.kind}:${t.value}`
  const bySubject = new Map<string, Triple[]>()
  for (const t of triples) {
    const k = key(t.s)
    if (!bySubject.has(k)) bySubject.set(k, [])
    bySubject.get(k)!.push(t)
  }
  const objects = (s: string, p: string) => (bySubject.get(s) ?? []).filter((t) => t.p === p).map((t) => t.o)
  const one = (s: string, ...ps: string[]) => {
    for (const p of ps) {
      const o = objects(s, p)[0]
      if (o) return o
    }
    return undefined
  }
  const types = (s: string) => new Set(objects(s, NS.rdf + "type").map((o) => o.value))
  const consumed = new Set<string>()
  const use = (s: string, p: string) => consumed.add(`${s} ${p}`)

  if (triples.some((t) => t.p === NS.owl + "imports")) report.problems.push({ kind: "unsupported", detail: "owl:imports is not followed" })

  // Grounding: uc:Table nodes name catalog tables.
  const tableOf = (node: Term | undefined): string | undefined => {
    if (!node) return undefined
    const k = key(node)
    const name = one(k, NS.uc + "fullName", NS.rdfs + "label")?.value
    return name
  }

  const label = (s: string) => one(s, NS.rdfs + "label", NS.skos + "prefLabel")?.value
  const domainOf = (s: string) => {
    const scheme = one(s, NS.skos + "inScheme")
    return scheme ? scheme.value.replace(/\/$/, "").split(/[/#]/).pop()! : undefined
  }

  const candidates: { s: string; iri: string; type: PageType }[] = []
  for (const [s] of bySubject) {
    if (!s.startsWith("iri:")) continue
    const t = types(s)
    const iri = s.slice(4)
    if (t.has(NS.uc + "Table")) continue
    if (t.has(NS.owl + "Class")) candidates.push({ s, iri, type: "CLASS" })
    else if (t.has(NS.owl + "ObjectProperty")) candidates.push({ s, iri, type: "RELATIONSHIP" })
    else if (t.has(NS.owl + "DatatypeProperty")) candidates.push({ s, iri, type: "PROPERTY" })
    else if (t.has(NS.skos + "Concept")) candidates.push({ s, iri, type: "DEFAULT" })
    else if (t.has(NS.skos + "ConceptScheme")) continue
    else if (t.size) report.dropped.push(`<${iri}>: type ${[...t].map(short).join(", ")} is not imported`)
  }
  const planned = new Set(candidates.map((c) => c.iri))
  const titleOf = new Map(candidates.map((c) => [c.iri, label(c.s) ?? ""]))

  for (const c of candidates) {
    const { s, iri, type } = c
    // A property or relationship without skos:inScheme takes its class's domain, then --domain.
    const owner = type === "PROPERTY" || type === "RELATIONSHIP" ? one(s, NS.rdfs + "domain") : undefined
    const domain = domainOf(s) ?? (owner ? domainOf(key(owner)) : undefined) ?? targetDomain
    if (!domain) {
      report.problems.push({ kind: "no_domain", detail: `record <${iri}> has no domain` })
      report.dropped.push(`record <${iri}>: no domain`)
      continue
    }
    if (targetDomain && domain !== targetDomain) {
      report.dropped.push(`record <${iri}>: wrong domain ${domain}`)
      continue
    }
    if (!state.domains.some((d) => d.id === domain)) {
      report.problems.push({ kind: "unknown_domain", detail: `record <${iri}>: domain "${domain}" does not exist` })
      report.dropped.push(`record <${iri}>: unknown domain ${domain}`)
      continue
    }
    const title = label(s)
    if (!title) {
      report.problems.push({ kind: "unsupported", detail: `page <${iri}> has no label or an invalid label` })
      report.dropped.push(`page <${iri}>: no label or an invalid label`)
      continue
    }
    ;[NS.rdf + "type", NS.rdfs + "label", NS.skos + "prefLabel", NS.skos + "inScheme"].forEach((p) => use(s, p))
    const description = one(s, NS.skos + "definition", NS.rdfs + "comment")?.value ?? ""
    use(s, NS.skos + "definition")
    use(s, NS.rdfs + "comment")
    const body = [one(s, NS.dcterms + "description")?.value, one(s, NS.skos + "scopeNote")?.value].filter(Boolean).join("\n\n")
    use(s, NS.dcterms + "description")
    use(s, NS.skos + "scopeNote")
    const synonyms = objects(s, NS.skos + "altLabel").map((o) => o.value)
    use(s, NS.skos + "altLabel")
    if (type === "CLASS" && !description) {
      report.problems.push({ kind: "no_description", detail: `class <${iri}> has no description` })
      report.dropped.push(`class <${iri}>: no description`)
      continue
    }
    const page: PlannedPage = { externalId: iri, pageType: type, title, description, body, synonyms, domain, action: "create" }
    const existing = state.pages.find((p) => p.externalId === iri)
    if (existing) page.action = "update"

    const mapping = one(s, NS.uc + "mapsTo")
    use(s, NS.uc + "mapsTo")
    if (mapping) {
      const table = tableOf(mapping)
      if (!table || !state.tables.some((t) => t.fullName === table)) {
        report.problems.push({ kind: "unresolved_asset", detail: `<${iri}> maps to ${table ?? mapping.value}, which is not in the catalog` })
        report.dropped.push(`statement <${iri}> uc:mapsTo: table not found`)
      } else page.dataMapping = table
    }
    if (type === "CLASS") {
      for (const parent of objects(s, NS.rdfs + "subClassOf")) {
        if (parent.kind === "blank") {
          const restriction = types(key(parent)).has(NS.owl + "Restriction")
          report.problems.push({ kind: "unsupported", detail: `class <${iri}>: ${restriction ? "owl:Restriction" : "an anonymous class"} in rdfs:subClassOf is not supported` })
          report.dropped.push(`statement <${iri}> rdfs:subClassOf [${restriction ? "owl:Restriction" : "blank node"}]`)
        } else if (planned.has(parent.value)) page.subClassOf = parent.value
        else report.problems.push({ kind: "unresolved_link", detail: `class <${iri}>: parent <${parent.value}> is not in the file` })
      }
      use(s, NS.rdfs + "subClassOf")
    }
    if (type === "PROPERTY") {
      const dom = one(s, NS.rdfs + "domain")
      const range = one(s, NS.rdfs + "range")
      const col = one(s, NS.uc + "mapsToColumn")
      ;["domain", "range"].forEach((p) => use(s, NS.rdfs + p))
      use(s, NS.uc + "mapsToColumn")
      if (dom && planned.has(dom.value)) page.appliesTo = dom.value
      else report.problems.push({ kind: "unresolved_link", detail: `property <${iri}>: rdfs:domain ${dom ? `<${dom.value}>` : "is missing"}${dom ? " is not a class in the file" : ""}` })
      if (range?.value.startsWith(NS.xsd)) page.datatype = XSD_TYPES[range.value.slice(NS.xsd.length)] ?? "STRING"
      if (col) {
        const table = state.tables.find((t) => t.fullName === page.dataMapping)
        if (table && !table.columns.some((c) => c.name === col.value)) {
          report.problems.push({ kind: "unresolved_asset", detail: `property <${iri}>: column ${col.value} is not in ${table.fullName}` })
        } else page.column = col.value
      }
    }
    if (type === "RELATIONSHIP") {
      const dom = one(s, NS.rdfs + "domain")
      const range = one(s, NS.rdfs + "range")
      ;["domain", "range"].forEach((p) => use(s, NS.rdfs + p))
      if (dom && planned.has(dom.value)) page.origin = dom.value
      else report.problems.push({ kind: "unresolved_link", detail: `relationship <${iri}>: origin is not a class in the file` })
      if (range && planned.has(range.value)) page.destination = range.value
      else report.problems.push({ kind: "unresolved_link", detail: `relationship <${iri}>: destination is not a class in the file` })
      const t = types(s)
      const functional = t.has(NS.owl + "FunctionalProperty")
      const inverse = t.has(NS.owl + "InverseFunctionalProperty")
      const maxOne = one(s, NS.sh + "maxCount")?.value === "1"
      const declared = one(s, NS.uc + "cardinality")?.value.split(/[#/]/).pop()
      use(s, NS.uc + "cardinality")
      if (maxOne) use(s, NS.sh + "maxCount")
      page.cardinality = (declared as Cardinality) ?? (functional && inverse ? "ONE_TO_ONE" : functional || maxOne ? "MANY_TO_ONE" : inverse ? "ONE_TO_MANY" : undefined)
      // Keep what the mapping does not consume as axioms, so nothing about the relationship is lost.
      const rest = (bySubject.get(s) ?? []).filter((tr) => !consumed.has(`${s} ${tr.p}`) && !(tr.p === NS.rdf + "type"))
      if (rest.length) page.axioms = rest.map((tr) => `${short(tr.p)} ${tr.o.kind === "iri" ? short(tr.o.value) : JSON.stringify(tr.o.value)}`).join(" ;\n") + " ."
    }
    report.pages.push(page)
  }
  // Resolve page references to titles in problems for readability.
  report.domains = [...new Set(report.pages.map((p) => p.domain))]
  void titleOf
  return report
}

// ---- Export --------------------------------------------------------------

const lit = (s: string) => (s.includes("\n") ? `"""${s.replace(/"""/g, '\\"""')}"""` : JSON.stringify(s))
const XSD_OF: Record<Datatype, string> = { STRING: "string", INTEGER: "integer", DECIMAL: "decimal", BOOLEAN: "boolean", DATE: "date", TIMESTAMP: "dateTime", FLOAT: "double" }

export function pageIri(page: Page, state: State): string {
  return page.externalId ?? `https://ontology.${state.world.catalog.replace(/_/g, "-")}.example/pages/${page.id}`
}

export function exportTurtle(state: State, domainFilter?: string): string {
  const base = `https://ontology.${state.world.catalog.replace(/_/g, "-")}.example/`
  const out: string[] = [
    `@prefix owl: <${NS.owl}> .`,
    `@prefix rdf: <${NS.rdf}> .`,
    `@prefix rdfs: <${NS.rdfs}> .`,
    `@prefix skos: <${NS.skos}> .`,
    `@prefix dcterms: <${NS.dcterms}> .`,
    `@prefix xsd: <${NS.xsd}> .`,
    `@prefix uc: <${NS.uc}> .`,
    `@prefix dom: <${base}domains/> .`,
    "",
  ]
  const byId = new Map(state.pages.map((p) => [p.id, p]))
  const ref = (id?: string) => {
    const p = id ? (byId.get(id) ?? state.pages.find((x) => x.externalId === id)) : undefined
    return p ? `<${pageIri(p, state)}>` : undefined
  }
  const tables = new Set<string>()
  for (const d of state.domains) {
    if (domainFilter && d.id !== domainFilter) continue
    out.push(`dom:${d.id} a skos:ConceptScheme, uc:Domain ;`, `  rdfs:label ${lit(d.name)} ;`, `  uc:tagKey ${lit(d.tagKey)} ;`)
    if (d.description) out.push(`  dcterms:description ${lit(d.description)} ;`)
    out.push(`  uc:draft ${d.draft} .`, "")
  }
  for (const p of state.pages) {
    if (domainFilter && p.domain !== domainFilter) continue
    const kind = { CLASS: "owl:Class", PROPERTY: "owl:DatatypeProperty", RELATIONSHIP: "owl:ObjectProperty", DEFAULT: "skos:Concept" }[p.pageType]
    const types = [kind]
    if (p.pageType === "RELATIONSHIP" && p.cardinality === "MANY_TO_ONE") types.push("owl:FunctionalProperty")
    if (p.pageType === "RELATIONSHIP" && p.cardinality === "ONE_TO_MANY") types.push("owl:InverseFunctionalProperty")
    if (p.pageType === "RELATIONSHIP" && p.cardinality === "ONE_TO_ONE") types.push("owl:FunctionalProperty", "owl:InverseFunctionalProperty")
    const lines = [`<${pageIri(p, state)}> a ${types.join(", ")} ;`]
    lines.push(`  ${p.pageType === "DEFAULT" ? "skos:prefLabel" : "rdfs:label"} ${lit(p.title)} ;`)
    for (const s of p.synonyms) lines.push(`  skos:altLabel ${lit(s)} ;`)
    if (p.description) lines.push(`  skos:definition ${lit(p.description)} ;`)
    if (p.body) lines.push(`  ${p.pageType === "DEFAULT" ? "skos:scopeNote" : "dcterms:description"} ${lit(p.body)} ;`)
    if (p.dataMapping) {
      tables.add(p.dataMapping)
      lines.push(`  uc:mapsTo <${base}tables/${p.dataMapping}> ;`)
    }
    if (p.column) lines.push(`  uc:mapsToColumn ${lit(p.column)} ;`)
    if (p.appliesTo) lines.push(`  rdfs:domain ${ref(p.appliesTo)} ;`)
    if (p.datatype) lines.push(`  rdfs:range xsd:${XSD_OF[p.datatype]} ;`)
    if (p.origin) lines.push(`  rdfs:domain ${ref(p.origin)} ;`)
    if (p.destination) lines.push(`  rdfs:range ${ref(p.destination)} ;`)
    if (p.cardinality) lines.push(`  uc:cardinality uc:${p.cardinality} ;`)
    if (p.subClassOf && ref(p.subClassOf)) lines.push(`  rdfs:subClassOf ${ref(p.subClassOf)} ;`)
    lines.push(`  uc:state uc:${p.state} ;`)
    lines.push(`  skos:inScheme dom:${p.domain} .`)
    out.push(...lines, "")
  }
  for (const t of tables) out.push(`<${base}tables/${t}> a uc:Table ;`, `  uc:fullName ${lit(t)} .`, "")
  return out.join("\n")
}
