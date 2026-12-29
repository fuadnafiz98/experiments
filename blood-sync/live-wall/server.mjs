import { spawn, execFileSync } from 'node:child_process'
import { once } from 'node:events'
import { mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { createServer } from 'node:http'
import { homedir, tmpdir } from 'node:os'
import { extname, join, normalize } from 'node:path'
import { createInterface } from 'node:readline'
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { WebSocket, WebSocketServer } from 'ws'
import { goals } from './goals.js'

const here = fileURLToPath(new URL('.', import.meta.url))
const lab = join(here, '../sync/adapters/lab/edge')
const { CORES = '2', LOAD = '0,1,4-13', MEM = '1024', WALL = '40x12', PORT = '3100', AUDIENCE = '100x99' } = process.env
const [audienceRooms, audienceSize] = AUDIENCE.split('x').map(Number)
const cores = CORES.split(',').map(Number)
execFileSync('taskset', ['-apc', LOAD, String(process.pid)], { stdio: 'ignore' })
const percentile = values => values.length ? values.sort((a, b) => a - b)[Math.ceil(values.length * 0.95) - 1] : 0

const build = mkdtempSync(join(tmpdir(), 'live-wall-'))
for (const name of ['fanout', 'readers']) {
  execFileSync('g++', ['-std=c++17', '-O3', '-pthread', join(lab, name + '.cpp'), '-o', join(build, name), '-lssl', '-lcrypto', '-lz'])
}
const disk = join(homedir(), '.cache/blood-live-wall')
mkdirSync(disk, { recursive: true })

const instance = spawn('systemd-run', ['--user', '--scope', '-q', '-p', 'MemorySwapMax=0', '-p', `MemoryMax=${MEM}M`,
  'taskset', '-c', CORES, process.execPath, '--max-old-space-size=96', '--max-semi-space-size=4', join(lab, 'serve.mjs'), join(build, 'fanout')], {
  stdio: ['pipe', 'pipe', 'inherit'],
  env: { ...process.env, WALL, ROOMS: String(audienceRooms), READERS: String(audienceSize), STATS: '500', LANES: String(cores.length), MALLOC_ARENA_MAX: '2', TMPDIR: disk },
})
const lines = createInterface({ input: instance.stdout })
const info = JSON.parse((await once(lines, 'line'))[0])
const ca = readFileSync(info.ca)
const group = '/sys/fs/cgroup' + readFileSync(`/proc/${info.pid}/cgroup`, 'utf8').trim().slice(3)
const model = readFileSync('/proc/cpuinfo', 'utf8').match(/model name\s*: (.*)/)[1].replaceAll(/\(R\)|\(TM\)/g, '')

const rooms = new Map()
const people = info.wall.map(({ screen, write, live }, id) => {
  if (!rooms.has(screen)) rooms.set(screen, { cells: new Uint8Array(160), goal: screen % goals.length })
  return { id, screen, write, live, waiting: [] }
})
function connect(token, room, options) {
  return new Promise((done, fail) => {
    const socket = new WebSocket(`${info.url}/v1/${room}`, { ca, headers: { Authorization: `Bearer ${token}` } })
    let next = 0
    const link = { busy: false, queue: [], push(data) { this.queue.push(data); this.send() }, send() {
      if (this.busy || !this.queue.length) return
      this.busy = true
      socket.send(JSON.stringify({ v: 1, g: this.g, op: 'push', room, id: String(++next), data: this.queue[0].toString('base64') }))
    } }
    socket.on('message', raw => {
      const frame = JSON.parse(raw)
      if (frame.op === 'hello') { link.g = frame.g; done(link) }
      if (frame.op === 'ack') { const data = link.queue.shift(); link.busy = false; options?.(data); link.send() }
      if (frame.op === 'error') { link.busy = false; setTimeout(() => link.send(), 50) }
    })
    socket.on('error', fail)
  })
}
for (let i = 0; i < people.length; i += 24) {
  await Promise.all(people.slice(i, i + 24).map(async person => {
    const room = rooms.get(person.screen)
    person.link = await connect(person.write, 's' + person.screen, data => {
      room.cells[data[3]] = data[4]
      if (goals[room.goal].every((ink, at) => ink === room.cells[at])) room.goal = (room.goal + 1) % goals.length
    })
  }))
}

let latency = { cursor: [], paint: [] }
const relay = { now: null, before: null }
lines.on('line', line => {
  const message = JSON.parse(line)
  if (message.relay) relay.now = message.relay
})
const usage = () => {
  const stat = readFileSync('/proc/stat', 'utf8')
  return cores.map(core => stat.match(new RegExp(`^cpu${core} (.*)$`, 'm'))[1].split(' ').slice(0, 8).map(Number))
    .reduce((sum, v) => ({ total: sum.total + v.reduce((a, b) => a + b), idle: sum.idle + v[3] + v[4] }), { total: 0, idle: 0 })
}
const listeners = new Set()
export const history = []
let before = usage(), at = performance.now()
const clock = setInterval(() => {
  if (!relay.now) return
  const now = usage(), time = performance.now(), last = relay.before ?? relay.now, seconds = (time - at) / 1000
  const rate = key => Math.max(0, Math.round((relay.now[key] - last[key]) / seconds))
  latency.cursor.splice(0, latency.cursor.length - 4000)
  latency.paint.splice(0, latency.paint.length - 150)
  const interactive = people.filter(p => p.active).length
  const sample = {
    at: new Date().toISOString(), instance: `${cores.length === 1 ? 'One core' : cores.length + ' cores'} of ${model}, ${MEM} MiB memory limit`,
    cpu: 100 - (now.idle - before.idle) / Math.max(1, now.total - before.total) * 100,
    memory: Number(readFileSync(group + '/memory.current')) / 1048576, memoryLimit: Number(MEM),
    deliveries: rate('deliveries'), megabits: rate('bytes') * 8 / 1e6, commits: rate('events'),
    people: relay.now.open, interactive: Math.min(interactive, relay.now.open), dropped: relay.now.dropped, slow: relay.now.slow,
    cursorP95: percentile([...latency.cursor]), paintP95: percentile([...latency.paint]),
  }
  latency.cursor = []
  before = now; at = time; relay.before = relay.now
  history.push(sample)
  for (const response of listeners) response.write(`data: ${JSON.stringify(sample)}\n\n`)
}, 1000)

let audience
async function startAudience(seconds) {
  const events = seconds * 10
  const crowd = spawn('taskset', ['-c', LOAD, join(build, 'readers'), ...[info.port, info.ca, audienceRooms, audienceSize, events, 2].map(String)], { stdio: ['pipe', 'pipe', 'inherit'] })
  const finished = once(crowd, 'close'), output = []
  crowd.stdin.end(info.tokens)
  const writers = await Promise.all(info.writers.map((token, i) => connect(token, 'r' + i)))
  await once(crowd.stdout, 'data')
  crowd.stdout.on('data', chunk => output.push(chunk))
  const start = Number(process.hrtime.bigint())
  for (let round = 0; round < events; round++) {
    const due = start + round * 1e8
    await sleep(Math.max(0, (due - Number(process.hrtime.bigint())) / 1e6))
    writers.forEach((writer, i) => {
      const payload = Buffer.alloc(256)
      payload.writeUInt32LE(round * audienceRooms + i + 1)
      writer.push(payload)
    })
  }
  const [code] = await finished
  if (code !== 0) throw Error('audience failed')
  const times = Buffer.concat(output), clients = audienceRooms * audienceSize, late = []
  for (let i = 0; i < events * clients; i++) late.push((Number(times.readBigInt64LE(i * 8)) - start) / 1e6 - Math.floor(i / clients) * 100)
  return { deliveries: late.length, p95: percentile(late) }
}

const types = { '.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2' }
const web = createServer(async (request, response) => {
  const url = new URL(request.url, 'http://localhost')
  if (url.pathname === '/api/stats') {
    response.writeHead(200, { 'content-type': 'text/event-stream', 'cache-control': 'no-store' })
    for (const sample of history.slice(-120)) response.write(`data: ${JSON.stringify(sample)}\n\n`)
    listeners.add(response)
    response.on('close', () => listeners.delete(response))
    return
  }
  if (url.pathname === '/api/people') {
    const from = Number(url.searchParams.get('from')), count = Number(url.searchParams.get('count'))
    response.setHeader('content-type', 'application/json')
    response.end(JSON.stringify({ edge: `wss://127.0.0.1:${info.port}`, people: people.slice(from, from + count).map(p => {
      p.active = true
      const { cells, goal } = rooms.get(p.screen)
      return { id: p.id, screen: p.screen, live: p.live, cells: [...cells], goal }
    }) }))
    return
  }
  if (url.pathname === '/api/audience' && request.method === 'POST' && request.headers.origin === undefined) {
    audience ??= startAudience(Number(url.searchParams.get('seconds') ?? 20)).finally(() => { audience = undefined })
    response.end(JSON.stringify(await audience))
    return
  }
  try {
    const path = normalize(url.pathname === '/' ? '/index.html' : url.pathname)
    response.setHeader('content-type', types[extname(path)] ?? 'application/octet-stream')
    response.end(readFileSync(join(here, 'dist', path)))
  } catch { response.writeHead(404).end() }
})
const origin = `http://127.0.0.1:${PORT}`
new WebSocketServer({ server: web, path: '/paint', maxPayload: 1 << 20, verifyClient: ({ req }) => req.headers.origin === origin }).on('connection', socket => {
  socket.on('message', raw => {
    const { stroke, samples } = JSON.parse(raw)
    if (samples) for (const key of ['cursor', 'paint']) for (const value of samples[key]) latency[key].push(value)
    if (!stroke) return
    const [id, cell, ink, time] = stroke, person = people[id]
    if (!person || !(cell >= 0 && cell < 160) || !(ink >= 0 && ink < 4) || person.link.queue.length > 8) return
    const data = Buffer.alloc(13)
    data[0] = 2
    data.writeUInt16BE(id, 1)
    data[3] = cell
    data[4] = ink
    data.writeDoubleBE(time, 5)
    person.link.push(data)
  })
})
web.listen(Number(PORT), '127.0.0.1')
await once(web, 'listening')
console.log(`${origin}/?view=monitor\n${origin}/?count=12&columns=4&labels`)

export async function stop() {
  clearInterval(clock)
  instance.stdin.end()
  await once(instance, 'exit')
  web.closeAllConnections()
  web.close()
  rmSync(build, { recursive: true })
}
process.once('SIGINT', () => stop().then(() => process.exit(0)))
