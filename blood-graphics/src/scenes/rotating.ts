import type { Block, Kernel } from "../engine/kernel"

export const NODES = 17
/** Length of the shaft in m, and its width. */
export const LONG = 0.8
export const THICK = 0.03
export const DISC = { radius: 0.1, thick: 0.02 }
const DENSITY = 7850
const STIFFNESS = 210e9
/** Nodes with a bearing. */
export const HELD = [1, 15]
export const PLACES = [[8], [5, 11], [4, 8, 12]]
export const DISC_MASS = DENSITY * Math.PI * DISC.radius ** 2 * DISC.thick

export const BEND = (STIFFNESS * Math.PI * THICK ** 4) / 64
export const HEAVY = (DENSITY * Math.PI * THICK ** 2) / 4

export type Shaft = { discs: number[]; weights: [number, number][]; stiff: number; damping: number; held?: number[] }

/** Works out how a shaft with discs shakes. Weights are in kg m, stiffness in N/m and damping in N s/m. */
export class Rotating {
  parts: Block
  private out: Block
  private kernel: Kernel

  constructor(kernel: Kernel) {
    this.kernel = kernel
    this.parts = kernel.reserve(NODES * 6)
    this.out = kernel.reserve(NODES * 4)
  }

  load({ discs, weights, stiff, damping, held = HELD }: Shaft) {
    const parts = this.kernel.floats(this.parts).fill(0)
    for (const node of held) parts.set([stiff, damping], node * 6 + 2)
    discs.forEach((node, i) => {
      parts[node * 6] = DISC_MASS
      parts[node * 6 + 1] = -(DISC_MASS * DISC.radius ** 2) / 4 + (DISC_MASS * DISC.thick ** 2) / 12
      parts.set(weights[i], node * 6 + 4)
    })
  }

  /** Movement of every node in m and its lean, each as a real and an imaginary part. */
  at(rpm: number) {
    this.kernel.call("rotor_answer", this.parts, BEND, HEAVY, LONG / (NODES - 1), (rpm * Math.PI) / 30, this.out)
    return this.kernel.floats(this.out)
  }

  /** The widest movement of any place on the shaft in µm. */
  widest(rpm: number) {
    const out = this.at(rpm)
    let most = 0
    for (let n = 0; n < NODES; n++) most = Math.max(most, Math.hypot(out[n * 4], out[n * 4 + 1]))
    return most * 1e6
  }
}
