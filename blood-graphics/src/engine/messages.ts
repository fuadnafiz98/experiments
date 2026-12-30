export type Command =
  | { type: "resize"; width: number; height: number; ratio: number; touch: boolean }
  | { type: "scene"; scene: string }
  | { type: "set"; scene: string; key: string; value: number }
  | { type: "palette"; value: number }
  | { type: "picture"; best: boolean }
  | { type: "act"; key: string }
  | { type: "drag"; x: number; y: number }
  | { type: "hold"; held: boolean }
  | { type: "zoom"; amount: number }
  | { type: "point"; x: number; y: number; active: boolean }
  | { type: "click" }
  | { type: "inset"; top: number; bottom: number }
  | { type: "play"; playing: boolean }
  | { type: "visible"; visible: boolean }

export type Start = {
  type: "start"
  canvas: OffscreenCanvas
  module: WebAssembly.Module
  scene: string
  size: Extract<Command, { type: "resize" }>
  playing: boolean
}

export type Mark = { text: string; x: number; y: number }

export type Curve = { points: number[]; axes: string[]; value: string; note: string; mark?: number }

export type Report =
  | { type: "curve"; curve: Curve | null }
  | { type: "labels"; labels: Mark[] }
  | { type: "sound"; samples: Float32Array<ArrayBuffer>; rate: number; strength: number; touch: "hit" | "tick" | "break" | null }
  | { type: "ready" }
  | { type: "failed"; message: string }
  | { type: "changed"; scene: string; key: string; value: number }
  | { type: "stats"; rate: number; simulation: number; width: number; height: number; detail: number }
