import { Fragment, useMemo, useState } from "react"
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Input } from "@workspace/ui/components/input"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Slider } from "@workspace/ui/components/slider"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { Textarea } from "@workspace/ui/components/textarea"
import { PlusIcon, RefreshIcon, TriangleAlertIcon } from "@workspace/ui/components/icons"
import { canListSnippets, canSeeDomain, canSeeSnippetInSearch, snippetDomains, snippetTables } from "../../engine/access.ts"
import { editSourceFiles, previewSync, promote, sync } from "../../engine/store.ts"
import type { Snippet } from "../../engine/types.ts"
import { usePlayground } from "../context.tsx"
import { Links, SectionTitle } from "../parts.tsx"

export function KnowledgeView() {
  const { state, persona, apply, update } = usePlayground()
  const [sourceId, setSourceId] = useState(state.sources[0]?.id)
  const source = state.sources.find((s) => s.id === sourceId) ?? state.sources[0]
  const [fileIndex, setFileIndex] = useState(0)
  const file = source.files[fileIndex] ?? source.files[0]
  const preview = useMemo(() => previewSync(state, source.id), [state, source.id])
  const runs = state.runs.filter((r) => r.sourceId === source.id)
  const admin = canListSnippets(persona, state)

  const setFiles = (files: typeof source.files) => apply(editSourceFiles(state, persona, source.id, files))

  return (
    <div className="flex flex-col gap-10">
      <section>
        <SectionTitle
          title="Sources and syncs"
          description="A connector turns one kind of source into snippets: markdown_folder makes one snippet per ## section, csv_glossary one per row. Edit the files below as if you were editing the wiki, then sync. Each sync replaces everything the source sent before."
        />
        <div className="mb-4 flex flex-wrap gap-2">
          {state.sources.map((s) => (
            <Button key={s.id} variant={s.id === source.id ? "default" : "secondary"} size="sm" onClick={() => (setSourceId(s.id), setFileIndex(0))}>
              {s.name}
              <span className="font-mono text-xs opacity-70">{s.connector}</span>
            </Button>
          ))}
        </div>
        <div className="grid gap-4 lg:grid-cols-[240px_1fr_320px]">
          <div className="flex flex-col gap-1">
            {source.files.map((f, i) => (
              <div key={f.path + i} className={`group flex items-center gap-1 rounded-lg ${i === fileIndex ? "bg-chip" : "hover:bg-panel"}`}>
                <button className="min-w-0 flex-1 truncate px-3 py-1.5 text-left font-mono text-xs" onClick={() => setFileIndex(i)}>
                  {f.path}
                </button>
                <Button variant="ghost" size="icon-xs" aria-label={`Delete ${f.path}`} onClick={() => (setFiles(source.files.filter((_, j) => j !== i)), setFileIndex(0))}>
                  ×
                </Button>
              </div>
            ))}
            <Button
              variant="ghost"
              size="sm"
              className="mt-1 self-start"
              onClick={() => {
                const md = source.connector === "markdown_folder"
                setFiles([...source.files, { path: md ? `notes/new-${source.files.length + 1}.md` : `extra-${source.files.length + 1}.csv`, text: md ? `+++\ntitle = "New note"\ntables = []\n+++\n\nWrite the rule here.\n` : "term,definition,synonyms,tables\n" }])
                setFileIndex(source.files.length)
              }}
            >
              <PlusIcon />
              Add file
            </Button>
            <Button variant="ghost" size="sm" className="self-start" onClick={() => (setFiles(source.files.slice(0, 1)), setFileIndex(0))}>
              Delete all but one
            </Button>
          </div>
          <div className="flex min-w-0 flex-col gap-2">
            {file ? (
              <>
                <Input aria-label="File path" className="font-mono text-xs" value={file.path} onChange={(e) => setFiles(source.files.map((f, i) => (i === fileIndex ? { ...f, path: e.target.value } : f)))} />
                <Textarea aria-label="File contents" className="min-h-80 font-mono text-xs" value={file.text} onChange={(e) => setFiles(source.files.map((f, i) => (i === fileIndex ? { ...f, text: e.target.value } : f)))} />
              </>
            ) : (
              <p className="text-sm text-faint">This source has no files.</p>
            )}
          </div>
          <div className="flex flex-col gap-3">
            <div className="rounded-xl bg-panel p-4">
              <h3 className="font-semibold text-title">Next sync</h3>
              <dl className="mt-2 grid grid-cols-2 gap-1 text-sm tabular-nums">
                <dt className="text-muted-foreground">Added</dt>
                <dd>{preview.added.length}</dd>
                <dt className="text-muted-foreground">Updated</dt>
                <dd>{preview.updated.length}</dd>
                <dt className="text-muted-foreground">Unchanged</dt>
                <dd>{preview.unchanged}</dd>
                <dt className="text-muted-foreground">Removed</dt>
                <dd>
                  {preview.removed.length} of {preview.existing}
                </dd>
              </dl>
              {preview.skipped.length > 0 && (
                <ul className="mt-2 text-xs text-warning">
                  {preview.skipped.map((s) => (
                    <li key={s.id}>
                      {s.id}: {s.reason}
                    </li>
                  ))}
                </ul>
              )}
              {preview.failSafe && (
                <Alert className="mt-3" variant="destructive">
                  <TriangleAlertIcon />
                  <AlertTitle>Fail-safe will refuse this run</AlertTitle>
                  <AlertDescription>
                    It removes {preview.removed.length} snippets: more than 10, and more than {Math.round(state.settings.failSafeShare * 100)}% of {preview.existing}.
                  </AlertDescription>
                </Alert>
              )}
              <div className="mt-3 flex flex-wrap gap-2">
                <Button onClick={() => apply(sync(state, persona, source.id, false))}>
                  <RefreshIcon />
                  Sync
                </Button>
                <Button variant="outline" onClick={() => apply(sync(state, persona, source.id, true))}>
                  Sync with force
                </Button>
              </div>
              {!admin && <p className="mt-2 text-xs text-faint">Syncs need a metastore admin. As {persona.name}, the server refuses.</p>}
            </div>
            <div className="rounded-xl bg-panel p-4">
              <div className="flex items-center justify-between text-sm">
                <span className="font-medium">Fail-safe share</span>
                <span className="tabular-nums">{Math.round(state.settings.failSafeShare * 100)}%</span>
              </div>
              <Slider className="mt-3" min={5} max={100} step={5} value={[state.settings.failSafeShare * 100]} onValueChange={(v) => update((s) => ({ ...s, settings: { ...s.settings, failSafeShare: (Array.isArray(v) ? v[0] : v) / 100 } }))} aria-label="Fail-safe share" />
              <p className="mt-2 text-xs text-faint">The server setting server.knowledge.fail-safe-share. A run that removes more than 10 snippets and more than this share fails safe.</p>
            </div>
            <div>
              <h3 className="mb-1 text-sm font-semibold text-title">Run history</h3>
              <ul className="flex flex-col gap-1 text-xs">
                {runs.slice(0, 8).map((r) => (
                  <li key={r.id} className="flex flex-wrap items-center gap-2">
                    <Badge variant={r.state === "SUCCEEDED" ? "secondary" : "destructive"}>{r.state}</Badge>
                    <span className="tabular-nums text-muted-foreground">
                      +{r.added.length} ~{r.updated.length} −{r.removed.length}
                      {r.forced ? " forced" : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </div>
        </div>
      </section>
      <SnippetList />
    </div>
  )
}

function SnippetList() {
  const { state, persona, apply } = usePlayground()
  const [filter, setFilter] = useState("")
  const [open, setOpen] = useState<string>()
  const admin = canListSnippets(persona, state)
  const list = state.snippets.filter((s) => !filter || `${s.title} ${s.body} ${s.synonyms.join(" ")}`.toLowerCase().includes(filter.toLowerCase()))
  return (
    <section>
      <SectionTitle
        title={`Snippets (${state.snippets.length})`}
        description={
          admin
            ? "The learned layer. Nobody edits a snippet: change the source and sync, or promote it to a draft page and edit that. A snippet's domains come from the tables it links."
            : `Only metastore admins list or read snippets directly. ${persona.name} only meets them through search. The column on the right shows which ones search would return to them.`
        }
        action={<Input className="w-56" placeholder="Filter snippets" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter snippets" />}
      />
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Title</TableHead>
            <TableHead>Source</TableHead>
            <TableHead>Domains</TableHead>
            <TableHead>Tables</TableHead>
            <TableHead>In search for {persona.name}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {list.map((s) => {
            const visible = canSeeSnippetInSearch(persona, s, state)
            return (
              <Fragment key={s.id}>
                <TableRow className="cursor-pointer" onClick={() => setOpen(open === s.id ? undefined : s.id)}>
                  <TableCell className="font-medium">{admin ? s.title : visible ? s.title : <span className="text-faint">Hidden</span>}</TableCell>
                  <TableCell className="text-muted-foreground">{state.sources.find((x) => x.id === s.sourceId)?.name}</TableCell>
                  <TableCell className="text-muted-foreground">{snippetDomains(s, state).join(", ") || "None"}</TableCell>
                  <TableCell className="tabular-nums text-muted-foreground">{snippetTables(s).length}</TableCell>
                  <TableCell>{visible ? <Badge variant="secondary">Visible</Badge> : <Badge variant="outline">Hidden</Badge>}</TableCell>
                </TableRow>
                {open === s.id && (admin || visible) && (
                  <TableRow>
                    <TableCell colSpan={5} className="bg-panel">
                      <SnippetDetail snippet={s} promote={(domain) => apply(promote(state, persona, s.id, domain))} />
                    </TableCell>
                  </TableRow>
                )}
              </Fragment>
            )
          })}
        </TableBody>
      </Table>
    </section>
  )
}

function SnippetDetail({ snippet, promote: onPromote }: { snippet: Snippet; promote: (domain: string) => boolean }) {
  const { state, persona } = usePlayground()
  const domains = state.domains.filter((d) => canSeeDomain(persona, d, state))
  const [domain, setDomain] = useState(snippetDomains(snippet, state)[0] ?? domains[0]?.id)
  return (
    <div className="grid gap-4 py-2 whitespace-normal md:grid-cols-[1fr_280px]">
      <div className="min-w-0">
        <div className="mb-2 flex flex-wrap gap-1.5 text-xs text-faint">
          <span className="font-mono">{snippet.externalId}</span>
          {snippet.kind && <Badge variant="outline">{snippet.kind}</Badge>}
          <span>updated {snippet.updated.slice(0, 10)}</span>
          {snippet.synonyms.length > 0 && <span>synonyms: {snippet.synonyms.join(", ")}</span>}
        </div>
        <pre className="font-mono text-xs leading-relaxed whitespace-pre-wrap">{snippet.body}</pre>
      </div>
      <div className="flex flex-col gap-3">
        <Links links={snippet.links} />
        <div className="flex flex-wrap items-center gap-2">
          <NativeSelect size="sm" value={domain} onChange={(e) => setDomain(e.target.value)} aria-label="Domain for the promoted page">
            {domains.map((d) => (
              <NativeSelectOption key={d.id} value={d.id}>
                {d.name}
              </NativeSelectOption>
            ))}
          </NativeSelect>
          <Button size="sm" onClick={() => onPromote(domain)}>
            Promote to draft page
          </Button>
        </div>
      </div>
    </div>
  )
}
