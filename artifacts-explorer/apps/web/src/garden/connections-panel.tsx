import { useMemo, useState } from "react";
import { Badge } from "@workspace/ui/components/badge";
import { SearchIcon } from "@workspace/ui/components/icons";
import { Input } from "@workspace/ui/components/input";
import { Spinner } from "@workspace/ui/components/spinner";
import { cn } from "@workspace/ui/lib/utils";
import type { IndexNode } from "../../shared/garden/memory";
import { formatDate, shortHash, useGardenQuery, type IndexResponse, type SearchResponse, type Workspace } from "./garden-data";
import { Section } from "./memory-views";

const WIDTH = 760;
const HEIGHT = 520;

interface Placed extends IndexNode {
  x: number;
  y: number;
}

/** Places folders on a ring and each folder's files on a smaller ring around it. Deterministic, no physics. */
function layout(nodes: IndexNode[]): { placed: Placed[]; folders: Array<{ name: string; x: number; y: number }> } {
  const byFolder = new Map<string, IndexNode[]>();
  for (const node of nodes) byFolder.set(node.folder, [...(byFolder.get(node.folder) ?? []), node]);
  const names = [...byFolder.keys()].sort();
  const placed: Placed[] = [];
  const folders: Array<{ name: string; x: number; y: number }> = [];
  names.forEach((name, folderIndex) => {
    const angle = (folderIndex / names.length) * Math.PI * 2 - Math.PI / 2;
    const cx = WIDTH / 2 + Math.cos(angle) * (WIDTH / 2 - 130);
    const cy = HEIGHT / 2 + Math.sin(angle) * (HEIGHT / 2 - 95);
    folders.push({ name, x: cx, y: cy });
    const members = byFolder.get(name)!.sort((a, b) => a.path.localeCompare(b.path));
    const radius = Math.min(80, 14 + members.length * 4);
    members.forEach((node, index) => {
      const a = (index / members.length) * Math.PI * 2;
      placed.push({ ...node, x: members.length === 1 ? cx : cx + Math.cos(a) * radius, y: members.length === 1 ? cy : cy + Math.sin(a) * radius });
    });
  });
  return { placed, folders };
}

/**
 * Search and connections: the Worker indexes paths (listFilePaths), links and
 * keywords after every write. The graph draws Markdown links between memory
 * documents; clicking a node opens the file in the Kumo block.
 */
export function ConnectionsPanel({ workspace, onOpenFile }: { workspace: Workspace; onOpenFile: (path: string) => void }) {
  const base = `/api/garden/repos/${workspace.namespace}/${workspace.repo}`;
  const index = useGardenQuery<IndexResponse>(`${base}/index`);
  const [query, setQuery] = useState("");
  const [hovered, setHovered] = useState<string | null>(null);
  const trimmed = query.trim();
  const search = useGardenQuery<SearchResponse>(trimmed.length >= 2 ? `${base}/search?q=${encodeURIComponent(trimmed)}` : null);
  const hits = trimmed.length >= 2 ? (search.data?.hits ?? []) : [];
  const hitPaths = new Set(hits.map((hit) => hit.node.path));

  const graph = useMemo(() => {
    if (!index.data) return null;
    // Session logs are many and link outward; keep them out of the picture unless they link to something.
    const nodes = index.data.index.nodes.filter((node) => node.folder !== "sessions" || index.data!.index.edges.some((edge) => edge.from === node.path));
    const { placed, folders } = layout(nodes);
    const byPath = new Map(placed.map((node) => [node.path, node]));
    const edges = index.data.index.edges.filter((edge) => byPath.has(edge.from) && byPath.has(edge.to));
    return { placed, folders, byPath, edges };
  }, [index.data]);

  const focus = hovered ?? null;
  const neighbours = new Set(graph?.edges.filter((edge) => edge.from === focus || edge.to === focus).flatMap((edge) => [edge.from, edge.to]) ?? []);

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_18rem]">
      <Section
        title="Connections"
        description={
          index.data
            ? `${index.data.index.nodes.length} documents and ${index.data.index.edges.length} links, indexed at ${shortHash(index.data.head)} on ${formatDate(index.data.builtAt)}. Click a document to open it.`
            : "Building the index…"
        }
      >
        {!graph ? (
          <Spinner />
        ) : (
          <div className="overflow-x-auto rounded-lg bg-background">
            <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} className="h-auto w-full min-w-[36rem]" role="img" aria-label="Memory connections graph" data-graph-nodes={graph.placed.length}>
              {graph.folders.map((folder) => (
                <text key={folder.name} x={folder.x} y={folder.y - 92 < 12 ? folder.y + 104 : folder.y - 92} textAnchor="middle" className="fill-muted-foreground font-mono text-[11px]">
                  {folder.name}/
                </text>
              ))}
              {graph.edges.map((edge) => {
                const from = graph.byPath.get(edge.from)!;
                const to = graph.byPath.get(edge.to)!;
                const active = focus !== null && (edge.from === focus || edge.to === focus);
                return (
                  <line
                    key={`${edge.from}->${edge.to}`}
                    x1={from.x}
                    y1={from.y}
                    x2={to.x}
                    y2={to.y}
                    className={cn("stroke-border", active && "stroke-foreground")}
                    strokeWidth={active ? 1.5 : 1}
                  />
                );
              })}
              {graph.placed.map((node) => {
                const hit = hitPaths.has(node.path);
                const dimmed = (focus !== null && node.path !== focus && !neighbours.has(node.path)) || (hitPaths.size > 0 && !hit);
                return (
                  <g
                    key={node.path}
                    role="button"
                    tabIndex={0}
                    aria-label={`Open ${node.path}`}
                    data-node={node.path}
                    className={cn("cursor-pointer outline-none", dimmed && "opacity-30")}
                    onClick={() => onOpenFile(node.path)}
                    onKeyDown={(event) => (event.key === "Enter" || event.key === " ") && onOpenFile(node.path)}
                    onMouseEnter={() => setHovered(node.path)}
                    onMouseLeave={() => setHovered(null)}
                    onFocus={() => setHovered(node.path)}
                    onBlur={() => setHovered(null)}
                  >
                    <circle cx={node.x} cy={node.y} r={hit ? 8 : 6} className={cn(hit ? "fill-primary" : "fill-muted-foreground", "stroke-background")} strokeWidth={2} />
                    <title>{`${node.path}\n${node.summary}`}</title>
                  </g>
                );
              })}
              {focus && graph.byPath.get(focus) && (
                <text x={graph.byPath.get(focus)!.x} y={graph.byPath.get(focus)!.y + 20} textAnchor="middle" className="pointer-events-none fill-foreground text-[11px]">
                  {graph.byPath.get(focus)!.title}
                </text>
              )}
            </svg>
          </div>
        )}
      </Section>

      <Section title="Search" description="Matches paths, titles and keywords from the index.">
        <div className="relative">
          <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input aria-label="Search memory" placeholder="payments, pnpm, timezone…" className="pl-8" value={query} onChange={(event) => setQuery(event.target.value)} />
        </div>
        {search.loading && <Spinner />}
        {trimmed.length >= 2 && !search.loading && hits.length === 0 && <p className="text-xs text-muted-foreground">No matches.</p>}
        <ul className="flex flex-col gap-1.5" aria-label="Search results">
          {hits.slice(0, 12).map((hit) => (
            <li key={hit.node.path}>
              <button
                type="button"
                data-hit={hit.node.path}
                onClick={() => onOpenFile(hit.node.path)}
                onMouseEnter={() => setHovered(hit.node.path)}
                onMouseLeave={() => setHovered(null)}
                className="w-full cursor-pointer rounded-lg bg-background px-3 py-2 text-left text-xs hover:bg-muted"
              >
                <span className="block font-medium text-title">{hit.node.title}</span>
                <span className="block font-mono text-muted-foreground">{hit.node.path}</span>
                <span className="mt-1 flex flex-wrap gap-1">
                  {hit.matched.map((term) => (
                    <Badge key={term} variant="secondary">
                      {term}
                    </Badge>
                  ))}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
