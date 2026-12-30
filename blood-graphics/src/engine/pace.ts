/** `scale` says how much the picture may cost: effects, then pixels. `detail` says how much the simulation may cost. */
type Level = { scale: number; detail: number; scaleCeiling: number; detailCeiling: number }

const FRAME = 1000 / 60
const WINDOW = 30
/** Parts of the time between two pictures that the graphics card may use. Between the outer two nothing changes. */
const WANTED = 0.51
const MUCH = 0.66
const LITTLE = 0.37
/** Below this scale the picture would lose sharpness. That is only worth it when the device cannot reach 60 frames. */
const SHARP = 0.6
const LEAST = 0.35
const LAST_RESORT = 0.12
const LEAST_DETAIL = 0.25
const BUDGET = 0.32
/** Loading makes the first seconds of a scene slow, so they do not limit what comes later. */
const WARM = 5000

const middle = (values: number[], at = 0.5) => values.toSorted((a, b) => a - b)[Math.floor((values.length - 1) * at)]

export class Pace {
  rate = 0
  simulation = 0
  /** Milliseconds that the graphics card needs for a frame, or 0 when they are not known. */
  graphics = 0
  level: Level
  private levels = new Map<string, Level>()
  /** Milliseconds between two refreshes of the screen. */
  private period = FRAME
  private beats: number[] = []
  private heard = 0
  private drawn = -1000
  private halved = false
  private debt = 0
  private gaps: number[] = []
  private costs: number[] = []
  private ignore = 8
  private work = 0
  private age = 0
  private calm = 0
  private late = 0
  private helpless = 0
  private from = 0
  private waited = 0
  private patience = 2
  private start: { scale: number; detail: number }

  constructor(start = { scale: 0.75, detail: 1 }) {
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
    this.costs = []
    this.ignore = Math.max(this.ignore, frames)
  }

  /** Leaves the next frames out of the measurement, but keeps the frames before them. */
  pause(frames = 2) {
    this.ignore = Math.max(this.ignore, frames)
  }

  enter(scene: string) {
    const known = this.levels.get(scene) ?? this.open()
    this.levels.set(scene, known)
    this.level = known
    this.simulation = this.work = this.graphics = 0
    this.age = this.calm = this.late = this.helpless = this.from = this.waited = 0
    this.patience = 2
    this.halved = false
    this.skip()
  }

  /** Refreshes of the screen for each picture: about 60 pictures a second, or an even 30 on a device that cannot do more. */
  private get every() {
    return Math.max(1, Math.floor(17.5 / this.period + 0.01)) * (this.halved ? 2 : 1)
  }

  /** Milliseconds between two pictures when all goes well. */
  get target() {
    return this.every * this.period
  }

  /** Whether to draw at this refresh of the screen. When the card is `busy`, the picture waits for the next one. */
  turn(now: number, busy = false) {
    const beat = now - this.heard
    this.heard = now
    if (beat > 2 && beat < 60) this.beats.push(beat)
    if (this.beats.length >= 40) {
      const period = middle(this.beats, 0.3)
      if (period < 24) this.period = Math.abs(period - FRAME) < 0.6 ? FRAME : period
      this.beats = []
    }
    if (busy || now - this.drawn < this.target - this.period / 2) return false
    this.drawn = now
    return true
  }

  /** The time that the scene moves on: whole refreshes, because the screen shows pictures only then. */
  step(gap: number) {
    const step = Math.max(1, Math.round((gap + this.debt) / this.period)) * this.period
    this.debt = Math.max(-this.period, Math.min(this.period, this.debt + gap - step))
    return step
  }

  /** `spent` is the time of the simulation, and `work` the time of the whole frame on this thread. */
  simulate(spent: number, work = spent) {
    this.simulation += (spent - this.simulation) * 0.08
    this.work += (work - this.work) * 0.08
  }

  /** Takes a measured time of the graphics card. */
  measure(cost: number) {
    if (this.ignore === 0 && cost > 0.02 && cost < 2000) this.costs.push(cost)
  }

  /** Takes the time since the last picture, and says whether the size of the picture changes. */
  add(gap: number) {
    if (this.ignore > 0) {
      this.ignore--
      return false
    }
    this.gaps.push(gap)
    const { target, level } = this
    const total = this.gaps.reduce((sum, x) => sum + x, 0)
    const mean = total / this.gaps.length
    const struggling = (this.gaps.length >= 8 && mean > target * 1.8) || total > 450 && this.gaps.length >= 3 && mean > 60
    if (this.gaps.length < WINDOW && !struggling) return false
    this.age += total
    this.rate = 1000 / mean
    if (this.costs.length >= 2) {
      this.graphics = middle(this.costs)
      this.costs = []
    }
    this.gaps = []
    const before = level.scale
    this.decide(mean, mean > target * 1.12)
    if (level.scale === before) return false
    this.costs = []
    this.graphics = 0
    this.ignore = 5
    return true
  }

  private decide(mean: number, late: boolean) {
    const { level, graphics, target } = this
    const thread = this.work > this.target * 0.55 && this.simulation > this.target * BUDGET
    const dear = graphics > MUCH * target
    this.late = late ? this.late + 1 : 0
    if (!late && !dear) return this.improve()
    this.calm = 0
    if (late && thread && !dear) return this.simplify(mean)
    if (late && graphics && graphics < WANTED * target) {
      this.from = 0
      if (this.late >= 3 && this.work > target * 0.4 && this.simulation > target * 0.2) this.simplify(mean)
      return
    }
    const fair = graphics || mean * WANTED
    const hopeless = fair > 0.84 * target || mean > 2.1 * target
    const least = hopeless ? (level.scale <= LEAST * 1.01 && mean > 60 ? LAST_RESORT : LEAST) : SHARP
    if (this.from && mean < target * 2.5) {
      level.scale = level.scaleCeiling = this.from
      this.patience = Math.min(200, Math.max(12, this.patience * 2))
      this.from = this.waited = 0
      return
    }
    this.from = 0
    if (level.scale > least) {
      level.scale = Math.max(least, level.scale * Math.max(mean > 100 ? 0.4 : 0.6, Math.min(0.92, Math.sqrt((WANTED * target) / fair))))
      if (this.age > WARM) level.scaleCeiling = Math.min(level.scaleCeiling, level.scale * 1.05)
      this.helpless = 0
      return
    }
    if (!late) return
    this.simplify(mean)
    if (++this.helpless >= 4 && mean > 20) {
      this.halved = true
      this.helpless = 0
    }
  }

  private improve() {
    const { level, graphics, target } = this
    this.helpless = 0
    if (this.from) this.from = 0
    if (graphics > LITTLE * target || ++this.calm < 2) return
    this.calm = 0
    if (this.halved) {
      if (++this.waited < this.patience * 4 || graphics > WANTED * 0.4 * target) return
      this.halved = false
      this.waited = 0
      this.patience = Math.min(200, this.patience * 2)
    } else if (level.scale < level.scaleCeiling) {
      this.from = level.scale
      level.scale = Math.min(level.scaleCeiling, level.scale * Math.min(1.18, graphics ? Math.sqrt((WANTED * this.target) / graphics) : 1.12))
    } else if (level.detail < level.detailCeiling && this.simulation < this.target * BUDGET * 0.75) {
      level.detail = Math.min(level.detailCeiling, level.detail * 1.15)
    } else if (++this.waited >= this.patience && (level.scaleCeiling < 1 || level.detailCeiling < 1)) {
      this.waited = 0
      level.scaleCeiling = Math.min(1, level.scaleCeiling * 1.12)
      if (this.simulation < target * BUDGET * 0.6) level.detailCeiling = Math.min(1, level.detailCeiling * 1.2)
    }
  }

  private simplify(mean: number) {
    const { level } = this
    level.detailCeiling = Math.min(level.detailCeiling, level.detail)
    level.detail = mean > 100 ? LEAST_DETAIL : Math.max(LEAST_DETAIL, level.detail * 0.75)
  }
}
