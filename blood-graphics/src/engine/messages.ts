export type Command =
  | { type: "resize"; width: number; height: number; ratio: number; native: number; touch: boolean }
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
  | { type: "rest"; resting: boolean }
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

/** A chart. `also` holds lines to compare with, `dots` named points, and `equal` gives both axes the same scale. */
export type Curve = {
  points: number[]
  axes: string[]
  value: string
  note: string
  mark?: number
  /** The result in a few plain words. It takes the place of the value. */
  status?: string
  /** One sentence that explains the chart. */
  about?: string
  /** What to try next. */
  tip?: string
  also?: { name: string; points: number[] }[]
  dots?: { name: string; x: number; y: number; chosen: boolean }[]
  equal?: boolean
  /** Values to rank, shown instead of a line. */
  bars?: { name: string; value: number; chosen: boolean }[]
  /** What the instruments show for a setting, which follows the setting with a delay. */
  readings?: Record<string, string>
  colors?: { stops: string[]; low: string; high: string }
}

export type Report =
  | { type: "curve"; curve: Curve | null }
  | { type: "labels"; labels: Mark[] }
  /** A sound that repeats. It comes with samples the first time and goes quiet by itself when no more reports arrive. */
  | { type: "loop"; key: string; samples?: Float32Array<ArrayBuffer>; rate: number; strength: number; side: number; tone: number; pitch: number }
  | { type: "sound"; samples: Float32Array<ArrayBuffer>; rate: number; strength: number; touch: "hit" | "tick" | "break" | null }
  | { type: "ready" }
  | { type: "failed"; message: string }
  | { type: "changed"; scene: string; key: string; value: number }
  | { type: "stats"; rate: number; simulation: number; graphics: number; width: number; height: number; detail: number }
