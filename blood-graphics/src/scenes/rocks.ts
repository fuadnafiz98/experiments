/** Boulders as meshes: balls chopped by flat sides and worn by noise. */

export type Rock = { x: number; z: number; low: number; size: [number, number, number]; turn: number; seed: number }

export const ROCKS: Rock[] = [
  { x: 1.05, z: -3.35, low: -0.1, size: [0.62, 0.42, 0.36], turn: 0.55, seed: 3 },
  { x: -2.7, z: -7.2, low: 0.12, size: [0.66, 0.62, 0.5], turn: 0.1, seed: 11 },
  { x: 1.75, z: -10.2, low: 0.05, size: [0.95, 0.78, 0.7], turn: 0.4, seed: 21 },
  { x: 2.85, z: -10.4, low: 0.0, size: [0.8, 0.55, 0.6], turn: -0.3, seed: 25 },
  { x: 4.5, z: -10.9, low: 0.02, size: [1.15, 0.72, 0.7], turn: 0.15, seed: 31 },
  { x: 6.3, z: -10.6, low: -0.05, size: [0.85, 0.5, 0.6], turn: 0.7, seed: 44 },
  { x: -7.6, z: -12.5, low: -0.05, size: [1.3, 0.6, 0.8], turn: 0.2, seed: 52 },
]

const hash = (x: number, y: number, z: number) => {
  const value = Math.sin(x * 127.1 + y * 311.7 + z * 74.7) * 43758.5453
  return value - Math.floor(value)
}

const smooth = (t: number) => t * t * (3 - 2 * t)

function noise(x: number, y: number, z: number) {
  const i = Math.floor(x)
  const j = Math.floor(y)
  const k = Math.floor(z)
  const u = smooth(x - i)
  const v = smooth(y - j)
  const w = smooth(z - k)
  let sum = 0
  for (let a = 0; a < 2; a++)
    for (let b = 0; b < 2; b++)
      for (let c = 0; c < 2; c++) sum += (a ? u : 1 - u) * (b ? v : 1 - v) * (c ? w : 1 - w) * hash(i + a, j + b, k + c)
  return sum
}

/** Corners as place and direction, and the order that draws them. */
export function rocks(list = ROCKS) {
  const grids = list.map((rock) => (rock.z > -5 ? [128, 80] : [64, 40]))
  const total = grids.reduce((sum, [across, up]) => sum + (across + 1) * (up + 1), 0)
  const corners = new Float32Array(total * 6)
  const order = new Uint32Array(grids.reduce((sum, [across, up]) => sum + across * up * 6, 0))
  let first = 0
  let drawn = 0
  list.forEach((rock, which) => {
    const [across, up] = grids[which]
    const wide = across + 1
    const count = wide * (up + 1)
    const places = new Float64Array(count * 3)
    /** Flat sides that chop a ball into a boulder. */
    const sides = new Float64Array(17 * 4)
    for (let k = 0; k < 17; k++) {
      const y = 1 - (2 * (k + 0.5)) / 17
      const turn = k * 2.39996 + hash(k, rock.seed, 1) * 0.9
      const round = Math.sqrt(1 - y * y)
      sides.set([Math.cos(turn) * round, y, Math.sin(turn) * round, 0.78 + 0.3 * hash(rock.seed, k, 2)], k * 4)
    }
    const c = Math.cos(rock.turn)
    const s = Math.sin(rock.turn)
    for (let j = 0; j <= up; j++)
      for (let i = 0; i <= across; i++) {
        const around = ((i % across) / across) * Math.PI * 2
        const over = (j / up) * Math.PI
        const nx = Math.sin(over) * Math.cos(around)
        const ny = Math.cos(over)
        const nz = Math.sin(over) * Math.sin(around)
        const qx = nx * 1.6 + rock.seed
        const qy = ny * 1.6 + rock.seed
        const qz = nz * 1.6 + rock.seed
        let inside = 0
        for (let k = 0; k < 68; k += 4) inside += Math.exp(((nx * sides[k] + ny * sides[k + 1] + nz * sides[k + 2]) / sides[k + 3]) * 20)
        const flat = 20 / Math.log(inside)
        const broad = noise(qx, qy, qz) - 0.5
        const fine = noise(qx * 3.4, qy * 4.6, qz * 3.4) - 0.5
        const grit = noise(qx * 9, qy * 11, qz * 9) - 0.5
        const r = flat * (1 + broad * 0.34 + (Math.abs(fine) - 0.1) * -0.26 + grit * 0.05)
        const x = nx * r * rock.size[0]
        const y = ny * r * rock.size[1]
        const z = nz * r * rock.size[2]
        places.set([rock.x + x * c - z * s, rock.low + y, rock.z + x * s + z * c], (j * wide + i) * 3)
      }
    const lean = new Float64Array(count * 3)
    const face = (p: number, q: number, r: number) => {
      order[drawn++] = first + p
      order[drawn++] = first + q
      order[drawn++] = first + r
      const ex = places[q * 3] - places[p * 3]
      const ey = places[q * 3 + 1] - places[p * 3 + 1]
      const ez = places[q * 3 + 2] - places[p * 3 + 2]
      const fx = places[r * 3] - places[p * 3]
      const fy = places[r * 3 + 1] - places[p * 3 + 1]
      const fz = places[r * 3 + 2] - places[p * 3 + 2]
      const nx = ey * fz - ez * fy
      const ny = ez * fx - ex * fz
      const nz = ex * fy - ey * fx
      for (const at of [p * 3, q * 3, r * 3]) {
        lean[at] += nx
        lean[at + 1] += ny
        lean[at + 2] += nz
      }
    }
    for (let j = 0; j < up; j++)
      for (let i = 0; i < across; i++) {
        const a = j * wide + i
        face(a, a + 1, a + wide)
        face(a + 1, a + wide + 1, a + wide)
      }
    for (let j = 0; j <= up; j++)
      for (let k = 0; k < 3; k++) {
        const a = j * wide * 3 + k
        const b = (j * wide + across) * 3 + k
        lean[a] = lean[b] = lean[a] + lean[b]
      }
    for (let i = 0; i < count; i++) {
      const size = Math.hypot(lean[i * 3], lean[i * 3 + 1], lean[i * 3 + 2]) || 1
      for (let k = 0; k < 3; k++) {
        corners[(first + i) * 6 + k] = places[i * 3 + k]
        corners[(first + i) * 6 + 3 + k] = lean[i * 3 + k] / size
      }
    }
    first += count
  })
  return { corners, order }
}
