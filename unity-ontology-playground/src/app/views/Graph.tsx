// A domain's graph: classes, properties, relationships, pages and tables, laid out by a small
// deterministic force simulation. The design system has no graph component, so this is drawn in
// SVG with the system's tokens.
import { useMemo, useState } from "react"
import { canReadPage, canReadTable, domainTables } from "../../engine/access.ts"
import type { Page, State } from "../../engine/types.ts"
import { usePlayground } from "../context.tsx"

type Kind = "class" | "property" | "page" | "table" | "external"
interface Node {
  id: string
  label: string
  kind: Kind
  x: number
  y: number
  w: number
  h: number
  pageId?: string
  hidden?: boolean
}
interface Edge {
  from: string
  to: string
  label?: string
  kind: "relationship" | "property" | "maps" | "link" | "subclass"
}

const W = 960
const H = 620

function build(state: State, domainId: string, readable: (p: Page) => boolean, tableOk: (t: string) => boolean) {
  const nodes = new Map<string, Node>()
  const edges: Edge[] = []
  const pages = state.pages.filter((p) => p.domain === domainId && readable(p))
  const width = (label: string, kind: Kind) => Math.min(220, label.length * (kind === "table" ? 6.6 : 7.2) + 26)
  const add = (id: string, label: string, kind: Kind, pageId?: string, hidden?: boolean) => {
    if (!nodes.has(id)) nodes.set(id, { id, label, kind, x: 0, y: 0, w: width(label, kind), h: kind === "property" ? 24 : 30, pageId, hidden })
  }
  const pageNode = (id?: string) => {
    if (!id) return undefined
    const p = state.pages.find((x) => x.id === id)
    if (!p) return undefined
    if (p.domain !== domainId) add(`p:${p.id}`, `${p.title} · ${p.domain}`, "external", p.id, !readable(p))
    return `p:${p.id}`
  }
  const tableNode = (name: string) => {
    const ok = tableOk(name)
    add(`t:${name}`, ok ? name.split(".").slice(1).join(".") : "hidden table", "table", undefined, !ok)
    return `t:${name}`
  }
  for (const p of pages) {
    const kind: Kind = p.pageType === "CLASS" ? "class" : p.pageType === "PROPERTY" ? "property" : p.pageType === "DEFAULT" ? "page" : "class"
    if (p.pageType === "RELATIONSHIP") continue
    add(`p:${p.id}`, p.pageType === "PROPERTY" && p.column ? `${p.title} (${p.column})` : p.title, kind, p.id)
  }
  for (const p of pages) {
    if (p.pageType === "RELATIONSHIP") {
      const a = pageNode(p.origin)
      const b = pageNode(p.destination)
      if (a && b) edges.push({ from: a, to: b, label: `${p.title} · ${p.cardinality?.toLowerCase().replace(/_/g, " ") ?? "unspecified"}`, kind: "relationship" })
    }
    if (p.pageType === "PROPERTY") {
      const c = pageNode(p.appliesTo)
      if (c) edges.push({ from: `p:${p.id}`, to: c, kind: "property" })
    }
    if (p.pageType === "CLASS" && p.dataMapping) edges.push({ from: `p:${p.id}`, to: tableNode(p.dataMapping), kind: "maps", label: "maps to" })
    if (p.subClassOf) {
      const parent = pageNode(p.subClassOf)
      if (parent) edges.push({ from: `p:${p.id}`, to: parent, kind: "subclass", label: "subclass of" })
    }
    if (p.pageType === "DEFAULT") {
      for (const l of p.links) {
        if (l.type === "table") edges.push({ from: `p:${p.id}`, to: tableNode(l.id), kind: "link" })
        if (l.type === "page") {
          const t = pageNode(l.id)
          if (t) edges.push({ from: `p:${p.id}`, to: t, kind: "link" })
        }
      }
    }
  }
  for (const t of domainTables(domainId, state)) tableNode(t.fullName)
  return { nodes: [...nodes.values()], edges }
}

function layout(nodes: Node[], edges: Edge[]) {
  const index = new Map(nodes.map((n) => [n.id, n]))
  const hubs = nodes.filter((n) => n.kind === "class" || n.kind === "external")
  const cx = W / 2
  const cy = H / 2
  // Classes on a ring, ordered so related classes sit next to each other.
  const order: Node[] = []
  const seen = new Set<string>()
  const visit = (n: Node) => {
    if (seen.has(n.id)) return
    seen.add(n.id)
    order.push(n)
    for (const e of edges) {
      if (e.kind !== "relationship" && e.kind !== "subclass") continue
      const other = e.from === n.id ? e.to : e.to === n.id ? e.from : undefined
      const o = other ? index.get(other) : undefined
      if (o && (o.kind === "class" || o.kind === "external")) visit(o)
    }
  }
  hubs.forEach(visit)
  const rx = order.length <= 1 ? 0 : Math.min(330, 120 + order.length * 45)
  const ry = order.length <= 1 ? 0 : Math.min(200, 80 + order.length * 28)
  const angleOf = new Map<string, number>()
  order.forEach((n, i) => {
    const a = order.length === 2 ? (i === 0 ? Math.PI : 0) : (i / order.length) * Math.PI * 2 - Math.PI / 2
    angleOf.set(n.id, a)
    n.x = cx + Math.cos(a) * rx
    n.y = cy + Math.sin(a) * ry
  })
  // Each class's properties and mapped table fan outward from it.
  const placed = new Set(order.map((n) => n.id))
  for (const hub of order) {
    const sats = edges
      .filter((e) => (e.kind === "property" && e.to === hub.id) || (e.kind === "maps" && e.from === hub.id))
      .map((e) => index.get(e.kind === "property" ? e.from : e.to)!)
      .filter((n) => n && !placed.has(n.id))
    const base = order.length <= 1 ? -Math.PI / 2 : angleOf.get(hub.id)!
    const spread = order.length <= 1 ? Math.PI * 2 : Math.min(Math.PI * 1.15, Math.max(1.0, 0.6 * (sats.length - 1)))
    sats.forEach((n, i) => {
      const t = sats.length === 1 ? 0 : i / (sats.length - (order.length <= 1 ? 0 : 1)) - (order.length <= 1 ? 0 : 0.5)
      const a = base + t * spread
      const dist = 150 + (i % 2) * 46
      n.x = hub.x + Math.cos(a) * dist * 1.25
      n.y = hub.y + Math.sin(a) * dist * 1.05
      placed.add(n.id)
    })
  }
  // Pages to the left, remaining tables to the right.
  const column = (list: Node[], x: number) =>
    list.forEach((n, i) => {
      n.x = x
      n.y = cy + (i - (list.length - 1) / 2) * 52
      placed.add(n.id)
    })
  column(nodes.filter((n) => !placed.has(n.id) && n.kind !== "table"), cx - rx - 250)
  column(nodes.filter((n) => !placed.has(n.id)), cx + rx + 250)
  // Push overlapping boxes apart.
  for (let it = 0; it < 300; it++) {
    let moved = false
    for (let i = 0; i < nodes.length; i++) {
      for (let j = i + 1; j < nodes.length; j++) {
        const a = nodes[i]
        const b = nodes[j]
        const ox = (a.w + b.w) / 2 + 16 - Math.abs(b.x - a.x)
        const oy = (a.h + b.h) / 2 + 14 - Math.abs(b.y - a.y)
        if (ox <= 0 || oy <= 0) continue
        moved = true
        const hubA = a.kind === "class" || a.kind === "external" ? 0.25 : 1
        const hubB = b.kind === "class" || b.kind === "external" ? 0.25 : 1
        if (oy < ox) {
          const d = (b.y >= a.y ? 1 : -1) * (oy / 2 + 0.5)
          a.y -= d * hubA
          b.y += d * hubB
        } else {
          const d = (b.x >= a.x ? 1 : -1) * (ox / 2 + 0.5)
          a.x -= d * hubA
          b.x += d * hubB
        }
      }
    }
    if (!moved) break
  }
}

/** Where the line from a node's centre toward (x, y) leaves its box. */
function edgePoint(n: Node, x: number, y: number) {
  const dx = x - n.x
  const dy = y - n.y
  const sx = n.w / 2 / Math.max(Math.abs(dx), 0.001)
  const sy = n.h / 2 / Math.max(Math.abs(dy), 0.001)
  const s = Math.min(sx, sy, 1)
  return { x: n.x + dx * s, y: n.y + dy * s }
}

export function DomainGraph({ domainId, onSelect, selected }: { domainId: string; onSelect: (pageId: string) => void; selected?: string }) {
  const { state, persona } = usePlayground()
  const [hover, setHover] = useState<string>()
  const { nodes, edges } = useMemo(() => {
    const g = build(
      state,
      domainId,
      (p) => canReadPage(persona, p, state),
      (t) => canReadTable(persona, t, state),
    )
    layout(g.nodes, g.edges)
    return g
  }, [state, domainId, persona])
  const index = new Map(nodes.map((n) => [n.id, n]))
  const fill: Record<Kind, string> = { class: "var(--primary)", property: "var(--chip)", page: "var(--background)", table: "var(--panel)", external: "var(--background)" }
  const text: Record<Kind, string> = { class: "var(--primary-foreground)", property: "var(--foreground)", page: "var(--foreground)", table: "var(--muted-foreground)", external: "var(--muted-foreground)" }
  const focus = hover ?? (selected ? `p:${selected}` : undefined)
  const near = new Set<string>()
  if (focus) {
    near.add(focus)
    for (const e of edges) if (e.from === focus || e.to === focus) near.add(e.from).add(e.to)
  }
  if (!nodes.length) return <p className="rounded-xl bg-panel p-6 text-sm text-muted-foreground">Nothing in this domain is visible to {persona.name}.</p>
  // Fit the view to the nodes, keeping the frame's aspect ratio, so small graphs are not lost.
  const pad = 36
  let x0 = Math.min(...nodes.map((n) => n.x - n.w / 2)) - pad
  let x1 = Math.max(...nodes.map((n) => n.x + n.w / 2)) + pad
  let y0 = Math.min(...nodes.map((n) => n.y - n.h / 2)) - pad
  let y1 = Math.max(...nodes.map((n) => n.y + n.h / 2)) + pad
  const minW = W * 0.75
  if (x1 - x0 < minW) [x0, x1] = [(x0 + x1) / 2 - minW / 2, (x0 + x1) / 2 + minW / 2]
  const aspect = W / H
  if ((x1 - x0) / (y1 - y0) > aspect) {
    const h = (x1 - x0) / aspect
    ;[y0, y1] = [(y0 + y1) / 2 - h / 2, (y0 + y1) / 2 + h / 2]
  } else {
    const w = (y1 - y0) * aspect
    ;[x0, x1] = [(x0 + x1) / 2 - w / 2, (x0 + x1) / 2 + w / 2]
  }
  return (
    <div className="overflow-hidden rounded-xl bg-panel">
      <svg viewBox={`${x0} ${y0} ${x1 - x0} ${y1 - y0}`} className="block h-auto w-full" role="img" aria-label="Domain graph">
        <defs>
          <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
            <path d="M0,0 L10,5 L0,10 z" fill="var(--muted-foreground)" />
          </marker>
        </defs>
        {edges.map((e, i) => {
          const a = index.get(e.from)
          const b = index.get(e.to)
          if (!a || !b) return null
          const p1 = edgePoint(a, b.x, b.y)
          const p2 = edgePoint(b, a.x, a.y)
          const dim = focus && !(near.has(e.from) && near.has(e.to))
          return (
            <g key={i} opacity={dim ? 0.15 : 1}>
              <line
                x1={p1.x}
                y1={p1.y}
                x2={p2.x}
                y2={p2.y}
                stroke="var(--muted-foreground)"
                strokeWidth={e.kind === "relationship" ? 1.6 : 1}
                strokeDasharray={e.kind === "maps" ? "5 4" : e.kind === "link" ? "2 4" : e.kind === "subclass" ? "8 3" : undefined}
                markerEnd={e.kind === "relationship" || e.kind === "subclass" ? "url(#arrow)" : undefined}
              />
              {e.label && (e.kind === "relationship" || !focus || near.has(e.from)) && (
                <text x={(p1.x + p2.x) / 2} y={(p1.y + p2.y) / 2 - 5} textAnchor="middle" fontSize={e.kind === "relationship" ? 11.5 : 10} fill="var(--muted-foreground)" stroke="var(--panel)" strokeWidth={4} paintOrder="stroke">
                  {e.label}
                </text>
              )}
            </g>
          )
        })}
        {nodes.map((n) => {
          const dim = focus && !near.has(n.id)
          const clickable = !!n.pageId && !n.hidden
          return (
            <g
              key={n.id}
              transform={`translate(${n.x - n.w / 2}, ${n.y - n.h / 2})`}
              opacity={dim ? 0.25 : 1}
              onMouseEnter={() => setHover(n.id)}
              onMouseLeave={() => setHover(undefined)}
              onClick={() => clickable && onSelect(n.pageId!)}
              style={{ cursor: clickable ? "pointer" : "default" }}
            >
              <rect
                width={n.w}
                height={n.h}
                rx={n.kind === "property" ? n.h / 2 : 8}
                fill={fill[n.kind]}
                stroke={n.kind === "class" ? "none" : "var(--border)"}
                strokeDasharray={n.kind === "table" || n.kind === "external" ? "4 3" : undefined}
                strokeWidth={selected && n.pageId === selected ? 2.5 : 1}
              />
              <text x={n.w / 2} y={n.h / 2 + 4} textAnchor="middle" fontSize={n.kind === "table" ? 11 : 12.5} fontFamily={n.kind === "table" ? "var(--font-mono)" : undefined} fontWeight={n.kind === "class" ? 600 : 550} fill={text[n.kind]}>
                {n.label.length > 30 ? n.label.slice(0, 29) + "…" : n.label}
              </text>
            </g>
          )
        })}
      </svg>
      <div className="flex flex-wrap gap-x-5 gap-y-1 border-t border-border px-4 py-2.5 text-xs text-muted-foreground">
        <span>■ Class</span>
        <span>● Property</span>
        <span>□ Page</span>
        <span>┄ Table or a class in another domain</span>
        <span>→ Relationship, with cardinality</span>
        <span>Hover to trace, click to open</span>
      </div>
    </div>
  )
}
