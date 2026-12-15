"use client";

import { useEffect, useRef, useState } from "react";
import { Alert, AlertDescription } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { Checkbox } from "@workspace/ui/components/checkbox";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty";
import { CheckIcon, CircleXIcon, FileIcon, TerminalIcon, TriangleAlertIcon, XIcon } from "@workspace/ui/components/icons";
import { Item, ItemContent, ItemDescription, ItemGroup, ItemMedia, ItemTitle } from "@workspace/ui/components/item";
import { Label } from "@workspace/ui/components/label";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@workspace/ui/components/select";
import { Spinner } from "@workspace/ui/components/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { Trace, TraceCollapsible, TraceCollapsibleContent, TraceCollapsibleTrigger, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace";
import type { Metrics, RunEvent } from "../../lib/agent";
import { modes, tasks, type Mode, type TaskId } from "../../lib/tasks";
import { ContextWindowCard, TurnChart, type Turn } from "./context-view";
import { MountPanel } from "../mount-panel";
import { Header } from "../navigation";
import { useHealth } from "../use-health";

type Step = { name: string; input: string; output?: string; ok?: boolean };
type Run = {
  status: "running" | "done" | "error";
  toolCount?: number; fixedTokens?: number; turn: number; promptTokens: number;
  steps: Step[]; turns: Turn[]; warnings: string[]; answer?: string; correct?: boolean; error?: string; metrics?: Metrics;
};
const modeOrder: Mode[] = ["mcpfs", "search", "gateway"];
const fmt = (n?: number) => n === undefined ? "–" : n.toLocaleString("en-US");
const providers = { openrouter: "OpenRouter", ollama: "Ollama" } as const;

export default function Playground() {
  const health = useHealth();
  const [task, setTask] = useState<TaskId>("invoice");
  const [model, setModel] = useState("offline");
  const [selected, setSelected] = useState<Mode[]>(modeOrder);
  const [runs, setRuns] = useState<Partial<Record<Mode, Run>>>({});
  const [error, setError] = useState("");
  const [windowTokens, setWindowTokens] = useState(200_000);
  const controller = useRef<AbortController | null>(null);
  const busy = Object.values(runs).some(run => run?.status === "running");
  const mounted = Boolean(health.mount?.mounted);
  useEffect(() => () => controller.current?.abort(), []);

  const update = (mode: Mode, change: (run: Run) => Run) => setRuns(current => current[mode] ? { ...current, [mode]: change(current[mode]!) } : current);

  function apply(mode: Mode, event: RunEvent) {
    update(mode, run => {
      switch (event.type) {
        case "start": return { ...run, toolCount: event.toolCount, fixedTokens: event.fixedTokens };
        case "turn": return { ...run, turn: event.turn, promptTokens: run.promptTokens + event.promptTokens, turns: [...run.turns, { turn: event.turn, ...event.context, total: event.promptTokens, estimated: event.estimated }] };
        case "call": return { ...run, steps: [...run.steps, { name: event.name, input: event.input }] };
        case "result": return { ...run, steps: run.steps.map((step, index) => index === run.steps.length - 1 ? { ...step, output: event.output, ok: event.ok } : step) };
        case "warning": return { ...run, warnings: [...run.warnings, event.text] };
        case "finish": return { ...run, status: "done", answer: event.answer, correct: event.correct, metrics: event.metrics };
        case "error": return { ...run, status: "error", error: event.text, metrics: event.metrics };
      }
    });
  }

  async function runMode(mode: Mode, signal: AbortSignal) {
    try {
      const response = await fetch("/api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ task, mode, model }), signal });
      if (!response.ok || !response.body) throw new Error((await response.json().catch(() => ({}))).error ?? "Could not start the run.");
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let pending = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        pending += value;
        const lines = pending.split("\n");
        pending = lines.pop() ?? "";
        for (const line of lines) if (line) apply(mode, JSON.parse(line) as RunEvent);
      }
      update(mode, run => run.status === "running" ? { ...run, status: "error", error: "The run stopped before it finished." } : run);
    } catch (problem) {
      update(mode, run => ({ ...run, status: "error", error: signal.aborted ? "Stopped." : problem instanceof Error ? problem.message : "The run failed." }));
    }
  }

  async function start() {
    if (busy || !mounted || !selected.length) return;
    setError("");
    const next = new AbortController();
    controller.current = next;
    const order = modeOrder.filter(mode => selected.includes(mode));
    setRuns(Object.fromEntries(order.map(mode => [mode, { status: "running", turn: 0, promptTokens: 0, steps: [], turns: [], warnings: [] } satisfies Run])));
    // Offline runs are instant, so run modes side by side. Live models run one mode at a time to respect rate limits.
    if (model === "offline") await Promise.all(order.map(mode => runMode(mode, next.signal)));
    else for (const mode of order) await runMode(mode, next.signal);
  }

  const modelChoice = health.models.find(choice => choice.id === model);
  const finished = modeOrder.flatMap(mode => runs[mode]?.metrics ? [[mode, runs[mode]!] as const] : []);
  const gatewayTokens = runs.gateway?.metrics?.promptTokens;

  return <main className="mx-auto max-w-6xl px-5 pb-12 sm:px-8">
    <Header />
    <div className="py-7 sm:py-9">
      <h1 className="text-2xl font-semibold tracking-tight text-title">Playground</h1>
      <p className="mt-1 max-w-2xl text-sm text-muted-foreground">Run one task through each mode and compare the input tokens, turns, and answers. Every mode calls the same mounted MCP servers.</p>
    </div>
    <div className="grid items-start gap-4 md:grid-cols-[17rem_minmax(0,1fr)]">
      <div className="space-y-4">
        <MountPanel mount={health.mount} busy={health.busy} error={health.error} onMount={health.mountCatalog} />
        <Card size="sm">
          <CardHeader><CardTitle>Run setup</CardTitle><CardDescription>Choose a task, a model, and the modes to compare.</CardDescription></CardHeader>
          <CardContent className="space-y-4">
            <ItemGroup className="gap-1">
              {(Object.keys(tasks) as TaskId[]).map(id => <Item key={id} size="sm" variant={task === id ? "muted" : "default"} className="w-full text-left"
                render={<button aria-pressed={task === id} disabled={busy} onClick={() => setTask(id)} />}>
                <ItemMedia variant="icon"><FileIcon /></ItemMedia>
                <ItemContent><ItemTitle>{tasks[id].title}</ItemTitle><ItemDescription>{tasks[id].description}</ItemDescription></ItemContent>
              </Item>)}
            </ItemGroup>
            <div className="space-y-1">
              <Label id="model-label">Model</Label>
              <Select value={model} disabled={busy} onValueChange={value => { if (value) setModel(value); }}>
                <SelectTrigger aria-labelledby="model-label" className="w-full">
                  <SelectValue className="min-w-0"><span className="truncate">{modelChoice?.provider === "offline" || !modelChoice ? "Offline example" : `${providers[modelChoice.provider]} · ${modelChoice.label}`}</span></SelectValue>
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="offline">Offline example</SelectItem>
                  {(["openrouter", "ollama"] as const).map(provider => {
                    const choices = health.models.filter(choice => choice.provider === provider);
                    return choices.length > 0 && <SelectGroup key={provider}>
                      <SelectLabel>{providers[provider]}</SelectLabel>
                      {choices.map(choice => <SelectItem key={choice.id} value={choice.id}>{choice.label}</SelectItem>)}
                    </SelectGroup>;
                  })}
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">{model === "offline" ? "A scripted model picks each step from the tool output. Token counts are estimates." : "Token counts come from the provider."}</p>
            </div>
            <fieldset className="space-y-2">
              <legend className="mb-1 text-sm font-semibold">Modes</legend>
              {modeOrder.map(mode => <Label key={mode} className="flex items-center gap-2 font-normal">
                <Checkbox checked={selected.includes(mode)} disabled={busy}
                  onCheckedChange={checked => setSelected(current => checked ? [...current, mode] : current.filter(item => item !== mode))} />
                {modes[mode].title}
              </Label>)}
            </fieldset>
            <p className="rounded-lg bg-background p-3 text-xs leading-relaxed text-muted-foreground">{tasks[task].prompt}</p>
            {busy ? <Button className="w-full" variant="outline" onClick={() => controller.current?.abort()}><XIcon /> Stop</Button> :
              <Button className="w-full" disabled={!mounted || !selected.length} onClick={() => void start()}><TerminalIcon /> Run task</Button>}
            {!mounted && <p className="text-xs text-muted-foreground">Mount the catalog to run a task.</p>}
          </CardContent>
        </Card>
      </div>

      <section aria-label="Results" className="min-w-0 space-y-4">
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        {!Object.keys(runs).length && <Empty className="bg-panel"><EmptyHeader><EmptyTitle>Run a task to compare the modes</EmptyTitle><EmptyDescription>Each mode’s tool calls, token use, and answer appear here.</EmptyDescription></EmptyHeader></Empty>}
        {finished.length > 0 && <Card size="sm">
          <CardHeader><CardTitle>Comparison</CardTitle><CardDescription>Input tokens add up every request in the run, including the tool list each time it is sent.</CardDescription></CardHeader>
          <CardContent>
            <Table>
              <TableHeader><TableRow>
                <TableHead>Mode</TableHead><TableHead>Answer</TableHead><TableHead className="text-right">Input tokens</TableHead>
                <TableHead className="hidden text-right sm:table-cell">Largest request</TableHead><TableHead className="text-right">Turns</TableHead><TableHead className="hidden text-right sm:table-cell">Time</TableHead>
              </TableRow></TableHeader>
              <TableBody>{finished.map(([mode, run]) => <TableRow key={mode}>
                <TableCell className="font-semibold">{modes[mode].title}</TableCell>
                <TableCell><Outcome run={run} /></TableCell>
                <TableCell className="text-right tabular-nums">{fmt(run.metrics!.promptTokens)}{gatewayTokens && mode !== "gateway" && run.metrics!.promptTokens ? <span className="block text-xs text-muted-foreground">{Math.round(gatewayTokens / run.metrics!.promptTokens).toLocaleString("en-US")}× fewer</span> : null}</TableCell>
                <TableCell className="hidden text-right tabular-nums sm:table-cell">{fmt(run.metrics!.peakPromptTokens)}</TableCell>
                <TableCell className="text-right tabular-nums">{run.metrics!.turns}</TableCell>
                <TableCell className="hidden text-right tabular-nums sm:table-cell">{(run.metrics!.elapsedMs / 1000).toFixed(1)} s</TableCell>
              </TableRow>)}</TableBody>
            </Table>
          </CardContent>
        </Card>}
        {Object.keys(runs).length > 0 && <ContextWindowCard windowTokens={windowTokens} onWindow={setWindowTokens}
          rows={modeOrder.flatMap(mode => runs[mode] ? [{ title: modes[mode].title, turns: runs[mode]!.turns }] : [])} />}
        <div className="grid items-start gap-3 lg:grid-cols-3">
          {modeOrder.map(mode => runs[mode] && <ModeCard key={mode} mode={mode} run={runs[mode]!} windowTokens={windowTokens} />)}
        </div>
      </section>
    </div>
  </main>;
}

function Outcome({ run }: { run: Run }) {
  if (run.status === "error") return <Badge variant="secondary" className="bg-destructive-muted text-destructive"><CircleXIcon /> Failed</Badge>;
  if (run.status === "running") return <Badge variant="secondary">Running</Badge>;
  return run.correct ? <Badge variant="secondary" className="bg-success-muted text-success"><CheckIcon /> Correct</Badge> :
    <Badge variant="secondary" className="bg-warning-muted text-warning"><TriangleAlertIcon /> Incorrect</Badge>;
}

function ModeCard({ mode, run, windowTokens }: { mode: Mode; run: Run; windowTokens: number }) {
  return <Card size="sm" className="min-w-0">
    <CardHeader>
      <div className="flex items-center justify-between gap-2"><CardTitle>{modes[mode].title}</CardTitle><Outcome run={run} /></div>
      <CardDescription className="leading-relaxed">{modes[mode].summary}</CardDescription>
    </CardHeader>
    <CardContent className="space-y-3">
      <dl className="grid grid-cols-2 gap-2 text-xs">
        <Metric label="Tool list sent" value={run.fixedTokens === undefined ? "–" : `${fmt(run.fixedTokens)} tokens`} />
        <Metric label="Input so far" value={`${fmt(run.promptTokens)} tokens`} />
        <Metric label="Turns" value={fmt(run.turn)} />
        <Metric label="Tool calls" value={fmt(run.steps.length)} />
      </dl>
      {run.turns.length > 0 && <TurnChart title={modes[mode].title} turns={run.turns} windowTokens={windowTokens} />}
      {run.warnings.map(text => <Alert key={text}><TriangleAlertIcon /><AlertDescription>{text}</AlertDescription></Alert>)}
      <Trace>
        {run.steps.map((step, index) => <TraceCollapsible key={index}>
          <TraceCollapsibleTrigger>
            <TraceLine status={step.ok === false ? "error" : undefined}>
              <TraceIcon>{step.output === undefined ? <Spinner /> : <TerminalIcon />}</TraceIcon>
              <TraceTitle className="font-mono text-xs">{step.name === "shell" ? step.input : `${step.name} ${step.input}`}</TraceTitle>
            </TraceLine>
          </TraceCollapsibleTrigger>
          <TraceCollapsibleContent>
            <pre className="max-h-48 overflow-auto rounded-lg bg-background p-2 text-xs whitespace-pre-wrap">{step.output}</pre>
          </TraceCollapsibleContent>
        </TraceCollapsible>)}
        {run.status === "running" && <TraceLine status="running"><TraceIcon><Spinner /></TraceIcon><TraceTitle>{run.turn ? `Turn ${run.turn}` : "Starting"}</TraceTitle></TraceLine>}
      </Trace>
      {run.answer && <p className="rounded-lg bg-background p-3 text-sm">{run.answer}</p>}
      {run.error && <Alert variant="destructive"><AlertDescription className="break-words">{run.error}</AlertDescription></Alert>}
    </CardContent>
  </Card>;
}

function Metric({ label, value }: { label: string; value: string }) {
  return <div className="rounded-lg bg-background px-2.5 py-2"><dt className="text-muted-foreground">{label}</dt><dd className="font-semibold text-title tabular-nums">{value}</dd></div>;
}
