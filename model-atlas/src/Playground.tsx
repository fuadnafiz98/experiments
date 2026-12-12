import ThreeGallery from "./ThreeGallery.tsx";
import Guide from "./Guide.tsx";
import Resonance from "./Resonance.tsx";
import { Architecture } from "./Architecture.tsx";
import { WeightTerrain } from "./WeightTerrain.tsx";
import { useEffect, useRef, useState } from "react";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Input } from "@workspace/ui/components/input";
import { Button } from "@workspace/ui/components/button";
import type { Inventory, Tensor } from "./safetensors.ts";
import { canReadMatrix, decode, readTile, type Tile } from "./weights.ts";
import embedding from "./embedding.bin?url&inline";
import attention from "./attention.bin?url&inline";
import { drawSchematic, hitTest } from "./MatrixSchematic.ts";
import "./playground.css";

let requestId = 0;
const demos = new Map([["wte.weight", embedding], ["h.0.attn.c_attn.weight", attention]]);
const fmt = (n: number) => n.toLocaleString("en");
const exact = (n: number) => Object.is(n, -0) ? "−0" : String(n).replace(/^-/, "−");
const decimal = (n: number) => Number.isFinite(n) && n !== 0 ? exact(Number(n.toPrecision(9))) : exact(n);
const aliases: Record<string, string> = {
  "wte.weight": "Token embeddings",
  "h.0.attn.c_attn.weight": "Block 0 · attention projection",
};

type Props = {
  source: string; inventory: Inventory; reader: Worker | null; selection: string;
  choose: (name: string) => void; loading: boolean; error: string;
  explore: () => void; drop: (file: File) => void;
};

export default function Playground(props: Props) {
  const [page, setPage] = useState(location.hash);
  useEffect(()=>{
    const update=()=>{setPage(location.hash); window.scrollTo(0,0);};
    window.addEventListener("hashchange",update);
    return ()=>window.removeEventListener("hashchange",update);
  },[]);
  const lab=page==="#resonance";
  const overview=page==="#architecture";
  const art=!page || page==="#studio";
  const gallery=art || page==="#gallery";
  const guide=!gallery && !lab && !overview && page!=="#weights";
  function inspect(name:string) {
    props.choose(name);
    location.hash="weights";
  }
  const matrices = props.inventory.tensors.filter(t => canReadMatrix(t) && (props.reader || demos.has(t.name)));
  const tensor = matrices.find(t => t.name === props.selection) ?? matrices[0];
  const input = useRef<HTMLInputElement>(null);
  const picker = <NativeSelect aria-label="Weight matrix" value={tensor.name} onChange={e => props.choose(e.target.value)}>
          {matrices.map(t => <NativeSelectOption key={t.name} value={t.name}>{aliases[t.name] ?? t.name}</NativeSelectOption>)}
        </NativeSelect>;
  return <main className={guide?"guide-mode":"atlas-console dark bg-background text-foreground"+(lab?" res-mode":"")}
    onDragOver={e => { if (e.dataTransfer.types.includes("Files")) e.preventDefault(); }}
    onDrop={e => { e.preventDefault(); if (e.dataTransfer.files.length === 1) props.drop(e.dataTransfer.files[0]); }}>
        <Input hidden ref={input} type="file" aria-label="SafeTensors file" accept=".safetensors" onChange={e => {
          const file = e.target.files?.[0];
          if (file) props.drop(file);
          e.target.value = "";
        }} />
    {gallery && <ThreeGallery key={art?"studio":"gallery"} art={art} matrixChoice={picker} current={tensor} inventory={props.inventory} matrices={matrices} demos={demos} reader={props.reader}
      source={props.source} open={()=>input.current?.click()} inspect={inspect} notice={props.loading?"Reading checkpoint…":props.error} />}
    {!gallery && <header className="atlas-console-header">
      <div className="atlas-brand">
        <span className="atlas-emblem" aria-hidden="true"><i /></span>
        <h1>Model Atlas</h1>
        <span className="atlas-model">{props.reader ? props.source : "GPT-2"}</span>
      </div>
      <div className="flex flex-wrap gap-2">
        {([["#studio","Studio"],["#gallery","3D gallery"],["#guide","Guide"],["#architecture","Architecture"],["#weights","Weight explorer"],["#resonance","Resonance"]] as const).map(([hash,title])=>
          <Button size="sm" key={title} variant={page===hash?"secondary":"ghost"} onClick={()=>{location.hash=hash;}}>{title}</Button>)}
        <Button size="sm" variant="ghost" onClick={props.explore}>Inventory</Button>
        <Button size="sm" variant="outline" onClick={() => input.current?.click()}>Open SafeTensors</Button>
      </div>
    </header>}
    {!gallery && <>
    {props.loading && <p className="atlas-notice" role="status">Reading checkpoint…</p>}
    {props.error && <p className="atlas-notice text-destructive" role="alert">{props.error}</p>}
    {guide ? <Guide inventory={props.inventory} source={props.source} reader={props.reader} demos={demos} explore={inspect}/> : lab ? <Resonance key={tensor.name} tensor={tensor} reader={props.reader} demo={demos.get(tensor.name)} picker={picker} /> : overview ? <Architecture source={props.source} demo={!props.reader} inventory={props.inventory} matrices={matrices}
      inspect={inspect} /> : <div className="atlas-workspace">
      <Matrix key={tensor.name} tensor={tensor} reader={props.reader} header={props.inventory.headerBytes}
        picker={picker} />
      <footer className="atlas-status">
        <span>{props.reader ? "Local file" : "GPT-2 demo · 12 rows per matrix"}</span>
        <span>{fmt(props.inventory.tensors.length)} tensors　 /　 {fmt(props.inventory.payloadBytes)} payload bytes</span>
      </footer>
    </div>}
    </>}
  </main>;
}

function Matrix({tensor, reader, header, picker}: {picker: React.ReactNode; tensor: Tensor; reader: Worker | null; header: number}) {
  const [height, width] = tensor.shape;
  const limit = reader ? height : 12;
  const [r, setRow] = useState(reader ? 0 : 5);
  const [col, setCol] = useState(0);
  const [landscape, setLandscape] = useState(true);
  const [spread, setSpread] = useState(false);
  const [open, setOpen] = useState(false);
  const [mask, setMask] = useState(0);
  const [tile, setTile] = useState<Tile>();
  const [detail, setDetail] = useState<Tile>();
  const [error, fail] = useState("");
  const stage = useRef<HTMLCanvasElement>(null);
  const page = Math.floor(r / 12) * 12;
  const start = Math.floor(col / 768) * 768;
  const ready = tile?.row === page && tile.column === start && tile.columns === Math.min(width-start, landscape ? 768 : 32);
  const expanded = open && detail?.row === r && detail.column === start;
  const targetRow = open ? r : page;
  useEffect(() => {
    const singleRow = open && ready;
    const row = singleRow ? targetRow : page;
    const id = "playground-" + ++requestId;
    if (!open && ready) return;
    let live = true;
    fail("");
    function receive({data}: MessageEvent) {
      if (data.id !== id || !live) return;
      if (data.error) fail(data.error);
      else (singleRow ? setDetail : setTile)(data.tile);
    }
    if (reader) {
      reader.addEventListener("message", receive);
      reader.postMessage({id, name: tensor.name, row, column: start, singleRow, landscape});
    } else {
      const file = new Blob([Uint8Array.from(atob(demos.get(tensor.name)!.split(",")[1]), c => c.charCodeAt(0))]);
      const sample = {...tensor, shape: [12, width], start: 0, end: file.size};
      readTile(file, {headerBytes: 0, payloadBytes: file.size, tensors: [sample]}, tensor.name, row, start, singleRow, landscape)
        .then(result => {
          if (live) (singleRow ? setDetail : setTile)({...result, offset: result.offset + header + tensor.start});
        }).catch(e => { if (live) fail(String(e)); });
    }
    return () => { live = false; reader?.removeEventListener("message", receive); };
  }, [reader, tensor, header, page, start, width, open, targetRow, ready, landscape]);

  const progress = useRef(0);
  const selected = expanded ? detail.values[col - start] : undefined;
  const bytes = selected?.hex.split(" ").map(hex => parseInt(hex, 16) & 255)
    .map((byte, i) => byte ^ ((mask >>> (8 * i)) & 255));
  const value = bytes && decode(new DataView(Uint8Array.from(bytes).buffer), 0, tensor.dtype);

  useEffect(() => {
    const canvas = stage.current;
    if (!canvas) { progress.current = 0; return; }
    if (!ready || (open && !expanded)) {
      canvas.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
      return;
    }
    let frame = 0;
    const scene = { tile, detail: expanded ? detail : undefined, row: r, column: col, value };
    const render = () => drawSchematic(canvas, progress.current, scene);
    const observer = new ResizeObserver(render);
    if (landscape && expanded) progress.current = 1;
    if (expanded && progress.current < 1 && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const begin = performance.now() - progress.current * 520;
      function tick(now: number) {
        progress.current = Math.min(1, Math.max(0, (now - begin) / 520));
        render();
        if (progress.current < 1) frame = requestAnimationFrame(tick);
      }
      frame = requestAnimationFrame(tick);
    } else progress.current = expanded ? 1 : 0;
    render();
    observer.observe(canvas);
    return () => { cancelAnimationFrame(frame); observer.disconnect(); };
  }, [ready, expanded, tile, detail, open, r, col, value, landscape]);

  function pick(row: number, column: number, expand = open) {
    const nextRow = Math.max(0, Math.min(limit - 1, row));
    const nextCol = Math.max(0, Math.min(width - 1, column));
    if (r === nextRow && col === nextCol && open === expand) return;
    setRow(nextRow);
    setCol(nextCol);
    setOpen(expand);
    setMask(0);
  }

  function pointer(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!ready || (open && !expanded) || (open && progress.current < 1)) return;
    const down = e.type === "pointerdown";
    if (open && !down && !(e.buttons & 1)) return;
    if (down && open) e.currentTarget.setPointerCapture(e.pointerId);
    const hit = hitTest(e.currentTarget, e.nativeEvent.offsetX, e.nativeEvent.offsetY, tile, expanded ? detail : undefined);
    if (hit) pick(hit.row, hit.col, open || down);
  }

  const sampleStart = Math.floor((col-start)/32)*32;
  const offset = ready ? (r-page)*tile.columns+sampleStart : 0;
  const preview = ready ? tile.values.slice(offset,offset+Math.min(32,tile.columns-sampleStart)) : [];
  const peak = Math.max(1e-30,...preview.map(({value}) => Number.isFinite(value) ? Math.abs(value) : 0));
  return <>
    <section className="atlas-view">
      <div className="atlas-view-header">
        <div>
          <p className="atlas-caption">{open ? "Row detail" : landscape ? "3D weight landscape" : "Radial map"}</p>
          <h2>{open ? `Row ${fmt(r)}` : aliases[tensor.name] ?? "Weight matrix"}</h2>
        </div>
        {open ? <Button size="sm" variant="outline" onClick={() => pick(r,start,false)}>Back to matrix</Button> :
          <div className="flex flex-wrap gap-2">
            {landscape && <Button size="sm" variant="secondary" aria-pressed={spread} onClick={() => setSpread(!spread)}>{spread ? "Rejoin rows" : "Separate rows"}</Button>}
            <Button size="sm" variant="outline" onClick={() => {setCol(start); setLandscape(!landscape);}}>{landscape ? "Radial map" : "3D landscape"}</Button>
          </div>}
      </div>
      {(error || !ready || (open && !expanded)) &&
        <p className="atlas-view-status" role={error ? "alert" : "status"}>{error || "Reading weights…"}</p>}
      {!open && landscape ? ready && <WeightTerrain tile={tile} row={r} column={col} spread={spread} onPick={pick} /> :
      <canvas className="atlas-schematic" ref={stage} tabIndex={0}
        aria-label={`Weight matrix. Row ${r}, column ${col}. Arrow keys navigate. Enter opens row. Escape returns to matrix.`}
        onPointerDown={pointer} onPointerMove={pointer} onKeyDown={e => {
          if (e.key === "Escape") pick(r,start,false);
          else if (e.key === "Enter") pick(r,col,true);
          else if (e.key === "ArrowLeft") pick(r,col-1);
          else if (e.key === "ArrowRight") pick(r,col+1,open || col-start >= 31);
          else if (e.key === "ArrowUp") pick(r-1,col);
          else if (e.key === "ArrowDown") pick(r+1,col);
          else return;
          e.preventDefault();
        }} />}
      {!open && landscape && <p className="atlas-controls">Drag to rotate　·　Scroll to zoom　·　Click a point to inspect</p>}
      <div className="atlas-view-footer">
        <div className="atlas-legend"><span>Negative</span><i aria-hidden="true" /><span>Positive</span></div>
        <span>{open && detail ? `Columns ${fmt(start)}–${fmt(start + detail.columns - 1)}`
          : tile ? `Sample · rows ${fmt(page)}–${fmt(Math.min(limit - 1, page + 11))} / columns ${fmt(start)}–${fmt(start+tile.columns-1)}` : ""}</span>
      </div>
    </section>
    <aside className="atlas-readout">
      <div className="atlas-picker">
        <h2 className="atlas-caption">Weight matrix</h2>
        {picker}
        <p className="font-mono break-all text-xs text-muted-foreground">{tensor.name}</p>
      </div>
      <div className="atlas-section">
      <h2 className="atlas-caption">{selected ? "Selected weight" : "Full matrix"}</h2>
      <div className="atlas-measurement">
        {selected ? <><div className="atlas-address">Row {fmt(r)} / column {fmt(col)}</div>
          <output aria-label="Weight value" title={exact(value!)}>{decimal(value!)}</output>
          {mask !== 0 && <p>Edited copy · Original <span className="font-mono" title={exact(selected.value)}>{decimal(selected.value)}</span></p>}
        </> : <><p className="atlas-dimensions">{fmt(height)} <span>×</span> {fmt(width)}</p>
          <p>Rows × columns</p></>}
      </div>
      <dl className="atlas-specs">
        <div><dt>Data type</dt><dd>{tensor.dtype}</dd></div>
        <div><dt>{selected ? "Byte offset" : "Matrix size"}</dt><dd>{fmt(selected && detail ? detail.offset + (col - start) * detail.bytes : tensor.end - tensor.start)} B</dd></div>
      </dl>
      </div>
      {!open && <div className="atlas-section">
        <div className="atlas-profile-heading"><h3>Row {r}</h3><span>Columns {start+sampleStart}–{start+sampleStart+preview.length-1}</span></div>
        <div className="atlas-profile" aria-label="Sampled weights, positive above the line and negative below">
          {preview.map(({value}, i) => <i key={i} data-negative={value < 0} data-active={i + start + sampleStart === col}
            style={{height: (Number.isFinite(value) ? Math.max(2,Math.abs(value)/peak*48) : 48) + "%"}} />)}
        </div>
        <p className="atlas-help">{landscape ? "Each point is one weight. Height shows magnitude. The highlighted row wraps into strips of up to 128 weights." : "Rows run from the center out. Columns run clockwise from the top. Select a segment to inspect one weight."}</p>
      </div>}
      {selected && bytes && <div className="atlas-section">
        <h3 className="atlas-caption">Bytes · file order</h3>
        <div className="atlas-byte-list">
          {bytes.map((byte, i) => <div className="atlas-byte" key={i}>
            <span>{byte.toString(16).padStart(2, "0").toUpperCase()}</span>
            <div className="atlas-bits">{Array.from({ length: 8 }, (_, j) => {
              const bit = i * 8 + 7 - j;
              return <Button key={bit} size="sm" variant={mask & (1 << bit) ? "secondary" : "ghost"}
                aria-label={`Flip byte ${i + 1}, bit ${7 - j}`}
                aria-pressed={Boolean(mask & (1 << bit))}
                onClick={() => setMask(m => m ^ (1 << bit))}>{(byte >>> (7 - j)) & 1}</Button>;
            })}</div>
          </div>)}
        </div>
        <p className="text-xs text-muted-foreground">Click a bit to experiment on a copy. Selecting another weight resets the edit.</p>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => setMask(m => m ^ (1 << (bytes.length * 8 - 1)))}>Flip sign</Button>
          <Button size="sm" variant="ghost" disabled={!mask} onClick={() => setMask(0)}>Restore</Button>
        </div>
      </div>}
      <div className="atlas-section">

        <div className="atlas-coordinates">
          <label>Row<Input type="number" min={0} max={limit-1} value={r} onChange={e => pick(Math.trunc(+e.target.value),col)} /></label>
          <label>Column<Input type="number" min={0} max={width-1} value={col} onChange={e => pick(r,Math.trunc(+e.target.value),true)} /></label>
        </div>
        {!open && <Button size="sm" variant="secondary" onClick={() => pick(r,col,true)}>Open row {r}</Button>}
      </div>
    </aside>
  </>;
}
