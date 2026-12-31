import { execFileSync, spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { createServer } from 'node:http'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { createInterface } from 'node:readline'
import { gzipSync } from 'node:zlib'
import { setTimeout as sleep } from 'node:timers/promises'
import { chromium } from 'playwright-core'

const { BOX, SOCKET, REMOTE, DOOR = '9101', EVERY = '5000', SECONDS = '30' } = process.env
if (!BOX || !REMOTE) throw Error('usage: BOX=user@host REMOTE=address node outside.mjs')
const home = '/opt/blood-sync', unit = 'blood-sync-film', first = Number(DOOR)
const ssh = [...SOCKET ? ['-o', 'ControlPath=' + SOCKET] : [], '-o', 'BatchMode=yes', BOX]
const box = text => execFileSync('ssh', [...ssh, text], { encoding: 'utf8' })
const temporary = mkdtempSync(join(homedir(), '.cache/live-wall-film-'))
const browsers = [], errors = [], samples = [], children = []
let info
const redirect = how => box(`iptables -t nat -${how} PREROUTING -p tcp --dport ${first}:${first + 3} -j REDIRECT --to-ports ${info.port}`)
async function clean() {
  await Promise.allSettled(browsers.map(b => b.close()))
  try { if (info) redirect('D') } catch {}
  try { box(`systemctl stop ${unit} 2>/dev/null; rm -rf /var/lib/private/${unit} /var/lib/${unit}`) } catch {}
  for (const child of children) child.kill()
}
process.on('unhandledRejection', async error => { console.error(error); await clean(); process.exit(1) })
setTimeout(async () => { console.error('took too long'); await clean(); process.exit(1) }, 240000).unref()

const instance = spawn('ssh', [...ssh, `systemd-run --pipe --quiet --collect --unit=${unit} -p DynamicUser=yes -p StateDirectory=${unit} -p MemoryMax=750M -p MemorySwapMax=0 -p LimitNOFILE=65536 -p NoNewPrivileges=yes -p ProtectHome=yes -E HOST=${REMOTE} -E LIVE_MS=40 -E CROWD=20x50 /bin/sh -c 'TMPDIR=$STATE_DIRECTORY exec ${home}/node/bin/node ${home}/app/adapters/lab/edge/heavy-serve.mjs ${home}/fanout'`], { stdio: ['pipe', 'pipe', 'inherit'] })
children.push(instance)
info = JSON.parse((await once(createInterface({ input: instance.stdout }), 'line'))[0])
redirect('A')

const web = createServer((request, response) => {
  const url = new URL(request.url, 'http://localhost')
  if (url.pathname === '/tokens') {
    const from = Number(url.searchParams.get('from')), count = Number(url.searchParams.get('count'))
    response.end(JSON.stringify(Array.from({ length: count }, (_, i) => info.tokens.slice((from + i) * 43, (from + i + 1) * 43))))
  } else if (url.pathname === '/goals.js') { response.setHeader('content-type', 'text/javascript'); response.end(readFileSync('goals.js')) }
  else if (url.pathname === '/') { response.setHeader('content-type', 'text/html'); response.end(readFileSync('outside.html')) }
  else response.writeHead(404).end()
})
web.listen(0, '127.0.0.1')
await once(web, 'listening')
const base = `http://127.0.0.1:${web.address().port}/`
const wall = (from, count, port, rest) => `?from=${from}&count=${count}&edge=${encodeURIComponent(`wss://${REMOTE}:${first + port}`)}&every=${EVERY}&${rest}`
const views = [
  { path: '?view=monitor', width: 1280, height: 110, scale: 2, at: [0, 0] },
  { path: wall(0, 8, 0, 'columns=8&tile=300&labels'), width: 1280, height: 150, scale: 2, at: [0, 220] },
  { path: wall(8, 242, 0, 'columns=25&tile=48&skip=8'), width: 1280, height: 360, scale: 1, at: [0, 520] },
  ...[1, 2, 3].map(i => ({ path: wall(i * 250, 250, i, 'columns=25&tile=48'), width: 1280, height: 360, scale: 1, at: [i % 2 * 1280, 520 + (i >> 1) * 360] })),
  { path: '?view=replies', width: 1280, height: 100, scale: 2, at: [0, 1240] },
]
const windows = await Promise.all(views.map(async (view, index) => {
  const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--ignore-certificate-errors', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--enable-gpu', '--use-angle=gl', '--ignore-gpu-blocklist'] })
  browsers.push(browser)
  const page = await (await browser.newContext({ viewport: { width: view.width, height: view.height }, deviceScaleFactor: view.scale })).newPage()
  page.on('pageerror', error => errors.push(error.message))
  return { ...view, index, page, frames: [] }
}))
const monitor = windows[0], panel = windows.at(-1), crowd = windows.slice(1, -1)
await Promise.all([monitor, panel].map(w => w.page.goto(base + w.path)))
for (const w of windows) {
  const session = await w.page.context().newCDPSession(w.page)
  session.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
    const name = join(temporary, `${w.index}-${String(w.frames.length).padStart(6, '0')}.jpg`)
    writeFileSync(name, Buffer.from(data, 'base64'))
    w.frames.push({ name, time: metadata.timestamp })
    session.send('Page.screencastFrameAck', { sessionId }).catch(() => {})
  })
  await session.send('Page.startScreencast', { format: 'jpeg', quality: 90, maxWidth: w.width * w.scale, maxHeight: w.height * w.scale })
}
const trips = []
const ping = spawn('ping', ['-i', '0.2', REMOTE], { stdio: ['ignore', 'pipe', 'ignore'] })
children.push(ping)
createInterface({ input: ping.stdout }).on('line', line => { const m = line.match(/time=([\d.]+)/); if (m) trips.push(+m[1]) })
const watch = spawn('ssh', [...ssh, `while sleep 1; do echo $(head -1 /proc/stat | cut -d' ' -f3-10) $(awk '/^(anon|kernel|sock) /{s+=$2}END{print s}' /sys/fs/cgroup/system.slice/${unit}.service/memory.stat); done`], { stdio: ['ignore', 'pipe', 'ignore'] })
children.push(watch)
let before, server = { cpu: 0, memory: 0 }
createInterface({ input: watch.stdout }).on('line', line => {
  const now = line.split(' ').map(Number)
  if (before) { const part = now.slice(0, 8).map((v, i) => v - before[i]), all = part.reduce((a, b) => a + b); server = { cpu: (all - part[3] - part[4]) / Math.max(1, all) * 100, memory: now[8] / 1048576 } }
  before = now
})
await sleep(1500)
const begin = Date.now() / 1000
await Promise.all(crowd.map(w => w.page.goto(base + w.path)))
const replies = [], counts = {}, recent = []
async function collect() {
  const fresh = (await Promise.all(crowd.map(w => w.page.evaluate(() => window.replies?.() ?? [])))).flat().sort((a, b) => a[0] - b[0])
  for (const r of fresh) {
    replies.push(r)
    counts[r[2]] = (counts[r[2]] ?? 0) + 1
    if (r[1] === 0) recent.push(`${new Date(r[0]).toISOString().slice(11, 23)}  ${r[2].padEnd(6)} #${String(r[3]).padEnd(4)} ${r[5] === '' ? '        ' : String(Math.round(r[5])).padStart(5) + ' ms'}  ${r[6].replace(/"v":1,|"g":"[^"]*",|"id":"[^"]*",?/g, '').slice(0, 100)}`)
  }
  await panel.page.evaluate(([c, l]) => window.show(c, l), [counts, recent.slice(-4)])
}
let last = performance.now(), everyone = [], total = { sent: 0, got: 0 }, started = 0
async function sample() {
  const parts = await Promise.all(crowd.map(w => w.page.evaluate(() => window.take?.() ?? { open: 0, sent: 0, got: 0, refused: 0, closed: 0, gaps: 0, late: [] })))
  const now = performance.now(), seconds = (now - last) / 1000, sum = key => parts.reduce((n, p) => n + p[key], 0), late = parts.flatMap(p => p.late).sort((a, b) => a - b)
  last = now
  total.sent += sum('sent'); total.got += sum('got')
  for (const v of late) everyone.push(v)
  const recent = trips.slice(-25).sort((a, b) => a - b)
  const row = { at: new Date().toISOString(), people: sum('open'), edits: Math.round(sum('sent') / seconds), delivered: Math.round(sum('got') / seconds), p95: late.length ? late[Math.floor(late.length * 0.95)] : null, trip: recent[recent.length >> 1], refused: sum('refused'), closed: sum('closed'), gaps: sum('gaps'), ...server }
  samples.push(row)
  await monitor.page.evaluate(s => window.show(s), row)
  return row
}
for (;;) {
  for (let i = 0; i < 3; i++) { await sleep(320); await collect() }
  const { people } = await sample()
  if (!started && people === 1000) { started = Date.now() }
  if (!started && Date.now() / 1000 - begin > 90) { errors.push(`only ${people} joined`); break }
  if (started && Date.now() - started > SECONDS * 1000) break
}
const end = Date.now() / 1000
await Promise.all(crowd.map(w => w.page.evaluate(() => window.rest())))
await sleep(3000)
await sample()
await collect()
const rooms = Map.groupBy((await Promise.all(crowd.map(w => w.page.evaluate(() => window.check())))).flat(), ([room]) => room)
const agreed = [...rooms.values()].filter(list => list.every(([, seq, cells]) => seq === list[0][1] && cells === list[0][2])).length
if (agreed !== 20) errors.push(`only ${agreed} of 20 rooms agree`)
for (const w of windows) w.frames = w.frames.filter(f => f.time < end)
await clean()
web.closeAllConnections(); web.close()

const inputs = [], filters = []
for (const [i, w] of windows.entries()) {
  const start = Math.max(0, w.frames.findLastIndex(f => f.time <= begin)), used = w.frames.slice(start), list = join(temporary, `${w.index}.txt`)
  writeFileSync(list, used.map((f, n) => `file '${f.name}'\nduration ${Math.max(0.001, (used[n + 1]?.time ?? end) - (n ? f.time : begin)).toFixed(4)}`).join('\n') + `\nfile '${used.at(-1).name}'\n`)
  inputs.push('-f', 'concat', '-safe', '0', '-i', list)
  filters.push(`[${i}:v]fps=30,scale=${w.width * w.scale}:${w.height * w.scale},setsar=1[v${i}]`)
  console.log(`window ${w.index}: ${(used.length / (end - begin)).toFixed(1)} frames per second`)
}
mkdirSync('videos', { recursive: true })
execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', ...inputs, '-filter_complex', `${filters.join(';')};${windows.map((_, i) => `[v${i}]`).join('')}xstack=inputs=${windows.length}:layout=${windows.map(w => w.at.join('_')).join('|')}:fill=0x0d0e10[out]`, '-map', '[out]', '-t', String(end - begin), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', 'videos/outside.mp4'], { stdio: 'inherit' })
rmSync(temporary, { recursive: true })
writeFileSync('videos/outside-replies.csv.gz', gzipSync('time,person,reply,sequence,bytes,milliseconds,content\n' + replies.map(([at, person, ...rest]) => [new Date(at).toISOString(), person + 1, ...rest.slice(0, 4), '"' + rest[4].replaceAll('"', '""') + '"'].join(',')).join('\n') + '\n'))
const acks = replies.filter(r => r[2] === 'ack' && r[5] !== '').map(r => r[5]).sort((a, b) => a - b)
everyone.sort((a, b) => a - b)
const busy = samples.filter(s => s.edits > 0), peak = key => Math.max(...busy.map(s => s[key] ?? 0)), at = q => +everyone[Math.floor(everyone.length * q)]?.toFixed(1)
const summary = { errors, roomsThatAgree: agreed, gaps: samples.at(-1).gaps, seconds: +(end - begin).toFixed(1), joinSeconds: +((started / 1000) - begin).toFixed(1), ...total, p50: at(0.5), p95: at(0.95), p99: at(0.99), peakCpu: peak('cpu'), peakMemory: peak('memory'), peakDelivered: peak('delivered'), replies: counts, receiptP50: acks[acks.length >> 1], receiptP95: acks[Math.floor(acks.length * 0.95)], refused: samples.at(-1).refused, closed: samples.at(-1).closed }
writeFileSync('videos/outside.json', JSON.stringify({ summary, samples }, null, 1))
console.log(summary)
process.exit(errors.length ? 1 : 0)
