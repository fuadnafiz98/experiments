import { launch } from "./launch"
import type { Command, Start } from "./messages"

let handle: ((command: Command) => void) | null = null

self.addEventListener("message", (event: MessageEvent<Start | Command>) => {
  if (event.data.type === "start") handle = launch(event.data, (report) => self.postMessage(report))
  else handle?.(event.data)
})
