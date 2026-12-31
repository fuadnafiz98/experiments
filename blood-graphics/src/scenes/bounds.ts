/** The middle and the radius of a ball around corners of nine values each. */
export function ball(corners: Float32Array): number[] {
  const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity]
  for (let i = 0; i < corners.length; i += 9)
    for (let k = 0; k < 3; k++) {
      low[k] = Math.min(low[k], corners[i + k])
      high[k] = Math.max(high[k], corners[i + k])
    }
  const middle = low.map((value, k) => (value + high[k]) / 2)
  let wide = 0
  for (let i = 0; i < corners.length; i += 9) wide = Math.max(wide, Math.hypot(corners[i] - middle[0], corners[i + 1] - middle[1], corners[i + 2] - middle[2]))
  return [...middle, wide]
}

/** Whether a ball may show inside the four sides of a view. `frame` places the ball in the world. */
export function inView(matrix: ArrayLike<number>, frame: ArrayLike<number>, [x, y, z, wide]: number[]) {
  const at = [0, 1, 2].map((k) => frame[k] * x + frame[k + 4] * y + frame[k + 8] * z + frame[k + 12])
  const reach = wide * Math.max(...[0, 4, 8].map((k) => Math.hypot(frame[k], frame[k + 1], frame[k + 2])))
  for (const row of [0, 1])
    for (const way of [1, -1]) {
      const side = [0, 4, 8, 12].map((k) => matrix[k + 3] + way * matrix[k + row])
      if (side[0] * at[0] + side[1] * at[1] + side[2] * at[2] + side[3] < -reach * Math.hypot(side[0], side[1], side[2])) return false
    }
  return true
}
