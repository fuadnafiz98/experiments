import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { CircleCheckIcon, CircleXIcon, RefreshIcon } from "@workspace/ui/components/icons"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { toast } from "@workspace/ui/components/toast"
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip"

import { DeptDot, NeedsSetup, useReady } from "@/components/brain-ui"
import { Page } from "@/components/site-header"
import { TableFade } from "@/components/table-fade"
import { roleLabel, api, datasetTitle, setActingPerson, useApi, type AccessMatrix, type AuditEntry } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { navigate } from "@/lib/router"

const label = roleLabel

const timeFormat = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" })
const when = (iso: string) => {
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? iso : timeFormat.format(d)
}

const actions: Record<string, string> = {
  ask: "Asked the agent",
  search: "Searched",
  graph: "Opened the graph",
  timeline: "Opened the timeline",
  read_document: "Read a document",
  read_document_denied: "Tried to read a document",
  list_documents_denied: "Tried to list documents",
  grant: "Granted access",
  revoke: "Revoked access",
  improve: "Consolidated memory",
  feedback: "Rated an answer",
  remember: "Saved to memory",
}

/*
  Department column header. The dot sits on the first text line so every dot shares one row however
  many lines the name takes; names wrap between words only, so a column grows to its longest word.
*/
function DeptHead({ name, title }: { name: string; title: string }) {
  return (
    <TableHead className="h-auto w-24 min-w-20 px-2 py-2 align-top text-xs leading-snug whitespace-normal">
      <span className="flex items-start gap-1.5" title={title}>
        <DeptDot name={name} className="mt-[0.3em]" />
        {/* Break inside a word only for one too long for a column, like a German compound. */}
        <span className={`line-clamp-3 ${title.split(/\s+/).some((w) => w.length > 16) ? "max-w-32 [overflow-wrap:anywhere]" : ""}`}>
          {title}
        </span>
      </span>
    </TableHead>
  )
}

export function AccessPage() {
  const ready = useReady()
  const { people, refresh } = useBrain()
  const { data, reload } = useApi<AccessMatrix>(ready ? "/api/access" : null)
  const [matrix, setMatrix] = React.useState<AccessMatrix>()
  const [saving, setSaving] = React.useState<string | null>(null)
  const audit = useApi<AuditEntry[]>(ready ? "/api/audit" : null)

  React.useEffect(() => setMatrix(data), [data])

  if (!ready) {
    return (
      <Page title="Access">
        <NeedsSetup />
      </Page>
    )
  }

  const m = matrix
  const datasets = (m?.datasets ?? []).filter((d) => !d.memory_of)
  const roles = Object.keys(m?.role_definitions ?? {})
  const titles = m?.datasets

  const change = async (kind: "role" | "person", key: string, dataset: string, grant: boolean) => {
    const id = `${kind}:${key}:${dataset}`
    setSaving(id)
    try {
      setMatrix(await api<AccessMatrix>("/api/access/grant", { method: "POST", json: { kind, key, dataset, grant } }))
      refresh()
      audit.reload()
      toast.add({
        title: grant ? "Access granted" : "Access revoked",
        description: `${label(key)} ${grant ? "can now read" : "can no longer read"} ${datasetTitle(titles, dataset)}. cognee enforces it on the next search.`,
      })
    } catch (error) {
      toast.add({ title: "Could not change access", description: (error as Error).message, type: "error" })
    } finally {
      setSaving(null)
    }
  }

  return (
    <Page
      wide
      title="Access"
      description="Permissions live in cognee's own access control: a tenant, roles, and read grants per dataset. The agent and every search pass the acting user to cognee, which only opens the datasets that user can read."
      actions={
        <Button
          variant="outline"
          onClick={() => {
            reload()
            audit.reload()
          }}
        >
          <RefreshIcon data-icon="inline-start" />
          Reload
        </Button>
      }
    >
      <Tabs defaultValue="people">
        <TabsList>
          <TabsTrigger value="people">People</TabsTrigger>
          <TabsTrigger value="roles">Roles</TabsTrigger>
          <TabsTrigger value="audit">Audit log</TabsTrigger>
        </TabsList>

        <TabsContent value="people" className="pt-3">
          <Card>
            <CardHeader>
              <CardTitle>Who can read what</CardTitle>
              <CardDescription>
                A tick shows read access and where it comes from. Tick an empty cell to give that person a direct grant; untick a
                direct grant to remove it. Access that comes from a role is changed on the Roles tab.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <TableFade>
                <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="sticky left-0 z-10 min-w-36 bg-card align-bottom">Person</TableHead>
                    {datasets.map((d) => (
                      <DeptHead key={d.name} name={d.name} title={d.title} />
                    ))}
                    <TableHead />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {m?.people.map((row) => {
                    const person = people.find((p) => p.id === row.person)
                    return (
                      <TableRow key={row.person}>
                        <TableCell className="sticky left-0 z-10 max-w-48 bg-card whitespace-normal">
                          <div className="flex flex-col">
                            <span className="font-medium [overflow-wrap:anywhere]">{person?.name ?? row.person}</span>
                            <span className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
                              {person?.roles.length ? person.roles.map(label).join(", ") : "No roles"}
                            </span>
                          </div>
                        </TableCell>
                        {datasets.map((d) => {
                          const via = row.cells[d.name] ?? []
                          const direct = via.includes("direct grant")
                          const fromRole = via.filter((v) => v !== "direct grant")
                          return (
                            <TableCell key={d.name} className="text-center">
                              <Tooltip>
                                <TooltipTrigger
                                  render={
                                    <span className="inline-flex flex-col items-center gap-0.5">
                                      {fromRole.length ? (
                                        <CircleCheckIcon className="size-4 text-success" aria-label="Read access through a role" />
                                      ) : (
                                        <Checkbox
                                          aria-label={`Direct grant for ${person?.name} on ${d.title}`}
                                          checked={direct}
                                          disabled={saving !== null}
                                          onCheckedChange={(on) => change("person", row.person, d.name, !!on)}
                                        />
                                      )}
                                    </span>
                                  }
                                />
                                <TooltipContent>
                                  {via.length ? `Read access through ${via.map(label).join(" and ")}` : "No access. Tick to grant it directly."}
                                </TooltipContent>
                              </Tooltip>
                            </TableCell>
                          )
                        })}
                        <TableCell>
                          <Button
                            variant="ghost"
                            size="xs"
                            onClick={() => {
                              setActingPerson(row.person)
                              navigate("/ask")
                            }}
                          >
                            Ask as
                          </Button>
                        </TableCell>
                      </TableRow>
                    )
                  })}
                </TableBody>
                </Table>
              </TableFade>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="roles" className="pt-3">
          <Card>
            <CardHeader>
              <CardTitle>Roles</CardTitle>
              <CardDescription>
                Each role is a cognee role in the tenant. Ticking a cell calls give_permission_on_dataset for the role; unticking
                revokes it. Everyone in the role gains or loses access at once.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <TableFade>
                <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="sticky left-0 z-10 min-w-36 bg-card align-bottom">Role</TableHead>
                    {datasets.map((d) => (
                      <DeptHead key={d.name} name={d.name} title={d.title} />
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {roles.map((r) => (
                    <TableRow key={r}>
                      <TableCell className="sticky left-0 z-10 max-w-48 bg-card whitespace-normal">
                        <div className="flex flex-col">
                          <span className="font-medium [overflow-wrap:anywhere]">{label(r)}</span>
                          <span className="line-clamp-2 text-xs text-muted-foreground">
                            {people.filter((p) => p.roles.includes(r)).map((p) => p.name).join(", ") || "No one"}
                          </span>
                        </div>
                      </TableCell>
                      {datasets.map((d) => (
                        <TableCell key={d.name} className="text-center">
                          <Checkbox
                            aria-label={`${label(r)} can read ${d.title}`}
                            checked={(m?.roles[r] ?? []).includes(d.name)}
                            disabled={saving !== null}
                            onCheckedChange={(on) => change("role", r, d.name, !!on)}
                          />
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
                </Table>
              </TableFade>
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="audit" className="pt-3">
          <Card>
            <CardHeader>
              <CardTitle>Audit log</CardTitle>
              <CardDescription>Every question, search, graph view and document read, with the datasets it touched and any it was refused.</CardDescription>
            </CardHeader>
            <CardContent>
              <TableFade>
                <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Time</TableHead>
                    <TableHead>Person</TableHead>
                    <TableHead>Action</TableHead>
                    <TableHead>Datasets</TableHead>
                    <TableHead>Details</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {(audit.data ?? []).map((e, i) => {
                    const used = (e.datasets as string[] | undefined) ?? []
                    const denied = (e.denied as string[] | undefined) ?? []
                    const detail = (e.query as string) || (e.question as string) || (e.document as string) || (e.principal as string) || ""
                    return (
                      <TableRow key={i}>
                        <TableCell className="font-mono text-xs whitespace-nowrap text-muted-foreground">{when(e.time)}</TableCell>
                        <TableCell className="max-w-48 truncate" title={people.find((p) => p.id === e.person)?.name ?? e.person}>
                          {people.find((p) => p.id === e.person)?.name ?? e.person}
                        </TableCell>
                        <TableCell className="whitespace-nowrap">{actions[e.action] ?? label(e.action)}</TableCell>
                        <TableCell>
                          <div className="flex max-w-80 min-w-48 flex-wrap gap-1">
                            {used.slice(0, 3).map((d) => (
                              <Badge key={d} variant="secondary" className="max-w-40" title={datasetTitle(titles, d)}>
                                <DeptDot name={d} />
                                <span className="truncate">{datasetTitle(titles, d)}</span>
                              </Badge>
                            ))}
                            {used.length > 3 && (
                              <Badge variant="secondary" title={used.slice(3).map((d) => datasetTitle(titles, d)).join(", ")}>
                                +{used.length - 3}
                              </Badge>
                            )}
                            {denied.slice(0, 3).map((d) => (
                              <Badge key={d} variant="outline" className="max-w-40 text-destructive" title={`Refused: ${datasetTitle(titles, d)}`}>
                                <CircleXIcon data-icon="inline-start" className="shrink-0" />
                                <span className="truncate">{datasetTitle(titles, d)}</span>
                              </Badge>
                            ))}
                            {denied.length > 3 && (
                              <Badge
                                variant="outline"
                                className="text-destructive"
                                title={`Refused: ${denied.slice(3).map((d) => datasetTitle(titles, d)).join(", ")}`}
                              >
                                +{denied.length - 3} refused
                              </Badge>
                            )}
                          </div>
                        </TableCell>
                        <TableCell className="max-w-80 truncate text-muted-foreground" title={detail || undefined}>{detail}</TableCell>
                      </TableRow>
                    )
                  })}
                </TableBody>
                </Table>
              </TableFade>
              {audit.data?.length === 0 && <p className="py-6 text-center text-sm text-muted-foreground">Nothing yet.</p>}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </Page>
  )
}
