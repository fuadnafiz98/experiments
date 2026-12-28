"use client";

import { useEffect, useRef } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Progress } from "@workspace/ui/components/progress";
import { getOperations } from "../../lib/api-actions";
import type { Operation } from "../../lib/contract";
import { formatBytes, formatDateTime, formatMs, formatNumber, plural } from "../format";
import { useResource } from "../use-resource";

/** Loads the index operations, and keeps loading them while one of them runs. `onFinished` runs when one of them is done. */
export function useOperations(allowed: boolean, onFinished?: () => void) {
  const { data, error, reload } = useResource(allowed ? "operations" : null, getOperations);
  const operations = data?.operations ?? [];
  const running = operations.some(({ state }) => state === "running");
  const before = useRef(false);
  useEffect(() => {
    if (before.current && !running) onFinished?.();
    before.current = running;
  }, [running, onFinished]);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(reload, 700);
    return () => clearInterval(timer);
  }, [running, reload]);
  return { operations, error, reload, running };
}

const states: Record<Operation["state"], { label: string; className: string }> = {
  running: { label: "Running", className: "bg-warning-muted text-warning" }, done: { label: "Done", className: "bg-success-muted text-success" },
  failed: { label: "Failed", className: "bg-destructive/10 text-destructive" }, interrupted: { label: "Interrupted", className: "" },
};

export function OperationList({ operations }: { operations: Operation[] }) {
  if (!operations.length) return null;
  return (
    <ul className="flex flex-col divide-y">
      {operations.map((operation) => (
        <li key={operation.id} className="flex flex-col gap-1.5 py-2 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant="secondary" className={states[operation.state].className}>{states[operation.state].label}</Badge>
            <span>{operation.label}</span>
            <span className="ml-auto text-xs text-muted-foreground tabular-nums">{formatDateTime(new Date(operation.startedMs).toISOString())}{operation.finishedMs !== null && `, took ${formatMs(operation.finishedMs - operation.startedMs)}`}</span>
          </div>
          {operation.state === "running" && (
            <>
              <Progress value={operation.total ? operation.done / operation.total * 100 : null} aria-label={operation.label} />
              <p className="text-xs text-muted-foreground tabular-nums">{operation.stage}{operation.total > 0 && ` (${formatNumber(operation.done)} of ${formatNumber(operation.total)})`}</p>
            </>
          )}
          {operation.error && <p className="text-xs text-destructive">{operation.error}</p>}
          {operation.state === "interrupted" && <p className="text-xs text-muted-foreground">The app was stopped meanwhile. {operation.kind === "rebuild" ? "Start it again and it continues." : "Start it again."}</p>}
          {operation.result && <p className="text-xs text-muted-foreground wrap-anywhere">{describe(operation)}</p>}
        </li>
      ))}
    </ul>
  );
}

function describe({ kind, result }: Operation): string {
  const values = result as Record<string, number> & { recall?: Record<string, number | null>; milliseconds?: Record<string, number>; name?: string };
  if (kind === "rebuild") return `${formatNumber(values.rows!)} rows in ${values.namespaces} namespaces, ${formatNumber(values.vectorsKept!)} kept their vectors, ${formatNumber(values.removed!)} outdated rows removed.`;
  if (kind === "recall") return `${Object.entries(values.recall!).map(([name, recall]) => `${name}: ${recall === null ? "no rows" : `${(recall * 100).toFixed(1)} %`}`).join(", ")}. Of the ${values.depth} nearest rows of ${values.samples} samples each.`;
  if (kind === "incremental") return `${values.name}, ${formatBytes(values.newBytes!)} new of ${formatBytes(values.bytes!)}`;
  if (kind === "export") return `${values.name}, ${plural(values.namespaces!, "namespace")}, ${formatBytes(values.bytes!)}.${values.leftOut ? ` ${plural(values.leftOut, "encrypted namespace")} left out.` : ""}`;
  if (values.accepted) return `Reef loads ${plural(values.accepted, "namespace")} in the background.`;
  if (kind === "backup") return `${values.name}, ${formatBytes(values.bytes!)}`;
  return Object.entries(values.milliseconds ?? {}).map(([name, time]) => `${name}: ${formatMs(time)}`).join(", ");
}
