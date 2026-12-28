"use client";

import { useState } from "react";
import { Button } from "@workspace/ui/components/button";
import { ItemGroup } from "@workspace/ui/components/item";
import { search } from "../../lib/api";
import type { SearchHit, SearchRequest } from "../../lib/contract";
import { formatNumber } from "../format";
import { errorText } from "../use-resource";
import { reasonsOf } from "./describe-search";
import { ResultItem } from "./result-item";

/** Shows a result with the reasons for its place and the other matches of its thread. */
export function SearchResult({ hit, request }: { hit: SearchHit; request: SearchRequest }) {
  const [explained, setExplained] = useState(false);
  const [open, setOpen] = useState(false);
  const [rest, setRest] = useState<SearchHit[]>();
  const [error, setError] = useState<string>();
  const more = hit.moreInThread ?? 0;
  const reasons = hit.why ? reasonsOf(hit.why) : [];

  async function toggleThread() {
    setOpen(!open);
    if (open || rest || !hit.threadId) return;
    setError(undefined);
    try {
      const { hits } = await search({ ...request, threadId: hit.threadId, onePerThread: false, rerank: false, facets: false, limit: 100 });
      setRest(hits.filter(({ id }) => id !== hit.id));
    } catch (reason) {
      setOpen(false);
      setError(errorText(reason));
    }
  }

  return (
    <div className="flex flex-col">
      <ResultItem hit={hit} />
      {(more > 0 || reasons.length > 0) && (
        <div className="flex flex-wrap gap-1 pb-1 pl-11 sm:pl-13">
          {more > 0 && <Button variant="ghost" size="xs" aria-expanded={open} onClick={() => void toggleThread()}>{open ? "Hide the other matches" : `${formatNumber(more)} more in this thread`}</Button>}
          {reasons.length > 0 && <Button variant="ghost" size="xs" className="text-muted-foreground" aria-expanded={explained} onClick={() => setExplained(!explained)}>Why this result</Button>}
        </div>
      )}
      {error && <p role="alert" className="pb-2 pl-13 text-xs text-destructive">The thread did not load. {error}</p>}
      {explained && <ul className="flex flex-col gap-1 pr-3 pb-2 pl-13 text-xs text-muted-foreground tabular-nums">{reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
      {open && (rest
        ? <ItemGroup className="ml-9 w-auto gap-0 border-l pl-2">{rest.map((other) => <div key={other.id} role="listitem"><ResultItem hit={other} compact /></div>)}</ItemGroup>
        : <p role="status" className="pb-2 pl-13 text-xs text-muted-foreground">Loading the thread…</p>)}
    </div>
  );
}
