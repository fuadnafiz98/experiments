import { useEffect, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import { Button } from "@workspace/ui/components/button"
import { RefreshIcon } from "@workspace/ui/components/icons"
import type { Curve } from "../engine/messages"
import { command, initial, listen, sceneInAddress } from "../main"
import { SCENES } from "../scenes/catalog"
import { PAGES, pathOf } from "../scenes/pages"
import type { Adjustable } from "./controls"
import { Menu, Pictures, Upright } from "./around"
import { Dock } from "./dock"
import { Gallery } from "./gallery"
import { Labels } from "./labels"
import { Options } from "./options"
import { Panel } from "./panel"
import { Readout } from "./readout"
import "../style.css"

const adjustable = (id: string) =>
  SCENES.find((item) => item.id === id)!.settings.filter((setting): setting is Adjustable => setting.kind !== "action")

const defaults = () => Object.fromEntries(SCENES.map(({ id }) => [id, Object.fromEntries(adjustable(id).map((setting) => [setting.key, setting.value]))]))

function Interface() {
  const [scene, setScene] = useState(initial.scene)
  const [playing, setPlaying] = useState(initial.playing)
  const [values, setValues] = useState<Record<string, Record<string, number>>>(defaults)
  const [chosen, setChosen] = useState<Record<string, string | null>>({})
  const [curve, setCurve] = useState<Curve | null>(null)
  const [tried, setTried] = useState<Record<string, boolean>>({})
  const [failure, setFailure] = useState("")
  const dock = useRef<HTMLElement>(null)
  const top = useRef<HTMLElement>(null)
  const chart = useRef<HTMLDivElement>(null)
  const info = SCENES.find((item) => item.id === scene)!
  const settings = adjustable(scene)
  const main = settings.filter((setting) => !setting.extra && !("when" in setting && setting.when && !setting.when.slice(1).includes(values[scene][setting.when[0]])))
  const sides = (["left", "right"] as const).flatMap((place) => main.filter((setting) => setting.kind === "range").filter((setting) => setting.place === place))
  const shown = main.filter((setting) => setting.kind === "choice").filter((setting) => setting.place === "pictures")
  const graph = main.filter((setting) => setting.kind === "choice").find((setting) => setting.place === "chart")
  const action = info.settings.find((setting) => setting.kind === "action")
  const active = chosen[scene] ?? null

  useEffect(() => listen((report) => {
    if (report.type === "curve") setCurve(report.curve)
    if (report.type === "failed") setFailure(report.message)
    if (report.type === "changed")
      setValues((all) => ({ ...all, [report.scene]: { ...all[report.scene], [report.key]: report.value } }))
  }), [])

  useEffect(() => {
    const follow = () => open(sceneInAddress())
    if (location.hash) history.replaceState(null, "", pathOf(initial.scene))
    addEventListener("popstate", follow)
    return () => removeEventListener("popstate", follow)
  }, [])

  useEffect(() => {
    const learn = (event: PointerEvent) => {
      if (event.target instanceof HTMLCanvasElement) {
        setTried((all) => (all[scene] ? all : { ...all, [scene]: true }))
        setChosen((all) => (all[scene] ? { ...all, [scene]: null } : all))
      }
    }
    addEventListener("pointerup", learn)
    return () => removeEventListener("pointerup", learn)
  }, [scene])

  useEffect(() => {
    if (!dock.current || !top.current) return
    const [low, high] = [dock.current, top.current]
    const place = () => command({ type: "inset", top: (innerWidth < 640 && chart.current ? chart.current : high).getBoundingClientRect().bottom, bottom: innerHeight - low.getBoundingClientRect().top })
    place()
    const watch = new ResizeObserver(place)
    watch.observe(low)
    if (chart.current) watch.observe(chart.current)
    addEventListener("resize", place)
    return () => {
      watch.disconnect()
      removeEventListener("resize", place)
    }
  }, [failure, scene])

  useEffect(() => void (document.title = PAGES[scene].title), [scene])

  function open(id: string) {
    setScene(id)
    command({ type: "scene", scene: id })
  }

  function choose(id: string) {
    if (id !== scene) history.pushState(null, "", pathOf(id))
    open(id)
  }

  function change(key: string, value: number) {
    setValues((all) => ({ ...all, [scene]: { ...all[scene], [key]: value } }))
    command({ type: "set", scene, key, value })
  }

  if (failure)
    return (
      <div role="alert" className={`fixed inset-x-4 top-4 mx-auto max-w-md p-4 text-sm rounded-xl bg-popover text-popover-foreground shadow-float ring-1 ring-foreground/10`}>
        <h1 className="mb-1 font-semibold text-title">The scene stopped</h1>
        <p className="text-muted-foreground">{failure}</p>
      </div>
    )

  return (
    <>
      <Labels />
      <div className="pointer-events-none fixed inset-3 flex flex-col gap-1.5 text-sm">
        <header ref={top} className="flex items-start justify-between gap-2">
          <Panel className="p-0.5"><Gallery scene={scene} onChoose={choose} /></Panel>
          <Panel className="flex p-0.5">
            <Button variant="ghost" className="min-w-14" onClick={() => { setPlaying(!playing); command({ type: "play", playing: !playing }) }}>
              {playing ? "Pause" : "Play"}
            </Button>
            <Options info={info} settings={settings.filter((setting) => setting.extra)} values={values[scene]} onChange={change} />
          </Panel>
        </header>
        <div className="flex items-start justify-between gap-2">
          <div ref={chart}>{curve && <Readout curve={curve} graph={graph} chosen={values[scene].graph} onGraph={(value) => change("graph", value)} />}</div>
          <div className="grid justify-items-end gap-1.5">
            {main.map((setting) => setting.kind === "choice" && setting.place === "top" && (
              <Menu key={setting.key} setting={setting} value={values[scene][setting.key]} onChange={(value) => change(setting.key, value)} />
            ))}
          </div>
        </div>
        <div className="flex min-h-0 grow items-end justify-between">
          {sides.map((setting) => <Upright key={setting.key} setting={setting} measured={curve?.readings?.[setting.key]} value={values[scene][setting.key]} onChange={(value) => change(setting.key, value)} />)}
        </div>
        <div className="mx-auto flex w-full max-w-3xl items-end justify-between gap-3">
          <p className={`rounded-xl bg-popover/90 px-2.5 py-1.5 text-xs ring-1 ring-foreground/10 transition-opacity duration-150 ease-out ${tried[scene] && !curve?.tip ? "opacity-0" : ""}`} aria-hidden={tried[scene] && !curve?.tip}>{curve?.tip ?? info.tap}</p>
          {action && (
            <Panel firm>
              <Button variant="ghost" onClick={() => command({ type: "act", key: action.key })}>
                <RefreshIcon data-icon="inline-start" />
                {action.label}
              </Button>
            </Panel>
          )}
        </div>
        {shown.length > 0
          ? <Pictures ref={dock} scene={scene} settings={shown} values={values[scene]} onChange={change} />
          : <Dock
              ref={dock}
              settings={main.filter((setting) => !("place" in setting && setting.place))}
              values={values[scene]}
              active={active}
              onActive={(key) => setChosen((all) => ({ ...all, [scene]: key }))}
              onChange={change}
            />}
      </div>
    </>
  )
}

createRoot(document.getElementById("root")!).render(<Interface />)
