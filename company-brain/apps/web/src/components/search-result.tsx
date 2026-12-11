import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import {
  CodeBlock,
  CodeBlockActions,
  CodeBlockContent,
  CodeBlockCopyButton,
  CodeBlockHeader,
  CodeBlockTitle,
} from "@workspace/ui/components/code-block"
import { ArrowRightIcon } from "@workspace/ui/components/icons"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"

import { CitedText, DeptDot } from "@/components/brain-ui"
import { count, datasetTitle } from "@/lib/api"
import { useBrain } from "@/lib/brain"

/*
  cognee returns a different shape for every search type: an answer string, a prompt with its
  context, chunk records, Cypher rows or a Markdown report. This turns each into something a
  person can read, and keeps the raw output one click away.
*/

export type Block = {
  dataset_name?: string
  dataset_id?: string
  search_result?: unknown
  [key: string]: unknown
}

type Fact = { subject: string; relation: string; object: string; note: string }
type GraphNode = { name: string; text: string }
type Passage = { title: string; text: string }
type Rec = { title: string; text: string; rank: number; score?: number; part?: number }

type Readable =
  | { kind: "empty" }
  | { kind: "text"; prose: string; facts: Fact[] }
  | { kind: "context"; question: string; nodes: GraphNode[]; facts: Fact[]; passages: Passage[] }
  | { kind: "records"; items: Rec[] }
  | { kind: "rows"; columns: string[]; rows: string[][] }
  | { kind: "raw" }

/* ------------------------------------------------------------------ parsing */

// A node name in a triplet: a passage title ("# Title... [words]"), a word list ("[a, b]") or one token.
const NAME = String.raw`(#[^\n]*?\]|\[[^\]\n]*\]|[^\s()]+)`
const TRIPLET = new RegExp(
  String.raw`${NAME}\s+--\[([^\]\n]+)\]-->\s+${NAME}(?:[ \t]+\(((?:[^()\n]|\([^()\n]*\))*)\))?`,
  "g"
)

const words = (s: string) => s.toLowerCase().replace(/[\W_]+/g, " ").trim()

function readableName(raw: string) {
  const s = raw.trim()
  if (s.startsWith("#") || s.startsWith("[")) {
    const title = s
      .replace(/^#+\s*/, "")
      .replace(/\s*\[[^\]]*\]$/, "")
      .replace(/\.\.\.$/, "")
      .replace(/\s+\S+:$/, "")
      .trim()
    if (title) return title
    return s.replace(/^\[|\]$/g, "")
  }
  return s.replace(/_/g, " ")
}

function factsIn(text: string): { facts: Fact[]; rest: string } {
  const facts: Fact[] = []
  const seen = new Set<string>()
  const rest = text.replace(TRIPLET, (_m, s: string, r: string, o: string, note?: string) => {
    const fact = { subject: readableName(s), relation: r.replace(/_/g, " "), object: readableName(o), note: "" }
    const cleaned = (note ?? "").replace(/^Document chunk mentions [^:]+:\s*/, "").trim()
    // "nv-7a is a alloy." only restates the row above it.
    const restates = words(cleaned) === words(`${s} ${r} ${o}`) || words(cleaned) === words(fact.subject)
    fact.note = restates ? "" : cleaned
    const key = `${fact.subject}|${fact.relation}|${fact.object}`
    if (!seen.has(key)) {
      seen.add(key)
      facts.push(fact)
    }
    return "\n"
  })
  return { facts, rest }
}

/* Drop repeated "ANSWER:" labels and sentences the model said twice. */
function cleanProse(text: string) {
  const lines = text
    .replace(/^\s*(?:answer\s*:\s*)+/gim, "")
    .split("\n")
    .map((l) => l.replace(/\s+$/, ""))
  const seen = new Set<string>()
  const out: string[] = []
  for (const line of lines) {
    if (!line.trim()) {
      if (out.length && out[out.length - 1] !== "") out.push("")
      continue
    }
    const kept = line
      .split(/(?<=[.!?])\s+(?=[A-Z0-9#*])/)
      .filter((sentence) => {
        const key = words(sentence)
        if (key.length > 12 && seen.has(key)) return false
        seen.add(key)
        return true
      })
      .join(" ")
    if (kept.trim()) out.push(kept)
  }
  return out.join("\n").trim()
}

/* A passage's own heading becomes its title, so it is not shown twice. */
function splitHeading(text: string, fallback: string) {
  const body = text.trim()
  const heading = body.match(/^#{1,3}\s+(.+)$/m)
  if (heading && body.startsWith(heading[0])) return { title: heading[1].trim(), text: body.slice(heading[0].length).trim() }
  return { title: fallback, text: body }
}

/* Plain lines ("person: marco_ruiz") stay on their own lines instead of running into one paragraph. */
function keepLines(text: string) {
  if (/\n\s*\n/.test(text)) return text
  return text.replace(/\n(?!\s*(?:[-*+]|\d+[.)])\s)/g, "\n\n")
}

function parseString(raw: string): Readable {
  const text = raw.replace(/\r/g, "")
  const question = text.match(/^The question is:\s*`([^`]*)`/)?.[1] ?? ""

  if (text.includes("__node_content_start__")) {
    const nodes: GraphNode[] = []
    const re = /Node:\s*(.*)\n__node_content_start__\n([\s\S]*?)\n?__node_content_end__/g
    for (const m of text.matchAll(re)) {
      const name = readableName(m[1])
      let body = m[2].trim()
      const own = splitHeading(body, name)
      if (words(own.title) === words(name)) body = own.text
      if (words(body) === words(name)) body = ""
      if (!nodes.some((n) => n.name === name)) nodes.push({ name, text: body })
    }
    const connections = text.split(/\nConnections:\n/)[1] ?? ""
    return { kind: "context", question, nodes, facts: factsIn(connections).facts, passages: [] }
  }

  if (question) {
    // RAG and temporal context: the passages sit in backticks after the word "context".
    const body = text.match(/context[^`]*?:\s*`([\s\S]*)`\s*$/i)?.[1] ?? text.split("\n").slice(1).join("\n")
    const passages = body
      .replace(/^##\s+Relevant passages\s*$/gm, "")
      .split(/\n-{3,}\n|\n(?=# )/)
      .map((p) => p.trim())
      .filter(Boolean)
      .map((p, i) => splitHeading(p, `Passage ${i + 1}`))
    return { kind: "context", question, nodes: [], facts: factsIn(body).facts, passages }
  }

  const { facts, rest } = factsIn(text)
  return { kind: "text", prose: cleanProse(rest), facts }
}

function humanDoc(name: unknown) {
  if (typeof name !== "string" || !name) return ""
  return name.replace(/[-_]+/g, " ").replace(/^./, (c) => c.toUpperCase())
}

function parse(inner: unknown): Readable {
  if (inner == null || inner === "") return { kind: "empty" }
  if (typeof inner === "string") return parseString(inner)
  if (!Array.isArray(inner)) return { kind: "raw" }
  if (inner.length === 0) return { kind: "empty" }
  if (inner.every((v) => typeof v === "string")) return parseString((inner as string[]).join("\n\n"))
  if (inner.every((v) => Array.isArray(v))) {
    const rows = (inner as unknown[][]).map((r) => r.map((c) => (typeof c === "string" ? c : JSON.stringify(c))))
    const width = Math.max(...rows.map((r) => r.length))
    return {
      kind: "rows",
      columns: Array.from({ length: width }, (_, i) => (width === 1 ? "Value" : `Column ${i + 1}`)),
      rows,
    }
  }
  if (inner.every((v) => v && typeof v === "object" && typeof (v as { text?: unknown }).text === "string")) {
    return {
      kind: "records",
      items: (inner as Record<string, unknown>[]).map((r, i) => {
        const doc = humanDoc(r.document_name) || humanDoc(r.name)
        const own = splitHeading(String(r.text), doc || `Summary ${i + 1}`)
        return {
          title: own.title,
          text: keepLines(own.text),
          rank: i + 1,
          score: typeof r.score === "number" ? r.score : undefined,
          part: typeof r.chunk_index === "number" ? r.chunk_index + 1 : undefined,
        }
      }),
    }
  }
  return { kind: "raw" }
}

/* ------------------------------------------------------------------ views */

function FactRow({ fact }: { fact: Fact }) {
  return (
    <li className="flex flex-col gap-1 py-2.5 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-sm">
        <span className="font-medium text-title">{fact.subject}</span>
        <ArrowRightIcon className="size-3.5 shrink-0 text-faint" aria-hidden />
        <Badge variant="outline" className="shrink-0">
          {fact.relation}
        </Badge>
        <ArrowRightIcon className="size-3.5 shrink-0 text-faint" aria-hidden />
        <span className="font-medium text-title">{fact.object}</span>
      </div>
      {fact.note && <p className="text-xs text-muted-foreground">{fact.note}</p>}
    </li>
  )
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="flex flex-col gap-2">
      <h4 className="text-xs font-medium text-muted-foreground">{title}</h4>
      {children}
    </section>
  )
}

function Facts({ facts }: { facts: Fact[] }) {
  return (
    <Section title={`Graph facts (${facts.length})`}>
      <ul className="flex flex-col divide-y divide-border">
        {facts.map((f, i) => (
          <FactRow key={i} fact={f} />
        ))}
      </ul>
    </Section>
  )
}

/* Long passages show their first lines and fade out; the rest opens in place. */
function Clamped({ text }: { text: string }) {
  const ref = React.useRef<HTMLDivElement>(null)
  const [open, setOpen] = React.useState(false)
  const [long, setLong] = React.useState(false)
  React.useLayoutEffect(() => {
    const el = ref.current
    if (el) setLong(el.scrollHeight > el.clientHeight + 4)
  }, [text])
  if (!text) return null
  return (
    <div className="flex flex-col items-start gap-1">
      <div
        ref={ref}
        className={
          open ? "w-full" : `max-h-36 w-full overflow-hidden ${long ? "mask-b-from-[calc(100%-2.5rem)]" : ""}`
        }
      >
        <CitedText text={text} sources={[]} />
      </div>
      {(long || open) && (
        <Button variant="link" size="xs" className="h-auto px-0" onClick={() => setOpen(!open)}>
          {open ? "Show less" : "Show all"}
        </Button>
      )}
    </div>
  )
}

function Panel({ title, meta, children }: { title: string; meta?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-border bg-background p-3 text-sm">
      <div className="flex items-start justify-between gap-3">
        <span className="min-w-0 font-medium text-title">{title}</span>
        {meta && <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{meta}</span>}
      </div>
      {children}
    </div>
  )
}

function ReadableView({ data }: { data: Readable }) {
  switch (data.kind) {
    case "text":
      return (
        <div className="flex flex-col gap-4">
          {data.prose && (
            <div className="text-sm leading-relaxed">
              <CitedText text={data.prose} sources={[]} />
            </div>
          )}
          {data.facts.length > 0 && <Facts facts={data.facts} />}
        </div>
      )
    case "context":
      return (
        <div className="flex flex-col gap-4">
          <p className="text-xs text-muted-foreground">
            Context only: what cognee would give the model to answer the question. The model is not called.
          </p>
          {data.nodes.length > 0 && (
            <Section title={`Entities (${data.nodes.length})`}>
              <div className="flex flex-col gap-2">
                {data.nodes.map((n, i) => (
                  <Panel key={i} title={n.name}>
                    <Clamped text={n.text} />
                  </Panel>
                ))}
              </div>
            </Section>
          )}
          {data.facts.length > 0 && <Facts facts={data.facts} />}
          {data.passages.length > 0 && (
            <Section title={`Passages (${data.passages.length})`}>
              <div className="flex flex-col gap-2">
                {data.passages.map((p, i) => (
                  <Panel key={i} title={p.title}>
                    <Clamped text={p.text} />
                  </Panel>
                ))}
              </div>
            </Section>
          )}
          {data.nodes.length + data.facts.length + data.passages.length === 0 && (
            <p className="text-sm text-muted-foreground">cognee found no context for this question.</p>
          )}
        </div>
      )
    case "records":
      return (
        <div className="flex flex-col gap-2">
          {data.items.map((r, i) => (
            <Panel
              key={i}
              title={r.title}
              meta={
                <span title={r.score != null ? `cognee score ${r.score.toFixed(3)}` : undefined}>
                  {[r.part && r.part > 1 ? `Part ${r.part}` : "", `#${r.rank}`].filter(Boolean).join(" · ")}
                </span>
              }
            >
              <Clamped text={r.text} />
            </Panel>
          ))}
        </div>
      )
    case "rows":
      return (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-10 text-right">#</TableHead>
              {data.columns.map((c) => (
                <TableHead key={c}>{c}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {data.rows.map((row, i) => (
              <TableRow key={i}>
                <TableCell className="text-right text-muted-foreground tabular-nums">{i + 1}</TableCell>
                {data.columns.map((_, j) => (
                  <TableCell key={j} className="whitespace-normal [overflow-wrap:anywhere]">
                    {row[j] ?? ""}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )
    default:
      return null
  }
}

function sizeOf(data: Readable, inner: unknown) {
  switch (data.kind) {
    case "records":
      return count(data.items.length, "match", "matches")
    case "rows":
      return count(data.rows.length, "row")
    case "context":
      return [
        data.nodes.length && count(data.nodes.length, "entity", "entities"),
        data.facts.length && count(data.facts.length, "fact"),
        data.passages.length && count(data.passages.length, "passage"),
      ]
        .filter(Boolean)
        .join(" · ")
    case "text":
      if (data.facts.length) return count(data.facts.length, "graph fact")
      return data.prose.startsWith("#") ? "Report" : "Answer"
    case "raw":
      return Array.isArray(inner) ? count(inner.length, "item") : ""
    default:
      return ""
  }
}

export function ResultBlock({ block, index }: { block: Block; index: number }) {
  const { datasets } = useBrain()
  const inner = "search_result" in block ? block.search_result : block
  const data = React.useMemo(() => parse(inner), [inner])
  const [raw, setRaw] = React.useState(false)
  const rawText = typeof inner === "string" ? inner : JSON.stringify(inner, null, 2)
  const title = block.dataset_name ? datasetTitle(datasets, block.dataset_name) : `Result ${index + 1}`

  if (data.kind === "empty") {
    return (
      <div className="flex items-center gap-2 rounded-lg border border-dashed border-border px-3 py-2.5 text-sm text-muted-foreground">
        {block.dataset_name && <DeptDot name={block.dataset_name} />}
        <span className="min-w-0 truncate" title={title}>
          {title}
        </span>
        <span className="ml-auto shrink-0 text-xs">No results</span>
      </div>
    )
  }

  const showRaw = raw || data.kind === "raw"
  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="flex min-w-0 items-center gap-2">
          {block.dataset_name && <DeptDot name={block.dataset_name} />}
          <span className="min-w-0 truncate" title={title}>
            {title}
          </span>
        </CardTitle>
        <CardDescription>{sizeOf(data, inner)}</CardDescription>
        {data.kind !== "raw" && (
          <CardAction>
            <Button variant="outline" size="xs" onClick={() => setRaw(!raw)}>
              {raw ? "Show readable" : "Show raw"}
            </Button>
          </CardAction>
        )}
      </CardHeader>
      <CardContent>
        {showRaw ? (
          <CodeBlock>
            <CodeBlockHeader>
              <CodeBlockTitle>Raw cognee output</CodeBlockTitle>
              <CodeBlockActions>
                <CodeBlockCopyButton value={rawText} />
              </CodeBlockActions>
            </CodeBlockHeader>
            <CodeBlockContent wrap className="max-h-[28rem] text-xs">
              {rawText}
            </CodeBlockContent>
          </CodeBlock>
        ) : (
          <ReadableView data={data} />
        )}
      </CardContent>
    </Card>
  )
}

/*
  What an agent step got back from its tool: numbered passages ("[3] (quality/ncr-0457)" and the
  text), timeline facts, and graph facts. Shown as cards and fact rows instead of the raw prompt text.
*/
export function ToolPreview({ text }: { text: string }) {
  const { datasets } = useBrain()
  const [passagesText, ...graphParts] = text.split(/\n?Graph facts from [^:\n]+:\n/)
  const graph = graphParts.length ? parseString(graphParts.join("\n")) : null
  const graphFacts = graph?.kind === "context" || graph?.kind === "text" ? graph.facts : []
  const items: { n: string; dataset: string; label: string; body: string }[] = []
  const header = /^\[(\d+)\] \(([^)\n]+)\)[ \t]*(.*)$/gm
  const marks = [...passagesText.matchAll(header)]
  marks.forEach((m, i) => {
    const end = i + 1 < marks.length ? marks[i + 1].index : passagesText.length
    const source = m[2]
    const timeline = source.match(/^(\S+) timeline, (.+)$/)
    const [dataset, ...doc] = timeline ? [timeline[1]] : source.split("/")
    const label = timeline ? `Timeline · ${timeline[2]}` : doc.join("/") || source
    const body = (m[3] ? m[3] + "\n" : "") + passagesText.slice(m.index + m[0].length, end).trim()
    items.push({ n: m[1], dataset, label, body: body.trim() })
  })
  if (!items.length && !graphFacts.length) return <Clamped text={text} />
  return (
    <div className="flex flex-col gap-3">
      {items.length > 0 && (
        <div className="flex flex-col gap-2">
          {items.map((it) => (
            <Panel
              key={it.n}
              title={`${it.n} · ${it.label}`}
              meta={
                <span className="flex items-center gap-1.5">
                  <DeptDot name={it.dataset} />
                  {datasetTitle(datasets, it.dataset)}
                </span>
              }
            >
              <Clamped text={splitHeading(it.body, "").text} />
            </Panel>
          ))}
        </div>
      )}
      {graphFacts.length > 0 && <Facts facts={graphFacts} />}
    </div>
  )
}
