import * as React from "react"

import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Field, FieldContent, FieldDescription, FieldLabel } from "@workspace/ui/components/field"
import { ArrowRightIcon, CircleAlertIcon, CircleCheckIcon, SparklesIcon } from "@workspace/ui/components/icons"
import { Switch } from "@workspace/ui/components/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { toast } from "@workspace/ui/components/toast"

import { DatasetBadges, JobProgress } from "@/components/brain-ui"
import { Page } from "@/components/site-header"
import { api, count, datasetTitle, roleLabel, setActingPerson, useJob, type Job } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { explore, manage } from "@/lib/nav"
import { Link, navigate } from "@/lib/router"
import { pressableCard } from "@/lib/motion"

const pipeline = [
  { title: "Add", tool: "cognee.add", text: "Files from each department folder are stored as a cognee dataset, owned by the brain administrator." },
  { title: "Cognify", tool: "cognee.cognify", text: "The local model extracts entities and relations from every chunk. Names are matched to the materials ontology." },
  { title: "Store", tool: "LanceDB + Ladybug", text: "Each dataset gets its own LanceDB vector store and its own graph database, so permissions are enforced per file on disk." },
  { title: "Timeline", tool: "Graphiti", text: "Each document becomes a dated episode. Facts get start and end dates, and later documents can close earlier facts." },
  { title: "Answer", tool: "Agent on Ollama", text: "An agent searches the graph, passages and timeline as the person asking, and cites every source." },
]

const tour = [
  { href: "/compare", person: "jonas.brandt", title: "See permissions change an answer", text: "Ask the same question as the sales director and someone who reads every department. Sales only reads Sales, Company-wide and Customer visits." },
  { href: "/ask", person: "sofia.marchetti", title: "Connect the dots across departments", text: "Ask why the Kestrel plate failed and what it cost. The answer combines Quality, Research, Supply chain and Finance." },
  { href: "/timeline", person: "lena.okafor", title: "Watch a fact stop being true", text: "Tarn Alloys supplied the master alloy from February until aerospace grades returned to Borealis Metals in May." },
  { href: "/access", person: "aisha.rahman", title: "Grant access and ask again", text: "Give a person a direct grant on Finance, then ask again. cognee applies the grant immediately." },
]

export function HomePage() {
  const { status, people, datasets, refresh } = useBrain()
  const [timeline, setTimeline] = React.useState(true)
  const [jobId, setJobId] = React.useState<string | null>(null)
  const job = useJob(jobId, (j) => {
    refresh()
    if (j.status === "done") toast.add({ title: "The brain is ready", type: "success" })
    else toast.add({ title: "Setup failed", description: "Open the log for details.", type: "error" })
  })

  React.useEffect(() => {
    api<Job[]>("/api/jobs").then((jobs) => {
      const running = jobs.find((j) => j.status === "running" || j.status === "queued")
      if (running) setJobId(running.id)
    }).catch(() => {})
  }, [])

  const start = async () => {
    try {
      const j = await api<Job>("/api/setup", { method: "POST", json: { include_timeline: timeline } })
      setJobId(j.id)
    } catch (error) {
      toast.add({ title: "Could not start", description: (error as Error).message, type: "error" })
    }
  }

  const ollama = status?.ollama
  const ready = !!status?.ready && status.ingested
  const departmentCount = datasets.filter((d) => !d.memory_of).length
  // Tour cards name people from the sample company; show only those whose person exists in this brain.
  const tourItems = tour.filter((item) => !ready || people.some((p) => p.id === item.person))
  const modelsReady = !!ollama?.reachable && ollama.chat_model_ready && ollama.embedding_model_ready

  return (
    <Page
      title="A company brain that runs on your machine"
      description={
        <>
          {status?.ingested && status.tenant
            ? `Documents from ${count(departmentCount, "department")} of ${status.tenant} are`
            : "Company documents, one folder per department, are"}{" "}
          turned into a knowledge graph with cognee, stored in LanceDB, put on a timeline with Graphiti and answered by an
          agent on a local Ollama model. Every answer only uses what the person asking may read.
        </>
      }
    >
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,16rem),1fr))] gap-4">
        <StatusCard
          title="Local models"
          ok={modelsReady}
          lines={
            ollama
              ? [
                  ollama.reachable ? `Ollama at ${ollama.url}` : `Ollama not reachable at ${ollama.url}`,
                  `${ollama.chat_model} ${ollama.chat_model_ready ? "ready" : "not pulled"}`,
                  `${ollama.embedding_model} ${ollama.embedding_model_ready ? "ready" : "not pulled"}`,
                ]
              : ["Backend not running"]
          }
        />
        <StatusCard
          title="Knowledge"
          ok={ready}
          lines={
            ready
              ? [
                  `${count(status?.documents ?? 0, "document")} in ${count(status?.datasets ?? 0, "dataset")}`,
                  `${count(status?.people ?? 0, "person", "people")} in ${status?.tenant}`,
                  count(status?.timeline.facts ?? 0, "timeline fact"),
                ]
              : ["Nothing loaded yet"]
          }
        />
        <StatusCard
          title="Storage"
          ok={!!status}
          lines={status ? [status.stores.vectors, status.stores.graph, status.stores.timeline] : ["Backend not running"]}
        />
      </div>

      {status && !modelsReady && (
        <Alert>
          <CircleAlertIcon />
          <AlertTitle>Pull the models before loading</AlertTitle>
          <AlertDescription>
            Run <code>ollama pull {ollama?.chat_model}</code> and <code>ollama pull {ollama?.embedding_model}</code>, then
            reload this page.
          </AlertDescription>
        </Alert>
      )}

      {status && !ready && (
        <Card>
          <CardHeader>
            <CardTitle>Load the sample company</CardTitle>
            <CardDescription>
              Creates the tenant, roles and people in cognee, adds every document in the corpus folder, builds the graphs and the timeline. With an
              8B model on a laptop GPU this takes about 10 to 30 minutes. You can leave this page open and watch the steps.
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            <Field orientation="horizontal">
              <Switch id="timeline" checked={timeline} onCheckedChange={setTimeline} disabled={!!job && job.status === "running"} />
              <FieldContent>
                <FieldLabel htmlFor="timeline">Build the Graphiti timeline too</FieldLabel>
                <FieldDescription>Most of the loading time. You can build it later from Sources.</FieldDescription>
              </FieldContent>
            </Field>
            {job && <JobProgress job={job} />}
          </CardContent>
          <CardFooter>
            <Button onClick={start} disabled={!status || status.busy || (!!job && job.status === "running")}>
              <SparklesIcon data-icon="inline-start" />
              {job?.status === "failed" ? "Try again" : "Load the sample company"}
            </Button>
          </CardFooter>
        </Card>
      )}

      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold text-title">How it works</h2>
        <ol className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,11rem),1fr))] gap-3">
          {pipeline.map((step, i) => (
            <li key={step.title} className="flex flex-col gap-2 rounded-xl border border-border bg-panel p-4">
              <div className="flex items-center gap-2">
                <span
                  className="inline-flex size-5 shrink-0 items-center justify-center rounded-full text-xs font-semibold tabular-nums"
                  style={{ color: `var(--dept-${i + 1})`, background: `color-mix(in oklab, var(--dept-${i + 1}) 14%, transparent)` }}
                >
                  {i + 1}
                </span>
                <span className="font-medium">{step.title}</span>
              </div>
              <code className="w-fit text-xs">{step.tool}</code>
              <p className="text-sm text-muted-foreground">{step.text}</p>
            </li>
          ))}
        </ol>
      </section>

      {tourItems.length > 0 && (
      <section className="flex flex-col gap-3">
        <h2 className="text-lg font-semibold text-title">Try it</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {tourItems.map((item) => {
            const person = people.find((p) => p.id === item.person)
            return (
              <Card key={item.title} size="sm">
                <CardHeader>
                  <CardTitle>{item.title}</CardTitle>
                  <CardDescription>{item.text}</CardDescription>
                </CardHeader>
                <CardFooter className="mt-auto justify-between gap-2">
                  <span className="min-w-0 truncate text-xs text-muted-foreground" title={person?.name}>{person ? `As ${person.name}` : ""}</span>
                  <Button
                    size="sm"
                    variant="secondary"
                    disabled={!ready}
                    onClick={() => {
                      if (person) setActingPerson(person.id)
                      navigate(item.href)
                    }}
                  >
                    Open
                    <ArrowRightIcon data-icon="inline-end" />
                  </Button>
                </CardFooter>
              </Card>
            )
          })}
        </div>
      </section>
      )}

      {ready && status && status.sample_questions.length > 0 && (
        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold text-title">Questions that need several documents</h2>
          <div className="flex flex-col gap-2">
            {status.sample_questions.map((q) => (
              <Link
                key={q.question}
                href={`/ask?q=${encodeURIComponent(q.question)}`}
                className={`flex flex-col gap-2 rounded-lg border border-border bg-panel p-3 hover:bg-chip ${pressableCard}`}
              >
                <span className="font-medium [overflow-wrap:anywhere]">{q.question}</span>
                <DatasetBadges readable={q.needs} />
              </Link>
            ))}
          </div>
        </section>
      )}

      {ready && (
        <section className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold text-title">People you can act as</h2>
          <p className="text-sm text-muted-foreground">
            Each person is a cognee user in the {status?.tenant} tenant. Their roles decide which datasets they can read.
            Switch person from the bottom of the sidebar.
          </p>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Person</TableHead>
                <TableHead>Role</TableHead>
                <TableHead>Can read</TableHead>
                <TableHead />
              </TableRow>
            </TableHeader>
            <TableBody>
              {people
                .filter((p) => p.id !== "admin")
                .map((p) => (
                  <TableRow key={p.id}>
                    <TableCell className="min-w-40 whitespace-normal">
                      <div className="flex flex-col">
                        <span className="font-medium [overflow-wrap:anywhere]">{p.name}</span>
                        {p.title && <span className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{p.title}</span>}
                      </div>
                    </TableCell>
                    <TableCell className="whitespace-normal">
                      {p.roles.length ? (
                        <div className="flex max-w-56 flex-wrap gap-1">
                          {p.roles.map((r) => (
                            <Badge key={r} variant="outline" className="max-w-full" title={roleLabel(r)}>
                              <span className="truncate">{roleLabel(r)}</span>
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <span className="text-xs text-faint">No roles</span>
                      )}
                    </TableCell>
                    <TableCell className="max-w-md min-w-48 whitespace-normal text-muted-foreground">
                      {p.readable.length ? p.readable.map((d) => datasetTitle(datasets, d)).join(", ") : "Nothing"}
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          setActingPerson(p.id)
                          navigate("/ask")
                        }}
                      >
                        Ask as this person
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
            </TableBody>
          </Table>
        </section>
      )}

      <section className="grid gap-3 sm:grid-cols-2">
        {[...explore, ...manage].map((item) => (
          <Link key={item.href} href={item.href} className={`flex flex-col gap-1 rounded-lg border border-border bg-panel p-3 hover:bg-chip ${pressableCard}`}>
            <span className="font-medium">{item.title}</span>
            <span className="text-sm text-muted-foreground">{item.description}</span>
          </Link>
        ))}
      </section>

      {status && (
        <p className="text-xs text-faint">
          {Object.entries(status.versions)
            .map(([k, v]) => `${k} ${v}`)
            .join(" · ")}{" "}
          · data in <span className="[overflow-wrap:anywhere]">{status.stores.data_dir}</span>
        </p>
      )}
    </Page>
  )
}

function StatusCard({ title, ok, lines }: { title: string; ok: boolean; lines: string[] }) {
  return (
    <div className="flex flex-col gap-2 rounded-xl border border-border bg-panel p-4">
      <div className="flex items-center gap-2">
        {ok ? <CircleCheckIcon className="size-4 shrink-0 text-success" /> : <CircleAlertIcon className="size-4 shrink-0 text-warning" />}
        <span className="font-medium">{title}</span>
      </div>
      {lines.map((line) => (
        <span key={line} className="text-sm text-muted-foreground [overflow-wrap:anywhere]">
          {line}
        </span>
      ))}
    </div>
  )
}
