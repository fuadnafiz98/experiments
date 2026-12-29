import { columns, goals, lines } from './goals.js'

const cursorMs = 180
const clock = () => performance.timeOrigin + performance.now()
export const samples = { cursor: [], paint: [] }
export const totals = { open: 0, received: 0 }

function encodeCursor(user, x, y) {
  const view = new DataView(new ArrayBuffer(15))
  view.setUint8(0, 1)
  view.setUint16(1, user)
  view.setUint16(3, x * 65535)
  view.setUint16(5, y * 65535)
  view.setFloat64(7, clock())
  return view.buffer
}

export class Screen {
  constructor(person, edge, commit) {
    this.person = person
    this.commit = commit
    this.cells = Uint8Array.from(person.cells)
    this.peers = new Map()
    this.goal = person.goal
    this.x = Math.random()
    this.y = Math.random()
    this.manual = 0
    this.dirty = true
    this.flash = new Map()
    this.pickTarget()
    this.socket = new WebSocket(`${edge}/live?t=${person.live}`)
    this.socket.binaryType = 'arraybuffer'
    this.socket.onopen = () => {
      totals.open++
      this.timer = setInterval(() => this.step(), cursorMs + Math.random() * 10)
    }
    this.socket.onclose = () => {
      clearInterval(this.timer)
      totals.open--
      this.offline = true
      this.dirty = true
    }
    this.socket.onmessage = event => this.receive(new DataView(event.data))
  }
  receive(view) {
    totals.received++
    const type = view.getUint8(0)
    const user = view.getUint16(1)
    if (type === 1) {
      const x = view.getUint16(3) / 65535
      const y = view.getUint16(5) / 65535
      const peer = this.peers.get(user) ?? { x, y }
      this.peers.set(user, { ...peer, toX: x, toY: y })
      if (Math.random() < 0.05) samples.cursor.push(clock() - view.getFloat64(7))
    } else {
      const cell = view.getUint8(3)
      this.cells[cell] = view.getUint8(4)
      this.flash.set(cell, performance.now())
      samples.paint.push(clock() - view.getFloat64(5))
      if (goals[this.goal].every((ink, i) => ink === this.cells[i])) this.goal = (this.goal + 1) % goals.length
    }
    this.dirty = true
  }
  pickTarget() {
    const wrong = []
    goals[this.goal].forEach((ink, i) => { if (ink !== this.cells[i]) wrong.push(i) })
    const cell = wrong.length ? wrong[Math.floor(Math.random() * wrong.length)] : Math.floor(Math.random() * 160)
    this.target = { cell, x: (cell % columns + 0.5) / columns, y: (Math.floor(cell / columns) + 0.5) / lines, wait: Math.random() * 12 }
  }
  step() {
    if (performance.now() - this.manual < 2500) return
    const { target } = this
    const dx = target.x - this.x
    const dy = target.y - this.y
    const distance = Math.hypot(dx, dy)
    if (distance > 0.03) {
      const stride = Math.min(1, 0.1 / distance)
      this.x += dx * stride + (Math.random() - 0.5) * 0.02
      this.y += dy * stride + (Math.random() - 0.5) * 0.02
    } else if (target.wait-- <= 0) {
      const ink = goals[this.goal][target.cell]
      if (this.cells[target.cell] !== ink) this.paint(target.cell, ink)
      this.pickTarget()
    }
    this.move(this.x, this.y)
  }
  move(x, y) {
    this.x = Math.min(1, Math.max(0, x))
    this.y = Math.min(1, Math.max(0, y))
    if (this.socket.readyState === 1) this.socket.send(encodeCursor(this.person.id, this.x, this.y))
    this.dirty = true
  }
  paint(cell, ink) {
    this.commit(this.person.id, cell, ink, clock())
  }
  point(event, pressed) {
    const box = event.currentTarget.getBoundingClientRect()
    const x = (event.clientX - box.left) / box.width
    const y = (event.clientY - box.top) / box.height
    const now = performance.now()
    if (pressed || now - this.manual > 33) {
      this.manual = now
      this.move(x, y)
    }
    if (pressed) {
      const cell = Math.min(columns - 1, Math.floor(this.x * columns)) + columns * Math.min(lines - 1, Math.floor(this.y * lines))
      if (this.last !== cell) this.paint(cell, 3)
      this.last = cell
    }
  }
  draw(canvas, tones) {
    if (!this.dirty) return
    this.dirty = false
    const { width, height } = canvas
    const g = canvas.getContext('2d')
    const w = width / columns
    const h = height / lines
    g.fillStyle = tones.surface
    g.fillRect(0, 0, width, height)
    this.cells.forEach((ink, i) => {
      if (!ink) return
      g.fillStyle = tones.inks[ink]
      g.fillRect(Math.floor(i % columns * w), Math.floor(Math.floor(i / columns) * h), Math.ceil(w) - 1, Math.ceil(h) - 1)
    })
    const now = performance.now()
    for (const [cell, at] of this.flash) {
      if (now - at > 400) { this.flash.delete(cell); continue }
      g.strokeStyle = tones.live
      g.lineWidth = Math.max(1, width / 160)
      g.strokeRect(cell % columns * w, Math.floor(cell / columns) * h, w, h)
      this.dirty = true
    }
    const size = Math.max(5, width / 22)
    const arrow = (x, y, fill) => {
      g.beginPath()
      g.moveTo(x, y)
      g.lineTo(x, y + size)
      g.lineTo(x + size * 0.28, y + size * 0.74)
      g.lineTo(x + size * 0.72, y + size * 0.72)
      g.closePath()
      g.fillStyle = fill
      g.fill()
      g.strokeStyle = tones.surface
      g.lineWidth = 1
      g.stroke()
    }
    for (const [user, peer] of this.peers) {
      if (user === this.person.id) continue
      peer.x += (peer.toX - peer.x) * 0.3
      peer.y += (peer.toY - peer.y) * 0.3
      if (Math.abs(peer.toX - peer.x) + Math.abs(peer.toY - peer.y) > 0.004) this.dirty = true
      arrow(peer.x * width, peer.y * height, tones.peer)
    }
    this.shownX = (this.shownX ?? this.x) + (this.x - (this.shownX ?? this.x)) * 0.4
    this.shownY = (this.shownY ?? this.y) + (this.y - (this.shownY ?? this.y)) * 0.4
    arrow(this.shownX * width, this.shownY * height, tones.live)
    if (this.offline) {
      g.globalAlpha = 0.7
      g.fillStyle = tones.surface
      g.fillRect(0, 0, width, height)
      g.globalAlpha = 1
    }
  }
}
