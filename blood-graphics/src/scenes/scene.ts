import type { Camera, Orbit } from "../engine/camera"
import type { Device, Program, Target } from "../engine/gl"
import type { Light } from "../engine/light"
import type { Sounds } from "../engine/sounds"
import type { Kernel } from "../engine/kernel"
import type { Curve } from "../engine/messages"
import type { Vec3 } from "../engine/math"

export type Pointer = { x: number; y: number; active: boolean; held: boolean }

export type Frame = {
  time: number
  dt: number
  width: number
  height: number
  ratio: number
  detail: number
  /** How many effects the device can keep up with, from 0 to 1. */
  rich: number
  camera: Camera
  pointer: Pointer
  tint: Float32Array
  /** Whether the scene shows its own colours, not a palette that was chosen for all scenes. */
  natural: boolean
  noise: WebGLTexture
  output: Target
  light: Light
  settings: Record<string, number>
  backdrop: (glow: number, clean?: boolean) => void
  fadeThen: (action: () => void) => void
  label: (text: string, at: Vec3) => void
  /** Writes a text at a place of the screen, from -1 to 1. */
  note: (text: string, x: number, y: number) => void
  report: (key: string, value: number) => void
  sounds: Sounds
  curve: (curve: Curve) => void
}

export interface Scene {
  orbit: Orbit
  bloom: number
  settle?: number
  grab?: boolean
  /** Whether the scene starts afresh each time it is opened. */
  forgets?: boolean
  /** Whether the scene is made of solid surfaces, whose edges are smoothed with several samples per pixel. */
  surfaces?: boolean
  programs: Program[]
  enter(frame: Frame): void
  /** Frees what is large and only needed while the scene is open. */
  release?(): void
  /** Prepares one more piece of the scene while another one is still on screen, and says whether it did. */
  ahead?(): boolean
  update(frame: Frame): void
  draw(frame: Frame): void
  act?(key: string, frame: Frame): void
  click?(frame: Frame): void
  /** The pointer goes down. This comes before the first drag. */
  press?(frame: Frame): void
}

export type SceneClass = new (device: Device, kernel: Kernel) => Scene
