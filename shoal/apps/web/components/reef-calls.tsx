import { Badge } from "@workspace/ui/components/badge";
import type { ReefCall } from "../lib/contract";
import { formatMs, formatNumber } from "./format";

const operations: Record<ReefCall["operation"], string> = { query: "Query", multi_query: "Multi-query", write: "Write", metadata: "Metadata" };

/** The requests Shoal sent to Reef for one result, with what each one cost. */
export function ReefCallList({ calls }: { calls: ReefCall[] }) {
  if (!calls.length) return <p className="text-sm text-muted-foreground">No requests were sent to Reef.</p>;
  return (
    <ol className="flex flex-col gap-3">
      {calls.map((call, index) => (
        <li key={index} className="flex min-w-0 flex-col gap-1.5 rounded-lg bg-panel p-3">
          <div className="flex min-w-0 items-center justify-between gap-2">
            <code className="min-w-0 truncate text-xs" title={call.namespace}>{call.namespace}</code>
            <Badge variant="outline">{operations[call.operation]}</Badge>
          </div>
          <p className="text-xs wrap-anywhere text-muted-foreground">{call.description}</p>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs tabular-nums">
            <Measure label="Rows" value={formatNumber(call.rows)} />
            {call.paths && <Measure label="Path" value={[...new Set(call.paths)].join(", ")} />}
            <Measure label="Client" value={formatMs(call.clientMs)} />
            <Measure label="Examined" value={call.exhaustiveSearchCount === null ? "—" : formatNumber(call.exhaustiveSearchCount)} />
            <Measure label="Server" value={formatMs(call.serverMs)} />
            {call.embeddingMs !== undefined && <Measure label="Embed" value={formatMs(call.embeddingMs)} />}
          </dl>
        </li>
      ))}
    </ol>
  );
}

function Measure({ label, value }: { label: string; value: string }) {
  return <div className="flex justify-between gap-2"><dt className="text-muted-foreground">{label}</dt><dd>{value}</dd></div>;
}
