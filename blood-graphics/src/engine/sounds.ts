import type { Block, Kernel } from "./kernel"
import type { Report } from "./messages"

const RATE = 44100
const LONGEST = RATE * 2
const LONGEST_LOOP = 200000
/** Loss added by the supports that hold a bar. */
const SUPPORT = 0.0006

/** Works out sounds in Blood and sends them to the page. Each sound is worked out once. */
export class Sounds {
  private room?: Block
  private long?: Block
  private sent = new Set<string>()
  private known = new Map<string, Float32Array<ArrayBuffer>>()

  constructor(private kernel: Kernel, private send: (report: Report) => void) {}

  private make(key: string, seconds: number, fill: (out: Block) => void) {
    let samples = this.known.get(key)
    if (!samples) {
      this.room ??= this.kernel.reserve(LONGEST)
      const out = { at: this.room.at, count: Math.min(LONGEST, Math.round(seconds * RATE)) }
      fill(out)
      samples = this.kernel.floats(out).slice() as Float32Array<ArrayBuffer>
      if (this.known.size > 60) this.known.clear()
      this.known.set(key, samples)
    }
    return samples
  }

  /** A struck bar. */
  ring(pitch: number, loss: number, strength: number, place = 0.12, touch = true) {
    const total = loss + SUPPORT
    const where = Math.round(place * 12) / 12 || 0.03
    const seconds = Math.min(2, Math.max(0.12, 4.5 / (Math.PI * pitch * total)))
    const samples = this.make(`ring ${pitch.toFixed(0)} ${loss} ${where}`, seconds, (out) =>
      this.kernel.call("sound_ring", out, RATE, pitch, total, where, 9000))
    this.send({ type: "sound", samples, rate: RATE, strength, touch: touch ? "hit" : null })
  }

  /** A sound that repeats until it is no longer asked for. `side` is where it is heard, from -1 to 1, and `tone` the highest pitch that passes, in hertz. `pitch` makes it run faster or slower. */
  repeat(key: string, rate: number, seconds: number, fill: (out: Block) => void, strength: number, side = 0, tone = 12000, pitch = 1) {
    let samples: Float32Array<ArrayBuffer> | undefined
    if (!this.sent.has(key)) {
      this.sent.add(key)
      this.long ??= this.kernel.reserve(LONGEST_LOOP)
      const out = { at: this.long.at, count: Math.min(LONGEST_LOOP, Math.round(rate * seconds)) }
      fill(out)
      samples = this.kernel.floats(out).slice() as Float32Array<ArrayBuffer>
    }
    this.send({ type: "loop", key, samples, rate, strength, side, tone, pitch })
  }

  /** Water: `many` bubbles between two pitches in hertz. */
  splash(many: number, low: number, high: number, spread: number, seconds: number, strength: number, touch: "tick" | null = null) {
    const seed = Math.floor(Math.random() * 6)
    const samples = this.make(`splash ${many} ${low} ${high} ${seed}`, seconds, (out) =>
      this.kernel.call("sound_water", out, RATE, many, low, high, spread, 0, seed * 7919))
    this.send({ type: "sound", samples, rate: RATE, strength, touch })
  }

  /** Breaking metal. `tone` is in hertz. */
  crack(tone: number, seconds: number, strength: number, feel: "tick" | "break" | null) {
    const seed = Math.floor(Math.random() * 6)
    const samples = this.make(`crack ${tone} ${seconds} ${seed}`, seconds, (out) =>
      this.kernel.call("sound_crack", out, RATE, tone, seconds, seed * 100000))
    this.send({ type: "sound", samples, rate: RATE, strength, touch: feel })
  }
}
