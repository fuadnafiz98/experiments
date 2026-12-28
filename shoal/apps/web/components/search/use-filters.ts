"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useCallback, useMemo } from "react";
import type { SearchRequest, SearchScope } from "../../lib/contract";

export const scopes: { value: SearchScope; label: string }[] = [
  { value: "messages", label: "Messages" }, { value: "threads", label: "Threads" },
  { value: "memory", label: "Memory" }, { value: "documents", label: "Documents" },
];
export const modes: { value: SearchRequest["mode"]; label: string }[] = [
  { value: "hybrid", label: "Hybrid" }, { value: "text", label: "Text" }, { value: "semantic", label: "Semantic" },
];
export const sorts: { value: SearchRequest["sort"]; label: string }[] = [
  { value: "relevance", label: "Most relevant" }, { value: "recent", label: "Relevant, recent first" }, { value: "decisions", label: "Relevant, decisions first" },
  { value: "newest", label: "Newest first" }, { value: "oldest", label: "Oldest first" },
];

/** Returns the sort orders that fit a scope. Threads and documents are not decisions, so they cannot be sorted by them. */
export const sortsFor = (scope: SearchScope) => sorts.filter(({ value }) => value !== "decisions" || scope === "messages" || scope === "memory");

function oneOf<T extends string>(options: { value: T }[], value: string | null): T {
  return options.find((option) => option.value === value)?.value ?? options[0]!.value;
}

export type ListFilter = "channel" | "author" | "kind";

export interface Filters {
  query: string; scope: SearchScope; mode: SearchRequest["mode"]; sort: SearchRequest["sort"];
  channel: string[]; author: string[]; kind: string[]; from: string; to: string;
  perThread: boolean; rerank: boolean;
}

/**
 * Reads and changes the search settings in the address.
 * They live there so that a search can be shared, reloaded and stepped back through.
 */
export function useFilters() {
  const router = useRouter();
  const params = useSearchParams();
  const filters = useMemo<Filters>(() => {
    const scope = oneOf(scopes, params.get("scope"));
    return {
    query: params.get("q") ?? "",
    scope, mode: oneOf(modes, params.get("mode")), sort: oneOf(sortsFor(scope), params.get("sort")),
    channel: params.getAll("channel"), author: params.getAll("author"), kind: params.getAll("kind"),
    from: params.get("from") ?? "", to: params.get("to") ?? "",
    perThread: scope === "messages" && params.get("threads") === "1", rerank: params.get("rerank") === "1",
    };
  }, [params]);

  const update = useCallback((change: Partial<Filters>) => {
    const next = { ...filters, ...change };
    const query = new URLSearchParams();
    if (next.query) query.set("q", next.query);
    if (next.scope !== scopes[0]!.value) query.set("scope", next.scope);
    if (next.mode !== modes[0]!.value) query.set("mode", next.mode);
    if (next.sort !== sorts[0]!.value) query.set("sort", next.sort);
    for (const name of ["channel", "author", "kind"] as const) for (const value of next[name]) query.append(name, value);
    if (next.from) query.set("from", next.from);
    if (next.to) query.set("to", next.to);
    if (next.perThread) query.set("threads", "1");
    if (next.rerank) query.set("rerank", "1");
    router.replace(query.size ? `/search?${query}` : "/search", { scroll: false });
  }, [filters, router]);

  return { filters, update };
}

export const noFilters = { channel: [], author: [], kind: [], from: "", to: "" } satisfies Partial<Filters>;

export const activeFilterCount = ({ channel, author, kind, from, to }: Filters) => channel.length + author.length + kind.length + (from || to ? 1 : 0);
