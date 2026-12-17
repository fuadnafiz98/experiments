import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty";
import { clearRequests, useRequestLog, type LoggedRequest } from "../lib/request-log";

function statusVariant(status: number | null) {
  if (status === null || status >= 400) return "destructive" as const;
  return "secondary" as const;
}

/** Every request the repository browser makes, newest first. */
export function RequestLogPanel() {
  const entries = useRequestLog();
  return (
    <div className="flex min-h-0 flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-muted-foreground">
          {entries.length === 0 ? "Nothing yet." : `${entries.length} requests. Git objects come from the client cache after the first read.`}
        </p>
        <Button size="xs" variant="ghost" onClick={clearRequests} disabled={entries.length === 0}>
          Clear
        </Button>
      </div>
      {entries.length === 0 ? (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>No requests yet</EmptyTitle>
            <EmptyDescription>Open a file, switch branches or view history to see each SDK call.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <ol className="flex flex-col divide-y divide-border">
          {entries.map((entry) => (
            <RequestRow key={entry.id} entry={entry} />
          ))}
        </ol>
      )}
    </div>
  );
}

function RequestRow({ entry }: { entry: LoggedRequest }) {
  return (
    <li className="flex flex-col gap-0.5 py-2">
      <div className="flex items-center gap-2">
        <Badge variant={statusVariant(entry.status)} className="tabular-nums">
          {entry.status ?? "failed"}
        </Badge>
        <span className="font-mono text-xs">{entry.method}</span>
        <span className="ml-auto text-xs text-muted-foreground tabular-nums">{Math.round(entry.durationMs)} ms</span>
      </div>
      <code className="text-xs break-all text-muted-foreground">{entry.path}</code>
      {entry.message && <span className="text-xs text-destructive">{entry.message}</span>}
      <span className="text-xs text-muted-foreground">{entry.source}</span>
    </li>
  );
}
