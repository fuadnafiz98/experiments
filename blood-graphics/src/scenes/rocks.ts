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
  const [i, j, k] = [Math.floor(x), Math.floor(y), Math.floor(z)]
  const [u, v, w] = [smooth(x - i), smooth(y - j), smooth(z - k)]
  let sum = 0
  for (const a of [0, 1])
    for (const b of [0, 1])
      for (const c of [0, 1]) sum += (a ? u : 1 - u) * (b ? v : 1 - v) * (c ? w : 1 - w) * hash(i + a, j + b, k + c)
  return sum
}

/** Corners as place and direction, and the order that draws them. */
export function rocks(list = ROCKS) {
  const corners: number[] = []
  const order: number[] = []
  for (const rock of list) {
    const [across, up] = rock.z > -5 ? [128, 80] : [64, 40]
    const first = corners.length / 6
    const places: number[][] = []
    /** Flat sides that chop a ball into a boulder. */
    const sides = Array.from({ length: 17 }, (_, k) => {
      const y = 1 - (2 * (k + 0.5)) / 17
      const turn = k * 2.39996 + hash(k, rock.seed, 1) * 0.9
      const wide = Math.sqrt(1 - y * y)
      return [Math.cos(turn) * wide, y, Math.sin(turn) * wide, 0.78 + 0.3 * hash(rock.seed, k, 2)]
    })
    for (let j = 0; j <= up; j++)
      for (let i = 0; i <= across; i++) {
        const around = ((i % across) / across) * Math.PI * 2
        const over = (j / up) * Math.PI
        const n = [Math.sin(over) * Math.cos(around), Math.cos(over), Math.sin(over) * Math.sin(around)]
        const q = n.map((value) => value * 1.6 + rock.seed)
        let inside = 0
        for (const [px, py, pz, far] of sides) inside += Math.exp(((n[0] * px + n[1] * py + n[2] * pz) / far) * 20)
        const flat = 20 / Math.log(inside)
        const broad = noise(q[0], q[1], q[2]) - 0.5
        const fine = noise(q[0] * 3.4, q[1] * 4.6, q[2] * 3.4) - 0.5
        const grit = noise(q[0] * 9, q[1] * 11, q[2] * 9) - 0.5
        const r = flat * (1 + broad * 0.34 + (Math.abs(fine) - 0.1) * -0.26 + grit * 0.05)
        const [x, y, z] = n.map((value, k) => value * r * rock.size[k])
        const [c, s] = [Math.cos(rock.turn), Math.sin(rock.turn)]
        places.push([rock.x + x * c - z * s, rock.low + y, rock.z + x * s + z * c])
      }
    const lean = places.map(() => [0, 0, 0])
    const wide = across + 1
    for (let j = 0; j < up; j++)
      for (let i = 0; i < across; i++) {
        const a = j * wide + i
        for (const [p, q, r] of [[a, a + 1, a + wide], [a + 1, a + wide + 1, a + wide]]) {
          order.push(first + p, first + q, first + r)
          const [P, Q, R] = [places[p], places[q], places[r]]
          const e = Q.map((value, k) => value - P[k])
          const f = R.map((value, k) => value - P[k])
          const n = [e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0]]
          for (const at of [p, q, r]) for (const k of [0, 1, 2]) lean[at][k] += n[k]
        }
      }
    for (let j = 0; j <= up; j++) {
      const [a, b] = [j * wide, j * wide + across]
      const sum = lean[a].map((value, k) => value + lean[b][k])
      lean[a] = sum
      lean[b] = sum
    }
    places.forEach((place, i) => {
      const size = Math.hypot(...lean[i]) || 1
      corners.push(...place, ...lean[i].map((value) => value / size))
    })
  }
  return { corners: new Float32Array(corners), order: new Uint32Array(order) }
}
