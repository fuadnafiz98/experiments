"use client";

import { useEffect, useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { BoltIcon, FilterIcon, SearchIcon, XIcon } from "@workspace/ui/components/icons";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@workspace/ui/components/input-group";
import { ItemGroup } from "@workspace/ui/components/item";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@workspace/ui/components/sheet";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group";
import { search, warmSearch } from "../../lib/api";
import type { SearchHit, SearchRequest, SearchResponse } from "../../lib/contract";
import { formatMs, plural } from "../format";
import { PageHeader } from "../page-header";
import { ReefCallList } from "../reef-calls";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { errorText, useDebounced, useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";
import { DegradedNotice } from "./degraded-notice";
import { FilterRail } from "./filter-rail";
import { AskAgentButton } from "./ask-agent";
import { ActivityStrip } from "./activity-strip";
import { QueryHelp } from "./query-help";
import { ExportMenu, SearchOptions } from "./search-options";
import { SearchResult } from "./search-result";
import { SearchHelp, useSearchHelp } from "./search-help";
import { activeFilterCount, modes, noFilters, scopes, sortsFor, useFilters, type Filters } from "./use-filters";

const PAGE = 20;

export function SearchView() {
  const { session, error: sessionError, reload: reloadSession } = useWorkspace();
  const { filters, update } = useFilters();
  const viewerId = session?.viewer.id;
  /** The search whose nearest results somebody wants to see although nothing speaks for them. */
  const [nearestFor, setNearestFor] = useState<string>();
  const request: SearchRequest = {
    query: filters.query, scope: filters.scope, mode: filters.mode, sort: filters.sort, channelIds: filters.channel, authorIds: filters.author,
    kinds: filters.kind, from: filters.from || undefined, to: filters.to || undefined, limit: PAGE,
    onePerThread: filters.perThread || undefined, rerank: filters.rerank || undefined, nearest: (filters.query !== "" && nearestFor === filters.query) || undefined,
  };
  useEffect(warmSearch, []);
  const [exported, setExported] = useState<{ key: string; text: string; failed: boolean }>();
  const { data, previous, error, loading, reload } = useResource(viewerId ? JSON.stringify({ viewerId, ...request }) : null,
    (signal) => search(request, signal), viewerId);
  // While the next answer loads, the last one stays in place so nothing jumps.
  const response = data ?? (loading ? previous : undefined);
  const chosen = activeFilterCount(filters);
  // Words that match well need no help, unless filters may hide what is meant.
  const unsure = data !== undefined && filters.query !== "" && data.fit !== null && (data.fit !== "words" || chosen > 0);
  const help = useSearchHelp(unsure ? { ...request, facets: false, nearest: undefined } : null, viewerId);
  const resultsKey = JSON.stringify({ viewerId, ...request });

  const filterRail = <FilterRail facets={response?.facets} filters={filters} update={update} />;
  const reefCalls = response ? <ReefCallList calls={[...response.reef, ...(unsure ? help.help?.reef ?? [] : [])]} /> : <LoadingRows rows={3} label="Loading requests" />;

  return (
    <>
      <PageHeader title="Search" description="Messages, threads, decisions and documents you can read" />
      <div className="flex min-h-0 flex-1">
        <aside aria-label="Filters" tabIndex={0} className="hidden w-60 shrink-0 overflow-y-auto border-r p-4 outline-none lg:block">{filterRail}</aside>
        <section aria-label="Results" className="flex min-w-0 flex-1 flex-col">
          <div className="flex shrink-0 flex-col gap-3 border-b p-3 sm:p-4">
            <QueryInput query={filters.query} onChange={(query) => update({ query })} />
            <Tabs value={filters.scope} onValueChange={(scope) => update({ scope: scope as Filters["scope"], kind: [] })}>
              <TabsList aria-label="What to search">{scopes.map(({ value, label }) => <TabsTrigger key={value} value={value}>{label}</TabsTrigger>)}</TabsList>
            </Tabs>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <ToggleGroup aria-label="How to match" size="sm" variant="outline" spacing={0} value={[filters.mode]} onValueChange={([mode]) => { if (mode) update({ mode: mode as Filters["mode"] }); }}>
                {modes.map(({ value, label }) => <ToggleGroupItem key={value} value={value}>{label}</ToggleGroupItem>)}
              </ToggleGroup>
              <div className="flex flex-wrap items-center gap-1">
                <PanelSheet className="lg:hidden" title="Filters" icon={<FilterIcon />} label={chosen ? `Filters (${chosen})` : "Filters"}>{filterRail}</PanelSheet>
                <PanelSheet className="xl:hidden" title="How Reef answered" icon={<BoltIcon />} label="Reef">{reefCalls}</PanelSheet>
                <SearchOptions filters={filters} update={update} />
                {response && response.hits.length > 0 && <ExportMenu request={request} onNotice={(text, failed = false) => setExported({ key: resultsKey, text, failed })} />}
                <NativeSelect size="sm" aria-label="Sort results" value={filters.sort} onChange={(event) => update({ sort: event.target.value as Filters["sort"] })}>
                  {sortsFor(filters.scope).map(({ value, label }) => <NativeSelectOption key={value} value={value}>{label}</NativeSelectOption>)}
                </NativeSelect>
              </div>
            </div>
            <div className="flex min-h-8 items-center justify-between gap-2">
              <p role="status" className="min-w-0 truncate text-xs text-muted-foreground tabular-nums">
                {loading ? "Searching…" : response ? describeResults(response) : ""}
              </p>
              {filters.query && <AskAgentButton question={filters.query} />}
            </div>
            {response?.understood && response.understood.length > 0 && (
              <ul aria-label="Conditions" className="flex flex-wrap gap-1.5">{response.understood.map(({ kind, text }) => <li key={`${kind}-${text}`} className="min-w-0"><Badge variant="secondary" className="max-w-full"><span className="truncate">{text}</span></Badge></li>)}</ul>
            )}
            {response?.notices?.map((notice) => <p key={notice} className="text-xs text-muted-foreground">{notice}</p>)}
            {exported && exported.key === resultsKey && exported.text && <p role={exported.failed ? "alert" : "status"} className={exported.failed ? "text-xs text-destructive" : "text-xs text-muted-foreground"}>{exported.text}</p>}
          </div>
          <div tabIndex={0} role="region" aria-label="Result list" className="flex min-h-0 flex-1 flex-col overflow-y-auto outline-none">
            {response?.degraded && <div className="p-3 pb-0"><DegradedNotice degraded={response.degraded} /></div>}
            {response && !response.degraded && filters.mode === "semantic" && session?.comparesPrivateMeaning === false && (
              <p className="px-4 pt-3 text-xs text-muted-foreground">Private channels and direct messages are not part of semantic search. Choose Text or Hybrid to search them by words.</p>
            )}
            {response && <ActivityStrip facet={response.facets.find(({ field }) => field === "month")} filters={filters} update={update} />}
            {response?.highlightedBy === "app" && response.hits.length > 0 && <p className="px-4 pt-3 text-xs text-muted-foreground">Shoal marked the matching words itself, because Reef is busy or could not mark all of them.</p>}
            {unsure && <SearchHelp {...help} onSearch={(query) => update({ query, ...noFilters })} />}
            {sessionError ? <ErrorState title="Shoal did not load" message={sessionError} onRetry={reloadSession} />
                : error ? <ErrorState title="Search failed" message={error} onRetry={reload} />
                  : !response ? <div className="p-4"><LoadingRows rows={6} label="Loading results" avatar /></div>
                    : response.withheld ? (
                      <EmptyState icon={SearchIcon} title="Nothing found" description={chosen ? "Nothing matches this search with these filters." : "Nothing matches this search. Other words may find it."}>
                        <Button variant="outline" size="sm" onClick={() => setNearestFor(filters.query)}>Show the nearest results anyway</Button>
                        {chosen > 0 && <Button variant="outline" size="sm" onClick={() => update(noFilters)}>Clear filters</Button>}
                      </EmptyState>
                    ) : !response.hits.length ? (
                      <EmptyState icon={SearchIcon} title="Nothing found" description={chosen ? "No result matches these filters." : "Try other words, or another kind of match."}>
                        {chosen > 0 && <Button variant="outline" size="sm" onClick={() => update(noFilters)}>Clear filters</Button>}
                      </EmptyState>
                    ) : <Results key={resultsKey} first={response} request={request} />}
          </div>
        </section>
        <aside aria-label="How Reef answered" tabIndex={0} className="hidden w-72 shrink-0 flex-col gap-3 overflow-y-auto border-l p-4 outline-none xl:flex">
          <h2 className="text-sm">How Reef answered</h2>
          {reefCalls}
        </aside>
      </div>
    </>
  );
}

function describeResults({ hits, total, threads, fit, correctedQuery, tookMs, rerankMs }: SearchResponse): string {
  // Messages without replies count as a thread of one.
  const count = total === null ? `Best ${hits.length} results` : `${plural(total, "result")}${threads ? ` in ${plural(threads, "thread")}` : ""}`;
  if (fit === "weak" && hits.length) return `Nothing close found. The nearest ${hits.length} in ${formatMs(tookMs)}`;
  return `${count}${correctedQuery ? ` for “${correctedQuery}”` : ""} in ${formatMs(tookMs)}${typeof rerankMs === "number" ? `, reranking took ${formatMs(rerankMs)} of it` : ""}`;
}

function QueryInput({ query, onChange }: { query: string; onChange: (query: string) => void }) {
  const [text, setText] = useState(query);
  const [seen, setSeen] = useState(query);
  const [sent, setSent] = useState(query);
  const settled = useDebounced(text.trim(), 250);

  // Following a link changes the address without typing. Our own updates also arrive here, late, and must not undo newer typing.
  if (query !== seen) {
    setSeen(query);
    if (query !== sent) { setSent(query); setText(query); }
  }
  useEffect(() => {
    if (settled !== text.trim() || settled === sent) return;
    setSent(settled);
    onChange(settled);
  }, [settled, text, sent, onChange]);

  return (
    <InputGroup>
      <InputGroupAddon><SearchIcon /></InputGroupAddon>
      <InputGroupInput type="search" autoFocus aria-label="Search the workspace" placeholder="Search the workspace" value={text} onChange={(event) => setText(event.target.value)} className="[&::-webkit-search-cancel-button]:hidden" />
      <InputGroupAddon align="inline-end">
        {text && <InputGroupButton size="icon-xs" aria-label="Clear search" onClick={() => setText("")}><XIcon /></InputGroupButton>}
        <QueryHelp />
      </InputGroupAddon>
    </InputGroup>
  );
}

/** The next page begins where the last one ended, also when new messages arrive in between. */
function Results({ first, request }: { first: SearchResponse; request: SearchRequest }) {
  const [more, setMore] = useState<SearchHit[]>([]);
  const [cursor, setCursor] = useState(first.nextCursor ?? null);
  const [state, setState] = useState<{ loading: boolean; error?: string }>({ loading: false });
  const seen = new Set(first.hits.map(({ id }) => id));
  const hits = [...first.hits, ...more.filter(({ id }) => !seen.has(id) && seen.add(id))];

  async function load() {
    if (!cursor) return;
    setState({ loading: true });
    try {
      const next = await search({ ...request, cursor, facets: false });
      setMore([...more, ...next.hits]);
      setCursor(next.nextCursor ?? null);
      setState({ loading: false });
    } catch (reason) {
      setState({ loading: false, error: errorText(reason) });
    }
  }

  return (
    <div className="flex flex-col items-center gap-3 p-2 pb-6">
      <ItemGroup className="gap-1">{hits.map((hit) => <div key={`${hit.scope}-${hit.id}`} role="listitem"><SearchResult hit={hit} request={request} /></div>)}</ItemGroup>
      {state.error && <p role="alert" className="text-sm text-destructive">More results did not load. {state.error}</p>}
      {cursor && <Button variant="outline" size="sm" disabled={state.loading} onClick={() => void load()}>{state.loading ? "Loading…" : "Show more results"}</Button>}
    </div>
  );
}

function PanelSheet({ title, icon, label, className, children }: { title: string; icon: React.ReactNode; label: string; className: string; children: React.ReactNode }) {
  return (
    <Sheet>
      <SheetTrigger render={<Button variant="outline" size="sm" className={className} />}>{icon}{label}</SheetTrigger>
      <SheetContent className="gap-0">
        <div className="flex h-12 shrink-0 items-center border-b px-4"><SheetTitle className="text-sm">{title}</SheetTitle></div>
        <div className="min-h-0 flex-1 overflow-y-auto p-4">{children}</div>
      </SheetContent>
    </Sheet>
  );
}
