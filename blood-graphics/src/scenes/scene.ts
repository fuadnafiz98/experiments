import type { Camera, Orbit } from "../engine/camera"
import type { Device, Program, Target } from "../engine/gl"
import type { Light } from "../engine/light"
import type { Sounds } from "../engine/sounds"
import type { Kernel } from "../engine/kernel"
import type { Curve } from "../engine/messages"
import type { Vec3 } from "../engine/math"

export type Pointer = { x: number; y: number; active: boolean }

export type Frame = {
  time: number
  dt: number
  width: number
  height: number
  ratio: number
  detail: number
  camera: Camera
  pointer: Pointer
  tint: Float32Array
  noise: WebGLTexture
  output: Target
  light: Light
  settings: Record<string, number>
  backdrop: (glow: number, clean?: boolean) => void
  fadeThen: (action: () => void) => void
  label: (text: string, at: Vec3) => void
  report: (key: string, value: number) => void
  sounds: Sounds
  curve: (curve: Curve) => void
}

export interface Scene {
  orbit: Orbit
  bloom: number
  settle?: number
  grab?: boolean
  /** Whether the scene is made of solid surfaces, whose edges are smoothed with several samples per pixel. */
  surfaces?: boolean
  programs: Program[]
  enter(): void
  update(frame: Frame): void
  draw(frame: Frame): void
  act?(key: string, frame: Frame): void
  click?(frame: Frame): void
}

export type SceneClass = new (device: Device, kernel: Kernel) => Scene
