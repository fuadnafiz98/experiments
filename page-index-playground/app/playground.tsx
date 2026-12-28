"use client";

import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { Badge } from "@workspace/ui/components/badge";
import { Input } from "@workspace/ui/components/input";
import { NativeSelect } from "@workspace/ui/components/native-select";
import { Textarea } from "@workspace/ui/components/textarea";
import { ArrowDownIcon, ArrowRightIcon, FileIcon, BookOpenIcon, LayersIcon } from "@workspace/ui/components/icons";
import { cases } from "../lib/cases";
import type { Comparison, Lane, Options, outline as documentOutline } from "../lib/retrieval";

const percent = (value: number | null) => value === null ? "—" : `${Math.round(value * 100)}%`;
const ms = (value: number) => value < 1 ? "<1 ms" : `${Math.round(value).toLocaleString()} ms`;
const backendNames = { exact: "In-memory cosine", qdrant: "Qdrant", chroma: "Chroma" };
const providerNames = { offline: "Offline", openai: "OpenAI", openrouter: "OpenRouter", ollama: "Ollama" };

function LanePanel({ lane, tree, options }: { lane: Lane; tree?: boolean; options: Options }) {
  const Icon = tree ? BookOpenIcon : LayersIcon;
  const title = tree ? "PageIndex" : "Vector search";
  const method = tree
    ? options.provider === "offline" ? "Outline matching" : "LLM-guided section selection"
    : `${backendNames[options.backend]} · ${options.provider === "offline" ? "Hashed term vectors" : "Dense embeddings"}`;
  return (
    <section className="min-w-0 rounded-xl bg-panel p-4 sm:p-5" aria-label={title}>
      <div className="flex items-start gap-3">
        <span className="rounded-lg bg-chip p-2"><Icon className="size-4" /></span>
        <div><h2 className="text-lg text-title">{title}</h2><p className="text-xs text-muted-foreground">{method}</p></div>
      </div>
      <dl className="mt-4 grid grid-cols-3 gap-2">
        {[
          ["Doc recall", percent(lane.recall)],
          ["Doc precision", percent(lane.precision)],
          ["Retrieval", ms(lane.retrievalMs)],
        ].map(([label, value]) => <div key={label} className="rounded-lg bg-background p-2 sm:p-3">
          <dt className="text-xs text-muted-foreground">{label}</dt><dd className="mt-1 text-lg tabular-nums text-title">{value}</dd>
        </div>)}
      </dl>
      {lane.error && <p role="alert" className="mt-3 rounded-lg bg-destructive-muted p-3 text-destructive">{lane.error}</p>}
      {lane.answer && <div className="mt-4 rounded-lg bg-background p-3">
        <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-title">Answer</h3>
          {lane.match !== null && <Badge variant={lane.match ? "secondary" : "outline"}>{lane.match ? "Expected value found" : "Expected value missing"}</Badge>}
        </div>
        <p className="mt-2 whitespace-pre-wrap">{lane.answer}</p>
        <p className="mt-2 break-words text-xs text-muted-foreground">Citations {lane.cited.join(", ") || "—"}</p>
      </div>}
      <details className="mt-4 rounded-lg bg-background p-3 text-xs">
        <summary className="cursor-pointer">Timing, context and retrieval trace</summary>
        <p className="mt-2 text-muted-foreground">Index work {ms(lane.indexMs)} · total {ms(lane.totalMs)} · {lane.contextChars.toLocaleString()} evidence characters</p>
        <p className="mt-1 text-muted-foreground">{lane.calls} model calls · {lane.inputTokens ?? "—"} input / {lane.outputTokens ?? "—"} output tokens</p>
        {lane.steps.map((step, i) => <p key={i} className="mt-1 break-words">Round {i + 1} · {step.join(", ")}</p>)}
      </details>
      <h3 className="mt-5 text-xs text-muted-foreground">Retrieved evidence · {lane.evidence.length}</h3>
      <div className="mt-2 space-y-1">
        {lane.evidence.map(item => (
          <details key={item.id} className="rounded-lg bg-background px-3 py-2">
            <summary className="cursor-pointer text-sm">
              <span className="text-title">{item.title}</span>
              <span className="ml-2 text-xs text-muted-foreground">{item.doc} · line {item.line}{item.score !== undefined && ` · ${item.score.toFixed(3)}`}</span>
            </summary>
            <pre className="mt-3 whitespace-pre-wrap break-words text-xs">{item.text}</pre>
          </details>
        ))}
        {!lane.evidence.length && <p className="text-sm text-muted-foreground">No passages retrieved.</p>}
      </div>
    </section>
  );
}

export default function Playground({ initial, outline }: { initial: Comparison; outline: typeof documentOutline }) {
  const [options, setOptions] = useState(initial.options);
  const [report, setReport] = useState(initial);
  const [suite, setSuite] = useState<Comparison[]>([]);
  const [pending, setPending] = useState("");
  const [error, setError] = useState("");
  const selectedCase = cases.find(item => item.id === options.caseId);
  const scoredCase = cases.find(item => item.id === report.options.caseId && item.question === report.options.question);

  const dirty = JSON.stringify(options) !== JSON.stringify(report.options);
  function update<K extends keyof Options>(key: K, value: Options[K]) {
    setOptions(current => ({ ...current, [key]: value }));
  }
  async function submit(data: Options) {
    const response = await fetch("/api/compare", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
    const output = await response.json();
    if (!response.ok) throw new Error(output.error || "Could not run the comparison.");
    return output as Comparison;
  }
  async function run(all: boolean) {
    setPending("Running comparison…");
    setError("");
    if (all) setSuite([]);
    try {
      if (all) {
        const results: Comparison[] = [];
        for (const [i, item] of cases.entries()) {
          setPending(`Running case ${i + 1} of ${cases.length}…`);
          results.push(await submit({ ...options, question: item.question, caseId: item.id }));
          setSuite([...results]);
          if (results.at(-1)?.tree.error && results.at(-1)?.vector.error) break;
        }
      } else {
        setReport(await submit(options));
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The run failed.");
    } finally {
      setPending("");
    }
  }
  function download() {
    const url = URL.createObjectURL(new Blob([JSON.stringify({ comparison: report, suite }, null, 2)], { type: "application/json" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "page-index-results.json";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return (
    <main className="mx-auto max-w-[1440px] px-4 pb-10 sm:px-8">
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-border py-4">
        <div className="flex items-center gap-2 text-title"><BookOpenIcon className="size-4" /> Page Index Playground</div>
        <nav className="flex items-center gap-4 text-xs text-muted-foreground">
          <a className="hover:underline" href="/workbench">RAG Workbench</a>
          <a className="hover:underline" href="#corpus">Corpus</a>
          <a className="hover:underline" href="https://github.com/VectifyAI/PageIndex">Upstream ↗</a>
        </nav>
      </header>
      <section className="py-6 sm:py-8">
        <h1 className="text-3xl tracking-tight text-title sm:text-4xl">Compare document retrieval</h1>
        <p className="mt-2 max-w-[68ch] text-base text-muted-foreground sm:text-sm">Test whether a document tree can find evidence a similarity search misses. Follow codes across tables, resolve superseded rules, and check the sources behind each answer.</p>
      </section>
      <div className="grid items-start gap-4 lg:grid-cols-[270px_minmax(0,1fr)]">
        <aside className="rounded-xl bg-panel p-4">
          <h2 className="text-lg text-title">Benchmark cases</h2>
          <div className="mt-3 grid gap-1">
            {cases.map(item => <Button key={item.id} disabled={!!pending} aria-pressed={selectedCase?.id === item.id}
              variant={selectedCase?.id === item.id ? "secondary" : "ghost"}
              className="h-auto min-h-11 justify-between gap-2 px-2 py-2 text-left whitespace-normal"
              onClick={() => setOptions(current => ({ ...current, caseId: item.id, question: item.question }))}>
              <span>{item.title}</span>
              <span className="shrink-0 text-xs tabular-nums text-muted-foreground">{item.gold.length ? `${item.gold.length} doc${item.gold.length === 1 ? "" : "s"}` : "Abstain"}</span>
            </Button>)}
          </div>
          <p className="mt-4 text-xs text-muted-foreground">Seven synthetic documents contain signed terms, tables, draft revisions and decoys.</p>
        </aside>
        <div className="min-w-0 space-y-4">
          <form className="rounded-xl bg-panel p-4 sm:p-5" onSubmit={event => { event.preventDefault(); void run(false); }}>
            <label htmlFor="question" className="text-lg text-title">Question</label>
            <Textarea id="question" className="mt-2 min-h-18 bg-background" maxLength={2000}
              required disabled={!!pending} value={options.question} onChange={event => {
                const question = event.target.value;
                setOptions(current => ({ ...current, question, caseId: cases.find(item => item.question === question)?.id }));
              }} />
            <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
              <label className="grid gap-1 text-xs">Model provider
                <NativeSelect className="w-full bg-background" value={options.provider} disabled={!!pending} onChange={event => update("provider", event.target.value as Options["provider"])}>
                  {Object.entries(providerNames).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                </NativeSelect>
              </label>
              <label className="grid gap-1 text-xs">Vector backend
                <NativeSelect className="w-full bg-background" value={options.backend} disabled={!!pending} onChange={event => update("backend", event.target.value as Options["backend"])}>
                  <option value="exact">In-memory cosine</option><option value="qdrant">Qdrant</option><option value="chroma">Chroma</option>
                </NativeSelect>
              </label>
              <label className="grid gap-1 text-xs">Passages per method
                <Input className="bg-background" type="number" min={3} max={10} required disabled={!!pending} value={options.limit || ""} onChange={event => update("limit", Number(event.target.value))} />
              </label>
              <label className="grid gap-1 text-xs">Vector chunk target (characters)
                <Input className="bg-background" type="number" min={180} max={600} required disabled={!!pending} value={options.chunkSize || ""} onChange={event => update("chunkSize", Number(event.target.value))} />
              </label>
            </div>
            <p className="mt-3 text-xs text-muted-foreground">{options.provider === "offline"
              ? "Offline runs use outline matching and local term vectors. Answer generation is available with a live model."
              : `${providerNames[options.provider]} uses the models configured on the server. Hosted models receive question and corpus text and can incur usage charges.`}</p>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <Button type="submit" variant="tactile" disabled={!!pending || !options.question.trim()}>Run comparison <ArrowRightIcon data-icon="inline-end" /></Button>
              <Button type="button" variant="outline" disabled={!!pending || options.limit < 3 || options.limit > 10 || options.chunkSize < 180 || options.chunkSize > 600} onClick={() => void run(true)}>Run all cases</Button>
              <span role="status" className="text-xs text-muted-foreground">{pending || (dirty ? "Settings changed" : "")}</span>
            </div>
            {error && <p role="alert" className="mt-2 text-sm text-destructive">{error}</p>}
          </form>
          {suite.length > 0 && <section className="rounded-xl bg-panel p-4">
            <h2 className="text-lg text-title">Benchmark results</h2>
            <div className="mt-2 overflow-x-auto"><table className="w-full text-left text-sm">
              <thead><tr className="text-xs text-muted-foreground"><th>Case</th><th>PageIndex recall</th><th>Vector recall</th><th>Answer match (tree / vector)</th><th className="sr-only">Inspect run</th></tr></thead>
              <tbody>{suite.map(result => <tr key={result.options.caseId}>
                <td>{cases.find(item => item.id === result.options.caseId)?.title}</td><td>{percent(result.tree.recall)}</td><td>{percent(result.vector.recall)}</td>
                <td className="text-xs text-muted-foreground">{result.options.provider === "offline" ? "—" : [
                  result.tree.match === null ? "—" : result.tree.match ? "Pass" : "Miss",
                  result.vector.match === null ? "—" : result.vector.match ? "Pass" : "Miss",
                ].join(" / ")}</td>
                <td className="text-right"><Button variant="ghost" size="sm" onClick={() => { setReport(result); setOptions(result.options); }}>Inspect</Button></td>
              </tr>)}</tbody>
            </table></div>
          </section>}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div><h2 className="text-lg text-title">Side-by-side result</h2>
              <p className="text-xs text-muted-foreground">{scoredCase?.title ?? "Custom question"} · {providerNames[report.options.provider]}{dirty ? " · previous run" : ""}</p></div>
            <Button variant="outline" onClick={download}><ArrowDownIcon data-icon="inline-start" /> Export JSON</Button>
          </div>
          <div className="grid gap-3 md:grid-cols-2">
            <LanePanel lane={report.tree} options={report.options} tree />
            <LanePanel lane={report.vector} options={report.options} />
          </div>
          {scoredCase && <details className="rounded-xl bg-panel p-4">
            <summary className="cursor-pointer text-title">Answer key and required documents</summary>
            <p className="mt-2 text-sm">{scoredCase.expected}</p>
            <p className="mt-1 text-xs text-muted-foreground">{scoredCase.gold.join(" · ") || "No answer is present in the corpus."}</p>
          </details>}
        </div>
      </div>
      <section id="corpus" className="mt-5 rounded-xl bg-panel p-4 sm:p-5">
        <div className="flex items-center gap-2"><FileIcon className="size-4" /><h2 className="text-lg text-title">Document outlines</h2></div>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {outline.filter(section => !section.path.includes(" / ")).map(root => <details key={root.id} className="rounded-lg bg-background p-3">
            <summary className="cursor-pointer">{root.title}</summary>
            <ul className="mt-2 space-y-1 text-xs text-muted-foreground">{outline.filter(section => section.doc === root.doc && section.id !== root.id).map(section => <li key={section.id}>{section.title} · line {section.line}</li>)}</ul>
          </details>)}
        </div>
      </section>
    </main>
  );
}
