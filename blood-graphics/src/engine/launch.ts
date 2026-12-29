import { Engine } from "./engine"
import { Kernel } from "./kernel"
import type { Command, Report, Start } from "./messages"

export function launch(start: Omit<Start, "canvas" | "type"> & { canvas: OffscreenCanvas | HTMLCanvasElement }, send: (report: Report) => void) {
  const waiting: Command[] = []
  let engine: Engine | null = null
  Kernel.load(start.module)
    .then((kernel) => {
      engine = new Engine(start.canvas, kernel, send)
      engine.handle(start.size)
      engine.handle({ type: "play", playing: start.playing })
      for (const command of waiting) engine.handle(command)
      const last = waiting.findLast((command) => command.type === "scene")
      engine.start(last?.type === "scene" ? last.scene : start.scene)
    })
    .catch((error) => send({ type: "failed", message: error instanceof Error ? error.message : String(error) }))
  return (command: Command) => (engine ? engine.handle(command) : void waiting.push(command))
}
