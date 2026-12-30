import { useState } from "react"
import { Button } from "@workspace/ui/components/button"
import { ChevronDownIcon, ChevronUpIcon } from "@workspace/ui/components/icons"
import { Choice, type Adjustable } from "./controls"
import { Panel } from "./panel"
import type { Curve } from "../engine/messages"

const pairs = (points: number[]) => Array.from({ length: points.length / 2 }, (_, i) => [points[i * 2], points[i * 2 + 1]])

function scale({ points, also = [], dots = [], equal }: Curve, width: number, height: number, compare = true) {
  const all = [...pairs(points), ...(compare ? also.flatMap((line) => pairs(line.points)) : []), ...dots.map((dot) => [dot.x, dot.y])]
  let [left, right, low, high] = [0, 1e-6, 0, 1e-6]
  for (const [a, b] of all) {
    left = Math.min(left, a)
    right = Math.max(right, a)
    low = Math.min(low, b)
    high = Math.max(high, b)
  }
  if (equal) {
    const unit = Math.max((right - left) / (width - 30), (high - low) / (height - 14), 1e-6)
    const [x, y] = [(left + right) / 2, (low + high) / 2]
    ;[left, right, low, high] = [x - (unit * (width - 10)) / 2, x + (unit * (width - 10)) / 2, y - (unit * (height - 10)) / 2, y + (unit * (height - 10)) / 2]
  }
  const x = (value: number) => 5 + ((value - left) / (right - left)) * (width - 10)
  const y = (value: number) => height - 5 - ((value - low) / (high - low)) * (height - 10)
  const draw = (values: number[]) => pairs(values).map(([a, b], i) => `${i ? "L" : "M"}${x(a).toFixed(1)} ${y(b).toFixed(1)}`).join("")
  return { count: points.length / 2, left, right, x, y, draw }
}

const DASHES = ["4 3", "1 3"]

function Chart({ curve, side, base }: { curve: Curve; side: string[]; base: string[] }) {
  const [WIDTH, HEIGHT] = matchMedia("(min-width: 640px)").matches ? [232, innerHeight < 660 ? 64 : innerHeight < 800 ? 90 : 124] : [188, innerHeight < 660 ? 64 : 80]
  const [over, setOver] = useState<number | null>(null)
  const { points, mark, also = [], dots = [], equal } = curve
  const { count, left, right, x, y, draw } = scale(curve, WIDTH, HEIGHT)
  const plain = count > 0 && !equal
  const nearest = (value: number) => {
    let best = 0
    for (let i = 1; i < count; i++) if (Math.abs(x(points[i * 2]) - value) < Math.abs(x(points[best * 2]) - value)) best = i
    return best
  }
  const at = over !== null && count ? nearest(over) : mark !== undefined ? nearest(x(mark)) : count - 1
  const [shownX, shownY] = [points[at * 2] ?? 0, points[at * 2 + 1] ?? 0]
  const probe = (event: { clientX: number; currentTarget: Element }) => plain && setOver(event.clientX - event.currentTarget.getBoundingClientRect().left)
  return (
    <div className="grid gap-1 px-2.5 pb-2.5 text-xs">
      <svg
        width={WIDTH}
        height={HEIGHT}
        role="img"
        aria-label={`${side.join(" in ")} against ${base.join(" in ")}`}
        className="touch-none"
        onPointerMove={probe}
        onPointerDown={probe}
        onPointerLeave={() => setOver(null)}
      >
        <line x1={0} x2={WIDTH} y1={y(0)} y2={y(0)} className="stroke-border" />
        {left < 0 && <line x1={x(0)} x2={x(0)} y1={0} y2={HEIGHT} className="stroke-border" />}
        {also.map((line, i) => <path key={line.name} d={draw(line.points)} fill="none" strokeWidth={1.5} strokeDasharray={DASHES[i % 2]} className="stroke-muted-foreground" />)}
        <path d={draw(points)} fill="none" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" className="stroke-foreground" />
        {over !== null && plain && <line x1={x(shownX)} x2={x(shownX)} y1={0} y2={HEIGHT} className="stroke-muted-foreground" />}
        {plain && <circle cx={x(shownX)} cy={y(shownY)} r={4} strokeWidth={2} className="fill-foreground stroke-popover" />}
        {dots.map((dot, i) => {
          const toLeft = i % 2 === 1
          return (
            <g key={dot.name}>
              <circle cx={x(dot.x)} cy={y(dot.y)} r={dot.chosen ? 5 : 4} strokeWidth={2} className={`stroke-popover ${dot.chosen ? "fill-foreground" : "fill-muted-foreground"}`} />
              <text x={x(dot.x) + (toLeft ? -8 : 8)} y={y(dot.y) + 3.5} fontSize={10} textAnchor={toLeft ? "end" : "start"} className={dot.chosen ? "fill-foreground" : "fill-muted-foreground"}>{dot.name}</text>
            </g>
          )
        })}
      </svg>
      <div className="flex justify-between text-muted-foreground tabular-nums">
        {over === null || !plain
          ? <><span>{base[0]}</span><span>{right.toFixed(Math.abs(right) < 20 ? 1 : 0)} {base[1]}</span></>
          : <span>{shownY.toFixed(Math.abs(shownY) < 20 ? 1 : 0)} {side[1]} at {shownX.toFixed(1)} {base[1]}</span>}
      </div>
      {also.map((line, i) => (
        <div key={line.name} className="flex items-center gap-1.5 text-muted-foreground">
          <svg width={18} height={4} aria-hidden><line x1={0} x2={18} y1={2} y2={2} strokeWidth={1.5} strokeDasharray={DASHES[i % 2]} className="stroke-muted-foreground" /></svg>
          {line.name}
        </div>
      ))}
      {curve.note && <p className="max-w-47 whitespace-pre-line text-muted-foreground tabular-nums sm:max-w-58 [@media(max-height:740px)]:hidden">{curve.note}</p>}
    </div>
  )
}

/** Values in order, with the chosen one brighter. */
function Bars({ bars, note }: { bars: NonNullable<Curve["bars"]>; note: string }) {
  const most = Math.max(...bars.map((bar) => bar.value), 1e-6)
  return (
    <div className="grid gap-1.5 px-2.5 pb-2.5 text-xs">
      <ol className="grid w-47 gap-1 sm:w-58">
        {bars.map((bar) => (
          <li key={bar.name} className={`grid grid-cols-[4.5rem_1fr_2rem] items-center gap-1.5 ${bar.chosen ? "" : "text-muted-foreground"}`}>
            <span className="truncate">{bar.name}</span>
            <span className={`h-2 rounded-r-sm ${bar.chosen ? "bg-foreground" : "bg-muted-foreground"}`} style={{ width: `${(bar.value / most) * 100}%` }} />
            <span className="text-right tabular-nums">{bar.value.toFixed(0)}</span>
          </li>
        ))}
      </ol>
      <p className="max-w-47 whitespace-pre-line text-muted-foreground sm:max-w-58">{note}</p>
    </div>
  )
}

type Props = { curve: Curve; graph?: Extract<Adjustable, { kind: "choice" }>; chosen: number; onGraph: (value: number) => void }

/** The result of the scene in a few words. It opens into charts that explain it. */
export function Readout({ curve, graph, chosen, onGraph }: Props) {
  const [open, setOpen] = useState(() => matchMedia("(min-width: 768px) and (min-height: 700px)").matches)
  const [side, base] = curve.axes.map((axis) => axis.split(", "))
  const { draw } = scale(curve, 44, 20, false)
  const { colors, status, about } = curve
  return (
    <Panel label="Result" className="w-fit p-0.5">
      <Button variant="ghost" aria-expanded={open} className="w-full justify-start aria-expanded:bg-transparent" onClick={() => setOpen(!open)}>
        {!status && (open
          ? <span className="text-muted-foreground">{side[0]}</span>
          : curve.points.length > 2 && <svg width={44} height={20} aria-hidden><path d={draw(curve.points)} fill="none" strokeWidth={2} strokeLinejoin="round" className="stroke-muted-foreground" /></svg>)}
        <span className="tabular-nums">{status ?? curve.value}</span>
        <span className="ml-auto">{open ? <ChevronUpIcon /> : <ChevronDownIcon />}</span>
      </Button>
      {open && graph && <Choice label={graph.label} options={graph.options} value={chosen} onChange={onGraph} className="max-w-54 px-2 pt-1 pb-2 sm:max-w-none" />}
      {open && about && <p className="max-w-52 px-2.5 pb-2 text-xs sm:max-w-63">{about}</p>}
      {open && (curve.bars ? <Bars bars={curve.bars} note={curve.note} /> : <Chart curve={curve} side={side} base={base} />)}
      {colors && (
        <div className={`grid gap-0.5 px-2.5 pb-2 text-xs text-muted-foreground tabular-nums ${open ? "max-sm:hidden" : ""}`}>
          <div className="h-1.5 rounded-full" style={{ background: `linear-gradient(to right, ${colors.stops.join(", ")})` }} />
          <div className="flex justify-between gap-3"><span>{colors.low}</span><span>{colors.high}</span></div>
        </div>
      )}
    </Panel>
  )
}
