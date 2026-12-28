"use client";

import { useEffect, useRef, useState } from "react";
import { Alert, AlertDescription } from "@workspace/ui/components/alert";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { CodeBlock, CodeBlockActions, CodeBlockContent, CodeBlockCopyButton, CodeBlockHeader, CodeBlockTitle } from "@workspace/ui/components/code-block";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty";
import { ArrowRightIcon, FileIcon, TerminalIcon, XIcon } from "@workspace/ui/components/icons";
import { Item, ItemContent, ItemGroup, ItemMedia, ItemTitle } from "@workspace/ui/components/item";
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@workspace/ui/components/select";
import { Spinner } from "@workspace/ui/components/spinner";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs";
import { Trace, TraceIcon, TraceLine, TraceTitle } from "@workspace/ui/components/trace";
import { Header } from "../navigation";
import options from "../../harness/options.json";

type Task = keyof typeof options.tasks;
type Model = "offline" | keyof typeof options.models | `ollama:${string}`;
type Finish = { type: "finish"; text: string; diff: string; files: { name: string; contents: string }[]; modelCalls: number; bashCalls: number };
type RunEvent =
  | { type: "start"; version: string }
  | { type: "model_call"; turn: number }
  | { type: "command"; command: string }
  | { type: "output" | "delta" | "error"; text: string }
  | Finish;
type Command = { command: string; output?: string };

export default function Playground() {
  const [task, setTask] = useState<Task>("fix");
  const [model, setModel] = useState<Model>("offline");
  const [models, setModels] = useState<Partial<typeof options.models>>({});
  const [ollamaModels, setOllamaModels] = useState<string[]>([]);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState("Ready");
  const [version, setVersion] = useState("");
  const [commands, setCommands] = useState<Command[]>([]);
  const [result, setResult] = useState<Finish>();
  const [reply, setReply] = useState("");
  const [error, setError] = useState("");
  const [tab, setTab] = useState("activity");
  const run = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/health", { signal: controller.signal }).then(async response => {
      if (!response.ok) throw new Error();
      const data = await response.json() as { ready: boolean; models: Partial<typeof options.models>; ollamaModels: string[] };
      setReady(data.ready);
      setModels(data.models);
      setOllamaModels(data.ollamaModels);
      if (!data.ready) setError("The Freehand Python runner is missing. See the project README to install it.");
    }).catch(() => { if (!controller.signal.aborted) setError("Could not check the Freehand runner."); });
    return () => { controller.abort(); run.current?.abort(); };
  }, []);

  const modelLabel = model === "offline" ? "Offline example" :
    model.startsWith("ollama:") ? "Ollama · " + model.slice("ollama:".length) :
    options.models[model as keyof typeof options.models];

  function update(event: RunEvent) {
    switch (event.type) {
      case "start": setVersion(event.version); break;
      case "model_call": setStatus("Model turn " + event.turn); break;
      case "command":
        setStatus("Running a command");
        setCommands(current => [...current, { command: event.command }]);
        break;
      case "output":
        setCommands(current => current.map((command, index) => index === current.length - 1 ? { ...command, output: event.text } : command));
        break;
      case "delta": setReply(text => text + event.text); break;
      case "finish": setResult(event); setReply(event.text); setStatus("Finished"); break;
      case "error": setError(event.text); setStatus("Run failed"); break;
    }
  }

  async function start() {
    if (!ready || run.current) return;
    const controller = new AbortController();
    run.current = controller;
    setCommands([]);
    setResult(undefined);
    setReply("");
    setError("");
    setTab("activity");
    setStatus("Starting Freehand");
    setBusy(true);
    try {
      const response = await fetch("/api/run", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ task, model }), signal: controller.signal,
      });
      if (!response.ok) throw new Error((await response.json()).error ?? "Could not start the run.");
      if (!response.body) throw new Error("The runner did not return a stream.");
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let pending = "";
      let finished = false;
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        pending += value;
        const lines = pending.split("\n");
        pending = lines.pop() ?? "";
        for (const line of lines) {
          if (!line) continue;
          const event = JSON.parse(line) as RunEvent;
          if (event.type === "finish" || event.type === "error") finished = true;
          update(event);
        }
      }
      if (!finished) throw new Error("The runner stopped before it finished.");
    } catch (problem) {
      if (controller.signal.aborted) setStatus("Stopped");
      else {
        setError(problem instanceof Error ? problem.message : "The run failed.");
        setStatus("Run failed");
      }
    } finally {
      run.current = null;
      setBusy(false);
    }
  }

  return <main className="mx-auto max-w-6xl px-5 pb-10 sm:px-8">
    <Header playground />
    <div className="py-7 sm:py-9">
      <h1 className="text-2xl font-semibold tracking-tight text-title">Playground</h1>
      <p className="mt-1 text-sm text-muted-foreground">Run Freehand against a fresh copy of the slug example.</p>
    </div>
    <div className="grid items-start gap-4 md:grid-cols-[17rem_minmax(0,1fr)]">
      <Card size="sm">
        <CardHeader><CardTitle>Run setup</CardTitle><CardDescription>Choose what the harness should do.</CardDescription></CardHeader>
        <CardContent className="space-y-4">
          <ItemGroup className="gap-1">
            {Object.entries(options.tasks).map(([id, choice]) =>
              <Item key={id} size="sm" variant={task === id ? "muted" : "default"} className="w-full text-left"
                render={<button aria-pressed={task === id} disabled={busy} onClick={() => setTask(id as Task)} />}>
                <ItemMedia variant="icon"><FileIcon /></ItemMedia>
                <ItemContent><ItemTitle>{choice.title}</ItemTitle></ItemContent>
              </Item>)}
          </ItemGroup>
          <div className="space-y-1">
            <label id="model-label" className="text-sm font-semibold">Model</label>
            <Select value={model} disabled={busy} onValueChange={value => { if (value) setModel(value as Model); }}>
              <SelectTrigger aria-labelledby="model-label" className="w-full">
                <SelectValue className="min-w-0"><span className="truncate">{modelLabel}</span></SelectValue>
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="offline">Offline example</SelectItem>
                {Object.keys(models).length > 0 && <SelectGroup>
                  <SelectLabel>OpenRouter</SelectLabel>
                  {Object.entries(models).map(([id, label]) => <SelectItem key={id} value={id}>{label}</SelectItem>)}
                </SelectGroup>}
                {ollamaModels.length > 0 && <SelectGroup>
                  <SelectLabel>Ollama</SelectLabel>
                  {ollamaModels.map(id => <SelectItem key={id} value={"ollama:" + id}>{id}</SelectItem>)}
                </SelectGroup>}
              </SelectContent>
            </Select>
          </div>
          <p className="text-xs leading-relaxed text-muted-foreground">{options.tasks[task].description}</p>
          {busy ? <Button className="w-full" variant="outline" onClick={() => run.current?.abort()}><XIcon /> Stop run</Button> :
            <Button className="w-full" disabled={!ready} onClick={() => void start()}><TerminalIcon /> Run task</Button>}
        </CardContent>
      </Card>
      <section aria-label="Run results" className="min-w-0">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold text-title">Run results</h2>
          <div className="flex items-center gap-2">
            {version && <Badge variant="outline">Freehand {version}</Badge>}
            <Badge variant="secondary" aria-live="polite" className={result ? "bg-success-muted text-success" : undefined}>{status}</Badge>
          </div>
        </div>
        <Tabs value={tab} onValueChange={setTab}>
          <TabsList aria-label="Run results">
            <TabsTrigger value="activity">Activity</TabsTrigger>
            <TabsTrigger value="files">Files</TabsTrigger>
            <TabsTrigger value="changes">Changes</TabsTrigger>
          </TabsList>
          {error && <Alert variant="destructive" className="mt-3"><AlertDescription>{error}</AlertDescription></Alert>}
          <TabsContent value="activity" className="mt-4 space-y-3">
            {!commands.length && !busy && !reply && <EmptyPanel title="Run a task to get started" detail="Commands and their output will appear here." />}
            {busy && <Trace><TraceLine status="running"><TraceIcon><Spinner /></TraceIcon><TraceTitle>{status}</TraceTitle></TraceLine></Trace>}
            {commands.map(({ command, output }, index) => <CodeBlock key={index} size="sm" className="bg-panel">
              <CodeBlockHeader>
                <CodeBlockTitle><TerminalIcon />{command}</CodeBlockTitle>
                <Badge variant="secondary" className={output?.includes("[exit 1,") ? "ml-auto bg-destructive-muted text-destructive" : "ml-auto"}>
                  {output === undefined ? "Running" : output.includes("[exit 0,") ? "Exit 0" : "See output"}
                </Badge>
              </CodeBlockHeader>
              {output !== undefined && <CodeBlockContent className="max-h-52 overflow-auto" wrap>{output}</CodeBlockContent>}
            </CodeBlock>)}
            {reply && <Card size="sm">
              <CardHeader><CardTitle>Freehand’s reply</CardTitle></CardHeader>
              <CardContent><p className="text-sm whitespace-pre-wrap">{reply}</p></CardContent>
            </Card>}
            {result && <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span>{result.modelCalls} model turns · {result.bashCalls} Bash commands</span>
              <Button size="sm" variant="ghost" onClick={() => setTab("changes")}>View changes <ArrowRightIcon /></Button>
            </div>}
          </TabsContent>
          <TabsContent value="files" className="mt-4 space-y-3">
            {result ? result.files.map(file => <Output key={file.name} title={file.name} text={file.contents} />) :
              <EmptyPanel title="No files to inspect yet" detail="The final sample files appear here when the run finishes." />}
          </TabsContent>
          <TabsContent value="changes" className="mt-4">
            {result?.diff ? <Output title="slug.py diff" text={result.diff} /> :
              <EmptyPanel title="No changes to show" detail="Run Fix the slug function to see a change." />}
          </TabsContent>
        </Tabs>
      </section>
    </div>
  </main>;
}

function Output({ title, text }: { title: string; text: string }) {
  return <CodeBlock size="sm">
    <CodeBlockHeader><CodeBlockTitle>{title}</CodeBlockTitle><CodeBlockActions><CodeBlockCopyButton value={text} /></CodeBlockActions></CodeBlockHeader>
    <CodeBlockContent wrap>{text}</CodeBlockContent>
  </CodeBlock>;
}

function EmptyPanel({ title, detail }: { title: string; detail: string }) {
  return <Empty className="bg-panel"><EmptyHeader><EmptyTitle>{title}</EmptyTitle><EmptyDescription>{detail}</EmptyDescription></EmptyHeader></Empty>;
}
