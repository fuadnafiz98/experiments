import * as React from "react"

import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Field, FieldLabel } from "@workspace/ui/components/field"
import { MinusIcon, PlusIcon, RefreshIcon, SearchIcon } from "@workspace/ui/components/icons"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@workspace/ui/components/input-group"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { Spinner } from "@workspace/ui/components/spinner"
import { Switch } from "@workspace/ui/components/switch"

import { DeptDot, NeedsSetup, useReady } from "@/components/brain-ui"
import { Page } from "@/components/site-header"
import { count, datasetTitle, useApi, type GraphData, type GraphEdge, type GraphNode } from "@/lib/api"
import { useBrain } from "@/lib/brain"
import { pressable } from "@/lib/motion"
import { deptColor } from "@/lib/colors"

type Point = { x: number; y: number; vx: number; vy: number }

/*
  The design system has no graph view, so this is a small force layout drawn as SVG.
  Repulsion between all nodes, springs along edges, a pull to the centre; it runs once per data set.
*/
function layout(nodes: GraphNode[], edges: GraphEdge[], width: number, height: number) {
  const pos = new Map<string, Point>()
  nodes.forEach((n, i) => {
    const a = (i / nodes.length) * Math.PI * 2 * 7.3
    const r = 40 + (i / nodes.length) * Math.min(width, height) * 0.45
    pos.set(n.id, { x: width / 2 + Math.cos(a) * r, y: height / 2 + Math.sin(a) * r, vx: 0, vy: 0 })
  })
  const list = nodes.map((n) => pos.get(n.id)!)
  const links = edges.map((e) => [pos.get(e.source)!, pos.get(e.target)!] as const).filter(([a, b]) => a && b)
  const iterations = 260
  for (let it = 0; it < iterations; it++) {
    const cool = 1 - it / iterations
    for (let i = 0; i < list.length; i++) {
      const a = list[i]
      for (let j = i + 1; j < list.length; j++) {
        const b = list[j]
        let dx = a.x - b.x
        let dy = a.y - b.y
        let d2 = dx * dx + dy * dy
        if (d2 < 0.01) {
          dx = Math.random() - 0.5
          dy = Math.random() - 0.5
          d2 = 0.25
        }
        if (d2 > 90000) continue
        const f = 900 / d2
        a.vx += dx * f
        a.vy += dy * f
        b.vx -= dx * f
        b.vy -= dy * f
      }
    }
    for (const [a, b] of links) {
      const dx = b.x - a.x
      const dy = b.y - a.y
      const d = Math.sqrt(dx * dx + dy * dy) || 1
      const f = (d - 60) * 0.02
      a.vx += (dx / d) * f
      a.vy += (dy / d) * f
      b.vx -= (dx / d) * f
      b.vy -= (dy / d) * f
    }
    for (const p of list) {
      p.vx += (width / 2 - p.x) * 0.004
      p.vy += (height / 2 - p.y) * 0.004
      const speed = Math.sqrt(p.vx * p.vx + p.vy * p.vy)
      const max = 12 * cool + 0.5
      if (speed > max) {
        p.vx = (p.vx / speed) * max
        p.vy = (p.vy / speed) * max
      }
      p.x += p.vx
      p.y += p.vy
      p.vx *= 0.6
      p.vy *= 0.6
    }
  }
  // Fit the result into the view with a margin for labels.
  if (list.length) {
    const xs = list.map((p) => p.x)
    const ys = list.map((p) => p.y)
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
    const margin = 60
    const k = Math.min((width - margin * 2) / (x1 - x0 || 1), (height - margin * 2) / (y1 - y0 || 1), 2.5)
    const ox = (width - (x1 - x0) * k) / 2
    const oy = (height - (y1 - y0) * k) / 2
    for (const p of list) {
      p.x = ox + (p.x - x0) * k
      p.y = oy + (p.y - y0) * k
    }
  }
  return pos
}

const W = 1200
const H = 800

/* Entity names are stored as ids ("tarn_alloys"); show them as words. */
function nodeLabel(label: string) {
  return label.replace(/_/g, " ")
}

export function GraphPage() {
  const ready = useReady()
  const { me, datasets } = useBrain()
  const readable = (me?.readable ?? []).filter((d) => !datasets.find((x) => x.name === d)?.memory_of)
  const [chosen, setChosen] = React.useState<string[] | null>(null)
  const [types, setTypes] = React.useState(false)
  const [filter, setFilter] = React.useState("")
  const [selected, setSelected] = React.useState<string | null>(null)
  const [zoom, setZoom] = React.useState(1)
  const [pan, setPan] = React.useState({ x: 0, y: 0 })
  const drag = React.useRef<{ x: number; y: number; px: number; py: number } | null>(null)

  React.useEffect(() => {
    setChosen(null)
    setSelected(null)
  }, [me?.id])

  const active = chosen ?? readable
  const query = ready && active.length ? `/api/graph?datasets=${active.join(",")}&kinds=${types ? "Entity,EntityType" : "Entity"}&limit=350` : null
  const { data, loading, reload } = useApi<GraphData>(query)

  const pos = React.useMemo(() => (data ? layout(data.nodes, data.edges, W, H) : new Map<string, Point>()), [data])
  const byId = React.useMemo(() => new Map((data?.nodes ?? []).map((n) => [n.id, n])), [data])
  const neighbours = React.useMemo(() => {
    const out = new Map<string, Set<string>>()
    for (const e of data?.edges ?? []) {
      if (!out.has(e.source)) out.set(e.source, new Set())
      if (!out.has(e.target)) out.set(e.target, new Set())
      out.get(e.source)!.add(e.target)
      out.get(e.target)!.add(e.source)
    }
    return out
  }, [data])

  const match = filter.trim().toLowerCase()
  const focus = selected ? new Set([selected, ...(neighbours.get(selected) ?? [])]) : null
  const highlighted = (id: string) => (focus ? focus.has(id) : match ? nodeLabel(byId.get(id)?.label ?? "").toLowerCase().includes(match.replace(/_/g, " ")) : true)

  /*
    Which labels to draw. Candidates go in order of importance (the selected entity, then the most
    connected) and a label is skipped when its box would cover one already placed, so names never
    print over each other. Sizes are in graph units, so the check follows the zoom.
  */
  const labelled = React.useMemo(() => {
    type Box = { x1: number; y1: number; x2: number; y2: number }
    const hit = (a: Box, b: Box) => a.x1 < b.x2 && a.x2 > b.x1 && a.y1 < b.y2 && a.y2 > b.y1
    const radius = (degree: number) => (5 + Math.min(10, Math.sqrt(degree) * 2)) / Math.sqrt(zoom)
    const all = data?.nodes ?? []
    // Every drawn dot is an obstacle too, so a name never runs through another entity.
    const dots = all
      .filter((n) => pos.has(n.id))
      .map((n) => {
        const p = pos.get(n.id)!
        const r = radius(n.degree)
        return { id: n.id, box: { x1: p.x - r, y1: p.y - r, x2: p.x + r, y2: p.y + r } }
      })
    const placed: Box[] = []
    const out = new Map<string, "right" | "left">()
    const nodes = all
      .filter((n) => {
        if (!pos.has(n.id) || !highlighted(n.id)) return false
        return n.id === selected || (focus && focus.has(n.id)) || (!focus && (n.degree >= 6 || !!match))
      })
      .sort((a, b) => (a.id === selected ? -1 : b.id === selected ? 1 : b.degree - a.degree))
    const font = 17 / zoom
    for (const n of nodes) {
      const p = pos.get(n.id)!
      const r = radius(n.degree)
      const width = nodeLabel(n.label).length * font * 0.56
      const gap = r + 3 / zoom
      const sides = {
        right: { x1: p.x + gap, y1: p.y - font * 0.75, x2: p.x + gap + width, y2: p.y + font * 0.4 },
        left: { x1: p.x - gap - width, y1: p.y - font * 0.75, x2: p.x - gap, y2: p.y + font * 0.4 },
      }
      const clashes = (box: Box) =>
        placed.filter((b) => hit(box, b)).length * 10 + dots.filter((d) => d.id !== n.id && hit(box, d.box)).length
      const right = clashes(sides.right)
      const left = clashes(sides.left)
      // The selected entity is always named, on its clearer side; others only where there is room.
      const side = right === 0 ? "right" : left === 0 ? "left" : n.id === selected ? (left < right ? "left" : "right") : null
      if (!side) continue
      placed.push(sides[side])
      out.set(n.id, side)
    }
    return out
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, pos, selected, match, zoom, neighbours])
  const node = selected ? byId.get(selected) : undefined
  const nodeEdges = (data?.edges ?? []).filter((e) => e.source === selected || e.target === selected)
  const topShared = (data?.nodes ?? []).filter((n) => n.datasets.length > 1).sort((a, b) => b.datasets.length - a.datasets.length || b.degree - a.degree).slice(0, 14)

  if (!ready) {
    return (
      <Page title="Knowledge graph">
        <NeedsSetup />
      </Page>
    )
  }

  return (
    <Page
      wide
      title="Knowledge graph"
      description="Entities and relations cognee extracted with the local model, read from each department's own Ladybug graph store. Entities found in more than one department are filled; they are where the documents connect."
      actions={
        <Button variant="outline" onClick={reload}>
          <RefreshIcon data-icon="inline-start" />
          Reload
        </Button>
      }
    >
      <div className="grid items-start gap-4 lg:grid-cols-[1fr_320px]">
        <Card className="overflow-hidden py-0">
          <div className="relative">
            {loading && !data ? (
              <div className="relative">
                <Skeleton className="aspect-[3/2] w-full rounded-none" />
                <p className="absolute inset-0 flex items-center justify-center gap-2 text-sm text-muted-foreground">
                  <Spinner /> Reading each department's graph
                </p>
              </div>
            ) : (
              <svg
                viewBox={`0 0 ${W} ${H}`}
                className="aspect-[3/2] w-full cursor-grab touch-none bg-panel select-none active:cursor-grabbing"
                role="img"
                aria-label="Knowledge graph"
                onPointerDown={(e) => {
                  drag.current = { x: e.clientX, y: e.clientY, px: pan.x, py: pan.y }
                  ;(e.target as Element).setPointerCapture?.(e.pointerId)
                }}
                onPointerMove={(e) => {
                  if (!drag.current) return
                  const scale = W / (e.currentTarget.clientWidth || W) / zoom
                  setPan({ x: drag.current.px + (e.clientX - drag.current.x) * scale, y: drag.current.py + (e.clientY - drag.current.y) * scale })
                }}
                onPointerUp={() => (drag.current = null)}
              >
                <g transform={`translate(${W / 2} ${H / 2}) scale(${zoom}) translate(${-W / 2 + pan.x} ${-H / 2 + pan.y})`}>
                  {data?.edges.map((e, i) => {
                    const a = pos.get(e.source)
                    const b = pos.get(e.target)
                    if (!a || !b) return null
                    const on = focus ? focus.has(e.source) && focus.has(e.target) && (e.source === selected || e.target === selected) : !match
                    return (
                      <line
                        key={i}
                        x1={a.x}
                        y1={a.y}
                        x2={b.x}
                        y2={b.y}
                        className={on && focus ? "stroke-info/70" : on ? "stroke-muted-foreground/50" : "stroke-border/60"}
                        strokeWidth={on && focus ? 1.5 / zoom : 0.8 / zoom}
                      />
                    )
                  })}
                  {data?.nodes.map((n) => {
                    const p = pos.get(n.id)
                    if (!p) return null
                    const r = 5 + Math.min(10, Math.sqrt(n.degree) * 2)
                    const on = highlighted(n.id)
                    const shared = n.datasets.length > 1
                    return (
                      <g
                        key={n.id}
                        className="cursor-pointer"
                        opacity={on ? 1 : 0.18}
                        onPointerDown={(e) => e.stopPropagation()}
                        onClick={() => setSelected(n.id === selected ? null : n.id)}
                      >
                        {n.id === selected && (
                          <circle cx={p.x} cy={p.y} r={(r + 5) / Math.sqrt(zoom)} className="fill-info/15 stroke-info" strokeWidth={1.5 / zoom} />
                        )}
                        <circle
                          cx={p.x}
                          cy={p.y}
                          r={r / Math.sqrt(zoom)}
                          className={
                            n.type === "EntityType"
                              ? "fill-background stroke-chart-3"
                              : shared
                                ? "fill-foreground stroke-background"
                                : "stroke-background"
                          }
                          // Entities in one department take that department's colour; shared ones stay black, as the connectors.
                          style={n.type !== "EntityType" && !shared ? { fill: deptColor(datasets, n.datasets[0]) } : undefined}
                          strokeWidth={1.5 / zoom}
                        />
                      </g>
                    )
                  })}
                  {/* Labels last, so no node is drawn over a name. */}
                  {data?.nodes.map((n) => {
                    const p = pos.get(n.id)
                    const side = labelled.get(n.id)
                    if (!p || !side) return null
                    const r = 5 + Math.min(10, Math.sqrt(n.degree) * 2)
                    const gap = r / Math.sqrt(zoom) + 3 / zoom
                    return (
                      <text
                        key={n.id}
                        x={side === "right" ? p.x + gap : p.x - gap}
                        textAnchor={side === "right" ? "start" : "end"}
                        y={p.y + 4 / zoom}
                        fontSize={17 / zoom}
                        className="pointer-events-none fill-foreground font-sans"
                        paintOrder="stroke"
                        stroke="var(--color-panel)"
                        strokeWidth={4 / zoom}
                      >
                        {nodeLabel(n.label)}
                      </text>
                    )
                  })}
                </g>
              </svg>
            )}
            <div className="absolute top-3 right-3 flex gap-1">
              <Button variant="outline" size="icon-sm" aria-label="Zoom in" onClick={() => setZoom((z) => Math.min(6, z * 1.4))}>
                <PlusIcon />
              </Button>
              <Button variant="outline" size="icon-sm" aria-label="Zoom out" onClick={() => setZoom((z) => Math.max(0.4, z / 1.4))}>
                <MinusIcon />
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setZoom(1)
                  setPan({ x: 0, y: 0 })
                }}
              >
                Fit
              </Button>
            </div>
            <div className="absolute bottom-3 left-3 flex flex-wrap gap-3 rounded-md bg-background/80 px-2 py-1 text-xs text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <span className="size-2.5 rounded-full bg-foreground" /> In several departments
              </span>
              <span className="flex items-center gap-1.5">
                <span className="flex">
                  {[1, 2, 3].map((i) => (
                    <span key={i} className="-ml-0.5 size-2.5 rounded-full ring-1 ring-background first:ml-0" style={{ background: `var(--dept-${i})` }} />
                  ))}
                </span>{" "}
                In one department, by colour
              </span>
              {types && (
                <span className="flex items-center gap-1.5">
                  <span className="size-2.5 rounded-full border border-chart-3" /> Entity type
                </span>
              )}
            </div>
          </div>
        </Card>

        <div className="flex flex-col gap-4">
          <Card size="sm">
            <CardHeader>
              <CardTitle>{data ? `${count(data.nodes.length, "entity", "entities")}, ${count(data.edges.length, "relation")}` : "Loading"}</CardTitle>
              <CardDescription>{data ? `${count(data.shared_entities, "entity", "entities")} ${data.shared_entities === 1 ? "appears" : "appear"} in more than one department.` : ""}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <InputGroup>
                <InputGroupAddon>
                  <SearchIcon />
                </InputGroupAddon>
                <InputGroupInput aria-label="Find an entity" placeholder="Find an entity" value={filter} onChange={(e) => setFilter(e.target.value)} />
              </InputGroup>
              <Field orientation="horizontal">
                <Switch id="graph-types" checked={types} onCheckedChange={setTypes} />
                <FieldLabel htmlFor="graph-types">Show entity types</FieldLabel>
              </Field>
              <div className="flex flex-col gap-2">
                <span className="text-xs text-muted-foreground">Departments you can read</span>
                {readable.map((d) => (
                  <Field key={d} orientation="horizontal">
                    <Checkbox
                      id={`graph-${d}`}
                      checked={active.includes(d)}
                      onCheckedChange={(on) => setChosen(on ? [...active, d] : active.filter((x) => x !== d))}
                    />
                    <FieldLabel htmlFor={`graph-${d}`} className="min-w-0 font-normal [overflow-wrap:anywhere]">
                      <DeptDot name={d} />
                      {datasetTitle(datasets, d)}
                    </FieldLabel>
                  </Field>
                ))}
              </div>
              {data && Object.keys(data.errors).length > 0 && (
                <p className="text-xs text-destructive">Could not read: {Object.keys(data.errors).join(", ")}</p>
              )}
            </CardContent>
          </Card>

          {node ? (
            <Card size="sm">
              <CardHeader>
                <CardTitle className="[overflow-wrap:anywhere]">{nodeLabel(node.label)}</CardTitle>
                <CardDescription>
                  {node.type} · {count(node.degree, "relation")}
                </CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-3 text-sm">
                {node.description && <p className="text-muted-foreground">{node.description}</p>}
                <div className="flex flex-wrap gap-1">
                  {node.datasets.map((d) => (
                    <Badge key={d} variant="secondary">
                      <DeptDot name={d} />
                      {datasetTitle(datasets, d)}
                    </Badge>
                  ))}
                </div>
                {node.ontology_uri && (
                  <p className="text-xs text-muted-foreground">Ontology class: {nodeLabel(node.ontology_uri.split("#").pop() ?? "")}</p>
                )}
                <div className="flex max-h-72 flex-col gap-1 overflow-y-auto">
                  {nodeEdges.slice(0, 40).map((e, i) => {
                    const other = byId.get(e.source === node.id ? e.target : e.source)
                    return (
                      <button
                        key={i}
                        type="button"
                        className={`rounded-md px-2 py-1 text-left hover:bg-muted ${pressable}`}
                        onClick={() => other && setSelected(other.id)}
                      >
                        <span className="text-muted-foreground">{e.source === node.id ? "→" : "←"} {e.label.replace(/_/g, " ")} </span>
                        {other && nodeLabel(other.label)}
                      </button>
                    )
                  })}
                </div>
              </CardContent>
            </Card>
          ) : (
            <Card size="sm">
              <CardHeader>
                <CardTitle>Where departments connect</CardTitle>
                <CardDescription>Select an entity to see its relations.</CardDescription>
              </CardHeader>
              <CardContent className="flex flex-col gap-1 text-sm">
                {topShared.map((n) => (
                  <button key={n.id} type="button" className={`flex items-center justify-between gap-2 rounded-md px-2 py-1 text-left hover:bg-muted ${pressable}`} onClick={() => setSelected(n.id)}>
                    <span className="truncate" title={nodeLabel(n.label)}>{nodeLabel(n.label)}</span>
                    <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{count(n.datasets.length, "department")}</span>
                  </button>
                ))}
                {topShared.length === 0 && <p className="text-muted-foreground">No shared entities in this selection.</p>}
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </Page>
  )
}
