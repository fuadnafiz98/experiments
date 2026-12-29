import { useEffect, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import { Button } from "@workspace/ui/components/button"
import { SettingsIcon, XIcon } from "@workspace/ui/components/icons"
import { Label } from "@workspace/ui/components/label"
import { Slider } from "@workspace/ui/components/slider"
import { Switch } from "@workspace/ui/components/switch"
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"
import type { Curve } from "./engine/messages"
import { setFeedback } from "./feedback"
import { command, initial, listen } from "./main"
import { PALETTES, SCENES, type Setting } from "./scenes/catalog"
import "./style.css"

declare const BUILT_AT: string

const updated = new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(BUILT_AT))

const surface = "rounded-xl bg-popover text-popover-foreground shadow-float ring-1 ring-foreground/10"

function defaults() {
  const all: Record<string, Record<string, number>> = {}
  for (const scene of SCENES) {
    all[scene.id] = {}
    for (const setting of scene.settings) if (setting.kind !== "action") all[scene.id][setting.key] = setting.value
  }
  return all
}

function Choice({ label, options, value, onChange }: { label: string; options: string[]; value: number; onChange: (value: number) => void }) {
  return (
    <div className="col-span-full grid gap-1.5">
      <span className="text-muted-foreground">{label}</span>
      <ToggleGroup
        aria-label={label}
        size="sm"
        spacing={1}
        className="flex-wrap max-md:-mx-4 max-md:max-w-[calc(100%+2rem)] max-md:flex-nowrap max-md:justify-start max-md:overflow-x-auto max-md:px-4"
        value={[String(value)]}
        onValueChange={(next) => next[0] !== undefined && onChange(Number(next[0]))}
      >
        {options.map((option, i) => <ToggleGroupItem key={option} value={String(i)}>{option}</ToggleGroupItem>)}
      </ToggleGroup>
    </div>
  )
}

function Control({ setting, value, onChange }: { setting: Setting; value: number; onChange: (value: number) => void }) {
  if (setting.kind === "choice")
    return <Choice label={setting.label} options={setting.options} value={value} onChange={onChange} />
  if (setting.kind === "toggle")
    return (
      <Label className="flex justify-between">
        {setting.label}
        <Switch checked={value === 1} onCheckedChange={(on) => onChange(on ? 1 : 0)} />
      </Label>
    )
  if (setting.kind === "range")
    return (
      <div className="grid content-start gap-2">
        <div className="flex justify-between">
          <span id={setting.key + "-label"} className="text-muted-foreground">{setting.label}</span>
          <span className="tabular-nums">{value}{setting.unit}</span>
        </div>
        <Slider
          aria-labelledby={setting.key + "-label"}
          min={setting.min}
          max={setting.max}
          step={setting.step}
          value={[value]}
          onValueChange={(next) => onChange(Array.isArray(next) ? next[0] : next)}
        />
      </div>
    )
  return <Button variant="secondary" onClick={() => command({ type: "act", key: setting.key })}>{setting.label}</Button>
}

function Labels() {
  const holder = useRef<HTMLDivElement>(null)
  useEffect(() => listen((report) => {
    if (report.type !== "labels" || !holder.current) return
    ;[...holder.current.children].forEach((element, i) => {
      const item = element as HTMLElement
      const label = report.labels[i]
      item.style.visibility = label ? "visible" : "hidden"
      if (!label) return
      if (item.textContent !== label.text) item.textContent = label.text
      item.style.transform = `translate(${label.x * innerWidth}px, ${label.y * innerHeight}px) translate(-50%, -50%)`
    })
  }), [])
  return (
    <div ref={holder} aria-hidden className="pointer-events-none fixed inset-0 overflow-hidden font-mono text-xs">
      {Array.from({ length: 10 }, (_, i) => (
        <span key={i} className="invisible absolute top-0 left-0 max-w-[92vw] rounded-md bg-popover/80 px-1.5 py-0.5 text-center whitespace-pre-line text-popover-foreground" />
      ))}
    </div>
  )
}


function Plot({ curve }: { curve: Curve }) {
  const [small] = useState(() => innerWidth < 768)
  const [WIDTH, HEIGHT] = small ? [104, 52] : [168, 84]
  const [over, setOver] = useState<number | null>(null)
  const { points, axes, mark } = curve
  const count = points.length / 2
  let [left, right, low, high] = [0, 1e-6, 0, 1e-6]
  for (let i = 0; i < count; i++) {
    left = Math.min(left, points[i * 2])
    right = Math.max(right, points[i * 2])
    low = Math.min(low, points[i * 2 + 1])
    high = Math.max(high, points[i * 2 + 1])
  }
  const x = (value: number) => 4 + ((value - left) / (right - left)) * (WIDTH - 8)
  const y = (value: number) => HEIGHT - 4 - ((value - low) / (high - low)) * (HEIGHT - 12)
  const nearest = (value: number) => {
    let best = 0
    for (let i = 1; i < count; i++) if (Math.abs(x(points[i * 2]) - value) < Math.abs(x(points[best * 2]) - value)) best = i
    return best
  }
  const at = over !== null && count ? nearest(over) : mark !== undefined ? nearest(x(mark)) : count - 1
  const [shownX, shownY] = [points[at * 2] ?? 0, points[at * 2 + 1] ?? 0]
  const [side, base] = axes.map((axis) => axis.split(", "))
  const path = Array.from({ length: count }, (_, i) => `${i ? "L" : "M"}${x(points[i * 2]).toFixed(1)} ${y(points[i * 2 + 1]).toFixed(1)}`).join("")
  return (
    <section aria-label={`${side[0]} by ${base[0].toLowerCase()}`} className={`fixed top-3 left-3 grid gap-1 p-2 text-xs md:p-3 ${surface}`}>
      <span className="text-muted-foreground">{side[0]}</span>
      <span className="text-sm font-semibold tabular-nums">
        {over === null ? curve.value : `${shownY.toFixed(Math.abs(shownY) < 20 ? 1 : 0)} ${side[1]} at ${shownX.toFixed(1)} ${base[1]}`}
      </span>
      <svg
        width={WIDTH}
        height={HEIGHT}
        role="img"
        aria-label={`${side.join(" in ")} against ${base.join(" in ")}`}
        className="touch-none"
        onPointerMove={(event) => setOver(event.clientX - event.currentTarget.getBoundingClientRect().left)}
        onPointerDown={(event) => setOver(event.clientX - event.currentTarget.getBoundingClientRect().left)}
        onPointerLeave={() => setOver(null)}
      >
        <line x1={0} x2={WIDTH} y1={y(0)} y2={y(0)} className="stroke-border" />
        <path d={path} fill="none" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" className="stroke-foreground" />
        {over !== null && <line x1={x(shownX)} x2={x(shownX)} y1={0} y2={HEIGHT} className="stroke-muted-foreground" />}
        {count > 0 && <circle cx={x(shownX)} cy={y(shownY)} r={4} strokeWidth={2} className="fill-foreground stroke-popover" />}
      </svg>
      <div className="flex justify-between text-muted-foreground tabular-nums">
        <span>{base[0]}</span>
        <span>{right.toFixed(right < 20 ? 1 : 0)} {base[1]}</span>
      </div>
      {curve.note && <p className="whitespace-pre-line tabular-nums max-md:hidden">{curve.note}</p>}
    </section>
  )
}

function Interface() {
  const [scene, setScene] = useState(initial.scene)
  const [playing, setPlaying] = useState(initial.playing)
  const [palette, setPalette] = useState(0)
  const [values, setValues] = useState(defaults)
  const [open, setOpen] = useState(() => matchMedia("(min-width: 768px)").matches)
  const [stats, setStats] = useState({ rate: 0, simulation: 0, scale: 1, detail: 1 })
  const [curve, setCurve] = useState<Curve | null>(null)
  const [feedback, setHeard] = useState(true)
  const [failure, setFailure] = useState("")
  const curved = curve !== null
  const panel = useRef<HTMLElement>(null)
  const info = SCENES.find((item) => item.id === scene)!

  useEffect(() => listen((report) => {
    if (report.type === "stats") setStats(report)
    if (report.type === "curve") setCurve(report.curve)
    if (report.type === "failed") setFailure(report.message)
    if (report.type === "changed")
      setValues((all) => ({ ...all, [report.scene]: { ...all[report.scene], [report.key]: report.value } }))
  }), [])

  useEffect(() => {
    const follow = () => {
      const next = SCENES.find((item) => item.id === location.hash.slice(1))
      if (next) choose(next.id)
    }
    addEventListener("hashchange", follow)
    return () => removeEventListener("hashchange", follow)
  }, [])

  useEffect(() => {
    const place = () => {
      const box = panel.current?.getBoundingClientRect()
      const beside = innerWidth >= 768
      command({ type: "inset", left: curved && !beside ? 96 : 0, right: box && beside ? 290 : 0, bottom: box && !beside ? innerHeight - box.top : 0 })
    }
    place()
    const watch = new ResizeObserver(place)
    if (panel.current) watch.observe(panel.current)
    addEventListener("resize", place)
    return () => {
      watch.disconnect()
      removeEventListener("resize", place)
    }
  }, [open, curved])

  function choose(id: string) {
    setScene(id)
    command({ type: "scene", scene: id })
    history.replaceState(null, "", "#" + id)
  }

  function change(key: string, value: number) {
    setValues((all) => ({ ...all, [scene]: { ...all[scene], [key]: value } }))
    command({ type: "set", scene, key, value })
  }

  if (failure)
    return (
      <div role="alert" className={`fixed inset-x-4 top-4 mx-auto max-w-md p-4 text-sm ${surface}`}>
        <h1 className="mb-1 font-semibold text-title">The scene stopped</h1>
        <p className="text-muted-foreground">{failure}</p>
      </div>
    )

  return (
    <>
      <Labels />
      {curve && <Plot curve={curve} />}
      <div className="fixed top-3 right-3 flex max-h-[calc(100dvh-5.5rem)] flex-col items-end gap-2 text-sm">
        <Button size="icon" variant="secondary" aria-expanded={open} aria-label={open ? "Hide controls" : "Show controls"} onClick={() => setOpen(!open)}>
          {open ? <XIcon /> : <SettingsIcon />}
        </Button>
        {open && (
          <section
            ref={panel}
            aria-label="Controls"
            className={`grid gap-4 overflow-y-auto overscroll-contain p-4 max-md:fixed max-md:inset-x-3 max-md:bottom-19 max-md:max-h-[38dvh] max-md:grid-cols-2 max-md:gap-x-6 md:w-68 ${surface}`}
          >
            <header className="col-span-full grid gap-1 max-md:hidden">
              <h1 className="font-semibold text-title">{info.name}</h1>
              <p className="text-muted-foreground">{info.about}</p>
            </header>
            <p className="col-span-full">{info.tap}</p>
            {curve?.note && <p className="col-span-full text-muted-foreground tabular-nums md:hidden">{curve.note.split("\n").join(" · ")}</p>}
            {info.settings.map((setting) => (
              <Control key={scene + setting.key} setting={setting} value={values[scene][setting.key]} onChange={(value) => change(setting.key, value)} />
            ))}
            <Label className="flex justify-between">
              Sound and vibration
              <Switch checked={feedback} onCheckedChange={(on) => { setHeard(on); setFeedback(on) }} />
            </Label>
            <Choice label="Colours" options={PALETTES} value={palette} onChange={(value) => { setPalette(value); command({ type: "palette", value }) }} />
            <Button variant="secondary" className="col-span-full" onClick={() => { setPlaying(!playing); command({ type: "play", playing: !playing }) }}>
              {playing ? "Pause" : "Play"}
            </Button>
            <dl className="col-span-full grid grid-cols-[1fr_auto] gap-y-1 text-xs text-muted-foreground tabular-nums">
              <dt>Frame rate</dt><dd>{stats.rate ? Math.round(stats.rate) + " fps" : "Measuring"}</dd>
              <dt>Blood simulation</dt><dd>{stats.simulation.toFixed(1)} ms</dd>
              <dt>Resolution</dt><dd>{Math.round(stats.scale * 100)}%</dd>
              <dt>Detail</dt><dd>{Math.round(stats.detail * 100)}%</dd>
              <dt>Last updated</dt><dd><time dateTime={BUILT_AT}>{updated}</time></dd>
            </dl>
          </section>
        )}
      </div>
      <nav aria-label="Scenes" className="fixed inset-x-0 bottom-3 flex justify-center px-3">
        <Tabs value={scene} onValueChange={(value) => choose(String(value))} className={`max-w-full overflow-x-auto p-1 ${surface}`}>
          <TabsList>
            {SCENES.map((item) => <TabsTrigger key={item.id} value={item.id}>{item.name}</TabsTrigger>)}
          </TabsList>
        </Tabs>
      </nav>
    </>
  )
}

createRoot(document.getElementById("root")!).render(<Interface />)
