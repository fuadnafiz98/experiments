"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowRightIcon } from "@workspace/ui/components/icons";
import { Command, CommandDialog, CommandGroup, CommandInput, CommandItem, CommandList } from "@workspace/ui/components/command";
import { search, warmSearch } from "../../lib/api";
import { ChannelMark, channelLabel } from "../channel-name";
import { channelHref, formatDate, formatMs, sourceHref } from "../format";
import { PersonAvatar } from "../person-avatar";
import { Highlighted } from "../rich-text";
import { useAskAgent } from "./ask-agent";
import { degradedText } from "./degraded-notice";
import { useDebounced, useResource } from "../use-resource";
import { useWorkspace } from "../workspace-provider";

export function SearchPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <CommandDialog open={open} onOpenChange={onOpenChange} title="Quick search" description="Search messages or go to a channel" className="sm:max-w-xl">
      <Palette close={() => onOpenChange(false)} />
    </CommandDialog>
  );
}

function Palette({ close }: { close: () => void }) {
  const router = useRouter();
  const { session, person, channel } = useWorkspace();
  const ask = useAskAgent();
  const [text, setText] = useState("");
  useEffect(warmSearch, []);
  const query = useDebounced(text.trim(), 150);
  const viewerId = session?.viewer.id;
  const { data, previous, error, loading } = useResource(viewerId && query ? `${viewerId}:${query}` : null,
    (signal) => search({ query, scope: "messages", mode: "hybrid", sort: "relevance", limit: 6, quick: true }, signal), viewerId);
  const results = data ?? (loading ? previous : undefined);
  const typed = text.trim();
  const channels = (session?.channels ?? []).filter((item) => item.name.toLowerCase().includes(typed.replace(/^#/, "").toLowerCase())).slice(0, 5);

  function open(href: string) {
    close();
    router.push(href);
  }

  return (
    <Command shouldFilter={false} label="Quick search">
      <CommandInput value={text} onValueChange={setText} placeholder="Search messages and channels" />
      <CommandList className="max-h-96">
        {typed && (
          <CommandGroup>
            <CommandItem value="all" onSelect={() => open(`/search?q=${encodeURIComponent(typed)}`)}>
              <ArrowRightIcon /><span className="min-w-0 truncate">See all results for “{typed}”</span>
            </CommandItem>
            <CommandItem value="ask" onSelect={() => { close(); ask(typed); }}>
              <ArrowRightIcon /><span className="min-w-0 truncate">Ask the agent “{typed}”</span>
            </CommandItem>
          </CommandGroup>
        )}
        {query && results && results.hits.length > 0 && (
          <CommandGroup heading={`Messages${results.correctedQuery ? ` for “${results.correctedQuery}”` : ""}, found in ${formatMs(results.tookMs)}`}>
            {results.hits.map((hit) => (
              <CommandItem key={hit.id} value={`hit-${hit.id}`} onSelect={() => open(sourceHref(hit))}>
                <PersonAvatar person={person(hit.authorId)} size="sm" />
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate"><Highlighted snippet={hit.snippet} /></span>
                  <span className="truncate text-xs text-muted-foreground">
                    {person(hit.authorId)?.name ?? hit.title} in {channelLabel(channel(hit.channelId))}, {formatDate(hit.ts)}
                  </span>
                </span>
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {channels.length > 0 && (
          <CommandGroup heading="Go to">
            {channels.map((item) => (
              <CommandItem key={item.id} value={`channel-${item.id}`} onSelect={() => open(channelHref(item.id))}>
                <ChannelMark kind={item.kind} /><span className="min-w-0 truncate">{item.name}</span>
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {query && results?.degraded && <p className="px-3 py-2 text-xs text-muted-foreground">These results match your words only. {degradedText(results.degraded)}</p>}
        <p role="status" className="px-3 py-2 text-xs text-muted-foreground empty:hidden">
          {error ? `Search failed. ${error}` : query && loading ? "Searching…" : query && data && !data.hits.length ? "No messages match." : query && data?.fit === "weak" ? "Nothing close found. These messages are only the nearest." : null}
        </p>
      </CommandList>
    </Command>
  );
}
