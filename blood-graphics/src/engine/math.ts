export type Vec3 = [number, number, number]

export const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

export const cross = (a: Vec3, b: Vec3): Vec3 => [
  a[1] * b[2] - a[2] * b[1],
  a[2] * b[0] - a[0] * b[2],
  a[0] * b[1] - a[1] * b[0],
]

export const normalize = (a: Vec3): Vec3 => {
  const n = Math.hypot(...a) || 1
  return [a[0] / n, a[1] / n, a[2] / n]
}

export const clamp = (x: number, low: number, high: number) => Math.min(Math.max(x, low), high)

export const mix = (a: number, b: number, t: number) => a + (b - a) * t

export function multiply(a: Float32Array, b: Float32Array) {
  const out = new Float32Array(16)
  for (let column = 0; column < 4; column++)
    for (let row = 0; row < 4; row++)
      for (let k = 0; k < 4; k++) out[column * 4 + row] += a[k * 4 + row] * b[column * 4 + k]
  return out
}

export function perspective(tangent: number, aspect: number, near: number, far: number) {
  const out = new Float32Array(16)
  out[0] = 1 / (tangent * aspect)
  out[5] = 1 / tangent
  out[10] = (far + near) / (near - far)
  out[11] = -1
  out[14] = (2 * far * near) / (near - far)
  return out
}

export function viewFrom(right: Vec3, up: Vec3, back: Vec3, eye: Vec3) {
  return new Float32Array([
    right[0], up[0], back[0], 0,
    right[1], up[1], back[1], 0,
    right[2], up[2], back[2], 0,
    -dot(right, eye), -dot(up, eye), -dot(back, eye), 1,
  ])
}
