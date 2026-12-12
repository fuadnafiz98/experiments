import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Button, ButtonDefs } from "@workspace/ui/components/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card";
import { Input } from "@workspace/ui/components/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { TooltipProvider } from "@workspace/ui/components/tooltip";
import gpt2 from "./gpt2.json";
import tiny from "../fixtures/tiny-demo.safetensors?url&inline";
import type { Inventory, Tensor } from "./safetensors.ts";
import { MatrixStage } from "./MatrixStage.tsx";
import "./styles.css";

import AttentionLesson from "./AttentionLesson.tsx";

const TransformerScene = lazy(() => import("./TransformerScene.tsx").catch(() => ({
  default: () => <p role="status">The 3D view could not load. The storage map and inventory are available below.</p>,
})));

const format = new Intl.NumberFormat("en");
const pageSize = 20;
const tensorBytes = (tensor: Tensor) => tensor.end - tensor.start;

function StorageMap({ inventory, selected, select }: {
  inventory: Inventory;
  selected?: Tensor;
  select: (tensor: Tensor) => void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    const context = canvas.getContext("2d");
    if (!context) return;
    const total = inventory.payloadBytes;
    const draw = () => {
      const { width, height } = canvas.getBoundingClientRect();
      const scale = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
      context.scale(scale, scale);
      const style = getComputedStyle(canvas);
      context.fillStyle = style.getPropertyValue("--muted").trim();
      context.fillRect(0, 0, width, height);
      if (!total) return;
      inventory.tensors.forEach((tensor, index) => {
        const left = tensor.start / total * width;
        const span = tensorBytes(tensor) / total * width;
        if (span < 1) return;
        context.fillStyle = style.getPropertyValue(index % 2 ? "--input" : "--border").trim();
        context.fillRect(left, 0, Math.max(1, span - 0.6), height);
      });
      if (selected) {
        const span = tensorBytes(selected) / total * width;
        if (span > 0) {
          const left = selected.start / total * width;
          context.fillStyle = style.getPropertyValue("--foreground").trim();
          context.fillRect(Math.min(left, width - 1), 0, Math.max(1, span), height);
        }
      }
    };
    const observer = new ResizeObserver(draw);
    observer.observe(canvas);
    draw();
    return () => observer.disconnect();
  }, [inventory, selected]);

  return <canvas ref={ref} aria-hidden="true" className="block h-16 w-full cursor-pointer rounded-lg"
    onClick={event => {
      const box = event.currentTarget.getBoundingClientRect();
      const offset = (event.clientX - box.left) / box.width * inventory.payloadBytes;
      const tensor = inventory.tensors.find(tensor => tensor.start <= offset && tensor.end > offset);
      if (tensor) select(tensor);
    }} />;
}

function App() {
  const [inventory, setInventory] = useState<Inventory>(gpt2);
  const [source, setSource] = useState("GPT-2 example");
  const [example, setExample] = useState(true);
  const [focus, setFocus] = useState<{ name?: string; block?: number }>({ name: "wte.weight" });
  const [sourceGeneration, setSourceGeneration] = useState(0);
  const [activeReader, setActiveReader] = useState<Worker | null>(null);
  const currentReader = useRef<Worker | null>(null);
  const selection = focus.name;
  const roleMatch = example ? /^h\.(\d+)\.(attn|mlp)\./.exec(selection ?? "") : null;
  const block = roleMatch ? Number(roleMatch[1]) : focus.block ?? null;
  const part = roleMatch ? (roleMatch[2] === "attn" ? "attention" as const : "feed-forward" as const) : null;
  const setSelection = (name: string) => setFocus({ name });
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const worker = useRef<Worker | null>(null);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => () => {
    worker.current?.terminate();
    currentReader.current?.terminate();
  }, []);

  const ordered = useMemo(() => [...inventory.tensors].sort((a, b) => tensorBytes(b) - tensorBytes(a)), [inventory]);
  const selected = ordered.find(tensor => tensor.name === selection);
  const matches = ordered.filter(tensor => tensor.name.toLowerCase().includes(query.trim().toLowerCase()));
  const visible = matches.slice(page * pageSize, (page + 1) * pageSize);

  function show(next: Inventory, name: string, isExample = false) {
    const largest = next.tensors.reduce<Tensor | undefined>((best, tensor) =>
      !best || tensorBytes(tensor) > tensorBytes(best) ? tensor : best, undefined);
    setInventory(next);
    setSource(name);
    setSourceGeneration(generation => generation + 1);
    setExample(isExample);
    setSelection(largest?.name ?? "");
    setQuery("");
    setPage(0);
  }

  function importModel(file: File) {
    worker.current?.terminate();
    setError("");
    setLoading(true);
    function finish(message: string) {
      worker.current?.terminate();
      worker.current = null;
      setLoading(false);
      setError(message);
    }
    try {
      const reader = new Worker(new URL("./inspect.worker.ts", import.meta.url), { type: "module" });
      worker.current = reader;
      reader.onmessage = ({ data }: MessageEvent<{ inventory?: Inventory; error?: string }>) => {
        if (worker.current !== reader) return;
        if (!data.inventory) {
          finish(data.error ?? "The header could not be read.");
          return;
        }
        reader.onmessage = null;
        currentReader.current?.terminate();
        currentReader.current = reader;
        setActiveReader(reader);
        worker.current = null;
        setLoading(false);
        show(data.inventory, file.name);
      };
      reader.onerror = () => {
        if (worker.current === reader) finish("The background reader stopped. Try opening the file again.");
      };
      reader.postMessage(file);
    } catch {
      finish("The browser could not start the background reader.");
    }
  }

  return <main className="mx-auto max-w-6xl space-y-5 px-4 py-8 sm:px-8 sm:py-12"
    onDragOver={event => {
      if (event.dataTransfer.types.includes("Files")) event.preventDefault();
    }}
    onDrop={event => {
      if (!event.dataTransfer.types.includes("Files")) return;
      event.preventDefault();
      if (event.dataTransfer.files.length === 1) importModel(event.dataTransfer.files[0]);
      else if (event.dataTransfer.files.length > 1) {
        worker.current?.terminate();
        worker.current = null;
        setLoading(false);
        setError("Open one SafeTensors file at a time.");
      }
    }}>
    <header className="flex flex-wrap items-end justify-between gap-5">
      <div>
        <h1 className="text-4xl tracking-tight text-title">Model Atlas</h1>
        <p className="mt-2 text-base text-muted-foreground">Explore what an open-weight model stores.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <Input ref={input} type="file" accept=".safetensors" tabIndex={-1} aria-label="SafeTensors file" hidden
          onChange={event => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (file) importModel(file);
          }} />
        {example && <Button variant="outline" onClick={() => {
          const encoded = tiny.slice(tiny.indexOf(",") + 1);
          const bytes = Uint8Array.from(atob(encoded), byte => byte.charCodeAt(0));
          importModel(new File([bytes], "tiny-demo.safetensors"));
        }}>Open 3D demo</Button>}
        <Button onClick={() => input.current?.click()}>Open SafeTensors</Button>
        <Button variant="outline" onClick={() => {
          worker.current?.terminate();
          worker.current = null;
          setError("");
          setLoading(false);
          currentReader.current?.terminate();
          currentReader.current = null;
          setActiveReader(null);
          show(gpt2, "GPT-2 example", true);
        }}>Reset to GPT-2</Button>
      </div>
    </header>
    <p className="text-sm text-muted-foreground" role="status">{loading ? "Reading the checkpoint header…" : "Drop one SafeTensors file anywhere on this explorer. It stays in your browser."}</p>
    {error && <p role="alert" className="break-words text-sm text-destructive">Could not open file. {error}</p>}
    {example && <Suspense fallback={<div className="h-[30rem] rounded-xl bg-card sm:h-[37rem]" role="status">Loading 3D architecture…</div>}>
      <TransformerScene block={block} part={part} selectTensor={setSelection}
        selectBlock={next => {
          const name = `h.${next}.${part === "attention" ? "attn.c_attn" : "mlp.c_fc"}.weight`;
          setFocus(part && inventory.tensors.some(tensor => tensor.name === name) ? { name } : { block: next });
        }} />
    </Suspense>}
    {activeReader && <MatrixStage key={sourceGeneration} reader={activeReader} source={source} inventory={inventory}
      selected={selected} selectTensor={setSelection} />}
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <Card>
        <CardHeader>
          <CardTitle className="break-all">{source}</CardTitle>
          <CardDescription>{format.format(inventory.tensors.length)} {inventory.tensors.length === 1 ? "tensor" : "tensors"} · {format.format(inventory.payloadBytes)} payload bytes</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <h2 className="text-sm text-title">Storage order</h2>
          <StorageMap inventory={inventory} selected={selected} select={tensor => setSelection(tensor.name)} />
          <div className="flex justify-between font-mono text-xs text-muted-foreground">
            <span>0 B</span><span>{format.format(inventory.payloadBytes)} B</span>
          </div>
          <p className="text-sm text-muted-foreground">Each segment spans the bytes of a tensor. The selected tensor is highlighted. Use the table to reach narrow or empty ranges.</p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Selected tensor</CardTitle>
          <CardDescription>Read from the checkpoint header</CardDescription>
        </CardHeader>
        <CardContent aria-live="polite">
          {selected ? <dl className="space-y-2 break-all">
            <div><dt className="text-muted-foreground">Name</dt><dd><code>{selected.name}</code></dd></div>
            <div><dt className="text-muted-foreground">Dimensions</dt><dd>{selected.shape.join(" × ") || "Scalar"} · {selected.dtype}</dd></div>
            <div><dt className="text-muted-foreground">Payload range (end excluded)</dt>
              <dd>{format.format(selected.start)}–{format.format(selected.end)} B</dd></div>
            <div><dt className="text-muted-foreground">Size</dt><dd>{format.format(tensorBytes(selected))} B
              {inventory.payloadBytes > 0 && ` · ${(tensorBytes(selected) / inventory.payloadBytes * 100).toFixed(2)}%`}</dd></div>
            {example && selected.name === "wte.weight" && <div><dt className="text-muted-foreground">Role in GPT-2</dt>
              <dd>One row of 768 values for each token ID.</dd></div>}
          </dl> : <p>{block === null ? "The checkpoint contains no tensors." : `Block ${block + 1} · Choose Attention or Feed-forward to inspect a weight.`}</p>}
        </CardContent>
      </Card>
    </div>
    <Card>
      <CardHeader>
        <CardTitle>Tensor inventory</CardTitle>
        <CardDescription>Sorted by stored bytes</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <Input value={query} onChange={event => { setQuery(event.target.value); setPage(0); }}
          placeholder="Search tensor names" aria-label="Search tensor names" />
        <Table aria-label="Tensor inventory">
          <TableHeader><TableRow><TableHead>Name</TableHead><TableHead>Shape</TableHead>
            <TableHead>Type</TableHead><TableHead className="text-right">Bytes</TableHead></TableRow></TableHeader>
          <TableBody>{visible.map(tensor => <TableRow key={tensor.name} data-state={selection === tensor.name ? "selected" : undefined}>
            <TableCell className="max-w-72 whitespace-normal wrap-anywhere"><Button variant="ghost" size="sm"
              className="h-auto min-h-7 max-w-full justify-start whitespace-normal text-left font-mono"
              aria-pressed={selection === tensor.name} onClick={() => setSelection(tensor.name)}>{tensor.name}</Button></TableCell>
            <TableCell>{tensor.shape.join(" × ") || "Scalar"}</TableCell>
            <TableCell>{tensor.dtype}</TableCell><TableCell className="text-right">{format.format(tensorBytes(tensor))}</TableCell>
          </TableRow>)}</TableBody>
        </Table>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p role="status" className="text-sm text-muted-foreground">{matches.length ?
            `${page * pageSize + 1}–${page * pageSize + visible.length} of ${format.format(matches.length)}` : "No matching tensors"}</p>
          <div className="flex gap-2">
            <Button variant="outline" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button variant="outline" disabled={(page + 1) * pageSize >= matches.length} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        </div>
      </CardContent>
    </Card>
  </main>;
}

function Workspace() {
  const [explore, setExplore] = useState(false);
  return <>
    <nav className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-4 pt-4 sm:px-8" aria-label="Model Atlas">
      <span className="font-mono text-sm text-title">Model Atlas</span>
      <div className="flex gap-2">
        <Button size="sm" variant={explore ? "ghost" : "outline"} aria-pressed={!explore} onClick={() => setExplore(false)}>Attention lesson</Button>
        <Button size="sm" variant={explore ? "outline" : "ghost"} aria-pressed={explore} onClick={() => setExplore(true)}>Checkpoint explorer</Button>
      </div>
    </nav>
    <main hidden={explore}><AttentionLesson /></main>
    {explore && <App />}
  </>;
}

createRoot(document.getElementById("root")!).render(
  <TooltipProvider><Workspace /><ButtonDefs /></TooltipProvider>,
);
