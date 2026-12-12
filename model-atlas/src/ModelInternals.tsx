import { useMemo, useState } from "react";
import { Button } from "@workspace/ui/components/button";
import type { Inventory, Tensor } from "./safetensors.ts";
import sample from "./gpt2-row-sample.json";

export type Group = { name: string; tensors: Tensor[]; bytes: number };
const size = (tensor: Tensor) => tensor.end - tensor.start;
const number = new Intl.NumberFormat("en");
export function human(bytes: number) {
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

import { Assembly } from "./Assembly.tsx";

export function groupTensors(inventory: Inventory, example: boolean) {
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
}

export default function ModelInternals({ inventory, source, example, selected, select, onValues }: {
  inventory: Inventory;
  source: string;
  example: boolean;
  selected?: Tensor;
  select: (name: string) => void;
  onValues?: () => void;
}) {
  const groups = useMemo(() => groupTensors(inventory, example), [inventory, example]);
  const active = selected ? groups.find(group => group.name === section(selected.name, example)) : groups[0];
  const [cell, setCell] = useState(0);
  const peak = Math.max(...sample.values.map(Math.abs));
  const chooseGroup = (group: Group) => select(group.tensors[0].name);

  return <section aria-label="Model internals" className="internals">
    <div className="internals-body">
      <div className="min-w-0">
        <header className="internals-header">
          <div className="min-w-0">
            <p className="truncate text-sm text-muted-foreground" title={source}>{example ? "GPT-2  /  12 blocks" : source}</p>
            <h2 className="mt-1 text-3xl tracking-tight text-title">Model internals</h2>
          </div>
          <div className="text-right font-mono">
            <p className="text-xl text-title">{human(inventory.payloadBytes)}</p>
            <p className="text-xs text-muted-foreground">{number.format(inventory.tensors.length)} tensors</p>
          </div>
        </header>
        <div className="internals-viewport">
          <Assembly groups={groups} selected={selected} select={select} />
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
        <p className="internals-caption">{example ? "GPT-2 module groups" : "Groups inferred from tensor names"} · Drag to rotate · Strip widths show byte share{groups.length > 16 ? " · 16 groups in view" : ""}</p>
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
          <p className="text-xs text-title">Embedding row 0 · 768 weights</p>
          <div className="internals-values">
            {sample.values.map((value, i) => <button key={i} aria-label={`Column ${i}: ${value}`}
              aria-pressed={i === cell} title={`Column ${i} · ${value}`} onMouseEnter={() => setCell(i)} onClick={() => setCell(i)}
              style={{ backgroundColor: `color-mix(in srgb, ${value < 0 ? "#c7663f" : "#506d80"} ${12 + 88 * Math.sqrt(Math.abs(value) / peak)}%, #f5f5f5)` }} />)}
          </div>
          <p className="flex justify-between text-xs text-muted-foreground"><span>− Orange</span><span>+ Blue</span></p>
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
