import type { GL } from "./gl"

type Timer = { TIME_ELAPSED_EXT: number; GPU_DISJOINT_EXT: number }

const EACH_TIMER = 3
const EACH_FENCE = 20
const LOST = 400

/** Measures how long the graphics card works on a frame, and counts the frames that it has not finished. */
export class Clock {
  private timer: Timer | null
  private queries: WebGLQuery[] = []
  private open: WebGLQuery | null = null
  private frames: { sync: WebGLSync; at: number }[] = []
  private count = 0
  private began = 0
  private channel = new MessageChannel()
  private watched: { sync: WebGLSync; from: number } | null = null

  constructor(private gl: GL, private tell: (cost: number) => void) {
    this.timer = gl.getExtension("EXT_disjoint_timer_query_webgl2") as Timer | null
    this.channel.port1.onmessage = () => this.watch()
  }

  /** Whether the card still works on two frames. Another one would only wait in line. */
  get full() {
    const { gl, frames } = this
    const now = performance.now()
    while (frames.length && (now - frames[0].at > LOST || gl.getSyncParameter(frames[0].sync, gl.SYNC_STATUS) === gl.SIGNALED)) gl.deleteSync(frames.shift()!.sync)
    return frames.length >= 2
  }

  begin() {
    const { gl, timer } = this
    this.began = performance.now()
    this.count++
    if (!timer) return
    const disjoint = gl.getParameter(timer.GPU_DISJOINT_EXT) as boolean
    while (this.queries.length && (disjoint || gl.getQueryParameter(this.queries[0], gl.QUERY_RESULT_AVAILABLE))) {
      const query = this.queries.shift()!
      if (!disjoint) this.tell((gl.getQueryParameter(query, gl.QUERY_RESULT) as number) / 1e6)
      gl.deleteQuery(query)
    }
    if (this.count % EACH_TIMER || this.queries.length > 2) return
    this.open = gl.createQuery()
    gl.beginQuery(timer.TIME_ELAPSED_EXT, this.open!)
  }

  end() {
    const { gl, timer } = this
    if (this.open && timer) {
      gl.endQuery(timer.TIME_ELAPSED_EXT)
      this.queries.push(this.open)
      this.open = null
    }
    const sync = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0)
    if (sync) this.frames.push({ sync, at: performance.now() })
    if (!timer && !this.watched && this.count % EACH_FENCE === 0) {
      const own = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0)
      if (own) {
        this.watched = { sync: own, from: this.began }
        this.channel.port2.postMessage(0)
      }
    }
    gl.flush()
  }

  /** Without a timer, asks again and again whether one frame is done. That happens for one frame in twenty. */
  private watch() {
    const { gl, watched } = this
    if (!watched) return
    const cost = performance.now() - watched.from
    const done = gl.getSyncParameter(watched.sync, gl.SYNC_STATUS) === gl.SIGNALED
    if (!done && cost < 150) return this.channel.port2.postMessage(0)
    gl.deleteSync(watched.sync)
    this.watched = null
    this.tell(cost)
  }
}
