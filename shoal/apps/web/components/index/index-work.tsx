"use client";

import { useState } from "react";
import { Alert, AlertDescription, AlertTitle } from "@workspace/ui/components/alert";
import { Button } from "@workspace/ui/components/button";
import { BoltIcon, DownloadIcon, InfoIcon, LayersIcon, RefreshIcon, SearchIcon } from "@workspace/ui/components/icons";
import { startOperation } from "../../lib/api-actions";
import type { IndexStatus } from "../../lib/contract";
import { formatDateTime, plural } from "../format";
import { errorText } from "../use-resource";
import { OperationList, useOperations } from "./operation-list";

const at = (ms: number | null) => ms === null ? "Never" : formatDateTime(new Date(ms).toISOString());

/** Shows the work on the whole index and what is waiting for Reef. */
export function IndexWork({ status, onChanged }: { status: IndexStatus; onChanged: () => void }) {
  const { operations, reload, running } = useOperations(true, onChanged);
  const [problem, setProblem] = useState<string>();
  const { queue } = status;

  function start(kind: Parameters<typeof startOperation>[0]) {
    setProblem(undefined);
    startOperation(kind).then(() => { reload(); onChanged(); }, (reason: unknown) => setProblem(errorText(reason)));
  }
  const jobs = [
    { kind: "warm", icon: BoltIcon, label: "Load into memory", detail: `So that the first search is fast. Last: ${at(status.warmedMs)}`, disabled: false },
    { kind: "recall", icon: SearchIcon, label: "Measure recall", detail: "How many of the nearest rows a vector search finds", disabled: false },
    { kind: "backup", icon: DownloadIcon, label: "Back up", detail: status.canBackUp ? `App database and index. Last: ${at(status.lastBackupMs)}` : "Only where Reef runs from a file on this machine", disabled: !status.canBackUp },
    ...(status.canAddBackups ? [{ kind: "incremental", icon: DownloadIcon, label: "Back up what is new", detail: "Adds the pieces that no earlier backup has, and keeps 48 backups", disabled: false } as const] : []),
    ...(status.canExport ? [{ kind: "export", icon: LayersIcon, label: "Export", detail: "A file for each namespace, with the texts in clear. Encrypted ones are left out", disabled: false } as const] : []),
    { kind: "rebuild", icon: RefreshIcon, label: "Rebuild", detail: "Beside the present index, which people use until it is done", disabled: false },
  ] as const;

  return (
    <section aria-labelledby="work" className="flex flex-col gap-3">
      <h2 id="work" className="text-sm">Maintenance</h2>
      {(queue.waiting > 0 || queue.failed > 0) && (
        <Alert variant={queue.failed ? "destructive" : "default"} className="shrink-0">
          <InfoIcon />
          <AlertTitle>{queue.failed ? `Reef refused ${plural(queue.failed, "write")}` : `${plural(queue.waiting, "write")} waiting for Reef`}</AlertTitle>
          <AlertDescription className="flex flex-col items-start gap-2">
            <span>{queue.problem} {queue.oldestMs !== null && `The oldest is from ${at(queue.oldestMs)}.`} The messages are saved and readable in their channels. Search does not find them yet.</span>
            <Button size="xs" variant="outline" className="text-foreground" onClick={() => start("retry")}>Send now</Button>
          </AlertDescription>
        </Alert>
      )}
      <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {jobs.map(({ kind, icon: Icon, label, detail, disabled }) => (
          <li key={kind} className="flex flex-col items-start gap-2 rounded-xl bg-panel p-3">
            <Button size="sm" variant="outline" disabled={disabled || running} onClick={() => start(kind)}><Icon />{label}</Button>
            <span className="text-xs text-muted-foreground">{detail}</span>
          </li>
        ))}
      </ul>
      {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
      <OperationList operations={operations.slice(0, 6)} />
    </section>
  );
}
