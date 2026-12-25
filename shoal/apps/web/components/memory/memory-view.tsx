"use client";

import { useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { BookmarkIcon, SearchIcon } from "@workspace/ui/components/icons";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@workspace/ui/components/input-group";
import { Input } from "@workspace/ui/components/input";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { getMemory, type MemoryQuery, type MemoryResponse } from "../../lib/api";
import type { Id } from "../../lib/contract";
import { channelLabel } from "../channel-name";
import { formatMs, plural } from "../format";
import { isKind, kinds, statuses, type Kind, type Status } from "../kind-badge";
import { PageHeader } from "../page-header";
import { EmptyState, ErrorState, LoadingRows } from "../states";
import { useDebounced, useResource } from "../use-resource";
import { AskAgentButton } from "../search/ask-agent";
import { DegradedNotice } from "../search/degraded-notice";
import { useWorkspace } from "../workspace-provider";
import { DraftList } from "./draft-list";
import { linkReplacements } from "./replacements";
import { RecordTable } from "./record-table";
import { RecordTimeline } from "./record-timeline";

const SHOWN = 50;

interface RecordFilters { status: Status | ""; channelId: string; ownerId: string; from: string; to: string }
const anything: RecordFilters = { status: "", channelId: "", ownerId: "", from: "", to: "" };

export function MemoryView() {
  const params = useSearchParams();
  const { session, error: sessionError, reload: reloadSession } = useWorkspace();
  const linked = params.get("record");
  const [kind, setKind] = useState<Kind | "all">(isKind(params.get("kind")) ? params.get("kind") as Kind : "all");
  const [filters, setFilters] = useState(anything);
  const [view, setView] = useState("table");
  const [text, setText] = useState("");
  const [shown, setShown] = useState(SHOWN);
  const query = useDebounced(text.trim(), 250);
  /** The search whose nearest records somebody wants to see although nothing speaks for them. */
  const [nearestFor, setNearestFor] = useState<string>();
  const viewerId = session?.viewer.id;

  const shared = { status: filters.status || undefined, channelId: filters.channelId || undefined, ownerId: filters.ownerId || undefined, from: filters.from || undefined, to: filters.to || undefined, q: query, nearest: query !== "" && nearestFor === query ? true as const : undefined };
  const every = useRecords(viewerId, shared);
  const narrowed = useRecords(kind === "all" ? undefined : viewerId, { ...shared, kind });
  // Replaced decisions name their successor whatever the filters hide, so the decisions are also loaded on their own.
  const decisions = useRecords(viewerId, { kind: "decision" });
  const { response, error, reload } = kind === "all" ? every : narrowed;
  const known = [...decisions.response?.records ?? [], ...every.response?.records ?? [], ...response?.records ?? []];
  const replacements = linkReplacements(known);

  const selected = (response?.records ?? []).filter((record) => (!filters.ownerId || record.ownerId === filters.ownerId)
    && (!filters.from || record.ts.slice(0, 10) >= filters.from) && (!filters.to || record.ts.slice(0, 10) <= filters.to));
  const linkedIndex = linked ? selected.findIndex((record) => record.id === linked) : -1;
  const visible = selected.slice(0, Math.max(shown, linkedIndex + 1));
  const filtered = kind !== "all" || Object.values(filters).some(Boolean) || Boolean(query);

  const listed = visible.length > 0;
  useEffect(() => {
    if (linked && listed) document.getElementById(`record-${linked}`)?.scrollIntoView({ block: "center" });
  }, [linked, listed, view]);

  const change = (values: Partial<RecordFilters>) => { setFilters({ ...filters, ...values }); setShown(SHOWN); };
  const reset = () => { setFilters(anything); setKind("all"); setText(""); };
  const reloadAll = () => { every.reload(); narrowed.reload(); decisions.reload(); };
  const list = { records: visible, replacements, linked, onReplaced: reloadAll };
  const counts = new Map(every.response?.facets.find((facet) => facet.field === "kind")?.values.map(({ value, count }) => [value, count]));
  const countAll = [...counts.values()].reduce((sum, count) => sum + count, 0);

  return (
    <>
      <PageHeader title="Memory" description="Decisions, problems, solutions, questions and ideas found in conversations" />
      <div className="flex shrink-0 flex-col gap-3 border-b p-3 sm:p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <Tabs value={kind} onValueChange={(value) => { setKind(value as Kind | "all"); setShown(SHOWN); }} className="max-w-full overflow-x-auto">
            <TabsList aria-label="Kind of record">
              <TabsTrigger value="all">All<Count value={every.response && countAll} /></TabsTrigger>
              {(Object.keys(kinds) as Kind[]).map((value) => (
                <TabsTrigger key={value} value={value}>{kinds[value].plural}<Count value={every.response && (counts.get(value) ?? 0)} /></TabsTrigger>
              ))}
            </TabsList>
          </Tabs>
          <Tabs value={view} onValueChange={(value) => setView(String(value))}>
            <TabsList aria-label="Layout"><TabsTrigger value="table">Table</TabsTrigger><TabsTrigger value="timeline">Timeline</TabsTrigger></TabsList>
          </Tabs>
        </div>
        <div className="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
          <InputGroup className="col-span-2 sm:w-60">
            <InputGroupAddon><SearchIcon /></InputGroupAddon>
            <InputGroupInput aria-label="Search memory" placeholder="Search memory" value={text} onChange={(event) => setText(event.target.value)} />
          </InputGroup>
          <Choice label="Status" value={filters.status} all="Any status" options={Object.entries(statuses)} onChange={(status) => change({ status: status as Status | "" })} />
          <Choice label="Channel" value={filters.channelId} all="All channels" options={(session?.channels ?? []).map((channel) => [channel.id, channelLabel(channel)])} onChange={(channelId) => change({ channelId })} />
          <Choice label="Owner" value={filters.ownerId} all="Any owner" options={(session?.people ?? []).map((person) => [person.id, person.name])} onChange={(ownerId) => change({ ownerId })} />
          <div className="col-span-2 flex items-center gap-2 text-sm text-muted-foreground">
            <Input type="date" aria-label="From date" className="sm:w-34" value={filters.from} max={filters.to || undefined} onChange={(event) => change({ from: event.target.value })} />
            to
            <Input type="date" aria-label="To date" className="sm:w-34" value={filters.to} min={filters.from || undefined} onChange={(event) => change({ to: event.target.value })} />
          </div>
          {text.trim() && <AskAgentButton question={text.trim()} />}
        </div>
        <p role="status" className="h-4 truncate text-xs text-muted-foreground tabular-nums">
          {response ? `${summary(selected.length, response)}. Reef answered in ${formatMs(Math.max(0, ...response.reef.map((call) => call.clientMs)))} from ${[...new Set(response.reef.map((call) => call.namespace))].join(", ")}` : ""}
        </p>
        {response?.notices?.map((notice) => <p key={notice} className="text-xs text-muted-foreground">{notice}</p>)}
      </div>
      <div tabIndex={0} role="region" aria-label="Records" className="flex min-h-0 flex-1 flex-col overflow-y-auto outline-none">
        {viewerId && <DraftList viewerId={viewerId} onAccepted={reloadAll} />}
        {response?.degraded && <div className="shrink-0 p-3 pb-0"><DegradedNotice degraded={response.degraded} /></div>}
        {sessionError ? <ErrorState title="Shoal did not load" message={sessionError} onRetry={reloadSession} />
          : error ? <ErrorState title="Memory did not load" message={error} onRetry={reload} />
            : !response ? <div className="p-4"><LoadingRows rows={8} label="Loading records" /></div>
              : response.withheld ? (
                <EmptyState icon={SearchIcon} title="No matching records" description="Nothing matches this search. Other words or filters may find it.">
                  <Button variant="outline" size="sm" onClick={() => setNearestFor(query)}>Show the nearest records anyway</Button>
                  <Button variant="outline" size="sm" onClick={reset}>Clear filters</Button>
                </EmptyState>
              ) : !listed ? (
                <EmptyState icon={BookmarkIcon} title={filtered ? "No matching records" : "Nothing remembered yet"} description={filtered ? "Change or clear the filters to see more." : "Decisions and problems appear here once they are found in conversations."}>
                  {filtered && <Button variant="outline" size="sm" onClick={reset}>Clear filters</Button>}
                </EmptyState>
              ) : (
                <>
                  <div className="shrink-0">{view === "table" ? <RecordTable {...list} /> : <RecordTimeline {...list} />}</div>
                  {visible.length < selected.length && <div className="flex shrink-0 justify-center p-4"><Button variant="outline" size="sm" onClick={() => setShown(visible.length + SHOWN)}>Show more records</Button></div>}
                </>
              )}
      </div>
    </>
  );
}

/** While the next answer loads, the last one stays in place so nothing jumps. */
function useRecords(viewerId: Id | undefined, query: MemoryQuery) {
  const { data, previous, error, loading, reload } = useResource(viewerId ? JSON.stringify({ viewerId, ...query }) : null, (signal) => getMemory(query, signal), viewerId);
  return { response: data ?? (loading ? previous : undefined), error, reload };
}

/** The server returns a limited number of records, so say when the list was picked from only the newest or best ones. */
function summary(listed: number, { records, facets, total, correctedQuery }: MemoryResponse): string {
  const matching = total ?? facets.find((facet) => facet.field === "kind")?.values.reduce((sum, { count }) => sum + count, 0) ?? records.length;
  const found = matching > records.length ? `${plural(listed, "record")} from the first ${records.length} of ${matching}` : plural(listed, "record");
  return correctedQuery ? `${found} for “${correctedQuery}”` : found;
}

function Count({ value }: { value: number | undefined }) {
  return <span className="min-w-3 text-xs text-muted-foreground tabular-nums">{value}</span>;
}

function Choice({ label, value, all, options, onChange }: { label: string; value: string; all: string; options: [string, string][]; onChange: (value: string) => void }) {
  return (
    <NativeSelect className="w-full sm:w-36" aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}>
      <NativeSelectOption value="">{all}</NativeSelectOption>
      {options.map(([id, name]) => <NativeSelectOption key={id} value={id}>{name}</NativeSelectOption>)}
    </NativeSelect>
  );
}
