import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { CircleCheckIcon, SearchIcon } from "@workspace/ui/components/icons"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@workspace/ui/components/input-group"
import { Progress } from "@workspace/ui/components/progress"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { Spinner } from "@workspace/ui/components/spinner"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"

import { NeedsSetup, useReady } from "@/components/brain-ui"
import { Page } from "@/components/site-header"
import { datasetTitle, useApi, type Ontology } from "@/lib/api"
import { useBrain } from "@/lib/brain"

type ClassNode = Ontology["classes"][number] & { children: ClassNode[] }

function tree(classes: Ontology["classes"]) {
  const nodes = new Map<string, ClassNode>(classes.map((c) => [c.id, { ...c, children: [] }]))
  const roots: ClassNode[] = []
  for (const n of nodes.values()) {
    const parent = n.parents.map((p) => nodes.get(p)).find(Boolean)
    if (parent) parent.children.push(n)
    else roots.push(n)
  }
  const sort = (list: ClassNode[]) => {
    list.sort((a, b) => a.id.localeCompare(b.id))
    list.forEach((n) => sort(n.children))
  }
  sort(roots)
  return roots
}

function ClassTree({ nodes, used, depth = 0 }: { nodes: ClassNode[]; used: Set<string>; depth?: number }) {
  return (
    <ul className={depth ? "ml-4 border-l border-border/60 pl-3" : ""}>
      {nodes.map((n) => (
        <li key={n.id} className="py-0.5">
          <span className="flex items-center gap-1.5 text-sm">
            <span className={used.has(n.id) ? "font-medium" : "text-muted-foreground"}>{n.id}</span>
            {used.has(n.id) && <CircleCheckIcon className="size-3.5 text-success" aria-label="Used in the graph" />}
          </span>
          {n.comment && depth < 1 && <span className="block text-xs text-muted-foreground">{n.comment}</span>}
          {n.children.length > 0 && <ClassTree nodes={n.children} used={used} depth={depth + 1} />}
        </li>
      ))}
    </ul>
  )
}

export function OntologyPage() {
  const ready = useReady()
  const { datasets } = useBrain()
  const { data, loading, error } = useApi<Ontology>(ready ? "/api/ontology" : null)
  const [filter, setFilter] = React.useState("")

  if (!ready) {
    return (
      <Page title="Ontology">
        <NeedsSetup />
      </Page>
    )
  }

  const g = data?.grounding
  const used = new Set(g?.classes_used ?? [])
  const roots = data ? tree(data.classes) : []
  const f = filter.toLowerCase()
  const individuals = (data?.individuals ?? []).filter((i) => !f || i.id.toLowerCase().includes(f) || i.types.some((t) => t.toLowerCase().includes(f)))
  const pct = g && g.entities ? Math.round((g.grounded_entities / g.entities) * 100) : 0

  return (
    <Page
      wide
      title="Ontology"
      description="A small OWL ontology for a materials company, passed to cognify(ontology_file_path=…). cognee's RDFLib resolver matches extracted entities and types to its classes and named individuals, so “Kestrel Aerospace” in a sales note and in an 8D report become the same node."
    >
      {error ? (
        <p className="text-sm text-destructive">{error.message}</p>
      ) : loading || !data ? (
        <div className="relative">
          <Skeleton className="h-64 w-full" />
          <p className="absolute inset-0 flex items-center justify-center gap-2 text-sm text-muted-foreground">
            <Spinner /> Matching the graph to the ontology
          </p>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,12rem),1fr))] gap-4">
            {[
              ["Classes", data.classes.length, `${used.size} used in the graph`],
              ["Relations", data.properties.length, "object properties"],
              ["Named individuals", data.individuals.length, `${data.individuals.filter((i) => g?.matched[i.id]).length} found in documents you can read`],
              ["Triples", data.triples, data.file.split("/").slice(-2).join("/")],
            ].map(([label, value, note]) => (
              <Card key={label} size="sm">
                <CardContent className="flex flex-col gap-1">
                  <span className="text-muted-foreground">{label}</span>
                  <span className="text-2xl font-semibold text-title tabular-nums">{value}</span>
                  <span className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{note}</span>
                </CardContent>
              </Card>
            ))}
          </div>

          <Card>
            <CardHeader>
              <CardTitle>Grounding in what you can read</CardTitle>
              <CardDescription>
                {g?.grounded_entities} of {g?.entities} extracted entities carry an ontology link ({pct}%). Entities without one are
                still in the graph, only without a class from the ontology.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <Progress value={pct} aria-label="Grounded entities" />
              {g && g.unmatched_examples.length > 0 && (
                <div className="flex flex-col gap-1.5">
                  <span className="text-xs text-muted-foreground">Examples without an ontology link</span>
                  <div className="flex flex-wrap gap-1">
                    {g.unmatched_examples.slice(0, 24).map((u) => (
                      <Badge key={u} variant="outline">
                        {u}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          <Tabs defaultValue="individuals">
            <TabsList>
              <TabsTrigger value="individuals">Named individuals</TabsTrigger>
              <TabsTrigger value="classes">Classes</TabsTrigger>
              <TabsTrigger value="relations">Relations</TabsTrigger>
            </TabsList>
            <TabsContent value="individuals" className="flex flex-col gap-3 pt-3">
              <InputGroup className="max-w-sm">
                <InputGroupAddon>
                  <SearchIcon />
                </InputGroupAddon>
                <InputGroupInput aria-label="Filter" placeholder="Filter by name or class" value={filter} onChange={(e) => setFilter(e.target.value)} />
              </InputGroup>
              <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
                {individuals.map((i) => {
                  const matched = g?.matched[i.id] ?? []
                  return (
                    <div key={i.id} className="flex flex-col gap-1.5 rounded-lg border border-border bg-panel p-3 text-sm">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="font-medium">{i.id.replace(/_/g, " ")}</span>
                        {i.types.map((t) => (
                          <Badge key={t} variant="outline">
                            {t}
                          </Badge>
                        ))}
                      </div>
                      {i.links.length > 0 && (
                        <span className="text-xs text-muted-foreground">
                          {i.links.map((l) => `${l.property} ${l.target.replace(/_/g, " ")}`).join(" · ")}
                        </span>
                      )}
                      {matched.length > 0 ? (
                        <span className="text-xs">
                          <CircleCheckIcon className="mr-1 inline size-3.5 align-[-2px] text-success" />
                          In the graph as {matched.map((m) => `“${m.label}”`).join(", ")} ·{" "}
                          {[...new Set(matched.flatMap((m) => m.datasets))].map((d) => datasetTitle(datasets, d)).join(", ")}
                        </span>
                      ) : (
                        <span className="text-xs text-faint">Not in a document you can read</span>
                      )}
                    </div>
                  )
                })}
              </div>
            </TabsContent>
            <TabsContent value="classes" className="pt-3">
              <Card>
                <CardContent>
                  <div className="columns-1 gap-8 md:columns-2 xl:columns-3 [&>ul>li]:break-inside-avoid">
                    <ClassTree nodes={roots} used={used} />
                  </div>
                </CardContent>
              </Card>
            </TabsContent>
            <TabsContent value="relations" className="pt-3">
              <Card>
                <CardContent className="flex flex-col divide-y divide-border/60">
                  {data.properties.map((p) => (
                    <div key={p.id} className="grid gap-1 py-2 text-sm sm:grid-cols-[200px_1fr]">
                      <span className="font-mono text-xs">{p.id}</span>
                      <span className="text-muted-foreground">
                        {p.domain.join(", ") || "anything"} → {p.range.join(", ") || "anything"}
                      </span>
                    </div>
                  ))}
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>
        </>
      )}
    </Page>
  )
}
