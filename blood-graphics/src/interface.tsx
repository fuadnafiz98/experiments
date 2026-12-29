import { useEffect, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import { Button } from "@workspace/ui/components/button"
import { SettingsIcon, XIcon } from "@workspace/ui/components/icons"
import { Label } from "@workspace/ui/components/label"
import { Slider } from "@workspace/ui/components/slider"
import { Switch } from "@workspace/ui/components/switch"
import { Tabs, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"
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
        className="flex-wrap"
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
      {Array.from({ length: 4 }, (_, i) => (
        <span key={i} className="invisible absolute top-0 left-0 max-w-[92vw] rounded-md bg-popover/80 px-1.5 py-0.5 text-center whitespace-pre-line text-popover-foreground" />
      ))}
    </div>
  )
}

function Interface() {
  const [scene, setScene] = useState(initial.scene)
  const [playing, setPlaying] = useState(initial.playing)
  const [palette, setPalette] = useState(0)
  const [values, setValues] = useState(defaults)
  const [open, setOpen] = useState(() => matchMedia("(min-width: 768px)").matches)
  const [stats, setStats] = useState({ rate: 0, simulation: 0, scale: 1, detail: 1 })
  const [failure, setFailure] = useState("")
  const panel = useRef<HTMLElement>(null)
  const info = SCENES.find((item) => item.id === scene)!

  useEffect(() => listen((report) => {
    if (report.type === "stats") setStats(report)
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
      command({ type: "inset", right: box && beside ? 290 : 0, bottom: box && !beside ? innerHeight - box.top : 0 })
    }
    place()
    const watch = new ResizeObserver(place)
    if (panel.current) watch.observe(panel.current)
    addEventListener("resize", place)
    return () => {
      watch.disconnect()
      removeEventListener("resize", place)
    }
  }, [open])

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
            {info.settings.map((setting) => (
              <Control key={scene + setting.key} setting={setting} value={values[scene][setting.key]} onChange={(value) => change(setting.key, value)} />
            ))}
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
