import { MODES, type Tetra } from "./tetra.ts"

/** Steel of the stop: stiffness in MPa, density in t/mm3 and ratio of side strain. */
export const STEEL = { stiffness: 206000, density: 7.85e-9, poisson: 0.3 }
/** What stands between the parcel and the stop, with its stiffness in N/mm. Urethane is 6 mm thick with 50 MPa on 40 by 16 mm. */
export const BUMPERS = [{ name: "Steel", stiff: 1e5, loss: 0 }, { name: "Urethane", stiff: (50 * 40 * 16) / 6, loss: 0.08 }]
/** Time between two kept moments, in s. */
export const TICK = 1e-5
const STEP = 4e-7
const EVERY = Math.round(TICK / STEP)
const DAMPING = 0.01

export type Crash = {
  /** Force on the stop in N, place of the parcel in mm and the shares of all shapes, for every moment. */
  force: number[]; parcel: number[]; shares: Float32Array[]
  /** When the parcel leaves the stop for good, in s, and the largest force. */
  end: number; most: number
  /** Highest stress in the rods and in the stop at every fourth moment, filled in later. */
  rods: number[]; top: number[]
}

/**
 * Lets a stiff parcel run into the stop. The stop moves as a sum of its shapes, and each of them swings by itself.
 * The parcel only pushes while it touches. `speed` is in m/min and `weight` in kg.
 */
export function crash(tetra: Tetra, speed: number, weight: number, bumper: number): Crash {
  const { stiff, loss } = BUMPERS[bumper]
  const { stiffness, density } = STEEL
  const squares = tetra.squares.map((square) => (square * stiffness) / density)
  const drives = tetra.drives.map((drive) => drive[2])
  const q = new Float64Array(MODES)
  const v = new Float64Array(MODES)
  const slow = squares.map((square) => 1 / (1 + 2 * DAMPING * Math.sqrt(square) * STEP))
  const mass = weight * 1e-3
  let place = 0
  let pace = (speed * 1000) / 60
  const out: Crash = { force: [], parcel: [], shares: [], end: 0, most: 0, rods: [], top: [] }
  const rub = loss * 2 * Math.sqrt(stiff * mass)
  for (let step = 0; step < 60000; step++) {
    let [there, going] = [0, 0]
    for (let m = 0; m < MODES; m++) {
      there += q[m] * drives[m]
      going += v[m] * drives[m]
    }
    const gap = place - there
    const force = gap > 0 ? Math.max(0, stiff * gap + rub * (pace - going)) : 0
    if (step % EVERY === 0) {
      out.force.push(force)
      out.parcel.push(place)
      out.shares.push(Float32Array.from(q))
      if (step * STEP > out.end + 0.0012) break
    }
    if (force > 0) out.end = step * STEP
    out.most = Math.max(out.most, force)
    pace -= (force / mass) * STEP
    place += pace * STEP
    for (let m = 0; m < MODES; m++) {
      v[m] = (v[m] + ((force * drives[m]) / density - squares[m] * q[m]) * STEP) * slow[m]
      q[m] += v[m] * STEP
    }
  }
  return out
}
