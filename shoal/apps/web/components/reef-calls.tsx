import { Badge } from "@workspace/ui/components/badge";
import type { ReefCall } from "../lib/contract";
import { formatMs, formatNumber } from "./format";

const operations: Record<ReefCall["operation"], string> = { query: "Query", multi_query: "Multi-query", write: "Write", metadata: "Metadata" };

/** Shows the requests that Shoal sent to Reef for one result, with the cost of each. */
export function ReefCallList({ calls }: { calls: ReefCall[] }) {
  if (!calls.length) return <p className="text-sm text-muted-foreground">No requests were sent to Reef.</p>;
  return (
    <ol className="flex flex-col gap-3">
      {calls.map((call, index) => (
        <li key={index} className="flex min-w-0 flex-col gap-1.5 rounded-lg bg-panel p-3">
          <div className="flex min-w-0 items-start justify-between gap-2">
            <code className="min-w-0 text-xs wrap-anywhere">{call.namespace}</code>
            <Badge variant="outline">{operations[call.operation]}</Badge>
          </div>
          <p className="text-xs wrap-anywhere text-muted-foreground">{call.description}</p>
          <dl className="grid grid-cols-2 gap-x-3 gap-y-0.5 text-xs tabular-nums">
            <Measure label="Rows" value={formatNumber(call.rows)} />
            {call.exhaustiveSearchCount !== null && <Measure label="Examined" value={formatNumber(call.exhaustiveSearchCount)} />}
            <Measure label="Client" value={formatMs(call.clientMs)} />
            <Measure label="Server" value={formatMs(call.serverMs)} />
            {call.embeddingMs !== undefined && <Measure label="Embed" value={formatMs(call.embeddingMs)} />}
            {call.paths && <Measure label="Path" value={[...new Set(call.paths)].join(", ")} className="col-span-2" />}
          </dl>
        </li>
      ))}
    </ol>
  );
}

function Measure({ label, value, className = "" }: { label: string; value: string; className?: string }) {
  return <div className={`flex justify-between gap-2 ${className}`}><dt className="text-muted-foreground">{label}</dt><dd className="text-right">{value}</dd></div>;
}
