import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Empty, EmptyContent, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from "@workspace/ui/components/empty"
import { HistoryIcon, SearchIcon } from "@workspace/ui/components/icons"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@workspace/ui/components/input-group"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"

import { DeptDot, DatasetBadges, NeedsSetup, useReady } from "@/components/brain-ui"
import { Page } from "@/components/site-header"
import { datasetTitle, useApi, type Episode, type Fact } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { Link } from "@/lib/router"

type TimelineData = { datasets: string[]; not_readable: string[]; facts: Fact[]; episodes: Episode[] }

const month = (iso: string | null) =>
  iso ? new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "long", timeZone: "UTC" }) : "Undated"
const day = (iso: string | null) => (iso ? iso.slice(0, 10) : "")

export function TimelinePage() {
  const ready = useReady()
  const { datasets, status } = useBrain()
  const [draft, setDraft] = React.useState("")
  const [query, setQuery] = React.useState("")
  const [only, setOnly] = React.useState<"all" | "ended">("all")
  const { data, loading, error } = useApi<TimelineData>(ready ? `/api/timeline?query=${encodeURIComponent(query)}` : null, [query])

  if (!ready) {
    return (
      <Page title="Timeline">
        <NeedsSetup />
      </Page>
    )
  }

  // Graphiti can extract the same fact from several episodes; show it once with a count.
  const seen = new Map<string, { fact: Fact; times: number }>()
  for (const f of data?.facts ?? []) {
    const key = [f.fact, f.dataset, f.valid_at, f.invalid_at].join("|")
    const hit = seen.get(key)
    if (hit) hit.times += 1
    else seen.set(key, { fact: f, times: 1 })
  }
  const repeats = new Map([...seen.values()].map((v) => [v.fact.id, v.times]))
  const facts = [...seen.values()].map((v) => v.fact).filter((f) => only === "all" || f.invalid_at || f.expired_at)
  if (!query) facts.sort((a, b) => (a.valid_at ? (b.valid_at ? a.valid_at.localeCompare(b.valid_at) : -1) : b.valid_at ? 1 : 0))
  const groups = new Map<string, Fact[]>()
  for (const f of facts) {
    const key = query ? "Best matches" : month(f.valid_at)
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key)!.push(f)
  }
  const ended = [...seen.values()].filter(({ fact: f }) => f.invalid_at || f.expired_at).length

  return (
    <Page
      title="Timeline"
      description="Graphiti turns each document into an episode and extracts facts with the dates they were true. When a later document contradicts a fact, Graphiti closes it instead of deleting it, so you can see what changed and when."
    >
      {status && status.timeline.episodes === 0 ? (
        <Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon">
              <HistoryIcon />
            </EmptyMedia>
            <EmptyTitle>No timeline yet</EmptyTitle>
            <EmptyDescription>The setup ran without Graphiti. Build the timeline from the sources page.</EmptyDescription>
          </EmptyHeader>
          <EmptyContent>
            <Button nativeButton={false} render={<Link href="/sources" />}>Go to sources</Button>
          </EmptyContent>
        </Empty>
      ) : (
        <>
          <div className="flex flex-col gap-3">
            <form
              onSubmit={(e) => {
                e.preventDefault()
                setQuery(draft.trim())
              }}
            >
              <InputGroup>
                <InputGroupAddon>
                  <SearchIcon />
                </InputGroupAddon>
                <InputGroupInput
                  aria-label="Search the timeline"
                  placeholder="Search facts, for example: master alloy supplier for NV-7A"
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                />
                <InputGroupAddon align="inline-end">
                  {query && (
                    <InputGroupButton
                      onClick={() => {
                        setDraft("")
                        setQuery("")
                      }}
                    >
                      Clear
                    </InputGroupButton>
                  )}
                  <InputGroupButton type="submit" variant="default">
                    Search
                  </InputGroupButton>
                </InputGroupAddon>
              </InputGroup>
            </form>
            {data && <DatasetBadges readable={data.datasets} notReadable={data.not_readable} />}
          </div>

          {error ? (
            <p className="text-sm text-destructive">{error.message}</p>
          ) : loading && !data ? (
            <div className="flex flex-col gap-2">
              {[0, 1, 2, 3].map((i) => (
                <Skeleton key={i} className="h-14 w-full" />
              ))}
            </div>
          ) : (
            <Tabs defaultValue="facts">
              <TabsList>
                <TabsTrigger value="facts">Facts · {seen.size}</TabsTrigger>
                <TabsTrigger value="episodes">Episodes · {data?.episodes.length ?? 0}</TabsTrigger>
              </TabsList>
              <TabsContent value="facts" className="flex flex-col gap-6 pt-4">
                <div className="flex flex-wrap gap-2">
                  <Button variant={only === "all" ? "secondary" : "ghost"} size="sm" onClick={() => setOnly("all")}>
                    All facts
                  </Button>
                  <Button variant={only === "ended" ? "secondary" : "ghost"} size="sm" onClick={() => setOnly("ended")}>
                    No longer true · {ended}
                  </Button>
                </div>
                {[...groups.entries()].map(([label, items]) => (
                  <section key={label} className="flex flex-col gap-2">
                    <h2 className="text-sm font-medium text-muted-foreground">{label}</h2>
                    <div className="flex flex-col gap-2">
                      {items.map((f) => {
                        const closed = f.invalid_at || f.expired_at
                        return (
                          <div key={f.id} className="flex flex-col gap-1.5 rounded-lg border border-border bg-panel p-3 text-sm sm:flex-row sm:items-start sm:gap-4">
                            <span className={`w-24 shrink-0 text-xs text-muted-foreground tabular-nums ${f.valid_at ? "font-mono" : ""}`}>{day(f.valid_at) || "No date"}</span>
                            <div className="flex min-w-0 flex-1 flex-col gap-1.5">
                              <p className={closed ? "text-muted-foreground [overflow-wrap:anywhere]" : "[overflow-wrap:anywhere]"}>{f.fact}</p>
                              <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                                <Badge variant="outline" className="max-w-full" title={datasetTitle(datasets, f.dataset)}>
                                  <DeptDot name={f.dataset} />
                                  <span className="truncate">{datasetTitle(datasets, f.dataset)}</span>
                                </Badge>
                                {f.relation && (
                                  <Badge variant="outline" className="max-w-full" title={f.relation}>
                                    <span className="truncate">{f.relation.replace(/_/g, " ").toLowerCase()}</span>
                                  </Badge>
                                )}
                                {(repeats.get(f.id) ?? 1) > 1 && (
                                  <Badge variant="secondary">Found in {repeats.get(f.id)} episodes</Badge>
                                )}
                                {closed && (
                                  <Badge variant="secondary" className="bg-warning-muted">
                                    No longer true{f.invalid_at ? ` from ${day(f.invalid_at)}` : ""}
                                  </Badge>
                                )}
                              </div>
                            </div>
                          </div>
                        )
                      })}
                    </div>
                  </section>
                ))}
                {facts.length === 0 && <p className="text-sm text-muted-foreground">No facts match.</p>}
              </TabsContent>
              <TabsContent value="episodes" className="pt-4">
                <Card>
                  <CardHeader>
                    <CardTitle>Episodes</CardTitle>
                    <CardDescription>One episode per document, placed at the first date the document mentions.</CardDescription>
                  </CardHeader>
                  <CardContent className="flex flex-col divide-y divide-border/60">
                    {data?.episodes.map((e) => (
                      <div key={e.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
                        <span className="w-24 shrink-0 font-mono text-xs text-muted-foreground tabular-nums">{day(e.valid_at)}</span>
                        <span className="min-w-0 flex-1 basis-48 [overflow-wrap:anywhere]" title={e.name}>
                          {e.name.split("/").pop()}
                        </span>
                        <Badge variant="outline" className="max-w-full" title={datasetTitle(datasets, e.dataset)}>
                          <DeptDot name={e.dataset} />
                          <span className="truncate">{datasetTitle(datasets, e.dataset)}</span>
                        </Badge>
                      </div>
                    ))}
                  </CardContent>
                </Card>
              </TabsContent>
            </Tabs>
          )}
        </>
      )}
    </Page>
  )
}
