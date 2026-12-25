"use client";

import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Checkbox } from "@workspace/ui/components/checkbox";
import { Input } from "@workspace/ui/components/input";
import { Skeleton } from "@workspace/ui/components/skeleton";
import type { Facet } from "../../lib/contract";
import { formatNumber } from "../format";
import { isKind, kinds } from "../kind-badge";
import { useWorkspace } from "../workspace-provider";
import { activeFilterCount, noFilters, type Filters, type ListFilter } from "./use-filters";

const SHOWN = 6;

interface Option { value: string; label: string; count: number | null }

export function FilterRail({ facets, filters, update }: { facets: Facet[] | undefined; filters: Filters; update: (change: Partial<Filters>) => void }) {
  const { channel, person } = useWorkspace();
  const names: Record<ListFilter, (value: string, label: string) => string> = {
    channel: (value, label) => channel(value)?.name ?? label,
    author: (value, label) => person(value)?.name ?? label,
    kind: (value, label) => isKind(value) ? kinds[value].label : label.charAt(0).toUpperCase() + label.slice(1),
  };

  if (!facets) {
    return <div role="status" aria-label="Loading filters" className="flex flex-col gap-3">{[0, 1, 2, 3, 4, 5, 6].map((row) => <Skeleton key={row} className="h-5 w-full" />)}</div>;
  }

  // A chosen value stays listed even when nothing in the current results carries it, so it can always be cleared.
  const optionsFor = (field: ListFilter): Option[] => {
    const found = facets.find((facet) => facet.field === field)?.values ?? [];
    const missing = filters[field].filter((value) => !found.some((option) => option.value === value));
    return [...missing.map((value) => ({ value, label: value, count: null })), ...found].map((option) => ({ ...option, label: names[field](option.value, option.label) }));
  };
  const years = facets.find((facet) => facet.field === "year")?.values ?? [];
  const yearRange = (year: string) => ({ from: `${year}-01-01`, to: `${year}-12-31` });
  const toggle = (field: ListFilter, value: string) => {
    const chosen = filters[field];
    update({ [field]: chosen.includes(value) ? chosen.filter((item) => item !== value) : [...chosen, value] });
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex h-6 items-center justify-between">
        <h2 className="text-sm">Filters</h2>
        {activeFilterCount(filters) > 0 && <Button variant="ghost" size="xs" onClick={() => update(noFilters)}>Clear all</Button>}
      </div>
      <OptionGroup title="Channel" options={optionsFor("channel")} chosen={filters.channel} onToggle={(value) => toggle("channel", value)} />
      <OptionGroup title="Author" options={optionsFor("author")} chosen={filters.author} onToggle={(value) => toggle("author", value)} />
      <OptionGroup title={filters.scope === "threads" ? "Status" : "Kind"} options={optionsFor("kind")} chosen={filters.kind} onToggle={(value) => toggle("kind", value)} />
      <OptionGroup title="Year" options={years} chosen={years.map(({ value }) => value).filter((year) => filters.from === yearRange(year).from && filters.to === yearRange(year).to)}
        onToggle={(year) => update(filters.from === yearRange(year).from && filters.to === yearRange(year).to ? { from: "", to: "" } : yearRange(year))} />
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-2 text-xs font-medium text-muted-foreground">Date range</legend>
        <label className="flex items-center justify-between gap-2 text-sm">From<Input type="date" className="w-36" value={filters.from} max={filters.to || undefined} onChange={(event) => update({ from: event.target.value })} /></label>
        <label className="flex items-center justify-between gap-2 text-sm">To<Input type="date" className="w-36" value={filters.to} min={filters.from || undefined} onChange={(event) => update({ to: event.target.value })} /></label>
      </fieldset>
    </div>
  );
}

function OptionGroup({ title, options, chosen, onToggle }: { title: string; options: Option[]; chosen: string[]; onToggle: (value: string) => void }) {
  const [expanded, setExpanded] = useState(false);
  if (!options.length) return null;
  const shown = expanded ? options : options.slice(0, SHOWN);
  return (
    <fieldset className="flex min-w-0 flex-col gap-1.5">
      <legend className="mb-2 text-xs font-medium text-muted-foreground">{title}</legend>
      {shown.map(({ value, label, count }) => (
        <label key={value} className="flex min-w-0 cursor-pointer items-center gap-2 text-sm">
          <Checkbox checked={chosen.includes(value)} onCheckedChange={() => onToggle(value)} />
          <span className="min-w-0 flex-1 truncate" title={label}>{label}</span>
          {count !== null && <span className="text-xs text-muted-foreground tabular-nums">{formatNumber(count)}</span>}
        </label>
      ))}
      {options.length > SHOWN && (
        <Button variant="ghost" size="xs" className="w-fit" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? "Show fewer" : `Show ${options.length - SHOWN} more`}
        </Button>
      )}
    </fieldset>
  );
}
