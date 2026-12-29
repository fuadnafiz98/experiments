import { useState } from "react"
import { Button } from "@workspace/ui/components/button"
import { ChevronDownIcon, ChevronUpIcon } from "@workspace/ui/components/icons"
import type { Curve } from "../engine/messages"

function scale({ points }: Curve, width: number, height: number) {
  const count = points.length / 2
  let [left, right, low, high] = [0, 1e-6, 0, 1e-6]
  for (let i = 0; i < count; i++) {
    left = Math.min(left, points[i * 2])
    right = Math.max(right, points[i * 2])
    low = Math.min(low, points[i * 2 + 1])
    high = Math.max(high, points[i * 2 + 1])
  }
  const x = (value: number) => 5 + ((value - left) / (right - left)) * (width - 10)
  const y = (value: number) => height - 5 - ((value - low) / (high - low)) * (height - 10)
  const path = Array.from({ length: count }, (_, i) => `${i ? "L" : "M"}${x(points[i * 2]).toFixed(1)} ${y(points[i * 2 + 1]).toFixed(1)}`).join("")
  return { count, right, x, y, path }
}

function Chart({ curve, side, base }: { curve: Curve; side: string[]; base: string[] }) {
  const [WIDTH, HEIGHT] = [224, 104]
  const [over, setOver] = useState<number | null>(null)
  const { points, mark } = curve
  const { count, right, x, y, path } = scale(curve, WIDTH, HEIGHT)
  const nearest = (value: number) => {
    let best = 0
    for (let i = 1; i < count; i++) if (Math.abs(x(points[i * 2]) - value) < Math.abs(x(points[best * 2]) - value)) best = i
    return best
  }
  const at = over !== null && count ? nearest(over) : mark !== undefined ? nearest(x(mark)) : count - 1
  const [shownX, shownY] = [points[at * 2] ?? 0, points[at * 2 + 1] ?? 0]
  const probe = (event: { clientX: number; currentTarget: Element }) => setOver(event.clientX - event.currentTarget.getBoundingClientRect().left)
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
        <path d={path} fill="none" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" className="stroke-foreground" />
        {over !== null && <line x1={x(shownX)} x2={x(shownX)} y1={0} y2={HEIGHT} className="stroke-muted-foreground" />}
        {count > 0 && <circle cx={x(shownX)} cy={y(shownY)} r={4} strokeWidth={2} className="fill-foreground stroke-popover" />}
      </svg>
      <div className="flex justify-between text-muted-foreground tabular-nums">
        {over === null
          ? <><span>{base[0]}</span><span>{right.toFixed(right < 20 ? 1 : 0)} {base[1]}</span></>
          : <span>{shownY.toFixed(Math.abs(shownY) < 20 ? 1 : 0)} {side[1]} at {shownX.toFixed(1)} {base[1]}</span>}
      </div>
      {curve.note && <p className="max-w-56 whitespace-pre-line tabular-nums">{curve.note}</p>}
    </div>
  )
}

/** The measurement of the scene in one line. It opens into a chart. */
export function Readout({ curve, className }: { curve: Curve; className: string }) {
  const [open, setOpen] = useState(() => matchMedia("(min-width: 768px)").matches)
  const [side, base] = curve.axes.map((axis) => axis.split(", "))
  const { path } = scale(curve, 44, 20)
  return (
    <section aria-label={`${side[0]} by ${base[0].toLowerCase()}`} className={`w-fit ${className}`}>
      <Button variant="ghost" size="lg" aria-expanded={open} className="w-full justify-start aria-expanded:bg-transparent" onClick={() => setOpen(!open)}>
        {open
          ? <span className="text-muted-foreground">{side[0]}</span>
          : <svg width={44} height={20} aria-hidden><path d={path} fill="none" strokeWidth={2} strokeLinejoin="round" className="stroke-muted-foreground" /></svg>}
        <span className="tabular-nums">{curve.value}</span>
        <span className="ml-auto">{open ? <ChevronUpIcon /> : <ChevronDownIcon />}</span>
      </Button>
      {open && <Chart curve={curve} side={side} base={base} />}
    </section>
  )
}
