import { WebHaptics } from "web-haptics"
import type { Report } from "./engine/messages"

const PATTERNS = {
  hit: [{ duration: 25, intensity: 0.8 }],
  tick: [{ duration: 8, intensity: 0.4 }],
  break: [{ duration: 60, intensity: 1 }, { delay: 30, duration: 25, intensity: 0.7 }, { delay: 40, duration: 15, intensity: 0.4 }],
}

const haptics = new WebHaptics()
let audio: AudioContext | null = null
let out: AudioNode | null = null
let on = true
let last = 0

/** Browsers allow sound only after a touch or a key press, so the page calls this from one. */
export function wake() {
  if (!on) return
  if (!audio) {
    audio = new AudioContext()
    const press = audio.createDynamicsCompressor()
    press.connect(audio.destination)
    out = press
  }
  if (audio.state === "suspended") void audio.resume()
}

export function setFeedback(value: boolean) {
  on = value
  if (on) wake()
  else {
    haptics.cancel()
    void audio?.suspend()
  }
}

export const touch = (kind: keyof typeof PATTERNS) => {
  if (on) void haptics.trigger(PATTERNS[kind])
}

export function play(report: Extract<Report, { type: "sound" }>) {
  if (!on) return
  const now = performance.now()
  if (report.touch === "break" || (report.touch === "tick" && now - last > 90)) {
    last = now
    touch(report.touch)
  }
  if (!audio || !out || audio.state !== "running") return
  const buffer = audio.createBuffer(1, report.samples.length, report.rate)
  buffer.copyToChannel(report.samples, 0)
  const source = audio.createBufferSource()
  const gain = audio.createGain()
  gain.gain.value = Math.min(1, report.strength) * 0.5
  source.buffer = buffer
  source.connect(gain).connect(out)
  source.start()
}
