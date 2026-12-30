import type { Block, Kernel } from "../engine/kernel"
import { growth, METALS, softening, springing } from "./alloys.ts"

export type Machine = Pick<Kernel, "reserve" | "call" | "floats">

export const PARTS = ["Hole", "Slot", "Notch", "Beam"]
export const [HOLE, SLOT, NOTCH, BEAM] = [0, 1, 2, 3]
/** Half the width and half the height of the plate, the length of the beam and the thickness of both, in mm. */
export const [WIDE, HIGH, LONG, THICK] = [20, 40, 80, 5]
const PLATE = [41, 45]
const BAR = [17, 97]
const MOST = 41 * 45
const ELEMENTS = 40 * 44
/** Elements next to each other share nodes, so a row of the matrix reaches this far. */
const BAND = Math.max(MOST * 2 * (2 * 41 + 4), 17 * 97 * 2 * (2 * 17 + 4))
export const POISSON = 0.33
/** Steps from rest to the furthest movement. */
const STEPS = 80
/** Degrees of one step. */
const WARMER = 8
/** Share of the force that may stay out of balance. Thin soft beams come down to the rounding of 32-bit numbers, so later rounds allow more. */
const CLOSE = 0.0004

/**
 * How many times higher the stress at the edge of the hole is than the mean stress in the metal beside it, from
 * tables for flat bars (Roark's Formulas for Stress and Strain, table 17.1). `share` is the share of the width that is cut away.
 */
export function concentration(part: number, share: number) {
  if (part === NOTCH) return 3.065 - 3.472 * share + 1.009 * share ** 2 + 0.405 * share ** 3
  const ratio = part === SLOT ? 4 : 1
  const root = Math.sqrt(ratio)
  return 1 + 2 * ratio
    + (-0.351 - 0.021 * root - 2.483 * ratio) * share
    + (3.621 - 5.183 * root + 4.494 * ratio) * share ** 2
    + (-2.27 + 5.204 * root - 4.011 * ratio) * share ** 3
}

/** A metal part under load, solved with finite elements in Blood. Holds everything except the drawing. */
export class Solid {
  private nodes: Block
  private held: Block
  private moved: Block
  private past: Block
  private now: Block
  private band: Block
  private push: Block
  private law: Block
  private out: Block
  private nodal: Block
  private tally: Block
  private safe = new Float32Array(0)
  private portion = 1
  private wait = 0
  part = 0
  metal = 0
  /** Share of the width that is cut away, or the height of the beam as a share of the same width. */
  size = 0
  nu = 0
  nv = 0
  /** How far the machine has moved in finished steps, in mm. */
  travel = 0
  /** Newton iterations of the last finished step. */
  rounds = 0
  /** Temperature of the part in finished steps, and the highest one so far. */
  celsius = 20
  private hottest = 20
  private next = 20
  private tried = 0
  private step = 0
  private machine: Machine

  constructor(machine: Machine) {
    this.machine = machine
    this.nodes = machine.reserve(MOST * 2)
    this.held = machine.reserve(MOST * 2)
    this.moved = machine.reserve(MOST * 2)
    this.past = machine.reserve(ELEMENTS * 16)
    this.now = machine.reserve(ELEMENTS * 64)
    this.band = machine.reserve(BAND)
    this.push = machine.reserve(MOST * 2)
    this.law = machine.reserve(8)
    this.out = machine.reserve(4)
    this.nodal = machine.reserve(MOST * 4)
    this.tally = machine.reserve(MOST)
  }

  get count() {
    return this.nu * this.nv
  }

  /** Half the height of the beam, or half the width of the hole. */
  get cut() {
    return WIDE * this.size
  }

  /** The furthest movement of the machine: well beyond the first yielding of strong metal, and beyond the breaking of glass. */
  get furthest() {
    const brittle = !METALS[this.metal].snap
    return this.part === BEAM ? ((brittle ? 0.0005 : 0.0052) * LONG ** 2) / this.cut : brittle ? 0.03 : 0.55
  }

  begin(part: number, metal: number, size: number) {
    Object.assign(this, { part, metal, size, travel: 0, celsius: 20, hottest: 20, next: 20, step: 0, tried: 0, rounds: 0, portion: 1, wait: 0 })
    ;[this.nu, this.nv] = part === BEAM ? BAR : PLATE
    const { machine, cut } = this
    machine.call("solid_mesh", part === BEAM ? 2 : part === NOTCH ? 1 : 0, this.nu, this.nv, cut, part === SLOT ? cut / 4 : cut, this.nodes, this.held)
    for (const block of [this.moved, this.past, this.now, this.out, this.nodal]) machine.floats(block).fill(0)
    this.obey(20)
    machine.floats(this.law)[5] = 0
    this.safe = machine.floats(this.moved).slice()
  }

  /** Yield strength in MPa at the present temperature. */
  get limit() {
    return METALS[this.metal].yield * softening(METALS[this.metal], this.celsius, this.hottest)
  }

  /** Share of the stiffness at room temperature. */
  get spring() {
    return springing(METALS[this.metal], this.celsius)
  }

  /** Glass stays elastic until it breaks. Metals harden in a straight line to their true strength at the start of necking. A beam is free to grow, so its growth is left out. */
  private obey(celsius: number) {
    const metal = METALS[this.metal]
    const { stiffness, yield: limit, peak, stretch, snap } = metal
    const even = (stretch / 100) * 0.7
    const soft = softening(metal, celsius, Math.max(this.hottest, celsius))
    const law = this.machine.floats(this.law)
    law.set([stiffness * 1000 * springing(metal, celsius), POISSON, snap ? limit * soft : 1e6, snap ? ((peak * (1 + even) - limit) / even) * soft : 0, THICK])
    law[7] = this.part === BEAM ? 0 : growth(metal, celsius)
    this.machine.floats(this.out)[3] = 0
  }

  /**
   * Moves the machine towards `goal` and the part towards the temperature `oven` in small steps. Every step takes a few
   * Newton iterations, at most `rounds` in one call. The part is held at its ends, so heat that cannot make it longer pushes on them.
   */
  advance(goal: number, rounds: number, oven = this.celsius) {
    const { machine } = this
    let changed = false
    for (let i = 0; i < rounds; i++) {
      let drive = 0
      if (!this.tried) {
        const most = (this.furthest / STEPS) * this.portion
        drive = Math.max(-most, Math.min(most, goal - this.travel))
        const warmer = Math.max(-WARMER * this.portion, Math.min(WARMER * this.portion, oven - this.celsius))
        const heats = Math.abs(warmer) > 0.2
        if (Math.abs(drive) < this.furthest * 1e-5) {
          if (!heats) break
          drive = 0
        }
        this.next = heats ? this.celsius + warmer : this.celsius
        if (heats) this.obey(this.next)
        this.step = drive
        this.safe = machine.floats(this.moved).slice()
      }
      this.tried++
      machine.floats(this.law)[6] = this.tried > 6 ? CLOSE * 10 : CLOSE
      const miss = machine.call(
        "solid_solve", this.nodes, this.held, this.moved, this.past, this.now, this.band, this.push, this.law, this.out, this.nu, this.nv, drive,
      )
      if (miss === 0) {
        this.travel += this.step
        this.celsius = this.next
        this.hottest = Math.max(this.hottest, this.next)
        if (this.step) machine.floats(this.law)[5] = this.step
        this.rounds = this.tried - 1
        this.tried = 0
        if (this.wait > 0) this.wait--
        else this.portion = Math.min(1, this.portion * 2)
        changed = true
      } else if (this.tried > 14 || !(miss < 1e6)) {
        machine.floats(this.moved).set(this.safe)
        if (this.next !== this.celsius) this.obey(this.celsius)
        this.portion = Math.max(1 / 64, this.portion / 2)
        this.wait = 4
        this.tried = 0
      }
    }
    if (changed && !this.tried) machine.call("solid_gather", this.now, { at: this.nodal.at, count: this.count * 4 }, { at: this.tally.at, count: this.count }, this.nu, this.nv)
    return changed
  }

  /** The force on the whole part in N. The plate is solved for a quarter, so its machine feels twice the force. */
  get force() {
    return this.machine.floats(this.out)[0] * (this.part === BEAM ? 1 : 2)
  }

  /** Share of the metal that is yielding, and the largest plastic strain. */
  get yielding() {
    return this.machine.floats(this.out)[1]
  }

  get strain() {
    return this.machine.floats(this.out)[2]
  }

  get places() {
    return this.machine.floats(this.nodes, this.count * 2)
  }

  get moves() {
    return this.machine.floats(this.moved, this.count * 2)
  }

  /** Four values per node: the stresses along x, along y and in shear, and the plastic strain. */
  get stresses() {
    return this.machine.floats(this.nodal, this.count * 4)
  }

  /** The mean stress in the metal beside the hole, or the stress at the surface of the fixed end of an elastic beam. */
  get nominal() {
    if (this.part === BEAM) return (this.force * LONG * 6) / (THICK * (2 * this.cut) ** 2)
    return this.force / (THICK * 2 * (WIDE - this.cut))
  }

  /** The nodes on the line from the hole to the far side, or through the beam at one beam height from the wall. */
  get section() {
    if (this.part !== BEAM) return Array.from({ length: this.nv }, (_, j) => j * this.nu)
    const column = Math.round((Math.min(LONG / 2, 2 * this.cut) / LONG) * (this.nv - 1))
    return Array.from({ length: this.nu }, (_, i) => column * this.nu + i)
  }
}
