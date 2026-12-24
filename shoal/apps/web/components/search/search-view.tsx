"use client";

import { useEffect, useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { BoltIcon, FilterIcon, SearchIcon, XIcon } from "@workspace/ui/components/icons";
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from "@workspace/ui/components/input-group";
import { ItemGroup } from "@workspace/ui/components/item";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Sheet, SheetContent, SheetTitle, SheetTrigger } from "@workspace/ui/components/sheet";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group";
import { search } from "../../lib/api";
import type { SearchHit, SearchResponse } from "../../lib/contract";
import { formatMs, plural } from "../format";
import { PageHeader } from "../page-header";
import { ReefCallList } from "../reef-calls";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { errorText, useDebounced, useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";
import { DegradedNotice } from "./degraded-notice";
import { FilterRail } from "./filter-rail";
import { AskAgentButton } from "./ask-agent";
import { ResultItem } from "./result-item";
import { SearchHelp, useSearchHelp } from "./search-help";
import { activeFilterCount, modes, noFilters, scopes, sorts, useFilters, type Filters } from "./use-filters";

const PAGE = 20;

export function SearchView() {
  const { session, error: sessionError, reload: reloadSession } = useWorkspace();
  const { filters, update } = useFilters();
  const viewerId = session?.viewer.id;
  const request = {
    query: filters.query, scope: filters.scope, mode: filters.mode, sort: filters.sort, channelIds: filters.channel, authorIds: filters.author,
    kinds: filters.kind, from: filters.from || undefined, to: filters.to || undefined, limit: PAGE,
  };
  const { data, previous, error, loading, reload } = useResource(viewerId ? JSON.stringify({ viewerId, ...request }) : null,
    (signal) => search(request, signal), viewerId);
  // While the next answer loads, the last one stays in place so nothing jumps.
  const response = data ?? (loading ? previous : undefined);
  const chosen = activeFilterCount(filters);
  // Words that match well need no help, unless filters may hide what is meant.
  const unsure = data !== undefined && filters.query !== "" && data.fit !== null && (data.fit !== "words" || chosen > 0);
  const help = useSearchHelp(unsure ? { ...request, facets: false } : null, viewerId);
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
              <div className="flex shrink-0 items-center gap-1">
                <PanelSheet className="lg:hidden" title="Filters" icon={<FilterIcon />} label={chosen ? `Filters (${chosen})` : "Filters"}>{filterRail}</PanelSheet>
                <PanelSheet className="xl:hidden" title="How Reef answered" icon={<BoltIcon />} label="Reef">{reefCalls}</PanelSheet>
                <NativeSelect size="sm" aria-label="Sort results" value={filters.sort} onChange={(event) => update({ sort: event.target.value as Filters["sort"] })}>
                  {sorts.map(({ value, label }) => <NativeSelectOption key={value} value={value}>{label}</NativeSelectOption>)}
                </NativeSelect>
              </div>
            </div>
            <div className="flex min-h-8 items-center justify-between gap-2">
              <p role="status" className="min-w-0 truncate text-xs text-muted-foreground tabular-nums">
                {loading ? "Searching…" : response ? describeResults(response) : ""}
              </p>
              {filters.query && <AskAgentButton question={filters.query} />}
            </div>
          </div>
          <div tabIndex={0} role="region" aria-label="Result list" className="flex min-h-0 flex-1 flex-col overflow-y-auto outline-none">
            {response?.degraded && <div className="p-3 pb-0"><DegradedNotice degraded={response.degraded} /></div>}
            {response && !response.degraded && filters.mode === "semantic" && session?.comparesPrivateMeaning === false && (
              <p className="px-4 pt-3 text-xs text-muted-foreground">Private channels and direct messages are not part of semantic search. Choose Text or Hybrid to search them by words.</p>
            )}
            {unsure && <SearchHelp {...help} onSearch={(query) => update({ query, ...noFilters })} />}
            {sessionError ? <ErrorState title="Shoal did not load" message={sessionError} onRetry={reloadSession} />
                : error ? <ErrorState title="Search failed" message={error} onRetry={reload} />
                  : !response ? <div className="p-4"><LoadingRows rows={6} label="Loading results" avatar /></div>
                    : !response.hits.length ? (
                      <EmptyState icon={SearchIcon} title="Nothing found" description={chosen ? "No result matches these filters." : "Try other words, or another kind of match."}>
                        {chosen > 0 && <Button variant="outline" size="sm" onClick={() => update(noFilters)}>Clear filters</Button>}
                      </EmptyState>
                    ) : <Results key={resultsKey} first={response.hits} total={response.total}
                          loadMore={(offset) => search({ ...request, offset, facets: false }).then(({ hits }) => hits)} />}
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

function describeResults({ hits, total, fit, correctedQuery, tookMs }: SearchResponse): string {
  const count = total === null ? `Best ${hits.length} results` : plural(total, "result");
  if (fit === "weak" && hits.length) return `Nothing close found. The nearest ${hits.length} in ${formatMs(tookMs)}`;
  return `${count}${correctedQuery ? ` for “${correctedQuery}”` : ""} in ${formatMs(tookMs)}`;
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
      {text && <InputGroupAddon align="inline-end"><InputGroupButton size="icon-xs" aria-label="Clear search" onClick={() => setText("")}><XIcon /></InputGroupButton></InputGroupAddon>}
    </InputGroup>
  );
}

function Results({ first, total, loadMore }: { first: SearchHit[]; total: number | null; loadMore: (offset: number) => Promise<SearchHit[]> }) {
  const [more, setMore] = useState<SearchHit[]>([]);
  const [ended, setEnded] = useState(false);
  const [state, setState] = useState<{ loading: boolean; error?: string }>({ loading: false });
  const hits = [...first, ...more];
  const complete = ended || first.length < PAGE || (total !== null && hits.length >= total);

  async function load() {
    setState({ loading: true });
    try {
      const next = await loadMore(hits.length);
      setMore([...more, ...next]);
      setEnded(next.length < PAGE);
      setState({ loading: false });
    } catch (reason) {
      setState({ loading: false, error: errorText(reason) });
    }
  }

  return (
    <div className="flex flex-col items-center gap-3 p-2 pb-6">
      <ItemGroup className="gap-1">{hits.map((hit) => <div key={`${hit.scope}-${hit.id}`} role="listitem"><ResultItem hit={hit} /></div>)}</ItemGroup>
      {state.error && <p role="alert" className="text-sm text-destructive">More results did not load. {state.error}</p>}
      {!complete && <Button variant="outline" size="sm" disabled={state.loading} onClick={() => void load()}>{state.loading ? "Loading…" : "Show more results"}</Button>}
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
