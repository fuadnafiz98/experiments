import { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "@workspace/ui/components/button";
import type { Inventory, Tensor } from "./safetensors.ts";
import sample from "./gpt2-row-sample.json";

type Group = { name: string; tensors: Tensor[]; bytes: number };
const size = (tensor: Tensor) => tensor.end - tensor.start;
const number = new Intl.NumberFormat("en");
function human(bytes: number) {
  for (const [unit, scale] of [["GB", 1e9], ["MB", 1e6], ["KB", 1e3]] as const) {
    if (bytes >= scale) return `${number.format(Math.round(bytes / scale * 100) / 100)} ${unit}`;
  }
  return `${number.format(bytes)} B`;
}

function section(name: string, example: boolean) {
  if (example && /^(wte|wpe)\./.test(name)) return "Embeddings";
  if (example && name.startsWith("ln_f.")) return "Final normalization";
  const block = /(?:^|\.)(h|layers|blocks?|layer)\.(\d+)(?:\.|$)/.exec(name);
  if (block) {
    const prefix = name.slice(0, block.index);
    return prefix ? `${prefix} · Block ${Number(block[2])}` : `Block ${Number(block[2])}`;
  }
  return example ? "Other tensors" : name.includes(".") ? name.split(".")[0] : "Other tensors";
}

type Point = [number, number];
function Assembly({ groups, active, onSelect }: {
  groups: Group[]; active?: Group; onSelect: (group: Group) => void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const hits = useRef<Array<{ path: Path2D; group: Group }>>([]);
  const [hover, setHover] = useState<Group>();
  const layout = useMemo(() => groups.slice(0, 24), [groups]);
  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    function draw() {
      const { width, height } = canvas.getBoundingClientRect();
      if (!width || !height) return;
      const scale = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
      ctx!.scale(scale, scale);
      hits.current = [];
      const unit = Math.min((width - 34) / 35, (height - 20) / 21);
      const x0 = width / 2 - 9 * unit;
      const y0 = height / 2 + 5.2 * unit;
      const project = (x: number, y: number, z: number): Point =>
        [x0 + (x + .63 * z) * unit, y0 + (.24 * z - .29 * x - y) * unit];
      function line(points: Point[], stroke: string) {
        ctx!.beginPath();
        points.forEach(([x, y], i) => i ? ctx!.lineTo(x, y) : ctx!.moveTo(x, y));
        ctx!.strokeStyle = stroke;
        ctx!.stroke();
      }
      function face(points: Point[], fill: string, stroke: string, group: Group) {
        const path = new Path2D();
        points.forEach(([x, y], i) => i ? path.lineTo(x, y) : path.moveTo(x, y));
        path.closePath();
        ctx!.fillStyle = fill;
        ctx!.strokeStyle = stroke;
        ctx!.fill(path);
        ctx!.stroke(path);
        hits.current.push({ path, group });
      }
      ctx!.lineWidth = .7;
      for (let x = -6; x <= 29; x += 2) line([project(x, -.35, -7), project(x, -.35, 10)], "#e8e9eb");
      for (let z = -7; z <= 10; z += 2) line([project(-6, -.35, z), project(29, -.35, z)], "#e8e9eb");

      const step = 21 / Math.max(1, layout.length);
      layout.forEach((group, i) => {
        const activeGroup = group === active;
        const x = i * step;
        const x2 = x + step * .83;
        const h = 6.5;
        const z = activeGroup ? 2.7 : 0;
        const z2 = z + 6.5;
        const edge = activeGroup ? "#c86b48" : group === hover ? "#526d7d" : "#89959f";
        ctx!.lineWidth = activeGroup ? 1.2 : .7;
        face([project(x,h,z),project(x2,h,z),project(x2,h,z2),project(x,h,z2)], activeGroup ? "#f8d8c6" : "#e4e9ed", edge, group);
        face([project(x,h,z2),project(x2,h,z2),project(x2,0,z2),project(x,0,z2)], activeGroup ? "#edac8e" : "#bcc8d0", edge, group);
        face([project(x2,h,z),project(x2,h,z2),project(x2,0,z2),project(x2,0,z)], activeGroup ? "#df936f" : "#a8b7c1", edge, group);
        const division = h / Math.min(12, group.tensors.length);
        for (let y = division; y < h - .001; y += division) {
          line([project(x,y,z2),project(x2,y,z2)], activeGroup ? "#d48665" : "#a5b4be");
          line([project(x2,y,z2),project(x2,y,z)], activeGroup ? "#cc7856" : "#879ca8");
        }
        for (let depth = z + 1; depth < z2; depth += 1.05) {
          line([project(x,h,depth),project(x2,h,depth)], activeGroup ? "#e4a98b" : "#b7c3ca");
        }
      });
      if (active && layout.includes(active)) {
        const index = layout.indexOf(active);
        const [ax, ay] = project(index * step + step * .4, 6.5, 5);
        const left = Math.max(8, Math.min(width - 133, ax - 62));
        const top = Math.max(5, ay - 59);
        line([[ax, ay], [ax, top + 31], [left + 62, top + 31]], "#b85a39");
        ctx!.fillStyle = "#29343a";
        ctx!.beginPath();
        ctx!.roundRect(left, top, 125, 31, 5);
        ctx!.fill();
        ctx!.fillStyle = "#fff";
        ctx!.font = "11px monospace";
        ctx!.fillText(active.name.length > 18 ? active.name.slice(0, 16) + "…" : active.name, left + 9, top + 19);
      }
    }
    const resize = new ResizeObserver(draw);
    resize.observe(canvas);
    draw();
    return () => resize.disconnect();
  }, [layout, active, hover]);
  function at(event: React.MouseEvent<HTMLCanvasElement>) {
    const canvas = event.currentTarget;
    const rect = canvas.getBoundingClientRect();
    const ctx = canvas.getContext("2d");
    // Hit regions use CSS coordinates, so clear the DPR transform for picking.
    if (!ctx || !rect.width) return;
    ctx.save();
    ctx.resetTransform();
    const hit = hits.current.findLast(({ path }) => ctx.isPointInPath(path, event.clientX - rect.left, event.clientY - rect.top));
    ctx.restore();
    return hit?.group;
  }
  return <canvas aria-hidden="true" ref={ref} className="block h-[17rem] w-full sm:h-[24rem]"
    style={{ cursor: hover ? "pointer" : "default" }} onMouseMove={event => setHover(at(event))}
    onMouseLeave={() => setHover(undefined)} onClick={event => { const hit = at(event); if (hit) onSelect(hit); }} />;
}

export default function ModelInternals({ inventory, source, example, selected, select, onValues }: {
  inventory: Inventory;
  source: string;
  example: boolean;
  selected?: Tensor;
  select: (name: string) => void;
  onValues?: () => void;
}) {
  const groups = useMemo(() => {
    const map = new Map<string, Group>();
    for (const tensor of inventory.tensors) {
      const name = section(tensor.name, example);
      const group = map.get(name) ?? { name, tensors: [], bytes: 0 };
      group.tensors.push(tensor);
      group.bytes += size(tensor);
      map.set(name, group);
    }
    return [...map.values()].sort((a, b) => {
      const order = (group: Group) => group.name === "Embeddings" ? -1
        : group.name.startsWith("Block ") ? Number(group.name.slice(6)) : Infinity;
      return order(a) === order(b) ? a.name.localeCompare(b.name) : order(a) - order(b);
    }).map(group => ({ ...group, tensors: group.tensors.sort((a, b) => size(b) - size(a)) }));
  }, [inventory, example]);
  const active = selected ? groups.find(group => group.name === section(selected.name, example)) : groups[0];
  const [cell, setCell] = useState(0);
  const peak = Math.max(...sample.values.map(Math.abs));
  const chooseGroup = (group: Group) => select(group.tensors[0].name);

  return <section aria-label="Model internals" className="internals rounded-xl">
    <div className="internals-body">
      <div className="min-w-0">
        <header className="internals-header">
          <div className="min-w-0">
            <p className="truncate font-mono text-xs text-muted-foreground" title={source}>{source}</p>
            <h2 className="mt-1 text-2xl tracking-tight text-title">Model internals</h2>
          </div>
          <div className="text-right font-mono">
            <p className="text-xl text-title">{human(inventory.payloadBytes)}</p>
            <p className="text-xs text-muted-foreground">{number.format(inventory.tensors.length)} tensors</p>
          </div>
        </header>
        <div className="internals-viewport">
          <Assembly groups={groups} active={active} onSelect={chooseGroup} />
        </div>
        <div className="internals-ruler" aria-label="Payload by group">
          {groups.filter(group => group.bytes > 0).slice(0, 99).map(group => <button key={group.name}
            aria-label={`${group.name}, ${human(group.bytes)}`} aria-pressed={group === active}
            title={`${group.name} · ${human(group.bytes)}`} onClick={() => chooseGroup(group)}
            style={{ flexGrow: group.bytes }} />)}
          {groups.filter(group => group.bytes > 0).length > 99 && <span style={{
            flexGrow: groups.filter(group => group.bytes > 0).slice(99).reduce((sum, group) => sum + group.bytes, 0)
          }} title="Remaining groups" />}
        </div>
        <p className="internals-caption">{example ? "GPT-2 module groups" : "Groups inferred from tensor names"} · Strip widths show byte share{groups.length > 24 ? " · First 24 groups shown above" : ""}</p>
        <div className="internals-groups" aria-label="Tensor groups">
          {groups.map(group => <Button key={group.name} variant="ghost" size="sm"
            aria-pressed={group === active} onClick={() => chooseGroup(group)}>
            <span className="min-w-0 truncate">{group.name}</span>
            <span className="shrink-0 font-mono text-xs text-muted-foreground">{human(group.bytes)}</span>
          </Button>)}
        </div>
      </div>
      <aside className="internals-inspector" aria-label="Selected tensor group">
        <div>
          <h3 className="text-lg text-title">{active?.name ?? "No tensor groups"}</h3>
          {active && <p className="mt-1 text-xs text-muted-foreground">{active.tensors.length} tensors · {human(active.bytes)}</p>}
        </div>
        {selected && <div className="internals-selection">
          <p className="break-all font-mono text-xs text-title">{selected.name}</p>
          <p className="mt-2 font-mono text-xs text-muted-foreground">
            {selected.shape.length ? selected.shape.map(n => number.format(n)).join(" × ") : "Scalar"} · {selected.dtype}
          </p>
          <p className="mt-1 text-xs text-muted-foreground">{human(size(selected))} · {inventory.payloadBytes
            ? `${(size(selected) / inventory.payloadBytes * 100).toFixed(2)}% of payload` : "Empty payload"}</p>
        </div>}
        {example && selected?.name === "wte.weight" && <div className="internals-sample">
          <p className="text-xs text-title">Stored weights · row 0, columns 0–31</p>
          <div className="internals-values">
            {sample.values.map((value, i) => <button key={i} aria-label={`Column ${i}: ${value}`}
              aria-pressed={i === cell} title={`Column ${i} · ${value}`} onClick={() => setCell(i)}
              style={{ backgroundColor: `color-mix(in srgb, ${value < 0 ? "#c7663f" : "#506d80"} ${18 + 82 * Math.abs(value) / peak}%, #f5f5f5)` }} />)}
          </div>
          <p className="font-mono text-xs text-muted-foreground">[0, {cell}] = {sample.values[cell].toPrecision(8)}</p>
          <p className="font-mono text-xs text-muted-foreground">File [{sample.fileOffset + cell * 4}, {sample.fileOffset + (cell + 1) * 4})</p>
        </div>}
        {!!active && <div className="internals-tensors">
          {active.tensors.map(tensor => <Button size="sm" variant="ghost" key={tensor.name}
            aria-pressed={tensor === selected} onClick={() => select(tensor.name)}>
            <span className="min-w-0 truncate font-mono text-xs" title={tensor.name}>{tensor.name}</span>
            <span className="shrink-0 font-mono text-xs text-muted-foreground">{human(size(tensor))}</span>
          </Button>)}
        </div>}
        {onValues && <Button variant="outline" size="sm" onClick={onValues}>Show local tensor viewer</Button>}
      </aside>
    </div>
  </section>;
}
