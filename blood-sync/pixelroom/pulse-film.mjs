// Films a computer and a phone on the live page while a test crowd arrives, taps and leaves.
import { execFileSync, spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { chromium } from 'playwright-core'
import { Visitor } from './crowd.mjs'

const crowdSize = 400
const dir = await mkdtemp(join(tmpdir(), 'pulse-film-'))
const server = spawn('taskset', ['-c', '0', process.execPath, 'server.mjs'], { stdio: ['ignore', 'pipe', 'inherit'],
  env: { ...process.env, PORT: '3977', HOST: '127.0.0.1', DATA_DIR: join(dir, 'data') } })
const base = 'http://127.0.0.1:3977'
let browser
try {
  await once(server.stdout, 'data')
  browser = await chromium.launch({ executablePath: '/usr/bin/chromium' })
  const film = async (viewport, extra = {}) => {
    const context = await browser.newContext({ viewport, recordVideo: { dir, size: viewport }, ...extra })
    const page = await context.newPage()
    const began = performance.now()
    await page.goto(`${base}/pulse`)
    await page.locator('#status[data-status=synced]').waitFor()
    return { page, context, began }
  }
  const phone = await film({ width: 390, height: 960 }, { isMobile: true, hasTouch: true, colorScheme: 'dark' })
  const desk = await film({ width: 1130, height: 960 })
  await desk.page.evaluate(() => {
    const bar = document.createElement('p')
    bar.id = 'meter'
    bar.style.cssText = 'position:fixed;bottom:0;left:0;right:0;padding:10px 24px;background:#191919;color:#fff;font:600 14px Inter;font-variant-numeric:tabular-nums'
    document.body.append(bar)
    document.querySelector('main').style.paddingBottom = '60px'
  })
  const clip = (performance.now() - desk.began) / 1000
  const report = { bytes: 0, delays: [], gaps: [], joins: [], sent: 0, saved: 0, refused: 0, dropped: 0 }
  const cookies = await Promise.all(Array.from({ length: 1000 }, async () => (await fetch(`${base}/api/me`)).headers.get('set-cookie').split(';')[0]))
  const crowd = []
  let visits = 0
  const enter = () => crowd.push(new Visitor(base, cookies[visits++ % cookies.length], false, report))
  const worker = (await readFile(`/proc/${server.pid}/task/${server.pid}/children`, 'utf8')).trim().split(' ')[0]
  const ticks = async () => (await Promise.all([server.pid, worker].map(async pid => (await readFile(`/proc/${pid}/stat`, 'utf8')).split(') ')[1].split(' ').slice(11, 13).reduce((a, b) => a + +b, 0)))).reduce((a, b) => a + b)
  const rss = async () => (await Promise.all([server.pid, worker].map(async pid => +(await readFile(`/proc/${pid}/status`, 'utf8')).match(/VmRSS:\s+(\d+)/)[1] / 1024))).reduce((a, b) => a + b)
  let phase = 'Two real browsers'
  let last = [await ticks(), report.bytes, report.saved, performance.now()]
  const meter = setInterval(async () => {
    const now = [await ticks(), report.bytes, report.saved, performance.now()]
    const seconds = (now[3] - last[3]) / 1000
    const text = `${phase}   |   server CPU ${((now[0] - last[0]) / seconds).toFixed(0)}% of one core   |   memory ${(await rss()).toFixed(0)} MiB   |   ${((now[1] - last[1]) / seconds / 1048576).toFixed(1)} MiB/s sent to the crowd   |   ${((now[2] - last[2]) / seconds).toFixed(0)} taps saved/s`
    last = now
    await desk.page.evaluate(text => { document.querySelector('#meter').textContent = text }, text).catch(() => {})
  }, 1000)
  const act = async (seconds, { taps = 0, churn = 0 }) => {
    const began = performance.now()
    let tapped = 0
    let swapped = 0
    while (performance.now() - began < seconds * 1000) {
      const passed = (performance.now() - began) / 1000
      for (let tries = 0; tapped < passed * taps && tries < 100; tries++) if (crowd[Math.floor(Math.random() * crowd.length)].tap(1)) tapped++
      for (; swapped < passed * churn; swapped++) { void crowd.splice(Math.floor(Math.random() * crowd.length), 1)[0].leave(); enter() }
      await sleep(10)
    }
  }
  await sleep(6000)
  phase = 'Test crowd arriving'
  while (crowd.length < crowdSize) { enter(); await sleep(17) }
  phase = `${crowdSize} people tapping`
  const press = (async () => {
    for (let i = 0; i < 40; i++) { await phone.page.locator('#votes button').nth(i % 2).tap(); await desk.page.locator('#votes button').nth(2 + i % 2).click(); await sleep(120) }
  })()
  await act(9, { taps: 200 })
  await press
  phase = '40 joining and 40 leaving every second'
  await act(9, { taps: 200, churn: 40 })
  phase = 'Crowd leaving'
  const gone = []
  while (crowd.length) { gone.push(crowd.pop().leave()); await sleep(12) }
  await Promise.all(gone)
  await sleep(3500)
  const views = await Promise.all([desk, phone].map(({ page }) => page.evaluate(() => [replica.getSnapshot().value.totals, document.querySelector('#people').textContent])))
  clearInterval(meter)
  await desk.page.screenshot({ path: join(dir, 'end.png') })
  const taps = views[0][0].reduce((a, b) => a + b, 0)
  console.log(JSON.stringify({ views, taps, expected: report.saved + 80, crowd: report.saved, dropped: report.dropped, refused: report.refused }))
  if (taps !== report.saved + 80 || JSON.stringify(views[0]) !== JSON.stringify(views[1])) throw Error('Screens disagree')
  await Promise.all([desk, phone].map(({ context }) => context.close()))
  const [left, right] = await Promise.all([desk, phone].map(({ page }) => page.video().path()))
  const lead = (desk.began - phone.began) / 1000
  await mkdir('../live-wall/videos', { recursive: true })
  execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-ss', String(clip), '-i', left, '-ss', String(clip + lead), '-i', right,
    '-filter_complex', '[0][1]hstack=shortest=1,fps=25', '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '../live-wall/videos/pulse.mp4'])
} finally {
  await browser?.close()
  server.kill('SIGTERM')
  await once(server, 'close')
  await rm(dir, { recursive: true, force: true })
}
process.exit(0)
