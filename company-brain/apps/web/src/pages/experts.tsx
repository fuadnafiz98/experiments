import * as React from "react"

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@workspace/ui/components/alert-dialog"
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardAction, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Field, FieldDescription, FieldLabel } from "@workspace/ui/components/field"
import {
  ArrowRightIcon,
  CircleCheckIcon,
  CircleXIcon,
  EyeIcon,
  InfoIcon,
  RefreshIcon,
  TriangleAlertIcon,
} from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Progress } from "@workspace/ui/components/progress"
import { Spinner } from "@workspace/ui/components/spinner"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { Textarea } from "@workspace/ui/components/textarea"
import { toast } from "@workspace/ui/components/toast"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"
import { cn } from "@workspace/ui/lib/utils"

import { CitedText, DeptDot, JobProgress, NeedsSetup, useReady } from "@/components/brain-ui"
import { Page } from "@/components/site-header"
import { TableFade } from "@/components/table-fade"
import {
  api,
  bytes,
  count,
  datasetTitle,
  initials,
  ms,
  useApi,
  useJob,
  type ExpertPassage,
  type EvalReport,
  type ExpertResult,
  type Grounding,
  type FanOut,
  type Job,
  type LastSearch,
  type MindInfo,
  type MindStats,
  type ScaleReport,
  type Source,
} from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { enter } from "@/lib/motion"

const SAMPLES = [
  "Who knows why the NV-7A plate had porosity, and what fixed it?",
  "Who should I talk to about yttria supply risk for Helios Turbines?",
  "Who can explain the penalty after the ECN-118 supplier switch?",
  "What do our people know about argon alarms during casting?",
]

const LEG_SHORT: Record<string, string> = {
  content: "Content",
  people: "People",
  work: "Work",
}
const LEG_LABEL: Record<string, string> = {
  content: "Content and themes",
  people: "People and bios",
  work: "Work history",
}

export function ExpertsPage() {
  const ready = useReady()
  const { data: stats, error: statsError, reload } = useApi<MindStats>(ready ? "/api/minds" : null)
  const [tab, setTab] = React.useState("ask")

  if (!ready) {
    return (
      <Page title="Ask the experts">
        <NeedsSetup />
      </Page>
    )
  }

  return (
    <Page
      wide
      title="Ask the experts"
      description="Every person has their own small LanceDB index of what they know. A question first searches three company-wide indexes to find the right people, then searches each of their indexes in parallel. Only departments you can read are searched."
    >
      {statsError && <ErrorNote className="mb-4" message={`Could not read the expert index: ${statsError.message}`} />}
      {stats?.needs_rebuild && (
        <ErrorNote
          className="mb-4"
          message={`The expert index was built with a different embedding model than ${stats.embedding_model}. Rebuild it on the Indexes and storage tab before asking.`}
        />
      )}
      <Tabs
        value={tab}
        onValueChange={(v) => {
          setTab(String(v))
          reload()
        }}
      >
        <TabsList>
          <TabsTrigger value="ask">Ask</TabsTrigger>
          <TabsTrigger value="storage">Indexes and storage</TabsTrigger>
        </TabsList>
        <TabsContent value="ask" className="pt-4">
          {stats && !stats.ready ? <BuildFirst onBuilt={reload} /> : <AskExperts onSearched={reload} />}
        </TabsContent>
        <TabsContent value="storage" className="pt-4">
          {stats && !stats.ready ? (
            <BuildFirst onBuilt={reload} />
          ) : stats ? (
            <Storage stats={stats} reload={reload} />
          ) : statsError ? null : (
            <Loading />
          )}
        </TabsContent>
      </Tabs>
    </Page>
  )
}

function ErrorNote({ message, className }: { message: string; className?: string }) {
  return (
    <Alert variant="destructive" className={className}>
      <CircleXIcon />
      <AlertDescription className="[overflow-wrap:anywhere]">{message}</AlertDescription>
    </Alert>
  )
}

function Loading() {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-muted-foreground">
      <Spinner /> Loading…
    </div>
  )
}

function BuildFirst({ onBuilt }: { onBuilt: () => void }) {
  const [jobId, setJobId] = React.useState<string | null>(null)
  const [error, setError] = React.useState("")
  const job = useJob(jobId, (j) => j.status === "done" && onBuilt())
  return (
    <Card className="max-w-2xl">
      <CardHeader>
        <CardTitle>Build the expert index</CardTitle>
        <CardDescription>
          Creates one LanceDB table per person from corpus/minds.yaml and every document that names them, then the three company-wide
          indexes. It takes under a minute.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {job && <JobProgress job={job} />}
        {error && <ErrorNote message={error} />}
      </CardContent>
      <CardFooter>
        <Button
          disabled={!!job && job.status !== "failed" && job.status !== "done"}
          onClick={async () => {
            setError("")
            try {
              setJobId(
                (
                  await api<Job>("/api/minds/build", {
                    method: "POST",
                    json: {},
                  })
                ).id
              )
            } catch (e) {
              setError((e as Error).message)
            }
          }}
        >
          Build the expert index
        </Button>
      </CardFooter>
    </Card>
  )
}

/* ------------------------------------------------------------------ ask */

function AskExperts({ onSearched }: { onSearched: () => void }) {
  const { me } = useBrain()
  const [question, setQuestion] = React.useState(SAMPLES[0])
  const [people, setPeople] = React.useState(4)
  const [running, setRunning] = React.useState(false)
  const [error, setError] = React.useState("")
  const [result, setResult] = React.useState<ExpertResult | null>(null)
  const request = React.useRef(0)
  const answerRef = React.useRef<HTMLDivElement>(null)

  const run = async (q = question) => {
    const id = ++request.current
    setRunning(true)
    setError("")
    try {
      const r = await api<ExpertResult>("/api/minds/search", {
        method: "POST",
        json: { question: q, candidates: people },
      })
      if (id !== request.current) return
      setResult(r)
      onSearched()
      // On a phone the answer is below the question card; bring it into view.
      if (window.matchMedia("(max-width: 1023px)").matches) {
        requestAnimationFrame(() => answerRef.current?.scrollIntoView({ block: "start" }))
      }
    } catch (e) {
      if (id === request.current) setError((e as Error).message)
    } finally {
      if (id === request.current) setRunning(false)
    }
  }

  // A new acting person sees different departments, so an old result, or one still on its way, would mislead.
  const lastPerson = React.useRef(me?.id)
  React.useEffect(() => {
    // The first load of the acting person is not a switch.
    if (lastPerson.current === undefined || lastPerson.current === me?.id) {
      lastPerson.current = me?.id
      return
    }
    lastPerson.current = me?.id
    request.current++
    setResult(null)
    setRunning(false)
    setError("")
  }, [me?.id])

  return (
    <div className="grid gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
      <Card className="self-start lg:sticky lg:top-6">
        <CardHeader>
          <CardTitle>Question</CardTitle>
          <CardDescription>Asked as {me?.name ?? "the administrator"}.</CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <Field>
            <FieldLabel htmlFor="experts-question">Question</FieldLabel>
            <Textarea
              id="experts-question"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && (e.metaKey || e.ctrlKey) && question.trim()) run()
              }}
              rows={3}
            />
          </Field>
          <div className="flex flex-col gap-1">
            <span className="text-xs text-muted-foreground">Try one of these</span>
            {SAMPLES.map((s) => (
              <Button
                key={s}
                variant="ghost"
                size="sm"
                className="h-auto justify-start py-1.5 text-left font-normal whitespace-normal text-muted-foreground"
                onClick={() => {
                  setQuestion(s)
                  run(s)
                }}
                disabled={running}
              >
                {s}
              </Button>
            ))}
          </div>
          <Field>
            <FieldLabel htmlFor="experts-people">People to search</FieldLabel>
            <Input
              id="experts-people"
              type="number"
              min={1}
              max={8}
              value={people}
              onChange={(e) => setPeople(Math.min(8, Math.max(1, Number(e.target.value) || 1)))}
            />
            <FieldDescription>How many of the best-matching people have their own index searched.</FieldDescription>
          </Field>
          <Button onClick={() => run()} disabled={running || !question.trim()}>
            {running ? <Spinner /> : <ArrowRightIcon />} Find experts
          </Button>
        </CardContent>
      </Card>

      <div ref={answerRef} className="flex min-w-0 scroll-mt-4 flex-col gap-4">
        {error && <ErrorNote message={error} />}
        {!result && !error && <HowItWorks running={running} />}
        {result && <ExpertAnswer result={result} />}
        {result && <StepOne result={result} />}
        {result && <StepTwo result={result} />}
      </div>
    </div>
  )
}

function HowItWorks({ running }: { running: boolean }) {
  const steps = [
    [
      "Find the people",
      "Three hybrid searches run in parallel on company-wide indexes: content and themes, people and bios, and work history. Reciprocal rank fusion merges the people they point to.",
    ],
    [
      "Search what they know",
      "Each chosen person's own index is searched in parallel, with the same vector and keyword search, filtered to departments you can read.",
    ],
    [
      "Rerank and answer",
      "All passages are reranked together by meaning, shared words and how well the person matched. The local model answers with citations.",
    ],
  ]
  return (
    <Card>
      <CardHeader>
        <CardTitle>{running ? "Searching…" : "How it works"}</CardTitle>
      </CardHeader>
      <CardContent>
        <ol className="grid gap-3 md:grid-cols-3">
          {steps.map(([title, text], i) => (
            <li key={title} className="flex flex-col gap-1.5 rounded-lg border border-border bg-background p-3 text-sm">
              <span className="flex items-center gap-2 font-medium">
                <span className="flex size-5 shrink-0 items-center justify-center rounded-full bg-info-muted text-xs tabular-nums text-info">
                  {i + 1}
                </span>
                {title}
              </span>
              <span className="text-muted-foreground">{text}</span>
            </li>
          ))}
        </ol>
      </CardContent>
    </Card>
  )
}

const TIMING_LABELS: [string, string][] = [
  ["embed", "Embed question"],
  ["indexes", "Company indexes"],
  ["minds", "Personal indexes"],
  ["rerank", "Rerank"],
  ["answer", "Answer"],
]

function ExpertAnswer({ result }: { result: ExpertResult }) {
  const sources: Source[] = result.passages.map((p) => ({
    n: p.n,
    kind: "passage",
    dataset: p.dataset,
    document: p.doc,
    text: p.text,
  }))
  return (
    <Card className={enter}>
      <CardHeader>
        <CardTitle>Answer</CardTitle>
        <CardDescription className="flex flex-wrap gap-x-3 gap-y-1 tabular-nums">
          {TIMING_LABELS.filter(([k]) => result.timings[k] != null).map(([k, label]) => (
            <span key={k}>
              {label} {ms(result.timings[k])}
            </span>
          ))}
          <span className="font-medium text-foreground">Total {ms(result.timings.total)}</span>
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {result.answer ? (
          <>
            <CitedText text={result.answer} sources={sources} />
            {result.grounding && <GroundingNote grounding={result.grounding} />}
          </>
        ) : !result.covered && result.passages.length > 0 ? (
          <p className="text-sm text-muted-foreground">
            The passages you can read do not mention the topic of this question, so the model was not asked. Try naming a product, customer,
            process or document.
          </p>
        ) : result.passages.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {result.readable.length === 0
              ? "You cannot read any department, so nothing was searched."
              : "None of the people found have passages you can read for this question."}
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">The local model returned an empty answer. The passages it was given are below.</p>
        )}
        {result.passages.length > 0 && result.covered && (
          <div className="grid gap-2 md:grid-cols-2">
            {result.passages.map((p) => (
              <PassageCard key={p.n} passage={p} />
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function GroundingNote({ grounding }: { grounding: Grounding }) {
  const notes: string[] = []
  if (grounding.uncited_sentences.length > 0)
    notes.push(
      `${grounding.uncited_sentences.length} of ${count(grounding.sentences, "sentence")} ${grounding.uncited_sentences.length === 1 ? "cites" : "cite"} no passage`
    )
  if (grounding.invalid.length > 0)
    notes.push(
      `${count(grounding.invalid.length, "citation")} to passages that do not exist ${grounding.invalid.length === 1 ? "was" : "were"} removed`
    )
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-border bg-background p-3 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        {grounding.grounded ? (
          <Badge variant="secondary">
            <CircleCheckIcon /> Every sentence cites a passage
          </Badge>
        ) : (
          <Badge variant="outline">
            <TriangleAlertIcon /> Not fully backed by passages
          </Badge>
        )}
        {notes.length > 0 && <span className="text-xs text-muted-foreground">{notes.join(". ")}.</span>}
      </div>
      {grounding.people.length > 0 ? (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <span className="text-xs text-muted-foreground">Drew on</span>
          {grounding.people.map((p) => (
            <span key={p.mind} className="flex min-w-0 items-center gap-1.5">
              <PersonMark name={p.name} />
              <span className="min-w-0 truncate">{p.name}</span>
              <span className="text-xs tabular-nums text-muted-foreground">{p.passages.map((n) => `[${n}]`).join("")}</span>
            </span>
          ))}
        </div>
      ) : (
        <span className="text-xs text-muted-foreground">The answer cites no passage, so it may not come from anyone's knowledge.</span>
      )}
    </div>
  )
}

function PassageCard({ passage }: { passage: ExpertPassage }) {
  const { datasets } = useBrain()
  return (
    <div
      id={`source-${passage.n}`}
      className="flex min-w-0 flex-col gap-1.5 rounded-lg border border-border bg-background p-3 text-sm shadow-tactile-soft"
    >
      <div className="flex min-w-0 items-center gap-2">
        <Badge variant="outline" className="border-info/30 bg-info-muted text-info tabular-nums">
          {passage.n}
        </Badge>
        <span className="min-w-0 truncate font-medium">{passage.name}</span>
      </div>
      <div className="flex min-w-0 items-center gap-1.5 text-muted-foreground">
        <DeptDot name={passage.dataset} />
        <span className="min-w-0 truncate" title={`${datasetTitle(datasets, passage.dataset)} · ${passage.title}`}>
          {datasetTitle(datasets, passage.dataset)} · {passage.kind === "note" ? `Note: ${passage.title}` : passage.title}
        </span>
      </div>
      <p className="line-clamp-4 text-muted-foreground [overflow-wrap:anywhere]">{plain(passage.text)}</p>
    </div>
  )
}

/* Passages are raw document text: drop Markdown marks, and read table rows as "a · b · c". */
function plain(text: string) {
  return text
    .replace(/^[ \t]*\|?([ \t]*:?-{3,}:?[ \t]*\|)+[ \t]*:?-*:?[ \t]*$/gm, "")
    .replace(
      /^[ \t]*\|(.*)\|[ \t]*$/gm,
      (_, row: string) =>
        row
          .split("|")
          .map((c) => c.trim())
          .filter(Boolean)
          .join(" · ") + "."
    )
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/\*\*|__/g, "")
    .replace(/^\s*[-*]\s+/gm, "")
    .replace(/\s+/g, " ")
    .trim()
}

function PersonMark({ name, chosen = true }: { name: string; chosen?: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "flex size-7 shrink-0 items-center justify-center rounded-full text-xs font-medium",
        chosen ? "bg-info-muted text-info" : "bg-muted text-muted-foreground"
      )}
    >
      {initials(name.replace(/^Dr\.\s+/, ""))}
    </span>
  )
}

function StepOne({ result }: { result: ExpertResult }) {
  const names = Object.fromEntries(result.candidates.map((c) => [c.mind, c.name]))
  return (
    <Card className={enter}>
      <CardHeader>
        <CardTitle>Step 1 · Find the people</CardTitle>
        <CardDescription>
          Three company-wide indexes, searched at the same time with vector and keyword search. Each list shows the people its best passages
          belong to.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="grid gap-3 md:grid-cols-3">
          {result.legs.map((leg) => (
            <div key={leg.key} className="flex min-w-0 flex-col gap-2 rounded-lg border border-border bg-background p-3 text-sm">
              <div className="flex items-baseline justify-between gap-2">
                <span className="font-medium">{leg.label}</span>
                <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{ms(leg.ms)}</span>
              </div>
              <span className="text-xs text-muted-foreground">
                {leg.fusion}. {count(leg.rows, "row")}, {count(leg.hits.length, "person", "people")}
                {leg.weight !== 1 ? `, counts ${Math.round(leg.weight * 100)}%` : ""}
              </span>
              <ol className="flex flex-col gap-1.5">
                {leg.hits.slice(0, 5).map((h) => (
                  <li key={h.mind} className="flex min-w-0 items-start gap-2">
                    <span className="w-4 shrink-0 text-right text-xs tabular-nums text-muted-foreground">{h.rank}</span>
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate">{h.name || names[h.mind] || h.mind}</span>
                      <span className="truncate text-xs text-muted-foreground" title={plain(h.text)}>
                        {h.keyword ? h.title : `Meaning only · ${h.title}`}
                      </span>
                    </span>
                  </li>
                ))}
                {leg.hits.length === 0 && <li className="text-muted-foreground">No matches you can read</li>}
              </ol>
            </div>
          ))}
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium">Merged with reciprocal rank fusion</span>
          <TableFade>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-44">Person</TableHead>
                  {result.legs.map((l) => (
                    <TableHead key={l.key} className="text-right">
                      {LEG_SHORT[l.key] ?? l.label}
                    </TableHead>
                  ))}
                  <TableHead className="text-right">Score</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {result.candidates.slice(0, 8).map((c) => (
                  <TableRow key={c.mind}>
                    <TableCell>
                      <span className="flex min-w-0 items-center gap-2">
                        <PersonMark name={c.name} chosen={c.chosen} />
                        <span className="flex min-w-0 flex-col">
                          <span className="truncate font-medium">{c.name}</span>
                          <span className="truncate text-xs text-muted-foreground">{c.title}</span>
                        </span>
                      </span>
                    </TableCell>
                    {result.legs.map((l) => (
                      <TableCell key={l.key} className="text-right tabular-nums text-muted-foreground">
                        {c.ranks[l.key] ?? "–"}
                      </TableCell>
                    ))}
                    <TableCell className="text-right tabular-nums">{c.score.toFixed(4)}</TableCell>
                    <TableCell className="text-right">
                      {c.chosen ? (
                        <Badge variant="outline" className="border-info/30 bg-info-muted text-info">
                          Searched
                        </Badge>
                      ) : (
                        <span className="text-xs text-muted-foreground">Not searched</span>
                      )}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </TableFade>
          <p className="text-xs text-muted-foreground">
            Columns show each person's position in that index, ranked by their best three passages. Score adds weight / (60 + position) over
            the three indexes; a match on meaning alone, with no shared words, counts 30%.
          </p>
        </div>
      </CardContent>
    </Card>
  )
}

function StepTwo({ result }: { result: ExpertResult }) {
  return (
    <Card className={enter}>
      <CardHeader>
        <CardTitle>Step 2 · Search what they know</CardTitle>
        <CardDescription>
          Each person's own index, searched in parallel in {ms(result.timings.minds)}. An index that was not loaded is read from disk on
          first use.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3 md:grid-cols-2">
        {result.fanout.map((f) => (
          <MindResult key={f.mind} mind={f} />
        ))}
      </CardContent>
    </Card>
  )
}

function MindResult({ mind }: { mind: FanOut }) {
  const { datasets } = useBrain()
  return (
    <div className="flex min-w-0 flex-col gap-2 rounded-lg border border-border bg-background p-3 text-sm">
      <div className="flex min-w-0 items-start gap-2">
        <PersonMark name={mind.name} />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className="truncate font-medium">{mind.name}</span>
          <span className="truncate text-xs text-muted-foreground" title={mind.title}>
            {mind.title}
          </span>
        </span>
        <LoadBadge cold={mind.cold} />
      </div>
      <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs tabular-nums text-muted-foreground">
        <span>{ms(mind.ms)}</span>
        <span>{count(mind.documents, "document")} in this index</span>
        <span>{count(mind.passages.length, "passage")} you can read</span>
      </div>
      {mind.passages.length > 0 && (
        <ul className="flex flex-col gap-1">
          {mind.passages.map((p, i) => (
            <li key={i} className="flex min-w-0 items-center gap-1.5">
              <DeptDot name={p.dataset} />
              <span className="min-w-0 truncate" title={plain(p.text)}>
                {p.kind === "note" ? `Note: ${p.title}` : p.title}
              </span>
            </li>
          ))}
        </ul>
      )}
      {mind.withheld.length > 0 && (
        <div className="flex items-start gap-1.5 rounded-md bg-warning-muted px-2 py-1.5 text-xs">
          <EyeIcon className="mt-0.5 size-3.5 shrink-0 text-warning" />
          <span>
            This index also holds{" "}
            {mind.withheld.map((w) => `${count(w.count, "passage")} from ${datasetTitle(datasets, w.dataset)}`).join(", ")}. You cannot read{" "}
            {mind.withheld.length === 1 ? "that department" : "those departments"}, so{" "}
            {mind.withheld.length === 1 && mind.withheld[0].count === 1 ? "it was" : "they were"} not searched.
          </span>
        </div>
      )}
    </div>
  )
}

function LoadBadge({ cold, pinned }: { cold?: boolean; pinned?: boolean }) {
  if (pinned)
    return (
      <Badge variant="outline" className="shrink-0 border-info/30 bg-info-muted text-info">
        Always loaded
      </Badge>
    )
  return cold ? (
    <Badge variant="outline" className="shrink-0">
      Read from disk
    </Badge>
  ) : (
    <Badge variant="secondary" className="shrink-0">
      Already loaded
    </Badge>
  )
}

/* -------------------------------------------------------------- storage */

function Storage({ stats, reload }: { stats: MindStats; reload: () => void }) {
  const { data: scale } = useApi<ScaleReport | Record<string, never>>("/api/minds/scale")
  const [jobId, setJobId] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState("")
  const [message, setMessage] = React.useState<{
    text: string
    error?: boolean
  } | null>(null)
  const job = useJob(jobId, (j) => {
    reload()
    toast.add(
      j.status === "done"
        ? { title: `${j.title}: done`, type: "success" }
        : {
            title: `${j.title} failed`,
            description: j.error || undefined,
            type: "error",
          }
    )
  })
  const building = (!!job && job.status !== "done" && job.status !== "failed") || !!stats.building

  const act = async (key: string, fn: () => Promise<string>) => {
    setBusy(key)
    setMessage(null)
    try {
      toast.add({ title: await fn(), type: "success" })
      reload()
    } catch (e) {
      setMessage({ text: (e as Error).message, error: true })
      toast.add({ title: (e as Error).message, type: "error" })
    } finally {
      setBusy("")
    }
  }
  const startJob = async (path: string) => {
    setMessage(null)
    try {
      const started = await api<Job>(path, { method: "POST", json: {} })
      setJobId(started.id)
      toast.add({ title: `${started.title} started`, type: "loading" })
    } catch (e) {
      setMessage({ text: (e as Error).message, error: true })
      toast.add({ title: (e as Error).message, type: "error" })
    }
  }

  const report = scale && "minds" in scale ? (scale as ScaleReport) : null
  const { data: evalData } = useApi<EvalReport | Record<string, never>>("/api/minds/eval")
  const quality = evalData && "mrr" in evalData ? (evalData as EvalReport) : null
  const stale = stats.stale ? stats.stale.added + stats.stale.changed + stats.stale.removed : 0

  return (
    <div className="flex flex-col gap-4">
      {stale > 0 && (
        <Alert>
          <InfoIcon />
          <AlertTitle>{count(stale, "document")} not in the expert index yet</AlertTitle>
          <AlertDescription>
            {[
              stats.stale!.added && `${stats.stale!.added} added`,
              stats.stale!.changed && `${stats.stale!.changed} changed`,
              stats.stale!.removed && `${stats.stale!.removed} removed`,
            ]
              .filter(Boolean)
              .join(", ")}
            . Updating reads and embeds only these documents and rewrites only the people they name.
            <div className="mt-2">
              <Button size="sm" variant="outline" disabled={!!busy || building} onClick={() => startJob("/api/minds/update")}>
                <RefreshIcon /> Update the expert index
              </Button>
            </div>
          </AlertDescription>
        </Alert>
      )}
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,13rem),1fr))] gap-3">
        <Stat
          label="People with an index"
          value={stats.minds.length.toLocaleString()}
          note={`median ${count(stats.median_documents, "document")} each`}
        />
        <Stat
          label="Loaded now"
          value={`${stats.warm} of ${stats.minds.length}`}
          note={`room for ${stats.cache_capacity}; the rest stay on disk`}
        />
        <Stat label="On disk" value={bytes(stats.bytes)} note="all personal and company indexes" />
        <Stat label="Embedding model" value={stats.embedding_model} note="run by Ollama, with search and passage prefixes" small />
      </div>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Documents per person</CardTitle>
            <CardDescription>Most indexes are tiny. They cost only disk until someone asks that person.</CardDescription>
          </CardHeader>
          <CardContent>
            <Histogram rows={stats.histogram.filter((h) => h.max <= 10_000)} />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Company-wide indexes</CardTitle>
            <CardDescription>Searched for every question, so they stay loaded.</CardDescription>
          </CardHeader>
          <CardContent>
            <TableFade>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Index</TableHead>
                    <TableHead className="text-right">Rows</TableHead>
                    <TableHead className="text-right">Size</TableHead>
                    <TableHead className="text-right">Last search</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {stats.meta.map((m) => (
                    <TableRow key={m.key}>
                      <TableCell>
                        <span className="flex flex-col">
                          <span className="font-medium">{m.label}</span>
                          <span className="text-xs text-muted-foreground">{m.fusion}</span>
                        </span>
                      </TableCell>
                      <TableCell className="text-right tabular-nums">{(m.rows ?? 0).toLocaleString()}</TableCell>
                      <TableCell className="text-right tabular-nums">{bytes(m.bytes ?? 0)}</TableCell>
                      <TableCell className="text-right tabular-nums text-muted-foreground">{lastLabel(m.last)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </TableFade>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="max-sm:has-data-[slot=card-action]:grid-cols-1">
          <CardTitle>Personal indexes</CardTitle>
          <CardDescription>
            One LanceDB table per person in {stats.uri.includes("://") ? "object storage" : "a local folder"}. Unload them all, then ask a
            question to see the first-search cost.
          </CardDescription>
          <CardAction className="flex flex-wrap gap-2 max-sm:col-start-1 max-sm:row-span-1 max-sm:row-start-3 max-sm:justify-self-start max-sm:pt-2">
            <Button
              variant="outline"
              size="sm"
              disabled={!!busy || building}
              onClick={() =>
                act("cool", async () => {
                  const r = await api<{ cooled: number }>("/api/minds/cool", {
                    method: "POST",
                    json: {},
                  })
                  return `Unloaded ${count(r.cooled, "index", "indexes")}.`
                })
              }
            >
              Unload all
            </Button>
            <Button variant="outline" size="sm" disabled={!!busy || building} onClick={() => startJob("/api/minds/build")}>
              <RefreshIcon /> Rebuild
            </Button>
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          {job && job.status !== "done" && <JobProgress job={job} />}
          {message &&
            (message.error ? <ErrorNote message={message.text} /> : <p className="text-sm text-muted-foreground">{message.text}</p>)}
          <TableFade>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-52">Person</TableHead>
                  <TableHead className="text-right">Documents</TableHead>
                  <TableHead>Departments</TableHead>
                  <TableHead className="text-right">Size</TableHead>
                  <TableHead>State</TableHead>
                  <TableHead className="text-right">Last search</TableHead>
                  <TableHead />
                </TableRow>
              </TableHeader>
              <TableBody>
                {stats.minds.map((m) => (
                  <MindRow key={m.slug} mind={m} busy={!!busy || building} act={act} />
                ))}
              </TableBody>
            </Table>
          </TableFade>
          {stats.deleted.length > 0 && (
            <div className="flex flex-col gap-2 rounded-lg border border-border bg-background p-3 text-sm">
              <span className="font-medium">Deleted</span>
              <span className="text-xs text-muted-foreground">Rebuilds leave these people out until an executive restores them.</span>
              <ul className="flex flex-col gap-1.5">
                {stats.deleted.map((d) => (
                  <li key={d.slug} className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                    <span className="flex min-w-0 flex-col">
                      <span className="truncate">{d.name}</span>
                      <span className="text-xs text-muted-foreground">
                        Deleted{" "}
                        {new Date(d.at * 1000).toLocaleString(undefined, {
                          month: "short",
                          day: "numeric",
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                      </span>
                    </span>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={!stats.can_restore || !!busy || building}
                      title={stats.can_restore ? undefined : "Only an executive can restore an index."}
                      onClick={() => startJob(`/api/minds/${d.slug}/restore`)}
                    >
                      {building ? (
                        <>
                          <Spinner /> Rebuilding
                        </>
                      ) : (
                        "Restore"
                      )}
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {stats.skipped_directory_docs.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Left out of every person's index because they name almost everyone: {stats.skipped_directory_docs.join(", ")}.
            </p>
          )}
        </CardContent>
      </Card>

      {quality && <QualityCard report={quality} />}
      {report && <ScaleCard report={report} />}
    </div>
  )
}

function lastLabel(last: LastSearch) {
  return last ? `${ms(last.ms)}${last.cold ? ", from disk" : ""}` : "–"
}

function MindRow({ mind, busy, act }: { mind: MindInfo; busy: boolean; act: (key: string, fn: () => Promise<string>) => void }) {
  const { datasets } = useBrain()
  return (
    <TableRow>
      <TableCell>
        <span className="flex min-w-0 items-center gap-2">
          <PersonMark name={mind.name} chosen={mind.state !== "cold"} />
          <span className="flex min-w-0 flex-col">
            <span className="truncate font-medium">{mind.name}</span>
            <span className="truncate text-xs text-muted-foreground">{mind.title}</span>
          </span>
        </span>
      </TableCell>
      <TableCell className="text-right tabular-nums">{mind.documents.toLocaleString()}</TableCell>
      <TableCell>
        <span className="flex items-center gap-1">
          {mind.datasets.map((d) => (
            <Tooltip key={d}>
              <TooltipTrigger render={<span className="flex size-4 items-center justify-center" />}>
                <DeptDot name={d} />
                <span className="sr-only">{datasetTitle(datasets, d)}</span>
              </TooltipTrigger>
              <TooltipContent>{datasetTitle(datasets, d)}</TooltipContent>
            </Tooltip>
          ))}
        </span>
      </TableCell>
      <TableCell className="text-right tabular-nums">{bytes(mind.bytes)}</TableCell>
      <TableCell>
        {mind.state === "cold" ? <span className="text-muted-foreground">On disk</span> : <Badge variant="secondary">Loaded</Badge>}
      </TableCell>
      <TableCell className="text-right tabular-nums text-muted-foreground">{lastLabel(mind.last)}</TableCell>
      <TableCell>
        <span className="flex justify-end gap-1">
          <Button
            variant="ghost"
            size="sm"
            disabled={busy}
            onClick={() =>
              act(`warm-${mind.slug}`, async () => {
                const r = await api<{ cold: boolean; ms: number }>(`/api/minds/${mind.slug}/warm`, { method: "POST", json: {} })
                return `${mind.name}: ${r.cold ? "loaded from disk" : "already loaded"} in ${ms(r.ms)}.`
              })
            }
          >
            Load
          </Button>
          <AlertDialog>
            <AlertDialogTrigger
              render={
                <Button
                  variant="ghost"
                  size="sm"
                  disabled={busy || !mind.can_delete}
                  title={mind.can_delete ? undefined : "Only the person or an executive can delete this index."}
                  className="text-destructive"
                />
              }
            >
              Delete
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete {mind.name}'s index?</AlertDialogTitle>
                <AlertDialogDescription>
                  This removes their own index, their notes, and their profile, themes and work history rows from the company-wide indexes,
                  and erases them from disk. Company documents that mention them stay in their departments and in other people's indexes.
                  Rebuilds leave them out until an executive restores them. The delete is written to the audit log.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction
                  variant="destructive"
                  onClick={() =>
                    act(`delete-${mind.slug}`, async () => {
                      const r = await api<{ index_rows_removed: number }>(`/api/minds/${mind.slug}`, { method: "DELETE" })
                      return `Deleted ${mind.name}'s index and ${count(r.index_rows_removed, "row")} about them in the company-wide indexes.`
                    })
                  }
                >
                  Delete
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </span>
      </TableCell>
    </TableRow>
  )
}

function Stat({ label, value, note, small }: { label: string; value: string; note: string; small?: boolean }) {
  return (
    <Card size="sm">
      <CardContent className="flex flex-col gap-1">
        <span className="text-muted-foreground">{label}</span>
        <span className={cn("font-semibold text-title tabular-nums [overflow-wrap:anywhere]", small ? "text-base leading-8" : "text-2xl")}>
          {value}
        </span>
        <span className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{note}</span>
      </CardContent>
    </Card>
  )
}

function Histogram({ rows }: { rows: { range: string; count: number }[] }) {
  const max = Math.max(1, ...rows.map((r) => r.count))
  return (
    <div className="flex flex-col gap-2">
      {rows.map((r) => (
        <div key={r.range} className="grid grid-cols-[6.5rem_minmax(0,1fr)_4.5rem] items-center gap-3 text-sm">
          <span className="text-right tabular-nums text-muted-foreground">{r.range}</span>
          <Progress value={r.count === 0 ? 0 : Math.max(1, (r.count / max) * 100)} aria-label={`${r.range} documents`} />
          <span className="tabular-nums">{r.count.toLocaleString()}</span>
        </div>
      ))}
      <span className="pl-[7.25rem] text-xs text-muted-foreground">People, by documents in their index</span>
    </div>
  )
}

const pct = (v: number) => `${Math.round(v * 100)}%`

function QualityCard({ report }: { report: EvalReport }) {
  const { data: stats } = useApi<MindStats>("/api/minds")
  const names = Object.fromEntries((stats?.minds ?? []).map((m) => [m.slug, m.name]))
  const rows: [string, string, number, number | undefined][] = [
    ["Right person chosen first", "An expected person is the first one searched", report.found_first, report.baseline?.found_first],
    [
      "Right person among the four searched",
      "An expected person is one of the four people searched",
      report.found_top4,
      report.baseline?.found_top4,
    ],
    ["Mean reciprocal rank", "1 / position of the first expected person, averaged", report.mrr, report.baseline?.mrr],
    ["Answer passages from an expected person", "The final passages include one of theirs", report.passage_recall, undefined],
  ]
  return (
    <Card>
      <CardHeader>
        <CardTitle>Search quality</CardTitle>
        <CardDescription>
          {report.questions} questions from corpus/minds-eval.yaml, each with the people who should be found. Run on {report.ran_at}
          {report.models?.embedding ? ` with ${report.models.embedding}` : ""}.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
        <TableFade>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Measure</TableHead>
                <TableHead className="text-right">Now</TableHead>
                {report.baseline && <TableHead className="text-right">Before</TableHead>}
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map(([label, note, now, before]) => (
                <TableRow key={label}>
                  <TableCell className="whitespace-normal">
                    <span className="flex flex-col">
                      <span className="font-medium">{label}</span>
                      <span className="text-xs text-muted-foreground">{note}</span>
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{label.startsWith("Mean") ? now.toFixed(2) : pct(now)}</TableCell>
                  {report.baseline && (
                    <TableCell className="text-right tabular-nums text-muted-foreground">
                      {before === undefined ? "–" : label.startsWith("Mean") ? before.toFixed(2) : pct(before)}
                    </TableCell>
                  )}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableFade>
        <div className="flex flex-col gap-4 text-sm">
          <div className="flex flex-col gap-2">
            <span className="font-medium">Each company-wide index on its own</span>
            {Object.entries(report.per_index_top4).map(([key, v]) => (
              <div key={key} className="grid grid-cols-[9rem_minmax(0,1fr)_3rem] items-center gap-3">
                <span className="text-muted-foreground">{LEG_LABEL[key] ?? key}</span>
                <Progress value={v * 100} aria-label={`${LEG_LABEL[key] ?? key}: ${pct(v)}`} />
                <span className="text-right tabular-nums">{pct(v)}</span>
              </div>
            ))}
            <span className="text-xs text-muted-foreground">
              Share of questions where the index alone has an expected person in its top four.
            </span>
          </div>
          <div className="flex flex-col gap-1">
            <span className="font-medium">Off-topic questions declined</span>
            <span className="text-muted-foreground">{report.declined}</span>
          </div>
          {report.misses.length > 0 && (
            <div className="flex flex-col gap-1">
              <span className="font-medium">Missed</span>
              {report.misses.map((m) => (
                <span key={m.q} className="text-muted-foreground">
                  {m.q} Expected {m.expect.map((s) => names[s] ?? s).join(" or ")}.
                </span>
              ))}
            </div>
          )}
        </div>
      </CardContent>
      <CardFooter className="flex flex-col items-start gap-1 text-xs text-muted-foreground">
        {report.note && <span>{report.note}</span>}
        <span>
          Run it yourself: <code className="font-mono">uv run python devtools/mind_eval.py --out .brain/minds-eval.json</code>
        </span>
      </CardFooter>
    </Card>
  )
}

function ScaleCard({ report }: { report: ScaleReport }) {
  const rows: [string, string, { p50: number; p95: number }][] = [
    [
      `Company-wide index, ${report.meta_rows.toLocaleString()} rows, kept loaded`,
      "Vector and keyword search with a department filter",
      report.meta_hybrid_ms,
    ],
    [
      "Personal index, first search",
      report.cold_disk ? "Opened on a new connection, file cache emptied first" : "Opened on a new connection",
      report.mind_cold_ms,
    ],
    ["Personal index, next search", "Already open", report.mind_warm_ms],
    ["Eight personal indexes at once", report.cold_disk ? "None open, file cache emptied first" : "None open yet", report.fanout8_ms],
  ]
  return (
    <Card>
      <CardHeader>
        <CardTitle>Scale test</CardTitle>
        <CardDescription>
          {report.minds.toLocaleString()} personal indexes holding {report.documents.toLocaleString()} documents (median{" "}
          {report.median_documents}, largest {report.largest_mind.toLocaleString()}), next to one large company-wide index. Run on{" "}
          {report.ran_at}, {report.machine}, LanceDB {report.lancedb}.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
        <div className="flex flex-col gap-4">
          <Histogram rows={report.histogram} />
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <div className="flex flex-col gap-0.5">
              <dt className="text-muted-foreground">Index with 1–10 documents</dt>
              <dd className="font-medium tabular-nums">{bytes(report.bytes_small_mind_median)} median</dd>
            </div>
            <div className="flex flex-col gap-0.5">
              <dt className="text-muted-foreground">Everything on disk</dt>
              <dd className="font-medium tabular-nums">{bytes(report.bytes_total)}</dd>
            </div>
            <div className="flex flex-col gap-0.5">
              <dt className="text-muted-foreground">Create one index</dt>
              <dd className="font-medium tabular-nums">{ms(report.create_ms.p50)}</dd>
            </div>
            <div className="flex flex-col gap-0.5">
              <dt className="text-muted-foreground">Create all of them</dt>
              <dd className="font-medium tabular-nums">{ms(report.build_seconds * 1000)}</dd>
            </div>
          </dl>
        </div>
        <TableFade>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Search</TableHead>
                <TableHead className="text-right">Median</TableHead>
                <TableHead className="text-right">95th percentile</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map(([label, note, p]) => (
                <TableRow key={label}>
                  <TableCell className="whitespace-normal">
                    <span className="flex flex-col">
                      <span className="font-medium">{label}</span>
                      <span className="text-xs text-muted-foreground">{note}</span>
                    </span>
                  </TableCell>
                  <TableCell className="text-right tabular-nums">{ms(p.p50)}</TableCell>
                  <TableCell className="text-right tabular-nums">{ms(p.p95)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableFade>
      </CardContent>
      <CardFooter className="flex flex-col items-start gap-1 text-xs text-muted-foreground">
        <span>{report.note}</span>
        <span>
          Run it yourself: <code className="font-mono">uv run python devtools/mind_scale_test.py --minds 10000 --drop-caches</code>
        </span>
      </CardFooter>
    </Card>
  )
}
