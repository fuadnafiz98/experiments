import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join, resolve } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { chromium } from 'playwright-core'

const scene = process.argv[2] ?? 'wall'
const output = resolve(process.argv[3] ?? 'videos')
process.env.WALL = scene === 'room' ? '12x12' : '64x8'
process.env.AUDIENCE = { room: '1x1', wall: '50x100', crowd: '100x99' }[scene]
process.env.CORES ??= scene === 'crowd' ? '2,3' : '2'
const { history, stop } = await import('./server.mjs')
const base = `http://127.0.0.1:${process.env.PORT ?? 3100}`
mkdirSync(join(homedir(), '.cache'), { recursive: true })
const temporary = mkdtempSync(join(homedir(), '.cache/live-wall-film-'))
mkdirSync(output, { recursive: true })
const browsers = []
const errors = []

const layouts = {
  wall: {
    size: [2560, 1440],
    views: [
      { path: '/?view=monitor', width: 1280, height: 260, scale: 2, at: [0, 0] },
      ...[0, 1, 2, 3].map(i => ({ path: `/?from=${i * 128}&count=128&columns=16&tile=80`, width: 1280, height: 460, scale: 1, at: [i % 2 * 1280, 520 + (i >> 1) * 460] })),
    ],
  },
  room: {
    size: [1920, 1440],
    views: [
      { path: '/?view=monitor', width: 1280, height: 260, scale: 1.5, at: [0, 0] },
      { path: '/?from=0&count=12&columns=4&tile=440&labels&hand=5', width: 1280, height: 700, scale: 1.5, at: [0, 390] },
    ],
    crowd: { path: '/?from=12&count=132&columns=16&tile=60', width: 1280, height: 480, scale: 1, hidden: true },
  },
}
const { size, views, crowd } = layouts[scene === 'room' ? 'room' : 'wall']
async function open(view, index) {
  const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--ignore-certificate-errors', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--enable-gpu', '--use-angle=gl', '--ignore-gpu-blocklist'] })
  browsers.push(browser)
  const context = await browser.newContext({ viewport: { width: view.width, height: view.height }, deviceScaleFactor: view.scale })
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(base + view.path)
  await page.evaluate(() => document.fonts.ready)
  return { ...view, page, index, frames: [] }
}
const windows = []
for (const [index, view] of [...views, ...crowd ? [crowd] : []].entries()) windows.push(await open(view, index))
await sleep(4000)

const filmed = windows.filter(w => !w.hidden)
for (const w of filmed) {
  const session = await w.page.context().newCDPSession(w.page)
  session.on('Page.screencastFrame', ({ data, metadata, sessionId }) => {
    const name = join(temporary, `${w.index}-${String(w.frames.length).padStart(6, '0')}.jpg`)
    writeFileSync(name, Buffer.from(data, 'base64'))
    w.frames.push({ name, time: metadata.timestamp })
    session.send('Page.screencastFrameAck', { sessionId }).catch(() => {})
  })
  await session.send('Page.startScreencast', { format: 'jpeg', quality: 88, maxWidth: w.width * w.scale, maxHeight: w.height * w.scale })
}
await sleep(500)
const begin = Date.now() / 1000
const mark = history.length
let audience
if (scene !== 'room') {
  await sleep(10000)
  audience = await (await fetch(`${base}/api/audience?seconds=15`, { method: 'POST' })).json()
  await sleep(5000)
} else {
  const { page } = windows[1]
  const box = await page.locator('canvas').nth(5).boundingBox()
  const spot = (x, y) => [box.x + (x + 0.5) / 16 * box.width, box.y + (y + 0.5) / 10 * box.height]
  await sleep(3000)
  for (let stroke = 0; stroke < 6; stroke++) {
    await page.mouse.move(...spot(1, 1 + stroke), { steps: 12 })
    await page.mouse.down()
    for (let x = 1; x < 15; x++) {
      await page.mouse.move(...spot(x, 1 + stroke + Math.round(Math.sin(x / 2) * 1.5 + 1.5)))
      await sleep(70)
    }
    await page.mouse.up()
    await sleep(500)
  }
  await sleep(4000)
}
const end = Date.now() / 1000
const samples = history.slice(mark)
await Promise.all(browsers.map(b => b.close()))
await stop()

const inputs = [], filters = []
for (const [i, w] of filmed.entries()) {
  const first = Math.max(0, w.frames.findLastIndex(f => f.time <= begin))
  const used = w.frames.slice(first).filter(f => f.time < end)
  const list = join(temporary, `${w.index}.txt`)
  writeFileSync(list, used.map((f, n) => `file '${f.name}'\nduration ${Math.max(0.001, (used[n + 1]?.time ?? end) - Math.max(begin, f.time)).toFixed(4)}`).join('\n') + `\nfile '${used.at(-1).name}'\n`)
  inputs.push('-f', 'concat', '-safe', '0', '-i', list)
  filters.push(`[${i}:v]fps=30,scale=${w.width * w.scale}:${w.height * w.scale},setsar=1[v${i}]`)
  console.log(`window ${w.index}: ${(used.length / (end - begin)).toFixed(1)} frames per second`)
}
const layout = filmed.map(w => w.at.join('_')).join('|')
execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', ...inputs, '-filter_complex',
  `${filters.join(';')};${filmed.map((_, i) => `[v${i}]`).join('')}xstack=inputs=${filmed.length}:layout=${layout}:fill=0x0a0a0a,crop=${size.join(':')}:0:0[out]`,
  '-map', '[out]', '-t', String(end - begin), '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', join(output, `${scene}.mp4`)], { stdio: 'inherit' })
writeFileSync(join(output, `${scene}.json`), JSON.stringify({ audience, errors, samples }, null, 1))
rmSync(temporary, { recursive: true })
const peak = key => Math.max(...samples.map(s => s[key]))
console.log({ audience, errors, seconds: end - begin, peakCpu: peak('cpu'), peakMemory: peak('memory'), peakDeliveries: peak('deliveries'), peakPeople: peak('people'), worstPaintP95: peak('paintP95'), slow: peak('slow') })
process.exit(errors.length ? 1 : 0)
