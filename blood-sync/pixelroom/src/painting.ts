import { HEIGHT, WIDTH } from './art'

export type Cell = { index: number; before: number; after: number }
export type Point = { x: number; y: number }

export function drawLine(from: Point, to: Point, visit: (x: number, y: number) => void) {
  let { x, y } = from
  const dx = Math.abs(to.x - x)
  const dy = -Math.abs(to.y - y)
  const sx = x < to.x ? 1 : -1
  const sy = y < to.y ? 1 : -1
  let error = dx + dy
  for (;;) {
    visit(x, y)
    if (x === to.x && y === to.y) break
    const next = error * 2
    if (next >= dy) { error += dy; x += sx }
    if (next <= dx) { error += dx; y += sy }
  }
}

export function flood(pixels: Int32Array, point: Point, after: number) {
  const start = point.y * WIDTH + point.x
  const before = pixels[start]
  if (before === after) return []
  const visited = new Uint8Array(pixels.length)
  const work = [start]
  const changes: Cell[] = []
  function enqueue(index: number) {
    if (!visited[index] && pixels[index] === before) {
      visited[index] = 1
      work.push(index)
    }
  }
  visited[start] = 1
  while (work.length) {
    const index = work.pop()!
    changes.push({ index, before, after })
    if (index % WIDTH > 0) enqueue(index - 1)
    if (index % WIDTH < WIDTH - 1) enqueue(index + 1)
    if (index >= WIDTH) enqueue(index - WIDTH)
    if (index < (HEIGHT - 1) * WIDTH) enqueue(index + WIDTH)
  }
  return changes
}

export function raster(canvas: HTMLCanvasElement, pixels: Int32Array) {
  const context = canvas.getContext('2d')
  if (!context) return
  const image = context.createImageData(WIDTH, HEIGHT)
  for (let i = 0; i < pixels.length; i++) {
    const color = pixels[i]
    if (color < 0) continue
    const offset = i * 4
    image.data[offset] = color >>> 16
    image.data[offset + 1] = (color >>> 8) & 255
    image.data[offset + 2] = color & 255
    image.data[offset + 3] = 255
  }
  context.putImageData(image, 0, 0)
}
