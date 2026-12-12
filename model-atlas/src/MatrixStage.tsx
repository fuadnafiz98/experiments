import { useEffect, useId, useMemo, useState, type CSSProperties } from "react";
import { Button } from "@workspace/ui/components/button";
import { Input } from "@workspace/ui/components/input";
import type { Inventory, Tensor } from "./safetensors.ts";
import { canReadMatrix, tileSize, type Tile } from "./weights.ts";

const number = new Intl.NumberFormat("en");
const showValue = (value: number) => Object.is(value, -0) ? "−0" : String(value);

export function MatrixStage({ reader, source, inventory, selected, selectTensor }: {
  reader: Worker;
  source: string;
  inventory: Inventory;
  selected?: Tensor;
  selectTensor: (name: string) => void;
}) {
  const footprint = useMemo(() => inventory.tensors
    .filter(tensor => tensor.end > tensor.start)
    .sort((a, b) => (b.end - b.start) - (a.end - a.start))
    .slice(0, 6)
    .sort((a, b) => a.start - b.start), [inventory]);
  const [open, setOpen] = useState(false);
  return <section aria-label="Checkpoint visualization" className="atlas-workspace rounded-xl bg-panel p-4 sm:p-7"
    onKeyDown={event => {
      if (event.key === "Escape") setOpen(false);
    }}>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <p className="break-all font-mono text-xs text-muted-foreground">{source}</p>
        <h2 className="text-2xl tracking-tight text-title">{open ? "Tensor values" : "Checkpoint in storage order"}</h2>
      </div>
      {selected && <Button variant={open ? "outline" : "default"} aria-expanded={open}
        disabled={!open && !canReadMatrix(selected)} onClick={() => setOpen(!open)}>
        {open ? "Return to storage" : "Open matrix"}
      </Button>}
    </div>

    <div className="atlas-viewport">
      <div className="atlas-assembly" data-open={open} aria-hidden={open} inert={open}>
        {footprint.map(tensor => <Button variant={tensor === selected ? "default" : "secondary"}
          className="atlas-plane h-auto justify-between gap-1 overflow-hidden rounded-sm text-left font-mono"
          key={tensor.name} aria-pressed={tensor === selected} onClick={() => selectTensor(tensor.name)}
          style={{ "--extent": Math.sqrt((tensor.end - tensor.start) / inventory.payloadBytes) } as CSSProperties}>
          <span className="min-w-0 truncate">{tensor.name}</span>
          <span className="shrink-0">{number.format(tensor.end - tensor.start)} B</span>
        </Button>)}
        {!footprint.length && <p className="text-muted-foreground">No nonempty tensor ranges.</p>}
      </div>
      <div className="atlas-matrix" data-open={open} aria-hidden={!open} inert={!open}>
        {open && selected && (canReadMatrix(selected) ?
          <Matrix key={selected.name} reader={reader} tensor={selected} /> :
          <p className="text-muted-foreground">Exact values require a nonempty two-dimensional F32, F16 or BF16 tensor.</p>)}
      </div>
    </div>
    {selected && <p className="break-all font-mono text-sm text-title">{selected.name} · {number.format(selected.end - selected.start)} B
      <span className="block text-xs text-muted-foreground">Payload [{number.format(selected.start)}, {number.format(selected.end)})</span>
    </p>}
    <div className="relative my-2 h-4 rounded-sm bg-chip" aria-hidden="true">
      {footprint.map(tensor => <div key={tensor.name} className={`absolute inset-y-0 border-r border-panel ${tensor === selected ? "bg-foreground" : "bg-muted-foreground"}`}
        style={{ left: `${tensor.start / inventory.payloadBytes * 100}%`, width: `${(tensor.end - tensor.start) / inventory.payloadBytes * 100}%` }} />)}
    </div>
    <div className="flex justify-between font-mono text-xs text-muted-foreground">
      <span>0 B</span><span>{number.format(inventory.payloadBytes)} B</span>
    </div>
    {inventory.tensors.length > footprint.length && <p className="mt-2 text-xs text-muted-foreground">The assembly shows up to six large ranges. The inventory includes every tensor.</p>}
  </section>;
}

function Matrix({ reader, tensor }: { reader: Worker; tensor: Tensor }) {
  const [row, setRow] = useState("0");
  const [column, setColumn] = useState("0");
  const currentRow = row === "" ? NaN : Number(row);
  const currentColumn = column === "" ? NaN : Number(column);
  const firstRow = Math.floor(currentRow / tileSize) * tileSize;
  const firstColumn = Math.floor(currentColumn / tileSize) * tileSize;
  const valid = Number.isSafeInteger(currentRow) && Number.isSafeInteger(currentColumn)
    && currentRow >= 0 && currentRow < tensor.shape[0] && currentColumn >= 0 && currentColumn < tensor.shape[1];
  const baseId = useId();
  const requestId = `${baseId}:${firstRow}:${firstColumn}`;
  const [result, setResult] = useState<{ id: string; tile?: Tile; error?: string }>();
  useEffect(() => {
    if (!valid) return;
    const receive = (event: MessageEvent<{ id: string; tile?: Tile; error?: string }>) => {
      if (event.data.id === requestId) setResult(event.data);
    };
    const fail = () => setResult({ id: requestId, error: "The background reader stopped." });
    reader.addEventListener("message", receive);
    reader.addEventListener("error", fail);
    reader.postMessage({ id: requestId, name: tensor.name, row: firstRow, column: firstColumn });
    return () => {
      reader.removeEventListener("message", receive);
      reader.removeEventListener("error", fail);
    };
  }, [reader, tensor.name, firstRow, firstColumn, requestId, valid]);

  const tile = valid && result?.id === requestId ? result.tile : undefined;
  const rowIndex = currentRow - firstRow;
  const columnIndex = currentColumn - firstColumn;
  const cell = tile?.values[rowIndex * tile.columns + columnIndex];
  const address = tile && tile.offset + rowIndex * tile.stride + columnIndex * tile.bytes;
  const max = tile ? Math.max(...tile.values.map(({ value }) => Number.isFinite(value) ? Math.abs(value) : 0)) : 0;

  return <div className="grid min-w-0 items-center gap-4 sm:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
    <div className="min-w-0">
      {tile && <div className="atlas-cells grid mx-auto"
        style={{ gridTemplateColumns: `repeat(${tile.columns}, minmax(0,1fr))`, width: `min(100%, ${tile.columns / tile.rows * 19}rem)` }}>
        {tile.values.map(({ value }, i) => {
          const y = tile.row + Math.floor(i / tile.columns);
          const x = tile.column + i % tile.columns;
          const magnitude = Number.isFinite(value) && max > 0 ? Math.abs(value) / max : 0;
          const active = y === currentRow && x === currentColumn;
          return <Button key={i} size="icon-xs" variant="ghost" tabIndex={active ? 0 : -1}
            aria-label={`Row ${y}, column ${x}`} aria-pressed={active}
            className="atlas-cell aspect-square size-full min-w-0 rounded-none p-0"
            data-sign={Number.isFinite(value) ? (value >= 0 ? "positive" : "negative") : "nonfinite"}
            style={{ "--magnitude": magnitude } as CSSProperties}
            onClick={() => { setRow(String(y)); setColumn(String(x)); }} />;
        })}
      </div>}
      {tile && <p className="mt-2 text-center font-mono text-xs text-muted-foreground">Rows {tile.row}–{tile.row + tile.rows - 1} · columns {tile.column}–{tile.column + tile.columns - 1}</p>}
    </div>
    <div className="min-w-0 space-y-3">
      <p className="font-mono text-sm text-title">{tensor.shape.join(" × ")} · {tensor.dtype}</p>
      <div className="grid grid-cols-2 gap-2">
        <label className="text-sm">Row<Input type="number" min={0} max={tensor.shape[0] - 1} value={row} onChange={event => setRow(event.target.value)} /></label>
        <label className="text-sm">Column<Input type="number" min={0} max={tensor.shape[1] - 1} value={column} onChange={event => setColumn(event.target.value)} /></label>
      </div>
      <div aria-live="polite">
        {cell && tile && address !== undefined ? <>
          <p className="break-all font-mono text-xl text-title">{showValue(cell.value)}</p>
          <p className="font-mono text-xs text-muted-foreground">File [{address}, {address + tile.bytes})</p>
          <p className="font-mono text-sm">{cell.hex}</p>
        </> : <p className="text-sm text-muted-foreground">{!valid ? "Enter zero-based coordinates within the matrix." :
          result?.id === requestId && result.error ? result.error : "Reading exact values…"}</p>}
      </div>
      <p className="text-xs text-muted-foreground">Exact values · Brightness shows magnitude within this tile. Hatched cells are negative. Crosshatching marks nonfinite values.</p>
    </div>
  </div>;
}
