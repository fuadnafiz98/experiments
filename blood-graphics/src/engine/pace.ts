type Level = { scale: number; detail: number; scaleCeiling: number; detailCeiling: number }

const WINDOW = 40
const LEAST_DETAIL = 0.25
const LEAST = 0.35
const LAST_RESORT = 0.12
/** Below this scale the picture would lose resolution. That is only worth it when frames take longer than `SLOW`. */
const SHARP = 0.6
const SLOW = 40
/** Loading makes the first seconds of a scene slow, so they say nothing about what the device can keep up with. */
const WARM = 8000
const BUDGET = 0.32
/** Screens that refresh faster than 60 times a second still aim for about 60, so that the picture stays sharp. */
const SHORTEST = 15.5

export class Pace {
  rate = 0
  simulation = 0
  level: Level
  private levels = new Map<string, Level>()
  private gaps: number[] = []
  private refresh = 16.7
  private calm = 0
  private ignore = 8
  private stuck = 0
  private waited = 0
  private patience = 2
  private age = 0
  private before = 0
  private bound = false
  private raised = false
  private tried = false
  /** The lowest scale. It only drops further when nothing else helps, as on a computer without a graphics card. */
  least = LEAST
  private last = 0
  private work = 0
  private from = 0
  /** Fast screens show every picture, or every second one when the device cannot keep up with all of them. */
  private every = 1
  private native = Infinity
  private beat = 16.7
  private heard = 0
  private odd = false
  private rest = 0
  private rests = 8

  private start: { scale: number; detail: number }

  constructor(start = { scale: 1, detail: 1 }) {
    this.start = start
    this.level = this.open()
  }

  private open(): Level {
    return { ...this.start, scaleCeiling: 1, detailCeiling: 1 }
  }

  begin(start: { scale: number; detail: number }) {
    this.start = start
    this.levels.clear()
    this.level = this.open()
  }

  skip(frames = 8) {
    this.gaps = []
    this.ignore = Math.max(this.ignore, frames)
  }

  /** Leaves the next frames out of the measurement, but keeps the frames before them. */
  pause(frames = 2) {
    this.ignore = Math.max(this.ignore, frames)
  }

  /** Whether to draw at this refresh of the screen. */
  turn(now: number) {
    this.beat += (Math.min(50, now - this.heard) - this.beat) * 0.1
    this.heard = now
    if (this.every === 1) return true
    if (this.beat > 12) {
      this.every = 1
      this.native = Infinity
      return true
    }
    this.odd = !this.odd
    return this.odd
  }

  enter(scene: string) {
    const known = this.levels.get(scene) ?? this.open()
    this.levels.set(scene, known)
    this.level = known
    this.simulation = this.work = this.from = 0
    this.calm = this.stuck = this.last = this.waited = 0
    this.patience = 2
    this.age = this.before = 0
    this.bound = this.raised = false
    this.tried = false
    this.least = LEAST
    this.skip()
  }

  /** `spent` is the time of the simulation, and `work` the time of the whole frame on this thread. */
  simulate(spent: number, work = spent) {
    this.simulation += (spent - this.simulation) * 0.08
    this.work += (work - this.work) * 0.08
  }

  add(gap: number) {
    if (this.ignore > 0) {
      this.ignore--
      return false
    }
    this.gaps.push(gap)
    const total = this.gaps.reduce((sum, x) => sum + x, 0)
    const struggling = (this.gaps.length >= 8 && total / this.gaps.length > this.refresh * 2.1) || (this.gaps.length >= 3 && total > 450)
    if (this.gaps.length < WINDOW && !struggling) return false
    const sorted = this.gaps.toSorted((a, b) => a - b)
    const mean = total / sorted.length
    const usual = sorted[sorted.length >> 1]
    this.gaps = []
    this.age += total
    this.rate = 1000 / mean
    this.refresh = Math.max(SHORTEST, Math.min(this.refresh, usual))
    const { level } = this
    const before = level.scale
    const heavy = this.simulation > this.refresh * BUDGET && this.work > mean * 0.5
    this.native = Math.min(this.native, sorted[Math.floor(sorted.length * 0.2)])
    if (this.every === 1 && this.native < 12 && mean > this.native * 1.15 && this.age > 2000) {
      this.every = 2
      this.beat = this.native
      this.rest = 0
      this.rests = Math.min(200, this.rests * 2)
      return false
    }
    if (this.every === 2 && ++this.rest > this.rests && mean < this.refresh * 1.1) this.every = 1
    if (mean > this.refresh * 1.22) {
      this.calm = 0
      this.stuck = this.last && Math.abs(mean - this.last) < this.last * 0.04 && !heavy ? this.stuck + 1 : 0
      this.last = mean
      const spread = sorted[Math.floor(sorted.length * 0.9)] - sorted[Math.floor(sorted.length * 0.1)]
      const limited = usual > 17.5 && usual < 36 && spread < 4 && level.scale >= SHARP
      if (this.stuck >= 3 && limited) {
        this.refresh = usual
        this.stuck = this.last = 0
        Object.assign(level, this.open())
      } else if (this.stuck >= 2 && !limited && !this.bound && this.least === LEAST && this.before > level.scale) {
        this.bound = true
        this.stuck = 0
        level.scale = level.scaleCeiling = this.before
        this.simplify(mean)
      } else if (heavy || this.bound || level.scale <= this.least || (this.stuck >= 2 && !limited)) this.simplify(mean)
      else if (level.scale > SHARP || mean > SLOW) {
        if (this.stuck === 0) this.before = level.scale
        const back = mean < SLOW ? this.from : 0
        if (this.age > WARM || this.raised) level.scaleCeiling = Math.min(level.scaleCeiling, Math.max(this.least, back || level.scale * 0.88))
        if (this.tried) this.patience = Math.min(160, Math.max(16, this.patience * 2))
        this.tried = false
        this.waited = 0
        level.scale = back || Math.max(mean > SLOW ? this.least : SHARP, level.scale * Math.max(mean > 100 ? 0.4 : 0.62, Math.min(0.92, Math.sqrt((this.refresh * 1.05) / mean))))
        this.from = 0
      }
    } else {
      this.last = this.stuck = this.from = 0
      if (this.simulation > this.refresh * BUDGET * 1.3 && this.work > this.refresh * 0.6) this.simplify()
      else if (++this.calm >= 3) {
        this.calm = 0
        if (level.scale < level.scaleCeiling) {
          this.raised = true
          this.from = level.scale
          level.scale = Math.min(level.scaleCeiling, level.scale * 1.2)
        }
        else if (++this.waited >= this.patience && level.scaleCeiling < 1) {
          this.waited = 0
          this.tried = true
          level.scaleCeiling = Math.min(1, level.scaleCeiling * 1.12)
        } else if (level.detail < level.detailCeiling && this.simulation < this.refresh * BUDGET * 0.75)
          level.detail = Math.min(level.detailCeiling, level.detail * 1.15)
      }
    }
    if (level.scale === before) return false
    this.ignore = 6
    return true
  }

  private simplify(mean = 0) {
    const { level } = this
    if (mean > 60 && level.detail <= LEAST_DETAIL && this.least > LAST_RESORT) {
      this.least = LAST_RESORT
      this.stuck = this.last = 0
    }
    level.detailCeiling = Math.min(level.detailCeiling, level.detail)
    level.detail = mean > 100 ? LEAST_DETAIL : Math.max(LEAST_DETAIL, level.detail * 0.75)
  }
}
