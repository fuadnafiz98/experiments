import { clamp } from "./math"

const WINDOW = 40

export class Pace {
  scale = 1
  rate = 0
  simulation = 0
  private gaps: number[] = []
  private refresh = 16.7
  private calm = 0
  private ceiling = 1
  private ignore = 8

  skip() {
    this.gaps = []
    this.ignore = 8
  }

  fresh() {
    this.ceiling = 1
    this.calm = 0
    this.skip()
  }

  simulate(spent: number) {
    this.simulation += (spent - this.simulation) * 0.08
  }

  add(gap: number) {
    if (this.ignore > 0) {
      this.ignore--
      return false
    }
    this.gaps.push(gap)
    const struggling = this.gaps.length >= 8 && this.gaps.reduce((sum, x) => sum + x, 0) / this.gaps.length > 36
    if (this.gaps.length < WINDOW && !struggling) return false
    const sorted = this.gaps.toSorted((a, b) => a - b)
    const mean = sorted.reduce((sum, x) => sum + x, 0) / sorted.length
    const usual = sorted[sorted.length >> 1]
    this.gaps = []
    this.rate = 1000 / mean
    this.refresh = clamp(Math.min(this.refresh, usual), 4, 16.7)
    const before = this.scale
    if (mean > this.refresh * 1.22) {
      this.calm = 0
      if (this.scale < this.ceiling) this.ceiling = this.scale
      const wanted = this.scale * clamp(Math.sqrt((this.refresh * 1.05) / mean), 0.62, 0.92)
      this.scale = Math.max(0.4, wanted)
    } else if (++this.calm >= 5 && this.scale < this.ceiling) {
      this.calm = 0
      this.scale = Math.min(this.ceiling, this.scale * 1.1)
    }
    if (this.scale === before) return false
    this.ignore = 6
    return true
  }
}
