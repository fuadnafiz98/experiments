import * as React from "react"

import { apiUrl, dataSet } from "@/lib/data-switch"

/* ---------- types returned by the FastAPI backend ---------- */

export type Status = {
  ollama: {
    url: string
    chat_model: string
    embedding_model: string
    reachable: boolean
    models: string[]
    chat_model_ready: boolean
    embedding_model_ready: boolean
    error?: string
  }
  ready: boolean
  ingested: boolean
  tenant: string
  datasets: number
  documents: number
  people: number
  timeline: { episodes: number; facts: number }
  busy: boolean
  versions: Record<string, string>
  stores: Record<string, string>
  show_withheld_sources: boolean
  sample_questions: { question: string; needs: string[] }[]
}

export type Person = {
  id: string
  name: string
  email: string
  title: string
  roles: string[]
  readable: string[]
}

export type Dataset = {
  name: string
  title: string
  description: string
  id: string
  source: string
  memory_of: string | null
  readable: boolean
  roles: string[]
  documents?: number
  lancedb_path?: string
  graph_path?: string
  lancedb_tables?: string[]
}

export type DocumentInfo = { id: string; name: string; extension: string; dataset: string; size: number }

export type JobStep = { key: string; label: string; status: string; detail: string; started: number | null; finished: number | null }
export type Job = { id: string; kind: string; title: string; status: string; steps: JobStep[]; log: string[]; error: string }

export type Source = {
  n: number
  kind: "passage" | "timeline" | "document"
  dataset: string
  document: string
  text: string
  valid_at?: string | null
  invalid_at?: string | null
}

export type Withheld = { dataset: string; title: string; matching_terms: number }

export type AgentEvent =
  | { type: "access"; session_id: string; readable: string[]; not_readable: string[] }
  | { type: "step"; id: string; tool: string; args: Record<string, unknown>; status: "running" | "done"; detail?: Record<string, unknown>; sources?: Source[]; preview?: string }
  | { type: "token"; text: string }
  | { type: "reset" }
  | { type: "answer"; text: string; sources: Source[]; withheld: Withheld[]; session_id: string; qa_id: string | null; elapsed_ms: number }
  | { type: "error"; message: string }

export type GraphNode = { id: string; label: string; type: string; datasets: string[]; ontology_uri?: string | null; description?: string; degree: number }
export type GraphEdge = { source: string; target: string; label: string; datasets: string[] }
export type GraphData = { datasets: string[]; nodes: GraphNode[]; edges: GraphEdge[]; shared_entities: number; errors: Record<string, string> }

export type SearchType = { id: string; label: string; llm: boolean; about: string }
export type SearchResult = { search_type: string; query: string; searched: string[]; denied: string[]; elapsed_ms: number; error: string; results: unknown }

export type Fact = { id: string; fact: string; relation: string; dataset: string; source?: string; target?: string; valid_at: string | null; invalid_at: string | null; expired_at: string | null; created_at?: string | null }
export type Episode = { id: string; name: string; dataset: string; valid_at: string | null }

export type AccessMatrix = {
  datasets: Dataset[]
  roles: Record<string, string[]>
  direct: Record<string, string[]>
  people: { person: string; cells: Record<string, string[]> }[]
  role_definitions: Record<string, string[]>
}

export type AuditEntry = { time: string; person: string; action: string; [key: string]: unknown }

export type Ontology = {
  file: string
  triples: number
  classes: { id: string; uri: string; parents: string[]; comment: string }[]
  properties: { id: string; domain: string[]; range: string[] }[]
  individuals: { id: string; uri: string; types: string[]; links: { property: string; target: string }[] }[]
  grounding: {
    entities: number
    grounded_entities: number
    matched: Record<string, { label: string; type: string; datasets: string[] }[]>
    unmatched_examples: string[]
    classes_used: string[]
    ontology_classes: number
  }
}

/* ---------- who the interface acts as ---------- */

const PERSON_KEY = dataSet === "demo" ? "company-brain.person" : `company-brain.person.${dataSet}`
const personListeners = new Set<() => void>()
let actingPerson = localStorage.getItem(PERSON_KEY) ?? "aisha.rahman"

export function setActingPerson(id: string) {
  actingPerson = id
  localStorage.setItem(PERSON_KEY, id)
  personListeners.forEach((l) => l())
}

export function useActingPerson() {
  return React.useSyncExternalStore(
    (l) => {
      personListeners.add(l)
      return () => personListeners.delete(l)
    },
    () => actingPerson
  )
}

/* ---------- requests ---------- */

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T>(path: string, init: RequestInit & { person?: string; json?: unknown } = {}): Promise<T> {
  const headers = new Headers(init.headers)
  headers.set("x-person", init.person ?? actingPerson)
  let body = init.body
  if (init.json !== undefined) {
    headers.set("content-type", "application/json")
    body = JSON.stringify(init.json)
  }
  const response = await fetch(apiUrl(path), { ...init, headers, body })
  if (!response.ok) {
    let message = response.statusText
    try {
      const data = await response.json()
      message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)
    } catch {
      /* keep the status text */
    }
    throw new ApiError(response.status, message)
  }
  return response.json() as Promise<T>
}

/* Stream the agent's events for one question. */
export async function ask(
  person: string,
  question: string,
  history: { role: string; content: string }[],
  sessionId: string | null,
  onEvent: (event: AgentEvent) => void,
  signal?: AbortSignal
) {
  const response = await fetch(apiUrl("/api/ask"), {
    method: "POST",
    headers: { "content-type": "application/json", "x-person": person },
    body: JSON.stringify({ question, history, session_id: sessionId }),
    signal,
  })
  if (!response.ok || !response.body) {
    const text = await response.text()
    let message = text
    try {
      message = JSON.parse(text).detail ?? text
    } catch {
      /* plain text */
    }
    onEvent({ type: "error", message })
    return
  }
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ""
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split("\n\n")
    buffer = parts.pop() ?? ""
    for (const part of parts) {
      const line = part.trim()
      if (line.startsWith("data: ")) onEvent(JSON.parse(line.slice(6)) as AgentEvent)
    }
  }
}

/* A small data hook: loads on mount and when its key changes, with a reload function. */
export function useApi<T>(path: string | null, deps: unknown[] = []) {
  const person = useActingPerson()
  const [state, setState] = React.useState<{ data?: T; error?: ApiError; loading: boolean }>({ loading: !!path })
  const [tick, setTick] = React.useState(0)
  React.useEffect(() => {
    if (!path) return
    let live = true
    setState((s) => ({ ...s, loading: true }))
    api<T>(path)
      .then((data) => live && setState({ data, loading: false }))
      .catch((error: ApiError) => live && setState({ error, loading: false }))
    return () => {
      live = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, person, tick, ...deps])
  const reload = React.useCallback(() => setTick((t) => t + 1), [])
  return { ...state, reload }
}

/* Poll a job until it finishes. */
export function useJob(jobId: string | null, onDone?: (job: Job) => void) {
  const [job, setJob] = React.useState<Job | null>(null)
  const done = React.useRef(onDone)
  done.current = onDone
  React.useEffect(() => {
    if (!jobId) return
    let live = true
    let timer: number
    const poll = async () => {
      try {
        const next = await api<Job>(`/api/jobs/${jobId}`)
        if (!live) return
        setJob(next)
        if (next.status === "done" || next.status === "failed") {
          done.current?.(next)
          return
        }
      } catch {
        /* keep polling */
      }
      timer = window.setTimeout(poll, 1500)
    }
    poll()
    return () => {
      live = false
      window.clearTimeout(timer)
    }
  }, [jobId])
  return job
}

export function datasetTitle(datasets: Dataset[] | undefined, name: string) {
  return datasets?.find((d) => d.name === name)?.title ?? name.replace(/_/g, " ")
}

/* First letters of the first and last word, by grapheme so emoji and accents stay whole; suffixes like III are skipped. */
const suffixes = new Set(["jr", "jr.", "sr", "sr.", "ii", "iii", "iv"])
export function initials(name: string) {
  const first = (word: string) => {
    const seg = new Intl.Segmenter(undefined, { granularity: "grapheme" }).segment(word)[Symbol.iterator]().next()
    return seg.done ? "" : seg.value.segment
  }
  const words = name
    .split(/\s+/)
    .filter((w) => w && !suffixes.has(w.toLowerCase()))
    .filter((w) => /\p{L}/u.test(w))
  if (words.length === 0) return "?"
  const picked = words.length === 1 ? [words[0]] : [words[0], words[words.length - 1]]
  return picked.map(first).join("").toUpperCase()
}

/* "1 document", "1,284 documents": counts with the right plural and a thousands separator. */
export function count(n: number, one: string, many = `${one}s`) {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`
}

/* "quality_assurance_lead" → "Quality assurance lead", "sales_emea" → "Sales EMEA". */
const acronyms = new Set(["qa", "ip", "hr", "it", "rd", "emea", "apac", "eu", "us", "uk", "ceo", "cfo", "cto", "ehs", "hse", "rnd", "ops"])
export function roleLabel(role: string) {
  const words = role.split(/[_\-\s]+/).filter(Boolean).map((w) => (acronyms.has(w.toLowerCase()) ? w.toUpperCase() : w))
  const text = words.join(" ")
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/* Ask the experts: a person's own index ("mind") and the three company-wide indexes that pick whose minds to search. */
export type LastSearch = { ms: number; cold: boolean; at: number } | null
export type MindInfo = {
  slug: string
  name: string
  title: string
  department: string
  table: string
  rows: number
  documents: number
  datasets: string[]
  bytes: number
  state: "cold" | "warm" | "pinned"
  last: LastSearch
  can_delete?: boolean
}
export type DeletedMind = { slug: string; name: string; title: string; by: string; at: number }
export type MetaIndex = { key: string; label: string; fusion: string; table?: string; rows?: number; bytes?: number; state: string; last: LastSearch }
export type MindStats = {
  ready: boolean
  uri: string
  embedding_model: string
  built: number | null
  cache_capacity: number
  minds: MindInfo[]
  meta: MetaIndex[]
  histogram: { range: string; min: number; max: number; count: number }[]
  warm: number
  median_documents: number
  bytes: number
  skipped_directory_docs: string[]
  deleted: DeletedMind[]
  needs_rebuild: boolean
  can_restore?: boolean
  building?: boolean
  stale?: { added: number; changed: number; removed: number }
}
type Percentiles = { p50: number; p95: number; p99: number; n: number }
export type ScaleReport = {
  ran_at: string
  machine: string
  lancedb: string
  dims: number
  minds: number
  documents: number
  median_documents: number
  largest_mind: number
  histogram: { range: string; count: number }[]
  meta_rows: number
  build_seconds: number
  create_ms: Percentiles
  bytes_total: number
  bytes_small_mind_median: number
  bytes_one_row_mind?: number
  cold_disk?: boolean
  bytes_meta: number
  meta_hybrid_ms: Percentiles
  mind_cold_ms: Percentiles
  mind_warm_ms: Percentiles
  fanout8_ms: Percentiles
  note: string
}
export type LegHit = {
  mind: string
  name: string
  rank: number
  rows: number
  score: number
  keyword: boolean
  title: string
  doc: string
  dataset: string
  kind: string
  text: string
}
export type Leg = { key: string; label: string; fusion: string; weight: number; ms: number; cold: boolean; rows: number; hits: LegHit[] }
export type Grounding = {
  cited: number[]
  invalid: number[]
  uncited_sentences: string[]
  sentences: number
  people: { mind: string; name: string; passages: number[] }[]
  grounded: boolean
}
export type EvalReport = {
  ran_at: string
  questions: number
  found_first: number
  found_top4: number
  mrr: number
  passage_recall: number
  per_index_top4: Record<string, number>
  declined: string
  misses: { q: string; expect: string[]; chosen: string[] }[]
  models?: { chat?: string; embedding?: string; server?: string }
  baseline?: { label: string; found_first: number; found_top4: number; mrr: number }
  note?: string
}
export type Candidate = {
  mind: string
  name: string
  title: string
  department: string
  documents: number
  score: number
  ranks: Record<string, number>
  position: number
  chosen: boolean
}
export type MindPassage = { text: string; title: string; doc: string; dataset: string; kind: string; score: number }
export type FanOut = {
  mind: string
  name: string
  title: string
  department: string
  documents: number
  ms: number
  cold: boolean
  passages: MindPassage[]
  withheld: { dataset: string; count: number }[]
}
export type ExpertPassage = MindPassage & { n: number; mind: string; name: string; fused: number }
export type ExpertResult = {
  question: string
  legs: Leg[]
  candidates: Candidate[]
  fanout: FanOut[]
  passages: ExpertPassage[]
  answer: string
  grounding: Grounding | null
  covered: boolean
  matched_terms: string[]
  timings: Record<string, number>
  readable: string[]
}

/* 1,116,534 → "1.1 MB". */
export function bytes(n: number) {
  if (n < 1024) return `${n} B`
  const units = ["KB", "MB", "GB", "TB"]
  let v = n / 1024
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${v.toLocaleString(undefined, { maximumFractionDigits: v < 10 ? 1 : 0 })} ${units[i]}`
}

/* 12.345 → "12 ms", 0.42 → "0.4 ms", 1834 → "1.8 s". */
export function ms(n: number) {
  if (n >= 1000) return `${(n / 1000).toLocaleString(undefined, { maximumFractionDigits: 1 })} s`
  return `${n.toLocaleString(undefined, { maximumFractionDigits: n < 10 ? 1 : 0 })} ms`
}
