import type { Block, Kernel } from "../engine/kernel"

/** How many shapes describe the movement of a part, and how many of them start the search. */
export const MODES = 24
const STARTS = 4
/** Products of numbers in one slice of the factorisation, about 2 ms on a phone. */
const SLICE = 3e6
/** Edges sharper than this stay sharp, as a cosine. */
const CREASE = Math.cos((35 / 180) * Math.PI)
const FACES = [[0, 1, 2, 4, 5, 6], [0, 3, 1, 7, 9, 4], [1, 3, 2, 9, 8, 5], [0, 2, 3, 6, 8, 7]]
/** Four small triangles draw a curved face with six nodes. */
const SMALL = [[0, 3, 5], [3, 1, 4], [5, 4, 2], [3, 4, 5]]

export type Mesh = { places: Float32Array; shares: Float32Array; parts: Uint32Array; held: Uint32Array; loaded: Uint32Array }

export function readMesh(file: ArrayBuffer): Mesh {
  const [nodes, elements, held, loaded] = new Uint32Array(file, 0, 4)
  const places = new Float32Array(file, 32, nodes * 3)
  const shares = new Float32Array(file, 32 + nodes * 12, loaded)
  const rest = new Uint16Array(file, 32 + nodes * 12 + loaded * 4)
  const [a, b] = [elements * 10, elements * 10 + held]
  return { places, shares, parts: Uint32Array.from(rest.subarray(0, a)), held: Uint32Array.from(rest.subarray(a, b)), loaded: Uint32Array.from(rest.subarray(b, b + loaded)) }
}

/** The outside of a part: its nodes, the corners that share a direction, and what is needed to draw it. */
export type Skin = {
  /** The node of the mesh behind every node of the skin. */
  nodes: Uint32Array
  directions: number
  /** Three nodes and three directions for every small triangle. */
  faces: Uint32Array
  /** Node, direction and place in the curved face (0 to 5) for every corner that is drawn. */
  corners: Float32Array
  /** Pairs of nodes of the skin along sharp edges. */
  edges: number[]
}

export function skinOf({ places, parts }: Mesh): Skin {
  const known = new Map<string, number[] | null>()
  for (let e = 0; e < parts.length; e += 10)
    for (const face of FACES) {
      const nodes = face.map((k) => parts[e + k])
      const key = nodes.slice(0, 3).sort((a, b) => a - b).join()
      known.set(key, known.has(key) ? null : [...nodes, e])
    }
  const at = (n: number) => places.subarray(n * 3, n * 3 + 3)
  const faces: { nodes: number[]; normal: number[] }[] = []
  for (const found of known.values()) {
    if (!found) continue
    const [e] = found.splice(6)
    const [a, b, c] = found.map(at)
    const [u, v] = [[0, 1, 2].map((k) => b[k] - a[k]), [0, 1, 2].map((k) => c[k] - a[k])]
    let normal = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]]
    const size = Math.hypot(...normal)
    const middle = [0, 1, 2].map((k) => (places[parts[e] * 3 + k] + places[parts[e + 1] * 3 + k] + places[parts[e + 2] * 3 + k] + places[parts[e + 3] * 3 + k]) / 4)
    const out = normal[0] * (a[0] - middle[0]) + normal[1] * (a[1] - middle[1]) + normal[2] * (a[2] - middle[2]) > 0 ? 1 : -1
    normal = normal.map((value) => (value / size) * out)
    faces.push({ nodes: out > 0 ? found : [found[0], found[2], found[1], found[5], found[4], found[3]], normal })
  }
  const nodes: number[] = []
  const index = new Map<number, number>()
  const groups: { normal: number[]; id: number }[][] = []
  let directions = 0
  const list: number[] = []
  const corners: number[] = []
  const sides = new Map<string, { ends: number[]; normal: number[] }>()
  const edges: number[] = []
  for (const { nodes: six, normal } of faces) {
    const ids = six.map((n) => {
      let id = index.get(n)
      if (id === undefined) {
        index.set(n, (id = nodes.length))
        nodes.push(n)
        groups.push([])
      }
      return id
    })
    const along = ids.map((id) => {
      let group = groups[id].find((other) => other.normal[0] * normal[0] + other.normal[1] * normal[1] + other.normal[2] * normal[2] > CREASE)
      if (!group) groups[id].push((group = { normal, id: directions++ }))
      return group.id
    })
    for (const small of SMALL) {
      list.push(...small.map((k) => ids[k]), ...small.map((k) => along[k]))
      for (const k of small) corners.push(ids[k], along[k], k)
    }
    for (const [a, middle, b] of [[0, 3, 1], [1, 4, 2], [2, 5, 0]]) {
      const key = String(ids[middle])
      const other = sides.get(key)
      if (!other) sides.set(key, { ends: [ids[a], ids[middle], ids[b]], normal })
      else if (other.normal[0] * normal[0] + other.normal[1] * normal[1] + other.normal[2] * normal[2] < CREASE) edges.push(ids[a], ids[middle], ids[middle], ids[b])
    }
  }
  while (nodes.length % 4) nodes.push(nodes[0])
  return { nodes: Uint32Array.from(nodes), directions, faces: Uint32Array.from(list), corners: Float32Array.from(corners), edges }
}

/** Turns a symmetric matrix until only its diagonal is left. Returns the diagonal and the turned axes as rows. */
function axes(matrix: number[][]) {
  const n = matrix.length
  const a = matrix.map((row) => row.slice())
  const v = a.map((_, i) => a.map((_, j) => (i === j ? 1 : 0)))
  for (let round = 0; round < 40; round++) {
    let off = 0
    for (let p = 0; p < n; p++)
      for (let q = p + 1; q < n; q++) {
        if (Math.abs(a[p][q]) < 1e-15 * Math.sqrt(Math.abs(a[p][p] * a[q][q]))) continue
        off++
        const half = (a[q][q] - a[p][p]) / (2 * a[p][q])
        const t = Math.sign(half || 1) / (Math.abs(half) + Math.hypot(half, 1))
        const c = 1 / Math.hypot(t, 1)
        const s = t * c
        for (let k = 0; k < n; k++) {
          const [x, y] = [a[k][p], a[k][q]]
          a[k][p] = c * x - s * y
          a[k][q] = s * x + c * y
        }
        for (const rows of [a, v])
          for (let k = 0; k < n; k++) {
            const [x, y] = [rows[p][k], rows[q][k]]
            rows[p][k] = c * x - s * y
            rows[q][k] = s * x + c * y
          }
      }
    if (!off) break
  }
  const order = a.map((_, i) => i).sort((i, j) => a[i][i] - a[j][j])
  return { values: order.map((i) => a[i][i]), rows: order.map((i) => v[i]) }
}

/**
 * A solid part, solved once for every direction of the load. The answers and the first ways in which the part
 * swings are kept as shapes, so any load and any blow afterwards is a sum of a few shapes.
 * Values are for a stiffness of 1 MPa and a density of 1 t/mm3: movements shrink with the stiffness of the metal, and
 * the squares of the frequencies grow with stiffness over density.
 */
export class Tetra {
  mesh!: Mesh
  skin!: Skin
  /** The square of the angular frequency of every shape. */
  squares: number[] = []
  /** How strongly a load of 1 N in x, y and z drives every shape. */
  drives: number[][] = []
  weight = 0
  done = 0
  highest = 0
  moves!: Block
  facing!: Block
  private modes!: Block
  private much!: Block
  private places!: Block
  private faces!: Block
  private pools = new Map<string, Block>()

  private kernel: Kernel

  constructor(kernel: Kernel) {
    this.kernel = kernel
  }

  private static shared?: Tetra

  /** The scenes share one, because the matrix of a part fills up to 50 MB. */
  static open(kernel: Kernel) {
    return (Tetra.shared ??= new Tetra(kernel))
  }

  /** Memory is kept and used again for the next part. */
  private pool(name: string, count: number, bytes = 4): Block {
    let block = this.pools.get(name)
    if (!block || block.count < count) this.pools.set(name, (block = this.kernel.reserve(Math.ceil(count * (block ? 1.2 : 1.05)), bytes)))
    return { at: block.at, count }
  }

  /** Solves a part in small steps. Each step takes a few ms at most on a computer. */
  *solve(mesh: Mesh, poisson: number): Generator<void> {
    const { kernel } = this
    this.done = 0
    this.mesh = mesh
    const count = mesh.places.length / 3
    const size = count * 3
    const elements = mesh.parts.length / 10
    const skin = skinOf(mesh)
    this.skin = skin
    yield
    const places = this.pool("all places", size)
    const parts = this.pool("parts", elements * 10)
    const slopes = this.pool("slopes", elements * 124, 8)
    const weight = this.pool("weight", count)
    const rows = this.pool("rows", count * 2)
    const held = this.pool("held", count)
    kernel.floats(places).set(mesh.places)
    kernel.words(parts).set(mesh.parts)
    kernel.floats(weight).fill(0)
    kernel.floats(held).fill(0)
    for (const node of mesh.held) kernel.floats(held)[node] = 1
    kernel.call("tetra_shape", places, parts, slopes, weight)
    this.weight = kernel.floats(weight).reduce((sum, value) => sum + value, 0)
    const band = this.pool("band", kernel.call("tetra_envelope", parts, rows) >>> 0)
    this.done = 0.05
    yield
    kernel.call("tetra_assemble", slopes, parts, rows, held, poisson, band)
    yield
    const heavy = Float64Array.from({ length: size }, (_, i) => (kernel.floats(held)[(i / 3) | 0] ? 0 : kernel.floats(weight)[(i / 3) | 0]))
    for (let node = 0; node < count; ) {
      node = kernel.call("tetra_factor", rows, band, node, SLICE)
      this.done = 0.05 + (0.6 * node) / count
      yield
    }
    const [push, shape, left] = ["push", "shape", "left"].map((name) => this.pool(name, size, 8))
    const spare = this.pool("spare", size)
    const loads = [0, 1, 2].map((way) => {
      const load = new Float64Array(size)
      mesh.loaded.forEach((node, i) => (load[node * 3 + way] = mesh.shares[i]))
      return load
    })
    let seed = 7
    const mixed = heavy.map((value) => value * ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5))
    const found: Float64Array[] = []
    const against: Float64Array[] = []
    for (let k = 0; k < MODES; k++) {
      const start = k < 3 ? loads[k] : k < STARTS ? mixed : found[k - STARTS].map((value, i) => value * heavy[i])
      kernel.doubles(push).set(start)
      kernel.call("tetra_answer", slopes, parts, rows, held, band, poisson, push, shape, left, spare, k < 3 ? 3 : 2)
      yield
      const next = kernel.doubles(shape).slice()
      for (let round = 0; round < 2; round++)
        for (const other of found) {
          let sum = 0
          for (let i = 0; i < size; i++) sum += other[i] * heavy[i] * next[i]
          for (let i = 0; i < size; i++) next[i] -= sum * other[i]
        }
      let sum = 0
      for (let i = 0; i < size; i++) sum += next[i] * next[i] * heavy[i]
      const scale = 1 / Math.sqrt(sum)
      for (let i = 0; i < size; i++) next[i] *= scale
      kernel.doubles(shape).set(next)
      kernel.call("tetra_forces", slopes, parts, held, poisson, shape, left)
      found.push(next)
      against.push(kernel.doubles(left).slice())
      this.done = 0.65 + (0.28 * (k + 1)) / MODES
      yield
    }
    const stiff: number[][] = []
    for (const a of found) {
      stiff.push(against.map((b) => {
        let sum = 0
        for (let i = 0; i < size; i++) sum += a[i] * b[i]
        return sum
      }))
      yield
    }
    for (let i = 0; i < MODES; i++) for (let j = 0; j < i; j++) stiff[i][j] = stiff[j][i] = (stiff[i][j] + stiff[j][i]) / 2
    const { values, rows: turned } = axes(stiff)
    this.squares = values
    const nodes = skin.nodes.length
    this.modes = this.pool("modes", MODES * nodes * 9)
    const stress = this.pool("stress", count * 6)
    const met = this.pool("met", count)
    yield
    this.drives = []
    for (let m = 0; m < MODES; m++) {
      const mode = kernel.doubles(shape)
      mode.fill(0)
      turned[m].forEach((share, k) => {
        const other = found[k]
        for (let i = 0; i < size; i++) mode[i] += share * other[i]
      })
      this.drives.push(loads.map((load) => mesh.loaded.reduce((sum, node) => sum + load[node * 3] * mode[node * 3] + load[node * 3 + 1] * mode[node * 3 + 1] + load[node * 3 + 2] * mode[node * 3 + 2], 0)))
      kernel.call("tetra_stress", slopes, parts, poisson, shape, stress, met)
      const [from, to] = [kernel.floats(stress), kernel.floats(this.modes)]
      const all = kernel.doubles(shape)
      skin.nodes.forEach((node, i) => {
        for (let c = 0; c < 3; c++) to[(m * 9 + c) * nodes + i] = all[node * 3 + c]
        for (let c = 0; c < 6; c++) to[(m * 9 + 3 + c) * nodes + i] = from[node * 6 + c]
      })
      this.done = 0.93 + (0.07 * (m + 1)) / MODES
      yield
    }
    this.moves = this.pool("moves", nodes * 4)
    this.much = this.pool("much", MODES)
    this.places = this.pool("places", nodes * 4)
    this.faces = this.pool("faces", skin.faces.length)
    this.facing = this.pool("facing", skin.directions * 4)
    kernel.words(this.faces).set(skin.faces)
    const on = kernel.floats(this.places)
    skin.nodes.forEach((node, i) => on.set(mesh.places.subarray(node * 3, node * 3 + 3), i * 4))
    this.done = 1
  }

  /** How much of every shape a steady force in N takes, for a stiffness of 1. */
  steady(force: readonly number[]) {
    return this.squares.map((square, m) => (this.drives[m][0] * force[0] + this.drives[m][1] * force[1] + this.drives[m][2] * force[2]) / square)
  }

  /** Bends the skin. Returns the highest von Mises stress, for a stiffness of 1. */
  bend(much: ArrayLike<number>) {
    this.kernel.floats(this.much).set(much)
    return (this.highest = this.kernel.call("tetra_mix", this.modes, this.much, this.moves))
  }

  /** Works out the directions of the skin, with the movements enlarged `grow` times. */
  face(grow: number) {
    this.kernel.call("tetra_facing", this.places, this.moves, this.faces, grow, this.facing)
  }

  get normals() {
    return this.kernel.floats(this.facing)
  }

  /** Movement in x, y and z and von Mises stress of every node of the skin. */
  get moved() {
    return this.kernel.floats(this.moves)
  }
}

/** Pairs of places along the sharp edges of a part, before it bends. */
export const outlines = ({ mesh, skin }: Tetra) =>
  Float32Array.from(skin.edges.flatMap((id) => [...mesh.places.subarray(skin.nodes[id] * 3, skin.nodes[id] * 3 + 3)]))

/** Fetches the mesh of a part once. */
export function meshes(files: string[]) {
  const known: (Mesh | "coming" | undefined)[] = []
  return (i: number) => {
    const mesh = known[i]
    if (!mesh) {
      known[i] = "coming"
      fetch(files[i]).then(async (answer) => {
        if (!answer.ok) throw new Error(`The part could not be loaded: ${answer.status}`)
        known[i] = readMesh(await answer.arrayBuffer())
      }).catch(() => setTimeout(() => (known[i] = undefined), 2000))
    }
    return mesh === "coming" ? undefined : mesh
  }
}
