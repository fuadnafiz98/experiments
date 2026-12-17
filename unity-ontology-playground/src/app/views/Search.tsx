import { useState } from "react"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table"
import { SearchIcon } from "@workspace/ui/components/icons"
import { search, type Hit } from "../../engine/search.ts"
import { usePlayground } from "../context.tsx"
import { Nothing, SectionTitle, StateBadge, TypeBadge } from "../parts.tsx"

const TIER_LABEL = { TITLE: "Title or synonym ×100", DESCRIPTION: "Description or asset ×10", BODY: "Body ×1" }

export function SearchView() {
  const { state, persona, personas, update, go } = usePlayground()
  const [query, setQuery] = useState(state.world.searches[0])
  const [max, setMax] = useState(5)
  const result = search(state, persona, query, max)
  const all = search(state, persona, query, 1000)
  return (
    <div className="flex flex-col gap-8">
      <SectionTitle
        title="Search"
        description={
          <>
            The engine behind <code>ontology_search</code>, ported from the server. Every query term must match. A record ranks first on an exact table name in the query, then on how many terms hit its title or synonyms, then its description, tags or linked asset names, then its body. Ties go to the newest record, then to an exact title match.
          </>
        }
      />
      <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => e.preventDefault()}>
        <div className="flex min-w-64 flex-1 flex-col gap-1.5">
          <Label htmlFor="q">Keywords</Label>
          <div className="relative">
            <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-faint" />
            <Input id="q" className="pl-8" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="1 to 3 keywords" />
          </div>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="max">max_results</Label>
          <NativeSelect id="max" value={String(max)} onChange={(e) => setMax(Number(e.target.value))}>
            {[1, 2, 3, 5, 10].map((n) => (
              <NativeSelectOption key={n} value={n}>
                {n}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex flex-col gap-1.5">
          <Label htmlFor="cap">Candidate cap</Label>
          <NativeSelect id="cap" value={String(state.settings.candidateCap)} onChange={(e) => update((s) => ({ ...s, settings: { ...s.settings, candidateCap: Number(e.target.value) } }))}>
            {[2, 5, 2000].map((n) => (
              <NativeSelectOption key={n} value={n}>
                {n === 2000 ? "2000 (default)" : n}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
      </form>
      <div className="-mt-4 flex flex-wrap gap-1.5">
        {state.world.searches.map((s) => (
          <Button key={s} variant="secondary" size="xs" onClick={() => setQuery(s)}>
            {s}
          </Button>
        ))}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
        <span>Query terms:</span>
        {result.terms.map((t) => (
          <code key={t}>{t}</code>
        ))}
        <span className="ml-2">
          {all.hits.length} match for {persona.name}, {result.examined} candidates examined
        </span>
        {result.partial && <Badge variant="outline">partial: the candidate cap was reached</Badge>}
      </div>

      {result.hits.length === 0 ? (
        <Nothing title="Nothing matched every term">The tool description tells agents to retry with fewer or broader keywords.</Nothing>
      ) : (
        <ol className="flex flex-col gap-3">
          {result.hits.map((h) => (
            <HitCard key={h.id} hit={h} open={() => (h.kind === "page" ? go("pages", h.id) : go("knowledge"))} />
          ))}
        </ol>
      )}

      {result.rejected.length > 0 && (
        <section>
          <h3 className="mb-2 font-semibold text-title">Matched, but not returned to {persona.name}</h3>
          <ul className="flex flex-col gap-1 text-sm">
            {result.rejected.map((r) => (
              <li key={r.id} className="flex flex-wrap gap-2">
                <Badge variant="outline">{r.kind}</Badge>
                <span className="font-medium">{r.title}</span>
                <span className="text-muted-foreground">{r.reason}</span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h3 className="mb-2 font-semibold text-title">The same query for everyone</h3>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Person</TableHead>
              <TableHead>Results</TableHead>
              <TableHead>Hidden</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {personas.map((p) => {
              const r = search(state, p, query, max)
              return (
                <TableRow key={p.id}>
                  <TableCell className="font-medium">{p.name}</TableCell>
                  <TableCell className="whitespace-normal">{r.hits.map((h) => `${h.title} (${h.kind})`).join(", ") || "None"}</TableCell>
                  <TableCell className="tabular-nums">{r.rejected.length}</TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
      </section>
    </div>
  )
}

function HitCard({ hit, open }: { hit: Hit; open: () => void }) {
  const { state } = usePlayground()
  const snippet = hit.kind === "snippet" ? state.snippets.find((s) => s.id === hit.id) : undefined
  const page = hit.kind === "page" ? state.pages.find((p) => p.id === hit.id) : undefined
  return (
    <li className="grid gap-4 rounded-xl bg-panel p-4 md:grid-cols-[1fr_300px]">
      <div className="min-w-0">
        <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
          <span className="text-sm text-faint tabular-nums">#{hit.rank}</span>
          <Badge variant={hit.kind === "page" ? "default" : "outline"}>{hit.kind}</Badge>
          {page && <TypeBadge type={page.pageType} />}
          {page && <StateBadge state={page.state} />}
          {hit.domains.map((d) => (
            <Badge key={d} variant="ghost">
              {d}
            </Badge>
          ))}
        </div>
        <button className="text-left font-semibold text-title underline-offset-4 hover:underline" onClick={open}>
          {hit.title}
        </button>
        <p className="mt-1 line-clamp-3 text-sm text-muted-foreground">{page ? page.description : snippet?.body}</p>
        {snippet && <p className="mt-1 text-xs text-faint">From {state.sources.find((s) => s.id === snippet.sourceId)?.name}</p>}
      </div>
      <div className="text-sm">
        <div className="flex items-baseline justify-between">
          <span className="text-muted-foreground">Score</span>
          <span className="text-lg font-semibold text-title tabular-nums">{hit.score}</span>
        </div>
        <ul className="mt-1 flex flex-col gap-0.5 text-xs">
          {hit.exactAssetName && (
            <li className="flex justify-between">
              <span>Exact table name in query</span>
              <span className="tabular-nums">+1000</span>
            </li>
          )}
          {hit.matches.map((m) => (
            <li key={m.term} className="flex justify-between gap-2">
              <span className="truncate">
                <code>{m.term}</code> in {m.field}
              </span>
              <span className="shrink-0 text-faint">{TIER_LABEL[m.tier]}</span>
            </li>
          ))}
        </ul>
      </div>
    </li>
  )
}
