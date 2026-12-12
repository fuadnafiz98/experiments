"use client";

import { useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@workspace/ui/components/collapsible";
import { ChevronDownIcon, TriangleAlertIcon } from "@workspace/ui/components/icons";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { Tooltip, TooltipContent, TooltipTrigger } from "@workspace/ui/components/tooltip";
import { cn } from "cn";

/** One model request: what its input was made of, and the total that was counted. */
export type Turn = { turn: number; tools: number; instructions: number; conversation: number; total: number; estimated: boolean };

/* The three parts stack in a fixed order, so they use an ordered ramp of the system's chart tokens
   (chart-4, chart-3, chart-2). Checked as an ordinal ramp against the card surface in light and dark. */
export const parts = [
  { key: "tools", label: "Tool definitions", detail: "The tool list sent with every request", swatch: "bg-chart-4" },
  { key: "instructions", label: "Instructions and task", detail: "System prompt and the user’s question", swatch: "bg-chart-3" },
  { key: "conversation", label: "Conversation so far", detail: "Earlier tool calls and their output", swatch: "bg-chart-2" },
] as const;
type PartKey = (typeof parts)[number]["key"];

export const windows = [
  { tokens: 32_768, label: "32k", detail: "Ollama runs here with a 32k window." },
  { tokens: 128_000, label: "128k", detail: "Many open models have a 128k window." },
  { tokens: 200_000, label: "200k", detail: "Many hosted models have a 200k window." },
  { tokens: 1_000_000, label: "1M", detail: "Long-context models have a 1M window." },
];

const fmt = (n: number) => Math.round(n).toLocaleString("en-US");
export const compact = (n: number) => n >= 1_000_000 ? `${+(n / 1_000_000).toFixed(1)}M` : n >= 10_000 ? `${Math.round(n / 1000)}K` : fmt(n);

/** Scale the estimated parts so they add up to the counted total (the provider's count on live runs). */
function scaled(turn: Turn) {
  const sum = turn.tools + turn.instructions + turn.conversation || 1;
  const ratio = turn.total / sum;
  return { tools: turn.tools * ratio, instructions: turn.instructions * ratio, conversation: turn.conversation * ratio };
}

export function Legend() {
  return <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground" aria-label="Legend">
    {parts.map(part => <li key={part.key} className="flex items-center gap-1.5"><span aria-hidden className={cn("size-2.5 rounded-[3px]", part.swatch)} />{part.label}</li>)}
  </ul>;
}

/** Shared-scale meters: each mode's largest request against one context window. */
export function ContextWindowCard({ rows, windowTokens, onWindow }: { rows: { title: string; turns: Turn[] }[]; windowTokens: number; onWindow: (tokens: number) => void }) {
  const selected = windows.find(item => item.tokens === windowTokens) ?? windows[2];
  return <Card size="sm">
    <CardHeader>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <CardTitle>Context window</CardTitle>
          <CardDescription className="max-w-2xl">Every request resends the tool list, the instructions, and the whole conversation so far. Each bar is a mode’s largest request on one shared scale. {selected.detail}</CardDescription>
        </div>
        <Tabs value={String(windowTokens)} onValueChange={value => onWindow(Number(value))}>
          <TabsList aria-label="Context window size">
            {windows.map(item => <TabsTrigger key={item.tokens} value={String(item.tokens)}>{item.label}</TabsTrigger>)}
          </TabsList>
        </Tabs>
      </div>
    </CardHeader>
    <CardContent className="space-y-4">
      <ul className="space-y-3">
        {rows.map(({ title, turns }) => {
          const largest = turns.reduce<Turn | undefined>((best, turn) => !best || turn.total > best.total ? turn : best, undefined);
          const share = largest ? largest.total / windowTokens : 0;
          const values = largest ? scaled(largest) : undefined;
          const filled = Math.min(share, 1);
          return <li key={title} className="grid gap-1.5 sm:grid-cols-[10rem_minmax(0,1fr)_12rem] sm:items-center sm:gap-3">
            <span className="text-sm font-semibold text-title">{title}</span>
            <div role="img" aria-label={largest ? `${title}: largest request ${fmt(largest.total)} tokens, ${Math.round(share * 100)}% of a ${selected.label} window` : `${title}: no requests yet`}
              className="flex h-2 w-full overflow-hidden rounded-full bg-chip">
              {values && <div className="flex h-full gap-0.5" style={{ width: `${Math.max(filled * 100, 0.6)}%` }}>
                {parts.map(part => values[part.key] > 0 && <span key={part.key} className={cn("h-full first:rounded-l-full last:rounded-r-full", part.swatch)} style={{ flexGrow: values[part.key], flexBasis: 0, minWidth: 2 }} />)}
              </div>}
            </div>
            <span className="flex items-center gap-2 text-xs text-muted-foreground sm:justify-end">
              {largest ? <>
                <span className="font-semibold text-title tabular-nums">{fmt(largest.total)}</span>
                {share > 1 ?
                  <Badge variant="secondary" className="bg-destructive-muted text-destructive"><TriangleAlertIcon /> {share >= 10 ? Math.round(share) : share.toFixed(1)}× the window</Badge> :
                  <span className="tabular-nums">{share < 0.01 ? "<1" : Math.round(share * 100)}% of {selected.label}</span>}
              </> : "Waiting"}
            </span>
          </li>;
        })}
      </ul>
      <Legend />
    </CardContent>
  </Card>;
}

/** Per-request stacked columns for one mode, on that mode's own scale, with a table view. */
export function TurnChart({ title, turns, windowTokens }: { title: string; turns: Turn[]; windowTokens: number }) {
  const [table, setTable] = useState(false);
  const peak = Math.max(1, ...turns.map(turn => turn.total));
  // Show the window as a reference line only when it sits near this mode's own scale.
  const showWindow = windowTokens <= peak * 1.4;
  const top = niceCeiling(showWindow ? Math.max(peak, windowTokens) : peak);
  const ticks = [top, top / 2, 0];
  // Fixed slots, so columns keep their place while a run is still adding requests.
  const slots = Math.max(turns.length, 6);
  const windowLabel = windows.find(item => item.tokens === windowTokens)?.label ?? compact(windowTokens);

  return <figure className="space-y-2" aria-label={`${title}: input tokens per request`}>
    <figcaption className="flex items-baseline justify-between gap-2 text-xs">
      <span className="font-semibold text-title">Input per request</span>
      <span className="text-muted-foreground">Own scale</span>
    </figcaption>
    <div className="grid grid-cols-[2.5rem_minmax(0,1fr)] gap-1.5">
      <div className="relative h-32 text-right text-[11px] text-muted-foreground tabular-nums" aria-hidden>
        {ticks.map(tick => <span key={tick} className="absolute right-0 -translate-y-1/2" style={{ top: `${(1 - tick / top) * 100}%` }}>{compact(tick)}</span>)}
      </div>
      <div className="relative h-32">
        {ticks.map(tick => <span key={tick} aria-hidden className="absolute inset-x-0 h-px bg-border" style={{ top: `${(1 - tick / top) * 100}%` }} />)}
        {showWindow && <div aria-hidden className="absolute inset-x-0 border-t-[1.5px] border-dashed border-muted-foreground" style={{ top: `${(1 - windowTokens / top) * 100}%` }} />}
        <ol className="absolute inset-0 grid items-end gap-1.5 px-1" style={{ gridTemplateColumns: `repeat(${slots}, minmax(0, 1fr))` }}>
          {turns.map((turn, index) => {
            const values = scaled(turn);
            const visible = parts.filter(part => values[part.key] > 0);
            const previous = turns[index - 1];
            return <li key={turn.turn} className="mx-auto flex h-full w-full max-w-6 items-end">
              <Tooltip>
                <TooltipTrigger render={<button type="button" className="relative flex h-full w-full cursor-pointer flex-col justify-end rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-ring/25" aria-label={`Request ${turn.turn}: ${fmt(turn.total)} input tokens`} />}>
                  {index === turns.length - 1 && !(showWindow && Math.abs(windowTokens - turn.total) / top < 0.16) && <span className="absolute inset-x-[-1rem] text-center text-[11px] font-semibold text-title tabular-nums" style={{ bottom: `calc(${Math.min(turn.total / top, 1) * 100}% + 2px)` }}>{compact(turn.total)}</span>}
                  <span className="flex w-full flex-col-reverse gap-0.5 hover:opacity-85" style={{ height: `${Math.min(turn.total / top, 1) * 100}%`, minHeight: 2 }}>
                    {visible.map((part, position) => <span key={part.key} className={cn("w-full", part.swatch, position === visible.length - 1 && "rounded-t-[4px]")}
                      style={{ flexGrow: values[part.key], flexBasis: 0, minHeight: 1 }} />)}
                  </span>
                </TooltipTrigger>
                <TooltipContent className="min-w-44"><div className="flex flex-col gap-0.5">
                  <p className="font-semibold tabular-nums">{fmt(turn.total)} tokens</p>
                  <p className="mb-1.5 opacity-70">Request {turn.turn}{previous ? ` · ${turn.total >= previous.total ? "+" : ""}${fmt(turn.total - previous.total)} since request ${previous.turn}` : ""}</p>
                  {parts.map(part => <p key={part.key} className="flex items-center gap-2"><span aria-hidden className={cn("h-0.5 w-3 rounded-full", part.swatch)} /><span className="tabular-nums">{fmt(values[part.key])}</span><span className="opacity-70">{part.label}</span></p>)}
                  {turn.estimated && <p className="mt-1.5 opacity-70">Estimated with o200k_base</p>}
                </div></TooltipContent>
              </Tooltip>
            </li>;
          })}
        </ol>
      </div>
    </div>
    <div className="grid grid-cols-[2.5rem_minmax(0,1fr)] gap-1.5 text-[11px] text-muted-foreground" aria-hidden>
      <span className="text-right">Request</span>
      <div className="grid gap-1.5 px-1 text-center tabular-nums" style={{ gridTemplateColumns: `repeat(${slots}, minmax(0, 1fr))` }}>
        {turns.map(turn => <span key={turn.turn}>{turn.turn}</span>)}
      </div>
    </div>
    {showWindow && <p className="ml-11 flex items-center gap-1.5 text-[11px] text-muted-foreground">
      <span aria-hidden className="w-4 border-t-[1.5px] border-dashed border-muted-foreground" />{windowLabel} context window · {fmt(windowTokens)} tokens
    </p>}
    <Collapsible open={table} onOpenChange={setTable}>
      <CollapsibleTrigger render={<Button variant="ghost" size="sm" className="-ml-2" />}>
        <ChevronDownIcon className={cn("transition-transform duration-200", table && "rotate-180")} /> {table ? "Hide table" : "Show as table"}
      </CollapsibleTrigger>
      <CollapsibleContent>
        <Table className="text-xs">
          <TableHeader><TableRow><TableHead>Request</TableHead><TableHead className="text-right">Tools</TableHead><TableHead className="text-right">Instructions</TableHead><TableHead className="text-right">Conversation</TableHead><TableHead className="text-right">Total</TableHead></TableRow></TableHeader>
          <TableBody>{turns.map(turn => {
            const values = scaled(turn);
            return <TableRow key={turn.turn}>
              <TableCell>{turn.turn}</TableCell>
              {(["tools", "instructions", "conversation"] as PartKey[]).map(key => <TableCell key={key} className="text-right tabular-nums">{fmt(values[key])}</TableCell>)}
              <TableCell className="text-right font-semibold tabular-nums">{fmt(turn.total)}</TableCell>
            </TableRow>;
          })}</TableBody>
        </Table>
      </CollapsibleContent>
    </Collapsible>
  </figure>;
}

function niceCeiling(value: number) {
  const magnitude = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 1.2, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) if (step * magnitude >= value) return step * magnitude;
  return 10 * magnitude;
}
