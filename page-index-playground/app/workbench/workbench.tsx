"use client";

import { useEffect, useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { NativeSelect } from "@workspace/ui/components/native-select";
import { Textarea } from "@workspace/ui/components/textarea";
import { ArrowRightIcon, BookOpenIcon } from "@workspace/ui/components/icons";

const methods = {
  tree: "PageIndex sections",
  dense: "Dense vector",
  hybrid: "Hybrid multi-hop",
  "hybrid-scoped": "Hybrid with matching scope",
};
const models: Record<string, string> = {
  "meta/muse-ember-1.1:free": "Meta Muse Ember",
  "nvidia/nemotron-3.5-lightning:free": "NVIDIA Nemotron",
};
type Case = { id: string; question: string; family: string; split: string; expected: string; gold: [string, string][] };
type Context = { id: string; source: string; locator: string; title: string; text: string };
type Lane = { context: Context[]; answer?: { value: string; citations: string[] }; error?: string; generation?: { seconds: number } };
type Metric = { model: string; method: keyof typeof methods; split: string; completed: number; attempted: number; correct: number; grounded: number; paired?: { count: number; correct: number; grounded: number }; recall: number | null };
type Example = Lane & { id: string; model: string; method: keyof typeof methods; correct?: boolean };
type Data = { cases: Case[]; live: boolean; summary: { metrics: Metric[] } };

function LanePanel({ method, value }: { method: string; value: Lane }) {
  return <article className="min-w-0 rounded-xl bg-panel p-4">
    <h3 className="text-lg text-title">{method}</h3>
    {value.answer && <div className="my-3 rounded-lg bg-background p-3">
      <p className="text-xs text-muted-foreground">Answer {value.generation && `· ${value.generation.seconds.toFixed(1)} s per request`}</p>
      <p className="mt-1 break-words text-xl text-title">{value.answer.value}</p>
    </div>}
    {value.error && <p role="alert" className="my-2 text-sm text-destructive">{value.error}</p>}
    <p className="my-3 text-xs text-muted-foreground">{value.context.length} retrieved passages</p>
    <div className="space-y-1">
      {value.context.map(item => <details key={item.id} className="rounded-lg bg-background p-2 text-sm">
        <summary className="cursor-pointer break-words text-title">{item.source} · {item.locator}
          {value.answer?.citations.includes(item.id) && <span className="ml-1 text-xs text-success">Cited</span>}
        </summary>
        <p className="mt-2 text-xs text-muted-foreground">{item.title}</p>
        <p className="mt-1 break-words">{item.text}</p>
        <a className="mt-2 inline-block text-xs underline" target="_blank" rel="noreferrer"
          href={`/api/workbench/source?name=${encodeURIComponent(item.source)}${/^p\d+$/.test(item.locator) ? "#page=" + item.locator.slice(1) : ""}`}>Open source</a>
      </details>)}
    </div>
  </article>;
}

export default function Workbench() {
  const [data, setData] = useState<Data>();
  const [question, setQuestion] = useState("");
  const [caseId, setCaseId] = useState("");
  const [model, setModel] = useState("");
  const [output, setOutput] = useState<Record<string, Lane>>();
  const [mode, setMode] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    fetch("/api/workbench").then(response => {
      if (!response.ok) throw new Error();
      return response.json();
    }).then((result: Data) => {
      setData(result);
      const chosen = result.cases.find(item => item.split === "holdout" && item.family === "calculation" && item.gold.length >= 6)
        || result.cases.find(item => item.split === "holdout" && item.family === "calculation");
      if (chosen) { setCaseId(chosen.id); setQuestion(chosen.question); }
    }).catch(() => setError("Could not load the workbench."));
  }, []);

  const metrics = data?.summary.metrics.filter(row => row.split === "holdout") ?? [];
  const selected = data?.cases.find(item => item.id === caseId && item.question === question);
  const liveModel = data?.live ? model : "";

  async function replay() {
    setError("");
    setBusy(true);
    try {
      const result = await fetch(`/api/workbench?case=${encodeURIComponent(caseId)}`);
      if (!result.ok) throw new Error("Could not load the recorded run.");
      const modelId = model || "meta/muse-ember-1.1:free";
      const examples = (await result.json() as Example[]).filter(row => row.model === modelId);
      if (!examples.length) throw new Error("This case has no recorded run for the selected model.");
      setOutput(Object.fromEntries(examples.map(row => [row.method,row])));
      setMode(`Recorded benchmark · ${models[modelId]}`);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not load the recorded run.");
    } finally {
      setBusy(false);
    }
  }

  async function run() {
    setError("");
    setBusy(true);
    try {
      const response = await fetch("/api/workbench", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, model: liveModel }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      setOutput(result);
      setMode(liveModel ? "Live model run" : "Live retrieval");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The comparison failed.");
    } finally {
      setBusy(false);
    }
  }

  return <main className="mx-auto max-w-[1440px] px-4 pb-10 sm:px-8">
    <header className="flex items-center justify-between gap-3 border-b border-border py-4">
      <div className="flex items-center gap-2 text-title"><BookOpenIcon className="size-4" /> Page Index Playground</div>
      <a href="/" className="text-xs text-muted-foreground hover:underline">Original benchmark</a>
    </header>
    <section className="py-7">
      <h1 className="text-3xl tracking-tight text-title sm:text-4xl">Document RAG Workbench</h1>
      <p className="mt-2 max-w-[76ch] text-base text-muted-foreground sm:text-sm">Compare four ways to retrieve the evidence behind the same question. Inspect the PDF pages, workbook rows, and citations used by each pipeline.</p>
    </section>
    <form className="rounded-xl bg-panel p-5" onSubmit={event => { event.preventDefault(); void run(); }}>
      <div className="grid gap-3 md:grid-cols-2">
        <label className="grid gap-1 text-sm">Benchmark case
          <NativeSelect className="w-full bg-background" disabled={busy} value={caseId} onChange={event => {
            const id = event.target.value;
            setCaseId(id);
            setQuestion(data?.cases.find(item => item.id === id)?.question || "");
            setOutput(undefined);
          }}>
            <option value="">Custom question</option>
            {data?.cases.map(item => <option key={item.id} value={item.id}>{item.id.replaceAll("-", " ")} · {item.split}</option>)}
          </NativeSelect>
        </label>
        <label className="grid gap-1 text-sm">{data?.live ? "Answer model" : "Recorded answer model"}
          <NativeSelect className="w-full bg-background" disabled={busy} value={model} onChange={event => { setModel(event.target.value); setOutput(undefined); }}>
            <option value="">{data?.live ? "Retrieval only" : "Meta Muse Ember (default replay)"}</option>
            {Object.entries(models).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </NativeSelect>
        </label>
      </div>
      <label htmlFor="enterprise-question" className="mt-4 block text-sm">Question</label>
      <Textarea id="enterprise-question" value={question} onChange={event => {
        setQuestion(event.target.value);
        if (event.target.value !== selected?.question) { setCaseId(""); setOutput(undefined); }
      }} className="mt-1 min-h-18 bg-background" disabled={busy} maxLength={1500} required />
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Button type="submit" variant="tactile" disabled={busy || !question.trim()}>Compare <ArrowRightIcon data-icon="inline-end" /></Button>
        {selected && metrics.length > 0 && <Button type="button" variant="outline" disabled={busy} onClick={() => void replay()}>Replay recorded answers</Button>}
        <span role="status" className="text-xs text-muted-foreground">{busy ? "Retrieving evidence…" : mode && output ? mode : ""}</span>
      </div>
      {error && <p role="alert" className="mt-3 text-destructive">{error}</p>}
    </form>
    {output && <section className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {Object.entries(methods).filter(([id]) => output[id]).map(([id, title]) => <LanePanel key={id} method={title} value={output[id]} />)}
    </section>}
    {selected && <details className="mt-4 rounded-xl bg-panel p-4">
      <summary className="cursor-pointer">Expected answer and evidence</summary>
      <p className="mt-2 text-title">{selected.expected}</p>
      {selected.gold.map(([file,loc]) => <p key={file+loc} className="text-sm text-muted-foreground">{file} · {loc}</p>)}
    </details>}
    {metrics.length > 0 && <section className="mt-5 rounded-xl bg-panel p-5">
      <h2 className="text-lg text-title">Holdout benchmark</h2>
      <p className="mt-1 text-sm text-muted-foreground">Paired scores use only questions completed by every retriever for that model. Completed counts and evidence recall cover each retriever’s own runs.</p>
      {metrics.some(row => !row.paired) && <p className="mt-2 text-sm text-muted-foreground">Re-export the benchmark journal to display paired scores for this recording.</p>}
      <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-sm">
        <thead><tr className="text-xs text-muted-foreground">{["Model","Retriever","Completed","Correct on paired cases","Fully cited on paired cases","Evidence recall"].map(label => <th className="p-2" key={label}>{label}</th>)}</tr></thead>
        <tbody>{metrics.map(row => <tr key={row.model+row.method} className="border-t border-border">
          <td className="p-2">{models[row.model] || row.model}</td><td className="p-2">{methods[row.method]}</td>
          <td className="p-2">{row.completed}/{row.attempted}</td><td className="p-2">{row.paired?.count ? `${row.paired.correct}/${row.paired.count}` : "—"}</td>
          <td className="p-2">{row.paired?.count ? `${row.paired.grounded}/${row.paired.count}` : "—"}</td><td className="p-2">{row.recall !== null ? `${Math.round(row.recall*100)}%` : "—"}</td>
        </tr>)}</tbody>
      </table></div>
    </section>}
  </main>;
}
