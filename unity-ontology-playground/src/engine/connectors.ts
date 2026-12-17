// The two built-in connectors from ai/knowledge: markdown_folder and csv_glossary.
import type { Link, Source } from "./types.ts"

export interface SnippetItem {
  externalId: string
  title: string
  body: string
  synonyms: string[]
  kind?: string
  links: Link[]
  updated: string
}

export interface ConnectorOutput {
  items: SnippetItem[]
  skipped: { id: string; reason: string }[]
}

/** A small TOML reader: strings, string arrays, bare values and [section] headers. */
export function parseFrontMatter(text: string): Record<string, unknown> {
  const out: Record<string, unknown> = {}
  let section: Record<string, unknown> = out
  const lines = text.split("\n")
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim()
    if (!line || line.startsWith("#")) continue
    const header = line.match(/^\[([\w.]+)\]$/)
    if (header) {
      section = {}
      out[header[1]] = section
      continue
    }
    const kv = line.match(/^([\w-]+)\s*=\s*(.*)$/)
    if (!kv) throw new Error(`cannot read front matter line "${line}"`)
    let raw = kv[2]
    if (raw.startsWith('"""')) {
      const parts = [raw.slice(3)]
      while (!parts[parts.length - 1].includes('"""') && i + 1 < lines.length) parts.push(lines[++i])
      section[kv[1]] = parts.join("\n").replace(/"""\s*$/, "").trim()
      continue
    }
    if (raw.startsWith("[")) {
      while (!raw.trimEnd().endsWith("]") && i + 1 < lines.length) raw += lines[++i]
      section[kv[1]] = [...raw.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((m) => m[1])
      continue
    }
    const str = raw.match(/^"((?:[^"\\]|\\.)*)"$/)
    section[kv[1]] = str ? str[1] : raw
  }
  return out
}

function tableLinks(tables: unknown): Link[] {
  if (!Array.isArray(tables)) return []
  return tables.map((t) => ({ category: "RELATED_ASSETS", type: "table", id: String(t) }) as Link)
}

export function markdownFolder(source: Source): ConnectorOutput {
  const items: SnippetItem[] = []
  const skipped: ConnectorOutput["skipped"] = []
  const taken = new Set<string>()
  for (const file of [...source.files].sort((a, b) => a.path.localeCompare(b.path))) {
    if (!file.path.endsWith(".md")) {
      skipped.push({ id: file.path, reason: "not a Markdown file" })
      continue
    }
    const externalId = file.path.replace(/\.md$/, "")
    let text = file.text
    let front: Record<string, unknown> = {}
    const fm = text.match(/^\+\+\+\n([\s\S]*?)\n\+\+\+\n?/)
    if (fm) {
      try {
        front = parseFrontMatter(fm[1])
      } catch (error) {
        skipped.push({ id: externalId, reason: `front matter: ${(error as Error).message}` })
        continue
      }
      text = text.slice(fm[0].length)
    }
    const firstHeading = text.match(/^#\s+(.+)$/m)?.[1]
    const title = String(front.title ?? front.headline ?? firstHeading ?? externalId.split("/").pop())
    const url = source.baseUrl ? `${source.baseUrl.replace(/\/$/, "")}/${externalId}` : ""
    const links = tableLinks(front.tables)
    if (url) links.push({ category: "SOURCE", type: "url", id: url })
    const synonyms = Array.isArray(front.synonyms) ? (front.synonyms as string[]) : []
    const updated = String(front.updated ?? "2026-12-01T00:00:00Z")
    const kind = typeof front.kind === "string" ? front.kind : undefined

    // Split on level-2 headings outside fenced code.
    const sections: { heading?: string; lines: string[] }[] = [{ lines: [] }]
    let fenced = false
    for (const line of text.split("\n")) {
      if (line.trimStart().startsWith("```")) fenced = !fenced
      if (!fenced && line.startsWith("## ")) sections.push({ heading: line.slice(3).trim(), lines: [] })
      else if (!fenced && /^#\s/.test(line)) continue
      else sections[sections.length - 1].lines.push(line)
    }
    const blocks: string[] = []
    const sql = front.sql as Record<string, string> | undefined
    if (sql?.expression) blocks.push(`SQL (${sql.alias ?? "expression"}):\n${sql.expression}`)
    const join = front.join as Record<string, unknown> | undefined
    if (join?.left) blocks.push(`Join: ${join.left} to ${join.right}, ${join.cardinality ?? ""}`.trim())

    sections.forEach((section, index) => {
      const body = section.lines.join("\n").trim()
      if (index === 0) {
        if (!body && sections.length > 1 && !blocks.length) return
        const full = [body, ...blocks].filter(Boolean).join("\n\n")
        push(externalId, title, full)
      } else {
        push(`${externalId}#${section.heading}`, section.heading!, `${title} > ${section.heading}\n\n${body}`)
      }
    })

    function push(id: string, display: string, body: string) {
      let unique = id
      let n = 2
      while (taken.has(unique)) unique = `${id} (${n++})`
      taken.add(unique)
      if (!body.trim()) {
        skipped.push({ id: unique, reason: "empty body" })
        return
      }
      items.push({ externalId: unique, title: display, body, synonyms, kind, links: [...links], updated })
    }
  }
  return { items, skipped }
}

function csvRows(text: string): string[][] {
  const rows: string[][] = []
  let row: string[] = []
  let cell = ""
  let quoted = false
  for (let i = 0; i < text.length; i++) {
    const c = text[i]
    if (quoted) {
      if (c === '"' && text[i + 1] === '"') {
        cell += '"'
        i++
      } else if (c === '"') quoted = false
      else cell += c
    } else if (c === '"') quoted = true
    else if (c === ",") {
      row.push(cell)
      cell = ""
    } else if (c === "\n") {
      row.push(cell)
      rows.push(row)
      row = []
      cell = ""
    } else if (c !== "\r") cell += c
  }
  if (cell || row.length) {
    row.push(cell)
    rows.push(row)
  }
  return rows.filter((r) => r.some((c) => c.trim()))
}

export function csvGlossary(source: Source): ConnectorOutput {
  const items: SnippetItem[] = []
  const skipped: ConnectorOutput["skipped"] = []
  for (const file of source.files) {
    const rows = csvRows(file.text)
    const header = (rows.shift() ?? []).map((h) => h.trim().toLowerCase())
    const missing = ["term", "definition"].filter((c) => !header.includes(c))
    if (missing.length) {
      skipped.push({ id: file.path, reason: `the CSV header is missing the columns ${missing.join(", ")}` })
      continue
    }
    const col = (row: string[], name: string) => (header.includes(name) ? (row[header.indexOf(name)] ?? "").trim() : "")
    const split = (cell: string) => [...new Set(cell.split(";").map((s) => s.trim()).filter(Boolean))]
    rows.forEach((row, i) => {
      const term = col(row, "term")
      const definition = col(row, "definition")
      if (!term || !definition) {
        skipped.push({ id: `${file.path}:${i + 2}`, reason: "a row needs a term and a definition" })
        return
      }
      items.push({
        externalId: term.toLowerCase(),
        title: term,
        body: definition,
        synonyms: split(col(row, "synonyms")),
        links: tableLinks(split(col(row, "tables"))),
        updated: "2026-12-01T00:00:00Z",
      })
    })
  }
  return { items, skipped }
}

export function runConnector(source: Source): ConnectorOutput {
  return source.connector === "csv_glossary" ? csvGlossary(source) : markdownFolder(source)
}
