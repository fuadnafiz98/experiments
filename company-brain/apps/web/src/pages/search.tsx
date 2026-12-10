import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { CodeBlock, CodeBlockActions, CodeBlockContent, CodeBlockCopyButton, CodeBlockHeader, CodeBlockTitle } from "@workspace/ui/components/code-block"
import { Field, FieldDescription, FieldLabel } from "@workspace/ui/components/field"
import { ArrowRightIcon, CircleXIcon } from "@workspace/ui/components/icons"
import { Input } from "@workspace/ui/components/input"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@workspace/ui/components/select"
import { Spinner } from "@workspace/ui/components/spinner"
import { Switch } from "@workspace/ui/components/switch"
import { Textarea } from "@workspace/ui/components/textarea"

import { DeptDot, DatasetBadges, NeedsSetup, useReady } from "@/components/brain-ui"
import { Page } from "@/components/site-header"
import { count, api, datasetTitle, useApi, type SearchResult, type SearchType } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { pressable } from "@/lib/motion"

type Block = { dataset_name?: string; dataset_id?: string; search_result?: unknown; [key: string]: unknown }

function asText(value: unknown): string | null {
  if (typeof value === "string") return value
  if (Array.isArray(value) && value.every((v) => typeof v === "string")) return value.join("\n\n")
  return null
}

/* One dataset's result: plain text when cognee returned text, otherwise the raw JSON. */
function ResultBlock({ block, index }: { block: Block; index: number }) {
  const { datasets } = useBrain()
  const inner = "search_result" in block ? block.search_result : block
  const text = asText(inner)
  const raw = JSON.stringify(inner, null, 2)
  const title = block.dataset_name ? datasetTitle(datasets, block.dataset_name) : `Result ${index + 1}`
  return (
    <CodeBlock>
      <CodeBlockHeader>
        <CodeBlockTitle title={title}>{title}</CodeBlockTitle>
        <CodeBlockActions>
          {Array.isArray(inner) && <span className="shrink-0 text-xs text-muted-foreground">{count(inner.length, "item")}</span>}
          <CodeBlockCopyButton value={text ?? raw} />
        </CodeBlockActions>
      </CodeBlockHeader>
      <CodeBlockContent wrap className="max-h-[28rem] text-xs">
        {text ?? raw}
      </CodeBlockContent>
    </CodeBlock>
  )
}

export function SearchPage() {
  const ready = useReady()
  const { datasets, me } = useBrain()
  const { data: types } = useApi<SearchType[]>(ready ? "/api/search/types" : null)
  const [type, setType] = React.useState("GRAPH_COMPLETION")
  const [query, setQuery] = React.useState("Which suppliers are linked to the NV-7A porosity defect?")
  const [chosen, setChosen] = React.useState<string[]>([])
  const [topK, setTopK] = React.useState(10)
  const [onlyContext, setOnlyContext] = React.useState(false)
  const [running, setRunning] = React.useState(false)
  const [result, setResult] = React.useState<SearchResult | null>(null)

  const all = datasets.filter((d) => !d.memory_of || d.memory_of === me?.id)
  const current = types?.find((t) => t.id === type)
  const items = (types ?? []).map((t) => ({ value: t.id, label: t.label }))

  React.useEffect(() => {
    if (type === "CYPHER") setQuery("MATCH (n:Node) WHERE n.type = 'Entity' RETURN n.name LIMIT 20")
  }, [type])

  const run = async () => {
    setRunning(true)
    try {
      setResult(
        await api<SearchResult>("/api/search", {
          method: "POST",
          json: { query, search_type: type, datasets: chosen.length ? chosen : null, top_k: topK, only_context: onlyContext },
        })
      )
    } catch (error) {
      setResult({ search_type: type, query, searched: [], denied: [], elapsed_ms: 0, error: (error as Error).message, results: [] })
    } finally {
      setRunning(false)
    }
  }

  if (!ready) {
    return (
      <Page title="Search lab">
        <NeedsSetup />
      </Page>
    )
  }

  const blocks = (Array.isArray(result?.results) ? result.results : result ? [result.results] : []) as Block[]

  return (
    <Page
      wide
      title="Search lab"
      description="Every cognee search type, run directly with the acting person's permissions. Pick datasets they cannot read to see cognee refuse them."
    >
      <div className="grid gap-4 lg:grid-cols-[360px_1fr]">
        <Card>
          <CardContent>
            <form
              className="flex flex-col gap-4"
              onSubmit={(e) => {
                e.preventDefault()
                run()
              }}
            >
              <Field>
                <FieldLabel>Search type</FieldLabel>
                <Select items={items} value={type} onValueChange={(v) => v && setType(v as string)}>
                  <SelectTrigger className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent alignItemWithTrigger={false}>
                    {[
                      ["Uses the local model", true],
                      ["No model call", false],
                    ].map(([label, llm]) => (
                      <SelectGroup key={String(label)}>
                        <SelectLabel>{label}</SelectLabel>
                        {(types ?? [])
                          .filter((t) => t.llm === llm)
                          .map((t) => (
                            <SelectItem key={t.id} value={t.id}>
                              {t.label}
                            </SelectItem>
                          ))}
                      </SelectGroup>
                    ))}
                  </SelectContent>
                </Select>
                {current && <FieldDescription>{current.about}</FieldDescription>}
              </Field>
              <Field>
                <FieldLabel htmlFor="search-query">{type === "CYPHER" ? "Cypher query" : "Query"}</FieldLabel>
                <Textarea
                  id="search-query"
                  rows={4}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  className={type === "CYPHER" ? "font-mono text-xs" : ""}
                />
              </Field>
              <div className="flex flex-col gap-2">
                <span className="text-sm font-medium">Datasets</span>
                <span className="text-xs text-muted-foreground">None ticked searches everything {me?.name ?? "this person"} can read.</span>
                {all.map((d) => (
                  <Field key={d.name} orientation="horizontal">
                    <Checkbox
                      id={`search-${d.name}`}
                      checked={chosen.includes(d.name)}
                      onCheckedChange={(on) => setChosen(on ? [...chosen, d.name] : chosen.filter((x) => x !== d.name))}
                    />
                    <FieldLabel
                      htmlFor={`search-${d.name}`}
                      className={`min-w-0 [overflow-wrap:anywhere] ${d.readable ? "font-normal" : "font-normal text-faint"}`}
                    >
                      <DeptDot name={d.name} className={d.readable ? "" : "opacity-40"} />
                      {d.title}
                      {!d.readable && <span className="shrink-0 text-xs"> (no access)</span>}
                    </FieldLabel>
                  </Field>
                ))}
              </div>
              <div className="grid grid-cols-2 items-end gap-3">
                <Field>
                  <FieldLabel htmlFor="search-topk">Top k</FieldLabel>
                  <Input id="search-topk" type="number" min={1} max={50} value={topK} onChange={(e) => setTopK(Number(e.target.value) || 10)} />
                </Field>
                <Field orientation="horizontal" className="pb-2">
                  <Switch id="search-context" checked={onlyContext} onCheckedChange={setOnlyContext} />
                  <FieldLabel htmlFor="search-context">Context only</FieldLabel>
                </Field>
              </div>
              <Button type="submit" disabled={running || !query.trim()}>
                {running ? <Spinner data-icon="inline-start" /> : <ArrowRightIcon data-icon="inline-start" />}
                Run search
              </Button>
            </form>
          </CardContent>
        </Card>

        <div className="flex min-w-0 flex-col gap-4">
          {result ? (
            <>
              <Card size="sm">
                <CardHeader>
                  <CardTitle className="[overflow-wrap:anywhere]">
                    {types?.find((t) => t.id === result.search_type)?.label} · {(result.elapsed_ms / 1000).toFixed(1)}s
                  </CardTitle>
                  <CardDescription className="[overflow-wrap:anywhere]">
                    cognee.search(query_type=SearchType.{result.search_type}) as {me?.name}
                  </CardDescription>
                </CardHeader>
                <CardContent className="flex flex-col gap-2">
                  <DatasetBadges readable={result.searched} notReadable={result.denied} />
                  {result.denied.length > 0 && (
                    <p className="text-xs text-muted-foreground">
                      Struck-through datasets were asked for but refused: this person has no read permission on them.
                    </p>
                  )}
                  {result.error && (
                    <p className="flex items-start gap-1.5 text-sm text-destructive">
                      <CircleXIcon className="mt-0.5 size-4 shrink-0" />
                      {result.error}
                    </p>
                  )}
                  {!result.error && result.searched.length === 0 && (
                    <Badge variant="outline">Nothing searched</Badge>
                  )}
                </CardContent>
              </Card>
              {blocks.map((block, i) => (
                <ResultBlock key={i} block={block} index={i} />
              ))}
              {!result.error && blocks.length === 0 && <p className="text-sm text-muted-foreground">No results.</p>}
            </>
          ) : (
            <Card>
              <CardHeader>
                <CardTitle>Search types</CardTitle>
                <CardDescription>What each cognee search type does.</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col divide-y divide-border/60">
                {types?.map((t) => (
                  <button
                    key={t.id}
                    type="button"
                    className={`flex flex-col gap-0.5 rounded-md py-2 text-left hover:text-foreground ${pressable}`}
                    onClick={() => setType(t.id)}
                  >
                    <span className="flex items-center gap-2 text-sm font-medium">
                      {t.label}
                      <Badge variant="outline" className="font-mono">
                        {t.id}
                      </Badge>
                      {!t.llm && <Badge variant="secondary">No model call</Badge>}
                    </span>
                    <span className="text-sm text-muted-foreground">{t.about}</span>
                  </button>
                ))}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </Page>
  )
}
