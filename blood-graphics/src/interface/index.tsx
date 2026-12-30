import { useEffect, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import { Button } from "@workspace/ui/components/button"
import { RefreshIcon } from "@workspace/ui/components/icons"
import type { Curve } from "../engine/messages"
import { command, initial, listen } from "../main"
import { SCENES } from "../scenes/catalog"
import type { Adjustable } from "./controls"
import { Dock } from "./dock"
import { Gallery } from "./gallery"
import { Labels } from "./labels"
import { Options } from "./options"
import { Readout } from "./readout"
import "../style.css"

const surface = "pointer-events-auto rounded-xl bg-popover text-popover-foreground shadow-float ring-1 ring-foreground/10"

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
  const info = SCENES.find((item) => item.id === scene)!
  const settings = adjustable(scene)
  const main = settings.filter((setting) => !setting.extra)
  const action = info.settings.find((setting) => setting.kind === "action")
  const active = chosen[scene] ?? null

  useEffect(() => listen((report) => {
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
    const place = () => command({ type: "inset", top: high.getBoundingClientRect().bottom, bottom: innerHeight - low.getBoundingClientRect().top })
    place()
    const watch = new ResizeObserver(place)
    watch.observe(low)
    addEventListener("resize", place)
    return () => {
      watch.disconnect()
      removeEventListener("resize", place)
    }
  }, [failure])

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
      <div className="pointer-events-none fixed inset-3 flex flex-col gap-2 text-sm">
        <header ref={top} className="flex items-start justify-between gap-2">
          <div className={`p-1 ${surface}`}><Gallery scene={scene} onChoose={choose} /></div>
          <div className={`flex p-1 ${surface}`}>
            <Button variant="ghost" size="lg" className="min-w-14" onClick={() => { setPlaying(!playing); command({ type: "play", playing: !playing }) }}>
              {playing ? "Pause" : "Play"}
            </Button>
            <Options info={info} settings={settings.filter((setting) => setting.extra)} values={values[scene]} onChange={change} />
          </div>
        </header>
        {curve && <Readout curve={curve} className={surface} />}
        <div className="mx-auto mt-auto flex w-full max-w-3xl items-end justify-between gap-3">
          <p className={`px-3 py-2 transition-opacity duration-150 ease-out ${surface} ${tried[scene] ? "opacity-0" : ""}`} aria-hidden={tried[scene]}>{info.tap}</p>
          {action && (
            <Button variant="secondary" size="lg" className="pointer-events-auto" onClick={() => command({ type: "act", key: action.key })}>
              <RefreshIcon data-icon="inline-start" />
              {action.label}
            </Button>
          )}
        </div>
        <Dock
          ref={dock}
          className={surface}
          settings={main}
          values={values[scene]}
          active={active}
          onActive={(key) => setChosen((all) => ({ ...all, [scene]: key }))}
          onChange={change}
        />
      </div>
    </>
  )
}

createRoot(document.getElementById("root")!).render(<Interface />)
