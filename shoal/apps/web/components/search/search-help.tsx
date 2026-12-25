"use client";

import { Button } from "@workspace/ui/components/button";
import { ItemGroup } from "@workspace/ui/components/item";
import { Skeleton } from "@workspace/ui/components/skeleton";
import { Spinner } from "@workspace/ui/components/spinner";
import { searchHelp } from "../../lib/api";
import type { Id, SearchHelp as Help, SearchRequest } from "../../lib/contract";
import { useDebounced, useResource } from "../use-resource";
import { ResultItem } from "./result-item";

/** Models answer slowly and their requests are limited, so they get a text only when nobody has typed for this long. */
const restMs = 900;

export interface SearchHelpState { help: Help | undefined; loading: boolean }

/** Help comes in two steps: what vectors find at once, then what the searches of a chat model add. Pass null for no help. */
export function useSearchHelp(request: SearchRequest | null, viewerId: Id | undefined): SearchHelpState {
  const key = request && viewerId ? JSON.stringify({ viewerId, ...request }) : null;
  const first = useResource(key, (signal) => searchHelp(request!, signal), viewerId);
  const rested = useDebounced(key, restMs);
  const rewrites = first.data?.modelAvailable === true;
  const second = useResource(rewrites && rested === key ? key : null, (signal) => searchHelp({ ...request!, rewrite: true }, signal), viewerId);
  if (!key) return { help: undefined, loading: false };
  // Help for the text before this one is not kept on screen: "Maybe you mean" would then point at something else.
  return { help: second.data ?? first.data, loading: first.loading || (rewrites && !second.data && !second.error) };
}

/** What may be meant when the words match nothing well. */
export function SearchHelp({ help, loading, onSearch }: SearchHelpState & { onSearch: (query: string) => void }) {
  if (!loading && !help?.hits.length && !help?.searches.length) return null;
  const corrected = help?.searches.find(({ by }) => by === "spelling");
  const written = help?.searches.filter(({ by }) => by === "model") ?? [];
  return (
    <section aria-label="Search help" aria-busy={loading} className="flex flex-col gap-2 border-b px-2 py-3">
      <div className="flex min-h-5 items-center gap-2 px-2 sm:px-3">
        <h2 className="text-sm">{!help || help.hits.length ? "Maybe you mean" : "Nothing close to this was decided or written down"}</h2>
        {help && loading && <span role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground"><Spinner className="size-3" />Trying other words…</span>}
      </div>
      {help?.withoutFilters && help.hits.length > 0 && <p className="px-2 text-xs text-muted-foreground sm:px-3">Found without your filters, in every channel you can read.</p>}
      {corrected && <Searches label="Did you mean" queries={[corrected.query]} onSearch={onSearch} />}
      {written.length > 0 && <Searches label="Also searched for" queries={written.map(({ query }) => query)} onSearch={onSearch} />}
      {help ? <ItemGroup className="gap-0">{help.hits.map((hit) => <div key={`${hit.scope}-${hit.id}`} role="listitem"><ResultItem hit={hit} compact /></div>)}</ItemGroup>
        : <div role="status" aria-label="Looking for what you may mean" className="flex flex-col gap-3 px-2 py-1 sm:px-3">{[0, 1, 2].map((row) => <Skeleton key={row} className="h-9 w-full" />)}</div>}
    </section>
  );
}

function Searches({ label, queries, onSearch }: { label: string; queries: string[]; onSearch: (query: string) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 px-2 text-xs text-muted-foreground sm:px-3">
      <span>{label}</span>
      {queries.map((query) => <Button key={query} variant="outline" size="xs" className="max-w-full text-foreground" onClick={() => onSearch(query)}><span className="truncate">{query}</span></Button>)}
    </div>
  );
}
