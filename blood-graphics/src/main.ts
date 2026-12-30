import { play, repeat, touch, wake } from "./feedback"
import address from "./engine/kernels.wasm?url"
import type { Command, Report } from "./engine/messages"
import { SCENES } from "./scenes/catalog"

const canvas = document.getElementById("view") as HTMLCanvasElement
const listeners = new Set<(report: Report) => void>()
let latest: Report | null = null

const receive = (report: Report) => {
  if (report.type === "ready") document.documentElement.dataset.ready = String(Math.round(performance.now()))
  if (report.type === "loop") repeat(report)
  if (report.type === "sound") play(report)
  if (report.type === "failed") latest = report
  for (const listener of listeners) listener(report)
}

export const listen = (listener: (report: Report) => void) => {
  listeners.add(listener)
  if (latest) listener(latest)
  return () => void listeners.delete(listener)
}

/** The scene in the address, such as `/ink`. Older links look like `/#ink`. */
export const sceneInAddress = () => {
  const named = location.hash.slice(1) || location.pathname.split("/")[1].replace(/\.html$/, "")
  return SCENES.find((scene) => scene.id === named)?.id ?? SCENES[0].id
}
const measure = () => ({
  type: "resize" as const, width: innerWidth, height: innerHeight, ratio: Math.min(Math.max(devicePixelRatio, 1.5), 3), native: devicePixelRatio,
  touch: matchMedia("(pointer: coarse)").matches,
})

export const initial = {
  scene: sceneInAddress(),
  playing: !matchMedia("(prefers-reduced-motion: reduce)").matches,
}

const compile = async () => {
  const response = await fetch(address)
  try {
    return await WebAssembly.compileStreaming(response.clone())
  } catch {
    return WebAssembly.compile(await response.arrayBuffer())
  }
}

const buffered: Command[] = []
let post: (value: Command) => void = (value) => void buffered.push(value)
export const command = (value: Command) => post(value)

const compiled = compile()
const start = async () => ({ module: await compiled, scene: initial.scene, size: measure(), playing: initial.playing })

const connect = (next: (value: Command) => void) => {
  buffered.splice(0).forEach(next)
  post = next
}

const onThisThread = async (target: HTMLCanvasElement) => {
  const { launch } = await import("./engine/launch")
  connect(launch({ ...(await start()), canvas: target }, receive))
}

const onWorker = async () => {
  const worker = new Worker(new URL("./engine/worker.ts", import.meta.url), { type: "module" })
  const offscreen = canvas.transferControlToOffscreen()
  worker.addEventListener("message", (event: MessageEvent<Report>) => receive(event.data))
  worker.addEventListener("error", () => {
    const fresh = canvas.cloneNode() as HTMLCanvasElement
    canvas.replaceWith(fresh)
    attach(fresh)
    void onThisThread(fresh)
  }, { once: true })
  worker.postMessage({ type: "start", canvas: offscreen, ...(await start()) }, [offscreen])
  connect((value) => worker.postMessage(value))
}

const run = "transferControlToOffscreen" in canvas ? onWorker() : onThisThread(canvas)
run.catch((error) => receive({ type: "failed", message: error instanceof Error ? error.message : String(error) }))

function attach(target: HTMLCanvasElement) {
  const touches = new Map<number, { x: number; y: number }>()
  let travelled = 0
  const place = (event: PointerEvent, active: boolean) =>
    command({ type: "point", x: (event.clientX / innerWidth) * 2 - 1, y: 1 - (event.clientY / innerHeight) * 2, active })
  const spread = () => {
    const [a, b] = [...touches.values()]
    return Math.hypot(a.x - b.x, a.y - b.y)
  }
  target.addEventListener("pointerdown", (event) => {
    target.setPointerCapture(event.pointerId)
    touches.set(event.pointerId, { x: event.clientX, y: event.clientY })
    travelled = 0
    place(event, true)
    command({ type: "hold", held: true })
  })
  target.addEventListener("pointermove", (event) => {
    place(event, true)
    const touch = touches.get(event.pointerId)
    if (!touch) return
    const dx = event.clientX - touch.x
    const dy = event.clientY - touch.y
    const before = touches.size === 2 ? spread() : 0
    touch.x = event.clientX
    touch.y = event.clientY
    travelled += Math.abs(dx) + Math.abs(dy)
    if (touches.size === 2) command({ type: "zoom", amount: before / Math.max(spread(), 1) })
    else command({ type: "drag", x: dx / innerHeight, y: dy / innerHeight })
  })
  const finish = (event: PointerEvent) => {
    if (!touches.delete(event.pointerId)) return
    if (!touches.size) command({ type: "hold", held: false })
    if (event.type === "pointerup" && travelled < 6 && !touches.size) {
      wake()
      touch("hit")
      command({ type: "click" })
    }
    if (event.pointerType !== "mouse") place(event, false)
  }
  target.addEventListener("pointerup", finish)
  target.addEventListener("pointercancel", finish)
  target.addEventListener("pointerleave", (event) => place(event, false))
  target.addEventListener("wheel", (event) => {
    event.preventDefault()
    const pixels = event.deltaY * (event.deltaMode === 1 ? 16 : 1)
    command({ type: "zoom", amount: Math.exp(Math.max(-80, Math.min(80, pixels)) * 0.0016) })
  }, { passive: false })
  target.addEventListener("keydown", (event) => {
    const turn = { ArrowLeft: [-0.03, 0], ArrowRight: [0.03, 0], ArrowUp: [0, -0.03], ArrowDown: [0, 0.03] }[event.key]
    if (turn) command({ type: "drag", x: turn[0], y: turn[1] })
    else if (event.key === "+" || event.key === "=") command({ type: "zoom", amount: 0.9 })
    else if (event.key === "-") command({ type: "zoom", amount: 1.1 })
    else return
    event.preventDefault()
  })
}

attach(canvas)
addEventListener("contextmenu", (event) => event.preventDefault())
addEventListener("resize", () => command(measure()))
document.addEventListener("visibilitychange", () => command({ type: "visible", visible: !document.hidden }))
void import("./interface")
