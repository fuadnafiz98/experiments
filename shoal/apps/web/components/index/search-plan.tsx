"use client";

import { useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { Button } from "@workspace/ui/components/button";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@workspace/ui/components/input-group";
import { SearchIcon } from "@workspace/ui/components/icons";
import { NativeSelect, NativeSelectOption } from "@workspace/ui/components/native-select";
import { Spinner } from "@workspace/ui/components/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import { explainQuery } from "../../lib/api-actions";
import type { QueryExplanation, ReefCall, SearchScope } from "../../lib/contract";
import { formatMs, formatNumber } from "../format";
import { errorText } from "../use-resource";

/** The plan of a request, and why Reef read every row if it did. */
export function Work({ call: { paths, plans } }: { call: ReefCall }) {
  if (!paths) return <span className="text-muted-foreground">Not said by this version of Reef</span>;
  const reads = [...new Set(plans?.flatMap((plan) => plan.match(/reads every one: ([^)]+)/)?.[1] ?? []))];
  // Reef gives one line for each query of a request, and the queries of a search by words and spelling often share a plan.
  const counts = new Map<string, number>();
  for (const line of plans?.flatMap((plan) => plan.split("\n")) ?? []) if (line.trim()) counts.set(line, (counts.get(line) ?? 0) + 1);
  return (
    <span className="flex flex-col items-start gap-1">
      <Badge variant="secondary" className={paths.includes("scan") ? "bg-warning-muted text-warning" : ""}>{[...new Set(paths)].join(", ")}</Badge>
      {reads.map((reason) => <span key={reason} className="text-xs text-warning">Read every row: {reason}</span>)}
      {[...counts].map(([plan, count]) => <span key={plan} className="text-xs text-muted-foreground"><code>{plan}</code>{count > 1 && ` ${count} times`}</span>)}
    </span>
  );
}

/** For a search that somebody calls slow: what Reef plans to do, and what it did when the search ran again. */
export function SearchPlan() {
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState<SearchScope>("messages");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<QueryExplanation>();
  const [problem, setProblem] = useState<string>();

  async function explain() {
    setBusy(true);
    setProblem(undefined);
    try {
      setAnswer(await explainQuery({ query, scope }));
    } catch (reason) {
      setAnswer(undefined);
      setProblem(errorText(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Explain a search" className="flex flex-col gap-4">
      <p className="text-sm text-muted-foreground">Paste a search that was slow or found the wrong things. It runs with the channels that you can read.</p>
      <form className="flex flex-wrap gap-2" onSubmit={(event) => { event.preventDefault(); void explain(); }}>
        <InputGroup className="w-full sm:w-96"><InputGroupAddon><SearchIcon /></InputGroupAddon><InputGroupInput aria-label="Search to explain" placeholder="Search to explain" value={query} onChange={(event) => setQuery(event.target.value)} /></InputGroup>
        <NativeSelect aria-label="Search in" value={scope} onChange={(event) => setScope(event.target.value as SearchScope)}>
          <NativeSelectOption value="messages">Messages</NativeSelectOption><NativeSelectOption value="threads">Threads</NativeSelectOption><NativeSelectOption value="memory">Memory</NativeSelectOption><NativeSelectOption value="documents">Documents</NativeSelectOption>
        </NativeSelect>
        <Button type="submit" disabled={busy || !query.trim()}>{busy && <Spinner />}Explain</Button>
      </form>
      {problem && <p role="alert" className="text-sm text-destructive">{problem}</p>}
      {answer && (
        <>
          <div className="flex flex-col gap-2">
            <h2 className="text-sm">What happened, in {formatMs(answer.tookMs)}</h2>
            <Table>
              <TableHeader><TableRow><TableHead>Namespace</TableHead><TableHead>Request</TableHead><TableHead>How Reef found it</TableHead><TableHead className="text-right whitespace-normal">Rows found</TableHead><TableHead className="text-right whitespace-normal">Rows compared one by one</TableHead><TableHead className="text-right">Reef</TableHead></TableRow></TableHeader>
              <TableBody>{answer.reef.map((call, index) => (
                <TableRow key={index}><TableCell><code>{call.namespace}</code></TableCell><TableCell className="min-w-48 whitespace-normal">{call.description}</TableCell><TableCell className="min-w-lg whitespace-pre-wrap"><Work call={call} /></TableCell><TableCell className="text-right">{formatNumber(call.rows)}</TableCell><TableCell className="text-right">{call.exhaustiveSearchCount === null ? "" : formatNumber(call.exhaustiveSearchCount)}</TableCell><TableCell className="text-right">{formatMs(call.serverMs)}</TableCell></TableRow>
              ))}</TableBody>
            </Table>
          </div>
          {answer.plans.length > 0 && <div className="flex flex-col gap-2">
            <h2 className="text-sm">What Reef plans</h2>
            <Table>
              <TableHeader><TableRow><TableHead>Namespace</TableHead><TableHead>By</TableHead><TableHead>Plan</TableHead></TableRow></TableHeader>
              <TableBody>{answer.plans.map((plan, index) => <TableRow key={index}><TableCell><code>{plan.namespace}</code></TableCell><TableCell>{plan.request}</TableCell><TableCell className="whitespace-pre-wrap"><code>{plan.plan}</code></TableCell></TableRow>)}</TableBody>
            </Table>
          </div>}
        </>
      )}
    </section>
  );
}
