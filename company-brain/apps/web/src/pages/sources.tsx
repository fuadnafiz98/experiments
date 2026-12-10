import * as React from "react"

import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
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
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@workspace/ui/components/collapsible"
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@workspace/ui/components/field"
import { ChevronDownIcon, FileIcon, FolderIcon, HistoryIcon, InfoIcon, UploadIcon } from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Switch } from "@workspace/ui/components/switch"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { toast } from "@workspace/ui/components/toast"

import { DeptDot, JobProgress, NeedsSetup, useReady } from "@/components/brain-ui"
import { DocumentSheet } from "@/components/document-sheet"
import { Page } from "@/components/site-header"
import { api, ApiError, count, roleLabel, useApi, useJob, type AccessMatrix, type Dataset, type DocumentInfo, type Job } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { pressable } from "@/lib/motion"

function size(bytes: number) {
  return bytes > 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

/* One dataset: documents for readers, and where cognee keeps its vectors and graph. */
function DatasetRow({ dataset, onOpen }: { dataset: Dataset; onOpen: (doc: string) => void }) {
  const [open, setOpen] = React.useState(false)
  const { data, error } = useApi<DocumentInfo[]>(open && dataset.readable ? `/api/datasets/${dataset.name}/documents` : null)
  return (
    <Collapsible open={open} onOpenChange={setOpen} className="rounded-lg bg-panel ring-1 ring-border">
      <CollapsibleTrigger className="flex w-full items-start gap-3 rounded-lg p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/25">
        <ChevronDownIcon className={`mt-0.5 size-4 shrink-0 text-muted-foreground transition-[rotate] duration-200 ease-out ${open ? "" : "-rotate-90"}`} />
        <div className="flex min-w-0 flex-1 flex-col gap-1.5">
          <div className="flex min-w-0 flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
            <span className="flex min-w-0 flex-wrap items-center gap-2 font-medium">
              <DeptDot name={dataset.name} />
              <span className="[overflow-wrap:anywhere]">{dataset.title}</span>
              {dataset.memory_of && <Badge variant="outline">Personal memory</Badge>}
              {!dataset.readable && <Badge variant="outline" className="text-faint">No access</Badge>}
            </span>
            <span className="shrink-0 text-sm text-muted-foreground tabular-nums">{count(dataset.documents ?? 0, "document")}</span>
          </div>
          {dataset.description && (
            <span className="line-clamp-2 text-sm text-muted-foreground" title={dataset.description}>
              {dataset.description}
            </span>
          )}
          {dataset.roles.length > 0 && (
            <div className="flex min-w-0 flex-wrap gap-1">
              {dataset.roles.map((r) => (
                <Badge key={r} variant="secondary" className="max-w-full" title={roleLabel(r)}>
                  <span className="truncate">{roleLabel(r)}</span>
                </Badge>
              ))}
            </div>
          )}
        </div>
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="flex min-w-0 flex-col gap-3 px-3 pb-3 sm:pl-10">
          <dl className="grid gap-x-4 gap-y-1 text-xs sm:grid-cols-[auto_1fr]">
            <dt className="text-muted-foreground">Dataset id</dt>
            <dd className="font-mono break-all">{dataset.id}</dd>
            <dt className="text-muted-foreground">LanceDB</dt>
            <dd className="font-mono break-all">{dataset.lancedb_path || "not built"}</dd>
            <dt className="text-muted-foreground">Vector tables</dt>
            <dd className="font-mono break-all">{dataset.lancedb_tables?.join(", ") || "none"}</dd>
            <dt className="text-muted-foreground">Graph</dt>
            <dd className="font-mono break-all">{dataset.graph_path || "not built"}</dd>
          </dl>
          {!dataset.readable ? (
            <p className="text-sm text-muted-foreground">You cannot read this dataset, so its documents are not listed.</p>
          ) : error ? (
            <p className="text-sm text-destructive">{error.message}</p>
          ) : (
            <div className="flex flex-col">
              {data?.map((d) => (
                <button
                  key={d.id}
                  type="button"
                  onClick={() => onOpen(d.name)}
                  className={`flex items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted ${pressable}`}
                >
                  <FileIcon className="size-4 shrink-0 text-muted-foreground" />
                  <span className="min-w-0 flex-1 truncate" title={d.name}>{d.name}</span>
                  <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{size(d.size)}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </CollapsibleContent>
    </Collapsible>
  )
}

/* Dataset name, who may read it, and whether Graphiti should also read it. */
function TargetFields({
  value,
  onChange,
  roles,
}: {
  value: { dataset: string; title: string; roles: string[]; timeline: boolean }
  onChange: (v: { dataset: string; title: string; roles: string[]; timeline: boolean }) => void
  roles: string[]
}) {
  return (
    <FieldGroup>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field>
          <FieldLabel htmlFor="target-dataset">Dataset</FieldLabel>
          <Input id="target-dataset" value={value.dataset} placeholder="customer_visits" onChange={(e) => onChange({ ...value, dataset: e.target.value })} />
          <FieldDescription>An existing name adds to it. A new name creates it.</FieldDescription>
        </Field>
        <Field>
          <FieldLabel htmlFor="target-title">Title</FieldLabel>
          <Input id="target-title" value={value.title} placeholder="Customer visits" onChange={(e) => onChange({ ...value, title: e.target.value })} />
        </Field>
      </div>
      <Field>
        <FieldLabel>Roles that can read it</FieldLabel>
        <div className="flex flex-wrap gap-x-4 gap-y-2">
          {roles.map((r) => (
            <Field key={r} orientation="horizontal" className="w-auto">
              <Checkbox
                id={`target-role-${r}`}
                checked={value.roles.includes(r)}
                onCheckedChange={(on) => onChange({ ...value, roles: on ? [...value.roles, r] : value.roles.filter((x) => x !== r) })}
              />
              <FieldLabel htmlFor={`target-role-${r}`} className="font-normal">
                {roleLabel(r)}
              </FieldLabel>
            </Field>
          ))}
        </div>
        <FieldDescription>Executives always get read access. Everyone else needs one of these roles or a direct grant.</FieldDescription>
      </Field>
      <Field orientation="horizontal">
        <Switch id="target-timeline" checked={value.timeline} onCheckedChange={(on) => onChange({ ...value, timeline: on })} />
        <FieldLabel htmlFor="target-timeline">Also add to the Graphiti timeline (slower)</FieldLabel>
      </Field>
    </FieldGroup>
  )
}

export function SourcesPage() {
  const ready = useReady()
  const { datasets, status, refresh } = useBrain()
  const { data: access } = useApi<AccessMatrix>(ready ? "/api/access" : null)
  const [open, setOpen] = React.useState<{ dataset: string; document: string } | null>(null)
  const [jobId, setJobId] = React.useState<string | null>(null)
  const [target, setTarget] = React.useState({ dataset: "", title: "", roles: [] as string[], timeline: false })
  const [files, setFiles] = React.useState<File[]>([])
  const [path, setPath] = React.useState("")
  const [skipped, setSkipped] = React.useState<string[]>([])
  const fileInput = React.useRef<HTMLInputElement>(null)
  const folderInput = React.useRef<HTMLInputElement>(null)
  const job = useJob(jobId, (j: Job) => {
    refresh()
    toast.add(j.status === "done" ? { title: j.title, description: "Finished.", type: "success" } : { title: "Job failed", description: j.error, type: "error" })
  })
  const running = !!job && job.status !== "done" && job.status !== "failed"
  const roles = Object.keys(access?.role_definitions ?? {}).filter((r) => r !== "executive")

  const fail = (error: unknown) => toast.add({ title: "Could not start", description: (error as ApiError).message, type: "error" })

  const upload = async () => {
    const form = new FormData()
    form.set("dataset", target.dataset)
    form.set("title", target.title)
    form.set("roles", target.roles.join(","))
    form.set("include_timeline", String(target.timeline))
    for (const f of files) form.append("files", f, f.webkitRelativePath || f.name)
    try {
      const j = await api<Job & { skipped: string[] }>("/api/ingest/upload", { method: "POST", body: form })
      setSkipped(j.skipped)
      setJobId(j.id)
      setFiles([])
    } catch (error) {
      fail(error)
    }
  }

  const importPath = async () => {
    try {
      const j = await api<Job>("/api/ingest/path", {
        method: "POST",
        json: { path, dataset: target.dataset, roles: target.roles, title: target.title, include_timeline: target.timeline },
      })
      setJobId(j.id)
    } catch (error) {
      fail(error)
    }
  }

  const post = (url: string) => async () => {
    try {
      const j = await api<Job>(url, { method: "POST", json: {} })
      setJobId(j.id)
    } catch (error) {
      fail(error)
    }
  }

  if (!ready) {
    return (
      <Page title="Sources">
        <NeedsSetup />
      </Page>
    )
  }

  const visible = datasets.filter((d) => !d.memory_of)
  const memory = datasets.filter((d) => d.memory_of)

  return (
    <Page
      title="Sources"
      description="Each department is a cognee dataset with its own LanceDB vector store and its own graph file. Add files, whole folders, or a folder on the server for thousands of files."
      actions={
        <>
          <Button variant="outline" onClick={post("/api/timeline/build")} disabled={running || status?.busy}>
            <HistoryIcon data-icon="inline-start" />
            Rebuild timeline
          </Button>
          <AlertDialog>
            <AlertDialogTrigger render={<Button variant="destructive" disabled={running || status?.busy} />}>Reset everything</AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete the whole brain?</AlertDialogTitle>
                <AlertDialogDescription>
                  This removes every dataset, the graph, the vectors, the timeline, people, permissions and the audit log. You
                  can load the sample company again from the home page.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction
                  variant="destructive"
                  onClick={async () => {
                    await api("/api/reset", { method: "POST", json: {} }).catch(fail)
                    refresh()
                  }}
                >
                  Delete everything
                </AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </>
      }
    >
      {job && (
        <Card size="sm">
          <CardHeader>
            <CardTitle>{job.title}</CardTitle>
            <CardDescription>{job.status === "done" ? "Finished" : job.status === "failed" ? job.error : "Running. The local model extracts entities from every chunk, so large imports take a while."}</CardDescription>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <JobProgress job={job} />
            {skipped.length > 0 && (
              <p className="text-xs text-muted-foreground">
                Skipped {count(skipped.length, "unsupported file")}: {skipped.slice(0, 8).join(", ")}
                {skipped.length > 8 ? "…" : ""}
              </p>
            )}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Add documents</CardTitle>
          <CardDescription>
            Supported: Markdown, text, CSV, JSON, HTML, XML, PDF, Word, PowerPoint, Excel and email files. cognee stores them, the
            local model builds the graph, and the ontology grounds the entities.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-6">
          <TargetFields value={target} onChange={setTarget} roles={roles} />
          <Tabs defaultValue="upload">
            <TabsList className="h-auto max-w-full flex-wrap">
              <TabsTrigger value="upload">Upload from this browser</TabsTrigger>
              <TabsTrigger value="path">Import a server folder</TabsTrigger>
            </TabsList>
            <TabsContent value="upload" className="flex flex-col gap-3 pt-3">
              <input ref={fileInput} type="file" multiple hidden onChange={(e) => setFiles([...(e.target.files ?? [])])} />
              <input
                ref={folderInput}
                type="file"
                multiple
                hidden
                {...({ webkitdirectory: "" } as Record<string, string>)}
                onChange={(e) => setFiles([...(e.target.files ?? [])])}
              />
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={() => fileInput.current?.click()}>
                  <FileIcon data-icon="inline-start" />
                  Choose files
                </Button>
                <Button variant="outline" onClick={() => folderInput.current?.click()}>
                  <FolderIcon data-icon="inline-start" />
                  Choose a folder
                </Button>
                {files.length > 0 && (
                  <span className="self-center text-sm text-muted-foreground">
                    {count(files.length, "file")}, {size(files.reduce((n, f) => n + f.size, 0))}
                  </span>
                )}
              </div>
              <div>
                <Button onClick={upload} disabled={running || !files.length || !target.dataset}>
                  <UploadIcon data-icon="inline-start" />
                  Upload and build
                </Button>
              </div>
            </TabsContent>
            <TabsContent value="path" className="flex flex-col gap-3 pt-3">
              <Field>
                <FieldLabel htmlFor="import-path">Folder path on the machine running the backend</FieldLabel>
                <Input id="import-path" className="font-mono" placeholder="/data/shared-drive/quality" value={path} onChange={(e) => setPath(e.target.value)} />
                <FieldDescription>Reads every supported file below the folder, skipping hidden folders. Use this for thousands of files.</FieldDescription>
              </Field>
              <div>
                <Button onClick={importPath} disabled={running || !path || !target.dataset}>
                  <FolderIcon data-icon="inline-start" />
                  Import and build
                </Button>
              </div>
            </TabsContent>
          </Tabs>
        </CardContent>
      </Card>

      <section className="flex flex-col gap-2">
        <h2 className="text-lg font-semibold text-title">Departments</h2>
        {visible.map((d) => (
          <DatasetRow key={d.name} dataset={d} onOpen={(doc) => setOpen({ dataset: d.name, document: doc })} />
        ))}
      </section>

      {memory.length > 0 && (
        <section className="flex flex-col gap-2">
          <h2 className="text-lg font-semibold text-title">Your memory</h2>
          {memory.map((d) => (
            <DatasetRow key={d.name} dataset={d} onOpen={(doc) => setOpen({ dataset: d.name, document: doc })} />
          ))}
        </section>
      )}

      <Alert>
        <InfoIcon />
        <AlertTitle>Where the data lives</AlertTitle>
        <AlertDescription>
          {Object.entries(status?.stores ?? {}).map(([k, v]) => (
            <span key={k} className="block">
              {k}: <span className="font-mono text-xs">{v}</span>
            </span>
          ))}
        </AlertDescription>
      </Alert>

      <DocumentSheet target={open} onClose={() => setOpen(null)} />
    </Page>
  )
}
