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

type Loop = { samples: Float32Array<ArrayBuffer>; rate: number; gain?: GainNode; filter?: BiquadFilterNode; side?: StereoPannerNode; source?: AudioBufferSourceNode }

const loops = new Map<string, Loop>()
let quiet = 0

/** Plays a sound that repeats, as long as reports keep coming. */
export function repeat({ key, samples, rate, strength, side, tone, pitch }: Extract<Report, { type: "loop" }>) {
  if (samples) loops.set(key, { samples, rate })
  const loop = loops.get(key)
  if (!loop || !on || !audio || !out || audio.state !== "running") return
  const now = audio.currentTime
  if (!loop.gain) {
    const buffer = audio.createBuffer(1, loop.samples.length, loop.rate)
    buffer.copyToChannel(loop.samples, 0)
    const source = audio.createBufferSource()
    source.buffer = buffer
    source.loop = true
    loop.source = source
    loop.gain = audio.createGain()
    loop.gain.gain.value = 0
    loop.filter = audio.createBiquadFilter()
    loop.side = audio.createStereoPanner()
    source.connect(loop.filter).connect(loop.gain).connect(loop.side).connect(out)
    source.start(0, Math.random() * buffer.duration)
  }
  loop.gain.gain.setTargetAtTime(strength, now, 0.09)
  loop.filter!.frequency.setTargetAtTime(tone, now, 0.09)
  loop.source!.playbackRate.setTargetAtTime(pitch, now, 0.09)
  loop.side!.pan.setTargetAtTime(side, now, 0.09)
  clearTimeout(quiet)
  quiet = window.setTimeout(() => {
    for (const { gain } of loops.values()) if (gain && audio) gain.gain.setTargetAtTime(0, audio.currentTime, 0.25)
  }, 900)
}
