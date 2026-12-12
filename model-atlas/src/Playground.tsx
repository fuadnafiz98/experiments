import { useEffect, useRef, useState } from "react";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Input } from "@workspace/ui/components/input";
import { Button } from "@workspace/ui/components/button";
import type { Inventory, Tensor } from "./safetensors.ts";
import { canReadMatrix, decode, readTile, type Tile } from "./weights.ts";
import embedding from "./embedding.bin?url&inline";
import attention from "./attention.bin?url&inline";

let requestId = 0;
const demos = new Map([["wte.weight", embedding], ["h.0.attn.c_attn.weight", attention]]);
const fmt = (n: number) => n.toLocaleString("en");
const decimal = (n: number) => !Number.isFinite(n) ? String(n) :
  (Math.abs(n) >= 10000 || (n && Math.abs(n) < .00001)) ? n.toExponential(5) : signed(n, 7);
const blue = "#64d9ef", red = "#ff8274", gold = "#ffda69", white = "#fafafa";
const ink = (v: number) => v < 0 || Object.is(v, -0) ? red : blue;
const signed = (v: number, precision = 2) =>
  (v < 0 || Object.is(v, -0) ? "−" : "+") + Math.abs(v).toFixed(precision);
const mix = (a: number, b: number, f: number) => a + (b - a) * f;
function ease(time: number, start: number, end: number) {
  const x = Math.max(0, Math.min(1, (time - start) / (end - start)));
  return x * x * (3 - 2 * x);
}

function layout(canvas: HTMLCanvasElement) {
  const { width, height } = canvas.getBoundingClientRect();
  const portrait = height > width;
  const scale = Math.min(width / (portrait ? 800 : 1280), height / (portrait ? 1240 : 650));
  return { width, height, portrait, scale,
    x: width / 2 - scale * (portrait ? 400 : 640),
    y: height / 2 - scale * (portrait ? 620 : 325) };
}

function grid(count: number) {
  const cols = Math.max(1, Math.min(32, Math.ceil(Math.sqrt(count * 4/3))));
  const lines = Math.ceil(count / cols);
  const step = Math.min(120, 608 / cols, 456 / Math.max(1, lines));
  return {cols, step, left: 400 - (cols - 1)*step/2, top: 338 - (lines - 1)*step/2};
}

type Scene = { tensor: Tensor; tile: Tile; detail?: Tile; r: number; col: number; mask: number };

function paint(canvas: HTMLCanvasElement, progress: number, scene: Scene) {
  const { tensor, tile, detail, r, col, mask } = scene;
  const [rows, columns] = tensor.shape;
  const row = detail?.values ?? [];
  const column = col - tile.column;
  const selected = row[column] ?? tile.values[(r - tile.row) * tile.columns + column];
  if (!selected) return;
  const data = Uint8Array.from(selected.hex.split(" "), h => parseInt(h, 16));
  data.forEach((v, i) => { data[i] = v ^ (mask >>> (8 * i)); });
  const value = decode(new DataView(data.buffer), 0, tensor.dtype);
  const { width, height, portrait, scale, x, y } = layout(canvas);
  const c = canvas.getContext("2d")!;
  const ratio = Math.min(devicePixelRatio, 2);
  if (canvas.width !== Math.round(width * ratio) || canvas.height !== Math.round(height * ratio)) {
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
  }
  c.resetTransform();
  c.clearRect(0, 0, canvas.width, canvas.height);
  c.setTransform(scale * ratio, 0, 0, scale * ratio, x * ratio, y * ratio);
  c.textAlign = "center";
  c.textBaseline = "middle";
  c.lineCap = "round";
  function label(text: string, x: number, y: number, size: number, color = white, italic = false, max = 740) {
    c.font = (italic ? "italic " : "") + size + 'px "Times New Roman", serif';
    c.fillStyle = color;
    c.fillText(text, x, y, max);
  }
  function path(d: string, color = white, w = 2, fraction = 1) {
    c.strokeStyle = color;
    c.lineWidth = w;
    c.setLineDash([fraction * 900, 1000]);
    c.stroke(new Path2D(d));
    c.setLineDash([]);
  }
  function layer(opacity: number, draw: () => void) {
    if (opacity <= 0) return;
    c.save();
    c.globalAlpha *= opacity;
    draw();
    c.restore();
  }
  const unfold = ease(progress, 0, .7);
  const focus = ease(progress, .6, 1);
  const dy = (r - tile.row) * 31;
  const {left,top,step,cols} = grid(row.length);
  const colX = left + (column % cols) * step;
  const colY = top + Math.floor(column / cols) * step;
  layer(1 - unfold, () => {
    label(tensor.name === "wte.weight" ? "Embedding matrix" :
      tensor.name === "h.0.attn.c_attn.weight" ? "Attention projection" : "Weight matrix", 400, 40, 48);
    label(`Columns ${tile.column}–${tile.column + Math.min(tile.columns, 10) - 1} of ${fmt(columns)}`, 400, 97, 26, gold, true);
    path("M60 143 C60 105 388 146 400 112 C412 146 740 105 740 143", gold, 2.4);
    path("M69 157 H49 V568 H69 M731 157 H751 V568 H731", white, 3);
    c.fillStyle = "#ffda691a";
    c.fillRect(60, 165 + dy, 680, 32);
    path(`M60 ${165+dy} h680 M60 ${197+dy} h680`, gold, 1.5);
    for (let i = 0; i < Math.min(tile.rows, 12); i++) {
      for (let j = 0; j < Math.min(tile.columns, 10); j++) {
        const v = tile.values[i * tile.columns + j].value;
        label(signed(v), 95 + j * 64, 181 + i * 31, 22, ink(v), false, 60);
      }
      if (columns > tile.column + 10) label("⋯", 710, 181 + i * 31, 23);
    }
    if (rows > tile.row + 12) for (let i = 0; i < Math.min(10, tile.columns); i++) label("⋮", 95 + i * 64, 545, 22);
    label(`Rows ${tile.row}–${tile.row + Math.min(tile.rows, 12) - 1}  ·  Select a number to unfold its row`, 400, 610, 25, white, true);
  });
  const peak = Math.max(1e-30, ...row.map(cell => Number.isFinite(cell.value) ? Math.abs(cell.value) : 0));
  row.forEach((cell, i) => {
    const v = i === column ? value : cell.value;
    const f = ease(progress, i / 2400, .65 + i / 2400);
    if (!f) return;
    const gx = mix(i < 10 ? 95 + i * 64 : 710, left + (i % cols) * step, f);
    const gy = mix(181 + dy, top + Math.floor(i / cols) * step, f) - 85 * Math.sin(f * Math.PI);
    const side = mix(4, step * .84, f);
    c.globalAlpha = Math.min(1, 5 * f) * (0.18 + 0.82 * Math.min(1, Math.sqrt(Math.abs(v) / peak)));
    c.fillStyle = Number.isFinite(v) ? ink(v) : gold;
    c.fillRect(gx - side / 2, gy - side / 2, side, side);
  });
  c.globalAlpha = 1;
  layer(unfold, () => {
    label(`Row ${r}`, 400, 39, 48);
    label(`Columns ${tile.column}–${tile.column + row.length - 1}  ·  ${cols} per line`, 400, 83, 25, white, true);
    path("M91 106 H80 V569 H91 M707 106 H718 V569 H707", white, 3);
    label("− negative", 181, 611, 26, red);

    label("+ positive", 619, 611, 26, blue);
    const grad = c.createLinearGradient(255, 0, 545, 0);
    grad.addColorStop(0, red);
    grad.addColorStop(.5, "#0a0a0a");
    grad.addColorStop(1, blue);
    c.fillStyle = grad;
    c.fillRect(255, 605, 290, 10);
    c.clearRect(388, 604, 24, 12);
    label("0", 400, 611, 25);
  });
  layer(focus, () => {
    const radius = mix(90, Math.max(15, step * .62), focus);
    c.strokeStyle = gold;
    c.lineWidth = 3;
    c.beginPath();
    c.arc(colX, colY, radius, 0, 2 * Math.PI);
    c.stroke();
    if (!portrait) {
      path(`M${colX + radius} ${colY} Q770 ${colY} 830 228`, gold, 1.7, focus);
    }
  });

  if (portrait) {
    c.translate(400, 950);
    c.scale(1.2, 1.2);
    c.translate(-1020, -325);
  }
  layer(1 - unfold, () => {
    label("W", 990, 150, 112, blue, true);
    if (!portrait) path(`M920 160 Q835 135 764 ${181 + dy} l2 -20 M764 ${181+dy} l18 -8`, blue, 3);
    label(`${fmt(rows)} × ${fmt(columns)}`, 1020, 254, 44, gold, false, 450);
    label(`${fmt(rows * columns)} weights`, 1020, 316, 32, white, false, 450);
    path("M840 360 Q994 355 1200 359", white, 1.5);
    label(`${fmt(tensor.end - tensor.start)} bytes`, 1020, 420, 37, blue, false, 450);
    label(`${tensor.dtype} · ${tile.bytes} bytes per weight`, 1020, 475, 27, white, true);
    label(`Open row ${r} →`, 1020, 560, 32, gold, true);
  });
  layer(focus, () => {
    label(`W [${r}, ${col}]`, 1020, 107, 46, gold, true, 430);
    label(decimal(value), 1020, 190, 57, ink(value), false, 430);
    label(mask ? `Original ${decimal(selected.value)}` : `${tensor.dtype} · file order`, 1020, 250, 25);
    data.forEach((byte, i) => {
      const x = 1020 + (i - (data.length - 1) / 2) * 112;
      path(`M1020 276 Q${x} 285 ${x} 320 l-6 -11 M${x} 320 l6 -11`, gold, 2);
      label(byte.toString(16).padStart(2, "0").toUpperCase(), x, 360, 40, gold);
      for (let j = 0; j < 8; j++) {
        const bit = i * 8 + 7 - j;
        label(String((byte >> (7-j)) & 1), x + (j-3.5)*13, 410, 23, mask & (1 << bit) ? gold : white);
      }
    });
    label("Tap a bit to flip it", 1020, 475, 32, gold, true);
    label(mask ? "Experiment · file unchanged" : `File offset ${fmt(detail!.offset + column * tile.bytes)}`, 1020, 529, 24);
    label("Drag across the grid to compare", 1020, 602, 24, white, true);
  });
}

type Props = {
  source: string; inventory: Inventory; reader: Worker | null; selection: string;
  choose: (name: string) => void; loading: boolean; error: string;
  explore: () => void; drop: (file: File) => void;
};

export default function Playground(props: Props) {
  const matrices = props.inventory.tensors.filter(t => canReadMatrix(t) && (props.reader || demos.has(t.name)));
  const tensor = matrices.find(t => t.name === props.selection) ?? matrices[0];
  const input = useRef<HTMLInputElement>(null);
  return <main className="dark bg-background text-foreground flex h-dvh flex-col px-3 sm:px-8"
    onDragOver={e => e.preventDefault()}
    onDrop={e => { e.preventDefault(); if (e.dataTransfer.files.length === 1) props.drop(e.dataTransfer.files[0]); }}>
    <header className="flex flex-wrap items-center justify-between gap-2 py-3">
      <h1 className="max-w-60 truncate text-sm">{props.reader ? props.source : "GPT-2 · 12 sampled rows"}</h1>
      <NativeSelect aria-label="Matrix" value={tensor.name} onChange={e => props.choose(e.target.value)}>
        {matrices.map(t => <NativeSelectOption key={t.name} value={t.name}>{t.name}</NativeSelectOption>)}
      </NativeSelect>
      <div className="flex gap-2">
        <Input hidden ref={input} type="file" accept=".safetensors" onChange={e => {
          const file = e.target.files?.[0];
          if (file) props.drop(file);
          e.target.value = "";
        }} />
        <Button size="sm" variant="ghost" onClick={props.explore}>3D inspector</Button>
        <Button size="sm" variant="outline" onClick={() => input.current?.click()}>Open SafeTensors</Button>
      </div>
    </header>
    {props.loading && <p role="status">Reading checkpoint…</p>}
    {props.error && <p role="alert">{props.error}</p>}
    <Matrix key={tensor.name} tensor={tensor} reader={props.reader} header={props.inventory.headerBytes} />
  </main>;
}

function Matrix({tensor, reader, header}: {tensor: Tensor; reader: Worker | null; header: number}) {
  const [height, width] = tensor.shape;
  const limit = reader ? height : 12;
  const [r, setRow] = useState(0);
  const [col, setCol] = useState(0);
  const [open, setOpen] = useState(false);
  const [mask, setMask] = useState(0);
  const [tile, setTile] = useState<Tile>();
  const [detail, setDetail] = useState<Tile>();
  const [error, fail] = useState("");
  const stage = useRef<HTMLCanvasElement>(null);
  const page = Math.floor(r / 12) * 12;
  const start = Math.floor(col / 768) * 768;
  const ready = tile?.row === page && tile.column === start;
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
      reader.postMessage({id, name: tensor.name, row, column: start, singleRow});
    } else {
      const file = new Blob([Uint8Array.from(atob(demos.get(tensor.name)!.split(",")[1]), c => c.charCodeAt(0))]);
      const sample = {...tensor, shape: [12, width], start: 0, end: file.size};
      readTile(file, {headerBytes: 0, payloadBytes: file.size, tensors: [sample]}, tensor.name, row, start, singleRow)
        .then(result => {
          if (live) (singleRow ? setDetail : setTile)({...result, offset: result.offset + header + tensor.start});
        }).catch(e => { if (live) fail(String(e)); });
    }
    return () => { live = false; reader?.removeEventListener("message", receive); };
  }, [reader, tensor, header, page, start, width, open, targetRow, ready]);

  const progress = useRef(0);
  useEffect(() => {
    const canvas = stage.current!;
    if (!ready || (open && !expanded)) {
      canvas.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
      return;
    }
    const scene = {tensor, tile, detail: expanded ? detail : undefined, r, col, mask};
    const render = () => paint(canvas, progress.current, scene);
    const observer = new ResizeObserver(render);
    let frame = 0;
    if (expanded && progress.current === 0 && !matchMedia("(prefers-reduced-motion: reduce)").matches) {
      const begin = performance.now();
      function tick(now: number) {
        progress.current = Math.min(1, Math.max(0, (now - begin) / 550));
        render();
        if (progress.current < 1) frame = requestAnimationFrame(tick);
      }
      frame = requestAnimationFrame(tick);
    } else progress.current = expanded ? 1 : 0;
    render();
    observer.observe(canvas);
    return () => { cancelAnimationFrame(frame); observer.disconnect(); };
  }, [ready, expanded, tile, detail, open, tensor, r, col, mask]);

  function pick(row: number, column: number, expand = open) {
    setRow(Math.max(0, Math.min(limit - 1, row)));
    setCol(Math.max(0, Math.min(width - 1, column)));
    setOpen(expand);
    setMask(0);
  }
  function pointer(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!ready) return;
    const {x,y,scale,portrait} = layout(e.currentTarget);
    const a = (e.nativeEvent.offsetX - x) / scale;
    const b = (e.nativeEvent.offsetY - y) / scale;
    const u = portrait ? (a - 400) / 1.2 + 1020 : a;
    const v = portrait ? (b - 950) / 1.2 + 325 : b;
    const down = e.type === "pointerdown";
    if (!open) {
      const i = Math.round((b - 181) / 31), j = Math.round((a - 95) / 64);
      if (i >= 0 && i < Math.min(tile.rows,12) && j >= 0 && j < Math.min(tile.columns,10)) {
        pick(page+i, start+j, down);
      } else if (down && Math.abs(u-1020)<140 && Math.abs(v-560)<30) pick(r,col,true);
    } else if (expanded) {
      const {left,top,step,cols} = grid(detail.columns);
      const i = Math.round((b-top)/step), j = Math.round((a-left)/step);
      if (i >= 0 && j >= 0 && j < cols && i*cols+j < detail.columns && (down || e.buttons)) {
        pick(r,start+i*cols+j);
      } else if (down && Math.abs(v-410)<23) {
        const byte = Math.floor((u-1020)/112 + tile.bytes/2);
        const bit = Math.round((1020 + (byte-(tile.bytes-1)/2)*112 - u)/13 + 3.5);
        if (byte >= 0 && byte < tile.bytes && bit >= 0 && bit < 8) setMask(m => m ^ (1 << (byte*8+bit)));
      }
    }
  }
  return <>
    {error && <p role="alert">{error}</p>}
    <canvas className="min-h-0 flex-1 w-full touch-none cursor-crosshair" ref={stage} tabIndex={0}
      aria-label={`Row ${r} column ${col}. Arrow keys navigate, Enter opens row, Escape returns to matrix.`}
      onPointerDown={pointer} onPointerMove={pointer} onKeyDown={e => {
        if (e.key === "Escape") pick(r,start,false);
        else if (e.key === "Enter") pick(r,col,true);
        else if (e.key === "ArrowLeft") pick(r,col-1,true);
        else if (e.key === "ArrowRight") pick(r,col+1,true);
        else if (e.key === "ArrowUp") pick(r-1,col);
        else if (e.key === "ArrowDown") pick(r+1,col);
        else return;
        e.preventDefault();
      }} />
    <footer className="flex flex-wrap items-center justify-center gap-2 py-3 text-sm">
      <Button size="sm" variant="secondary" onClick={() => pick(r,open ? start : col,!open)}>{open ? "Back to matrix" : "Open row"}</Button>
      <label className="flex items-center gap-2">Row
        <Input className="w-24" type="number" min={0} max={limit-1} value={r} onChange={e => pick(Math.trunc(+e.target.value),col)} />
      </label>
      <label className="flex items-center gap-2">Column
        <Input className="w-24" type="number" min={0} max={width-1} value={col} onChange={e => pick(r,Math.trunc(+e.target.value),true)} />
      </label>
      {expanded && <>
        <Button size="sm" variant="outline" onClick={() => setMask(m => m ^ (1 << (detail.bytes*8-1)))}>Flip sign</Button>
        <Button size="sm" variant="ghost" disabled={!mask} onClick={() => setMask(0)}>Restore</Button>
      </>}
    </footer>
  </>;
}
