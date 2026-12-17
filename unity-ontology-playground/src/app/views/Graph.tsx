// A domain's graph, drawn like an entity diagram: each class is a card that lists its properties
// and the table it maps to, relationships connect the cards, and plain pages and other tables
// sit in rows below. It is drawn at a fixed scale so text stays readable; wide graphs scroll.
// The design system has no graph component, so this is SVG using the system's tokens.
import { useEffect, useMemo, useRef, useState } from "react"
import { canReadPage, canReadTable, domainTables } from "../../engine/access.ts"
import type { Page, State } from "../../engine/types.ts"
import { usePlayground } from "../context.tsx"

const CARD_W = 228
const GAP_X = 128
const GAP_Y = 72
const PAD = 24
const HEAD = 44
const ROW = 28
const LANE_TITLE = 30
const CHIP_H = 28

interface Row {
  text: string
  note?: string
  mono?: boolean
  muted?: boolean
  pageId?: string
}
interface Card {
  id: string
  title: string
  subtitle: string
  kind: "class" | "external" | "page" | "loose"
  pageId?: string
  rows: Row[]
  x: number
  y: number
  h: number
}
interface Link {
  from: string
  to: string
  title: string
  note: string
  pageId?: string
  subclass?: boolean
}
interface Chip {
  label: string
  mono: boolean
  x: number
  y: number
  w: number
}

const shorten = (text: string, max: number) => (text.length > max ? text.slice(0, max - 1) + "…" : text)
/** Room for a property's column name, leaving the property's own name at least 16 characters. */
const noteMax = (r: Row) => Math.max(8, Math.min(14, 29 - r.text.length))
const tableName = (full: string) => full.split(".").slice(1).join(".")
const blank = { x: 0, y: 0, h: 0 }

function build(state: State, domainId: string, readable: (p: Page) => boolean, tableOk: (t: string) => boolean) {
  const byId = new Map(state.pages.map((p) => [p.id, p]))
  const pages = state.pages.filter((p) => p.domain === domainId && readable(p))
  const cards = new Map<string, Card>()
  const links: Link[] = []
  const usedTables = new Set<string>()
  const tableRow = (full: string, prefix: string): Row => {
    usedTables.add(full)
    return tableOk(full) ? { text: `${prefix}${tableName(full)}`, mono: true, muted: true } : { text: `${prefix}a table you cannot read`, muted: true }
  }
  const classCard = (id?: string): Card | undefined => {
    const p = id ? byId.get(id) : undefined
    if (!p) return undefined
    const existing = cards.get(p.id)
    if (existing) return existing
    const external = p.domain !== domainId
    const visible = readable(p)
    const card: Card = {
      id: p.id,
      title: visible ? p.title : "A page you cannot read",
      subtitle: external ? `Class in ${state.domains.find((d) => d.id === p.domain)?.name ?? p.domain}` : p.state === "DRAFT" ? "Class, draft" : "Class",
      kind: external ? "external" : "class",
      pageId: visible ? p.id : undefined,
      rows: [],
      ...blank,
    }
    cards.set(p.id, card)
    return card
  }
  const loose = () => {
    let card = cards.get("~loose")
    if (!card) {
      card = { id: "~loose", title: "Properties without a class", subtitle: "Properties", kind: "loose", rows: [], ...blank }
      cards.set(card.id, card)
    }
    return card
  }
  // Classes first, in page order, then whatever relationships and properties pull in.
  for (const p of pages) if (p.pageType === "CLASS") classCard(p.id)
  for (const p of pages) {
    if (p.pageType === "PROPERTY") (classCard(p.appliesTo) ?? loose()).rows.push({ text: p.title, note: p.column ?? p.datatype, pageId: p.id })
    if (p.pageType === "RELATIONSHIP") {
      const a = classCard(p.origin)
      const b = classCard(p.destination)
      if (a && b) links.push({ from: a.id, to: b.id, title: p.title, note: p.cardinality ? p.cardinality.toLowerCase().replace(/_/g, " ") : "no cardinality", pageId: p.id })
    }
    if (p.subClassOf) {
      const parent = classCard(p.subClassOf)
      const child = classCard(p.id)
      if (parent && child) links.push({ from: child.id, to: parent.id, title: "subclass of", note: "", subclass: true })
    }
  }
  for (const p of pages) if (p.pageType === "CLASS" && p.dataMapping) cards.get(p.id)!.rows.push(tableRow(p.dataMapping, "maps to "))

  const pageCards: Card[] = pages
    .filter((p) => p.pageType === "DEFAULT")
    .map((p) => {
      const rows: Row[] = []
      let hidden = 0
      for (const l of p.links) {
        if (l.type === "table") {
          if (tableOk(l.id)) rows.push(tableRow(l.id, ""))
          else hidden++
        } else if (l.type === "page") {
          const target = byId.get(l.id)
          if (target && readable(target)) rows.push({ text: target.title, pageId: target.id })
          else hidden++
        } else rows.push({ text: l.id.replace(/^https?:\/\//, ""), muted: true })
      }
      if (hidden) rows.push({ text: `${hidden} link${hidden > 1 ? "s" : ""} hidden from you`, muted: true })
      if (!rows.length) rows.push({ text: "No links", muted: true })
      return { id: p.id, title: p.title, subtitle: p.state === "DRAFT" ? "Page, draft" : "Page", kind: "page", pageId: p.id, rows, ...blank }
    })
  const chips: Chip[] = domainTables(domainId, state)
    .map((t) => t.fullName)
    .filter((t) => !usedTables.has(t))
    .map((t) => {
      const ok = tableOk(t)
      const label = ok ? tableName(t) : "a table you cannot read"
      return { label, mono: ok, w: label.length * (ok ? 7.2 : 6.6) + 20, x: 0, y: 0 }
    })
  return { classes: [...cards.values()], links, pageCards, chips }
}

/** Put related classes next to each other: walk relationships breadth first. */
function order(classes: Card[], links: Link[]) {
  const seen = new Set<string>()
  const out: Card[] = []
  const byId = new Map(classes.map((c) => [c.id, c]))
  for (const start of classes) {
    if (seen.has(start.id)) continue
    const queue = [start]
    seen.add(start.id)
    while (queue.length) {
      const c = queue.shift()!
      out.push(c)
      for (const l of links) {
        const other = l.from === c.id ? l.to : l.to === c.id ? l.from : undefined
        if (other && !seen.has(other)) {
          seen.add(other)
          queue.push(byId.get(other)!)
        }
      }
    }
  }
  return out
}

function layout(g: ReturnType<typeof build>, maxCols: number) {
  const classes = order(g.classes, g.links)
  const cols = Math.max(1, Math.min(maxCols, Math.max(classes.length, g.pageCards.length)))
  const width = PAD * 2 + cols * CARD_W + (cols - 1) * GAP_X
  const cardHeight = (c: Card) => HEAD + (c.rows.length ? c.rows.length * ROW + 8 : 0)
  let y = PAD
  const lanes: { title: string; y: number }[] = []
  const place = (list: Card[], gapY: number) => {
    for (let i = 0; i < list.length; i += cols) {
      const row = list.slice(i, i + cols)
      row.forEach((c, j) => {
        c.x = PAD + j * (CARD_W + GAP_X)
        c.y = y
        c.h = cardHeight(c)
      })
      y += Math.max(...row.map((c) => c.h)) + gapY
    }
    y -= gapY
  }
  const lane = (title: string) => {
    if (lanes.length || classes.length) y += 36
    lanes.push({ title, y })
    y += LANE_TITLE
  }
  if (classes.length) {
    // Links between cards that are not neighbours arc above the row.
    const arcs = g.links.filter((l) => {
      const a = classes.indexOf(classes.find((c) => c.id === l.from)!)
      const b = classes.indexOf(classes.find((c) => c.id === l.to)!)
      return Math.floor(a / cols) === Math.floor(b / cols) && Math.abs(a - b) > 1
    }).length
    y += arcs ? 24 + arcs * 16 : 0
    place(classes, GAP_Y)
  }
  if (g.pageCards.length) {
    lane("Pages")
    place(g.pageCards, 16)
  }
  if (g.chips.length) {
    lane("Other tables in this domain")
    let x = PAD
    for (const c of g.chips) {
      if (x + c.w > width - PAD && x > PAD) {
        x = PAD
        y += CHIP_H + 8
      }
      c.x = x
      c.y = y
      x += c.w + 8
    }
    y += CHIP_H
  }
  return { classes, width, height: y + PAD, lanes }
}

/** A connector between two class cards, and where its label goes. */
function connect(a: Card, b: Card, index: number, arc: number) {
  if (a.y === b.y) {
    if (Math.abs(a.x - b.x) <= CARD_W + GAP_X + 1) {
      // The line runs below the header band and its label sits above the line.
      const yy = a.y + HEAD + 14 + index * 56
      const x1 = a.x < b.x ? a.x + CARD_W : a.x
      const x2 = a.x < b.x ? b.x : b.x + CARD_W
      return { d: `M${x1},${yy} L${x2},${yy}`, lx: (x1 + x2) / 2, ly: yy - 24 }
    }
    // Arc over the cards in between.
    const top = a.y - 24 - arc * 16
    const x1 = a.x + CARD_W / 2
    const x2 = b.x + CARD_W / 2
    return { d: `M${x1},${a.y} C${x1},${top} ${x2},${top} ${x2},${b.y}`, lx: (x1 + x2) / 2, ly: a.y - (a.y - top) * 0.75 }
  }
  // Different rows: leave the bottom of the upper card and enter the top of the lower one.
  const down = a.y < b.y
  const x1 = a.x + CARD_W / 2 + index * 16
  const y1 = down ? a.y + a.h : a.y
  const x2 = b.x + CARD_W / 2 + index * 16
  const y2 = down ? b.y : b.y + b.h
  const my = (y1 + y2) / 2
  return { d: `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`, lx: (x1 + x2) / 2, ly: my }
}

export function DomainGraph({ domainId, onSelect, selected }: { domainId: string; onSelect: (pageId: string) => void; selected?: string }) {
  const { state, persona } = usePlayground()
  const [hover, setHover] = useState<string>()
  // As many card columns as fit, up to three, so narrow screens get one column instead of scrolling.
  const frame = useRef<HTMLDivElement>(null)
  const [maxCols, setMaxCols] = useState(3)
  const g = useMemo(() => {
    const built = build(
      state,
      domainId,
      (p) => canReadPage(persona, p, state),
      (t) => canReadTable(persona, t, state),
    )
    return { ...built, ...layout(built, maxCols) }
  }, [state, domainId, persona, maxCols])
  const empty = !g.classes.length && !g.pageCards.length && !g.chips.length
  useEffect(() => {
    const el = frame.current
    if (!el) return
    const fit = () => setMaxCols(Math.max(1, Math.min(3, Math.floor((el.clientWidth - PAD * 2 + GAP_X) / (CARD_W + GAP_X)))))
    fit()
    const observer = new ResizeObserver(fit)
    observer.observe(el)
    return () => observer.disconnect()
  }, [empty])
  if (empty)
    return (
      <div ref={frame} className="rounded-xl bg-panel p-6 text-sm text-muted-foreground">
        Nothing in this domain is visible to {persona.name}.
      </div>
    )

  const byId = new Map([...g.classes, ...g.pageCards].map((c) => [c.id, c]))
  // While hovering a card, keep it and the cards it connects to bright.
  const near = new Set<string>()
  if (hover) {
    near.add(hover)
    for (const l of g.links) if (l.from === hover || l.to === hover) near.add(l.from).add(l.to)
    // Pages that link to the hovered card, or to one of its properties, stay bright too.
    const hovered = byId.get(hover)
    const ids = new Set([hover, ...(hovered?.rows.map((r) => r.pageId) ?? [])])
    for (const c of g.pageCards) {
      if (c.rows.some((r) => r.pageId && ids.has(r.pageId))) near.add(c.id)
      if (c.id === hover) for (const r of c.rows) if (r.pageId) for (const k of g.classes) if (k.id === r.pageId || k.rows.some((x) => x.pageId === r.pageId)) near.add(k.id)
    }
  }
  const linkOpacity = (l: Link) => (hover && !(near.has(l.from) && near.has(l.to)) ? 0.15 : 1)
  const pairs = new Map<string, number>()
  let arcs = 0
  const paths = g.links.map((link) => {
    const a = byId.get(link.from)!
    const b = byId.get(link.to)!
    const key = [link.from, link.to].sort().join("|")
    const i = pairs.get(key) ?? 0
    pairs.set(key, i + 1)
    const isArc = a.y === b.y && Math.abs(a.x - b.x) > CARD_W + GAP_X + 1
    return { link, ...connect(a, b, i, isArc ? arcs++ : 0) }
  })
  const isSel = (id?: string) => !!id && id === selected

  const cardEl = (c: Card) => {
    const solid = c.kind === "class"
    return (
      <g key={c.id} transform={`translate(${c.x},${c.y})`} opacity={hover && !near.has(c.id) ? 0.35 : 1} onMouseEnter={() => setHover(c.id)} onMouseLeave={() => setHover(undefined)}>
        <rect width={CARD_W} height={c.h} rx={10} fill="var(--background)" stroke={isSel(c.pageId) ? "var(--foreground)" : "var(--border)"} strokeWidth={isSel(c.pageId) ? 2 : 1} strokeDasharray={c.kind === "external" ? "5 4" : undefined} />
        <g style={{ cursor: c.pageId ? "pointer" : "default" }} onClick={() => c.pageId && onSelect(c.pageId)}>
          {c.rows.length ? (
            <path d={`M0.5,10.5 a10,10 0 0 1 10,-10 h${CARD_W - 21} a10,10 0 0 1 10,10 v${HEAD - 10.5} h-${CARD_W - 1} z`} fill={solid ? "var(--primary)" : "var(--chip)"} />
          ) : (
            <rect x={0.5} y={0.5} width={CARD_W - 1} height={HEAD - 1} rx={9.5} fill={solid ? "var(--primary)" : "var(--chip)"} />
          )}
          <text x={12} y={19} fontSize={13} fontWeight={600} fill={solid ? "var(--primary-foreground)" : "var(--foreground)"}>
            {shorten(c.title, 28)}
          </text>
          <text x={12} y={35} fontSize={11} fill={solid ? "var(--primary-foreground)" : "var(--muted-foreground)"} opacity={solid ? 0.7 : 1}>
            {c.subtitle}
          </text>
        </g>
        {c.rows.map((r, i) => (
          <g key={i} transform={`translate(0,${HEAD + 4 + i * ROW})`} style={{ cursor: r.pageId ? "pointer" : "default" }} onClick={() => r.pageId && onSelect(r.pageId)}>
            <rect x={4} y={1} width={CARD_W - 8} height={ROW - 2} rx={6} fill={isSel(r.pageId) ? "var(--chip)" : "transparent"} />
            {i > 0 && <line x1={12} x2={CARD_W - 12} y1={0} y2={0} stroke="var(--border)" />}
            <text x={12} y={ROW / 2 + 4} fontSize={r.mono ? 11.5 : 12.5} fontFamily={r.mono ? "var(--font-mono)" : undefined} fill={r.muted ? "var(--muted-foreground)" : "var(--foreground)"}>
              {shorten(r.text, r.note ? 30 - Math.min(r.note.length, noteMax(r)) : r.mono ? 30 : 32)}
            </text>
            {r.note && (
              <text x={CARD_W - 12} y={ROW / 2 + 4} textAnchor="end" fontSize={11} fontFamily="var(--font-mono)" fill="var(--muted-foreground)">
                {shorten(r.note, noteMax(r))}
              </text>
            )}
          </g>
        ))}
      </g>
    )
  }

  return (
    <div ref={frame} className="overflow-hidden rounded-xl bg-panel">
      <div className="flex justify-center-safe overflow-x-auto">
        <svg width={g.width} height={g.height} viewBox={`0 0 ${g.width} ${g.height}`} className="block shrink-0" role="img" aria-label="Domain graph">
          <defs>
            <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
              <path d="M0,0 L10,5 L0,10 z" fill="var(--muted-foreground)" />
            </marker>
          </defs>
          {paths.map(({ link, d }, i) => (
            <path key={i} d={d} fill="none" stroke="var(--muted-foreground)" strokeWidth={1.5} strokeDasharray={link.subclass ? "6 4" : undefined} markerEnd="url(#arrow)" opacity={linkOpacity(link)} />
          ))}
          {g.classes.map(cardEl)}
          {g.pageCards.map(cardEl)}
          {paths.map(({ link, lx, ly }, i) => {
            const w = Math.max(link.title.length * 7, link.note.length * 6.3) + 18
            const h = link.note ? 36 : 22
            return (
              <g key={i} transform={`translate(${lx - w / 2},${ly - h / 2})`} opacity={linkOpacity(link)} style={{ cursor: link.pageId ? "pointer" : "default" }} onClick={() => link.pageId && onSelect(link.pageId)}>
                <rect width={w} height={h} rx={6} fill="var(--panel)" stroke={isSel(link.pageId) ? "var(--foreground)" : "none"} />
                <text x={w / 2} y={15} textAnchor="middle" fontSize={12} fontWeight={600} fill="var(--foreground)">
                  {link.title}
                </text>
                {link.note && (
                  <text x={w / 2} y={29} textAnchor="middle" fontSize={11} fill="var(--muted-foreground)">
                    {link.note}
                  </text>
                )}
              </g>
            )
          })}
          {g.lanes.map((lane) => (
            <text key={lane.title} x={PAD} y={lane.y + 16} fontSize={12} fontWeight={600} fill="var(--muted-foreground)">
              {lane.title}
            </text>
          ))}
          {g.chips.map((c) => (
            <g key={c.label + c.x + c.y} transform={`translate(${c.x},${c.y})`}>
              <rect width={c.w} height={CHIP_H} rx={6} fill="var(--background)" stroke="var(--border)" strokeDasharray="4 3" />
              <text x={10} y={18} fontSize={11.5} fontFamily={c.mono ? "var(--font-mono)" : undefined} fill="var(--muted-foreground)">
                {c.label}
              </text>
            </g>
          ))}
        </svg>
      </div>
      <div className="flex flex-wrap gap-x-5 gap-y-1 border-t border-border px-4 py-2.5 text-xs text-muted-foreground">
        <span>Dark card: a class in this domain</span>
        <span>Dashed card: a class in another domain</span>
        <span>Rows: properties and their columns, then the mapped table</span>
        <span>Arrow: a relationship and its cardinality</span>
        <span>Click a card, row or label to see its page</span>
      </div>
    </div>
  )
}
