import { spawn, fork } from 'node:child_process'
import { once } from 'node:events'
import { mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { chromium } from 'playwright-core'
import { WebSocket } from 'ws'
import { initial, reduce, schema } from './pulse-rules.mjs'

const self = fileURLToPath(import.meta.url)
const range = (values, part) => values.sort((a, b) => a - b)[Math.min(values.length - 1, Math.floor(values.length * part))]

// Every visitor keeps its own copy, as the browser does, so wrong or missing edits show up in its totals.
export class Visitor {
  constructor(base, cookie, watching, report) {
    Object.assign(this, { cookie, watching, report, state: initial, cursor: 0n, ahead: new Map(), waiting: new Map(), next: 0, began: performance.now() })
    this.name = 'v' + Math.random().toString(36).slice(2, 10)
    this.socket = new WebSocket(base.replace('http', 'ws') + '/pulse/world', { headers: { Cookie: cookie, Origin: base }, perMessageDeflate: false })
    this.socket.on('error', () => {})
    this.socket.on('message', data => this.receive(data))
    this.closed = once(this.socket, 'close').catch(() => {}).then(() => { if (!this.leaving) report.dropped++ })
  }
  send(body) { this.socket.send(JSON.stringify({ v: 1, room: 'world', g: this.g, ...body })) }
  apply(seq, data) {
    const now = this.watching && Date.now()
    this.ahead.set(seq, data)
    for (let next; (next = this.ahead.get(this.cursor + 1n)) !== undefined;) {
      this.ahead.delete(++this.cursor)
      const { id, action } = JSON.parse(Buffer.from(next, 'base64'))
      this.state = reduce(this.state, action)
      const sent = Number(id.split('_')[1])
      if (now && sent && this.ready) this.report.delays.push(now - sent)
    }
    if (this.ahead.size) this.pull()
  }
  pull() {
    if (this.asked) return
    this.asked = true
    this.send({ op: 'pull', id: 'p' + this.next++, after: String(this.cursor), schema })
  }
  receive(data) {
    this.report.bytes += data.length
    const frame = JSON.parse(data)
    if (frame.op === 'hello') { this.g = frame.g; this.send({ op: 'watch' }); this.pull() }
    else if (frame.op === 'stage') {
      if (frame.people) this.people = frame.people
      if (this.watching) { const now = performance.now(); if (this.staged) this.report.gaps.push(now - this.staged); this.staged = now }
    } else if (frame.op === 'event') { if (BigInt(frame.next) > this.cursor) this.apply(BigInt(frame.next), frame.data) }
    else if (frame.op === 'page') {
      this.asked = false
      if (BigInt(frame.next) > this.cursor) {
        if (frame.state) { this.state = frame.state; this.cursor = BigInt(frame.next) }
        else {
          const skip = Number(this.cursor - BigInt(frame.after))
          frame.deltas.slice(skip).forEach((data, i) => this.ahead.set(this.cursor + BigInt(i + 1), data))
          const first = this.ahead.get(this.cursor + 1n)
          if (first) this.apply(this.cursor + 1n, first)
        }
      }
      for (const seq of this.ahead.keys()) if (seq <= this.cursor) this.ahead.delete(seq)
      this.send({ op: 'applied', next: frame.next })
      if (frame.next !== frame.head || this.ahead.size) this.pull()
      if (!this.ready) { this.ready = true; this.report.joins.push(performance.now() - this.began) }
    } else if (frame.op === 'ack' || frame.op === 'acks') { this.report.saved += (frame.seqs ?? [1]).length; this.busy = false }
    else if (frame.op === 'error') {
      if (frame.id.startsWith('p')) { this.asked = false; setTimeout(() => { if (this.socket.readyState === 1) this.pull() }, 200); return }
      this.report.refused++
      setTimeout(() => { if (this.socket.readyState === 1) this.send(this.last) }, 200)
    }
  }
  tap(count) {
    if (!this.ready || this.busy || this.socket.readyState !== 1) return false
    const edits = Array.from({ length: count }, () => {
      const id = `${this.name}-${this.next++}_${Date.now()}`
      return { id, data: Buffer.from(JSON.stringify({ id, action: { vote: this.next % 4 } })).toString('base64') }
    })
    this.busy = true
    this.report.sent += count
    this.last = { op: 'push', ...edits[0], ...count > 1 && { more: edits.slice(1) } }
    this.send(this.last)
    return true
  }
  async leave() { while (this.busy && this.socket.readyState === 1) await sleep(5); this.leaving = true; this.socket.close(); await this.closed }
}

if (process.argv[1] !== self) {
  // Imported for its visitors.
} else if (process.argv[2] === 'bots') {
  const { base, people, churn, taps, seconds, cookies } = (await once(process, 'message'))[0]
  const report = { bytes: 0, delays: [], gaps: [], joins: [], sent: 0, saved: 0, refused: 0, dropped: 0, visits: 0 }
  const crowd = []
  const enter = () => crowd.push(new Visitor(base, cookies[report.visits++ % cookies.length], report.visits <= 4, report))
  for (let i = 0; i < people; i++) { enter(); if (i % 10 === 9) await sleep(25) }
  while (crowd.some(visitor => !visitor.ready && visitor.socket.readyState < 2)) await sleep(20)
  process.send('ready')
  await once(process, 'message')
  const arriving = report.joins
  Object.assign(report, { bytes: 0, delays: [], gaps: [], joins: [] })
  const began = performance.now()
  const leaving = []
  let swapped = 0
  let tapped = 0
  while (performance.now() - began < seconds * 1000) {
    const passed = (performance.now() - began) / 1000
    for (; swapped < passed * churn; swapped++) {
      const [gone] = crowd.splice(4 + Math.floor(Math.random() * (crowd.length - 4)), 1)
      leaving.push(gone.leave())
      enter()
    }
    for (let tries = 0; tapped < passed * taps && tries < 200; tries++) if (crowd[Math.floor(Math.random() * crowd.length)].tap(5)) tapped += 5
    await sleep(5)
  }
  await Promise.all(leaving)
  process.send({ measured: { ...report, joins: report.joins.length ? report.joins : arriving } })
  await once(process, 'message')
  const totals = new Map()
  for (const visitor of crowd) {
    const key = JSON.stringify([visitor.state.totals, visitor.people?.connections])
    totals.set(key, (totals.get(key) ?? 0) + 1)
  }
  process.send({ final: { open: crowd.filter(({ socket }) => socket.readyState === 1).length, saved: report.saved, sent: report.sent, refused: report.refused, dropped: report.dropped, totals: [...totals] } })
  await once(process, 'message')
  process.exit(0)
} else {
  const [people, churn, taps, feed = 1000, seconds = 10] = process.argv.slice(2).map(Number)
  const parts = Number(process.env.PARTS ?? Math.max(3, Math.min(9, Math.ceil(people * taps / 60000))))
  const dataDir = await mkdtemp(join(tmpdir(), 'crowd-'))
  const core = process.env.CORE ?? '0'
  const server = spawn('taskset', ['-c', core, process.execPath, '--max-old-space-size=300', ...process.env.PROFILE ? ['--cpu-prof', '--cpu-prof-dir=' + process.env.PROFILE] : [], '--input-type=module', '-e',
    `import {startServer} from ${JSON.stringify(new URL('./server.mjs', import.meta.url).href)}
     const s=await startServer({host:'127.0.0.1',port:0,publicOrigin:null,peopleLimit:6000,feed:'${feed}',dataDir:${JSON.stringify(dataDir)}})
     console.log(s.port);process.stdin.on('data',()=>console.log(JSON.stringify(s.stats())));process.stdin.on('end',()=>s.close().then(()=>process.exit(0)))`],
  { stdio: ['pipe', 'pipe', 'inherit'], cwd: fileURLToPath(new URL('.', import.meta.url)) })
  const base = 'http://127.0.0.1:' + String((await once(server.stdout, 'data'))[0]).trim()
  const cookies = []
  for (let i = 0; i < Math.min(6000, people + churn * seconds); i += 50) {
    cookies.push(...await Promise.all(Array.from({ length: 50 }, async () => (await fetch(base + '/api/me')).headers.get('set-cookie').split(';')[0])))
  }
  const worker = Number((await readFile(`/proc/${server.pid}/task/${server.pid}/children`, 'utf8')).trim().split(' ')[0])
  const cpu = async () => (await Promise.all([server.pid, worker].map(async pid => (await readFile(`/proc/${pid}/stat`, 'utf8')).split(') ')[1].split(' ').slice(11, 13).reduce((sum, value) => sum + +value, 0))))
  const memory = async pid => +(await readFile(`/proc/${pid}/status`, 'utf8')).match(/VmRSS:\s+(\d+)/)[1] / 1024
  const share = value => Math.floor(value / parts)
  const bots = Array.from({ length: parts }, (_, i) => {
    const bot = fork(self, ['bots'])
    bot.send({ base, people: share(people), churn: churn / parts, taps: taps / parts, seconds,
    cookies: cookies.filter((_, index) => index % parts === i) })
    return bot
  })
  const say = async word => { const answers = Promise.all(bots.map(bot => once(bot, 'message').then(([message]) => message))); if (word) for (const bot of bots) bot.send(word); return answers }
  await say()
  let screen
  if (process.env.BROWSER) {
    const browser = await chromium.launch({ executablePath: '/usr/bin/chromium' })
    const page = await (await browser.newContext({ viewport: { width: 1200, height: 900 } })).newPage()
    const metrics = await page.context().newCDPSession(page)
    await metrics.send('Performance.enable')
    if (process.env.SLOW) await metrics.send('Emulation.setCPUThrottlingRate', { rate: Number(process.env.SLOW) })
    await page.goto(base + '/pulse')
    await page.locator('#status[data-status=synced],#status[data-status=syncing]').waitFor()
    await page.evaluate(() => {
      window.frames_ = []
      const next = at => { window.frames_.push(at); requestAnimationFrame(next) }
      requestAnimationFrame(next)
    })
    const read = async () => Object.fromEntries((await metrics.send('Performance.getMetrics')).metrics.map(({ name, value }) => [name, value]))
    screen = { browser, page, read, first: await read() }
  }
  const before = await cpu()
  const measured = (await say('go')).map(message => message.measured)
  const after = await cpu()
  let browserResult
  if (screen) {
    const last = await screen.read()
    const gaps = await screen.page.evaluate(() => window.frames_.slice(1).map((at, i) => at - window.frames_[i]))
    browserResult = { busy: Math.round((last.TaskDuration - screen.first.TaskDuration) / (last.Timestamp - screen.first.Timestamp) * 100) + '%',
      fps: Math.round(1000 / (gaps.reduce((a, b) => a + b, 0) / gaps.length)), worstFrameMs: Math.round(Math.max(...gaps)), heapMiB: +(last.JSHeapUsedSize / 1048576).toFixed(1) }
  }
  await sleep(1500)
  if (screen) browserResult.totals = await screen.page.evaluate(() => window.replica.getSnapshot().value.totals.reduce((a, b) => a + b, 0))
  const finals = (await say('check')).map(message => message.final)
  const all = key => measured.flatMap(part => part[key])
  const sum = (list, key) => list.reduce((total, part) => total + part[key], 0)
  const open = sum(finals, 'open')
  const views = new Set(finals.flatMap(({ totals }) => totals.map(([view]) => view)))
  const [totals, seen] = JSON.parse([...views][0])
  server.stdin.write('x')
  const stats = JSON.parse((await once(server.stdout, 'data'))[0])
  console.log(JSON.stringify({ people, churn, taps, feed,
    cpu: ((after[0] - before[0]) / seconds).toFixed(0) + '+' + ((after[1] - before[1]) / seconds).toFixed(0) + '%',
    memory: (await memory(server.pid)).toFixed(0) + '+' + (await memory(worker)).toFixed(0) + ' MiB',
    editMs: [range(all('delays'), .5), range(all('delays'), .95)], joinMs: [range(all('joins'), .5), range(all('joins'), .95)].map(Math.round),
    stageGapMs: [range(all('gaps'), .5), range(all('gaps'), .99)].map(Math.round), kBps: +(sum(measured, 'bytes') / seconds / people / 1000).toFixed(1),
    tapsPerSecond: Math.round(sum(measured, 'sent') / seconds), sent: sum(finals, 'sent'), saved: sum(finals, 'saved'), counted: totals.reduce((a, b) => a + b, 0),
    refused: sum(finals, 'refused'), dropped: sum(finals, 'dropped'), open, seen, views: views.size, ...views.size > 1 && { split: finals.flatMap(({ totals }) => totals) }, skipped: stats.stageSkipped, snapshots: stats.snapshotReads, slow: stats.slow, browser: browserResult }))
  await screen?.browser.close()
  for (const bot of bots) bot.send('done')
  server.stdin.end()
  await once(server, 'close')
  await rm(dataDir, { recursive: true, force: true })
}
