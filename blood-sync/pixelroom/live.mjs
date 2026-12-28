import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { startServer } from './server.mjs'

const output = process.argv[2] ?? '/workspace/shared/downloads/pixelroom-live.mp4'
const scratch = await mkdtemp(join(tmpdir(), 'pixelroom-live-'))
const clips = []
const status = page => page.locator('button[data-status="synced"]').waitFor()
const canvas = page => page.getByLabel('Pixel canvas', { exact: true })
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))
let server
let browser

async function capture(page, duration) {
  const name = `frame-${String(clips.length).padStart(3, '0')}.png`
  await page.screenshot({ path: join(scratch, name) })
  clips.push({ name, duration })
}

async function setUp(page, url, label, tint) {
  await page.goto(url)
  await status(page)
  await page.evaluate(() => document.fonts.ready)
  await page.getByRole('button', { name: 'Demo collaborators' }).click()
  await page.evaluate(({ label, tint }) => {
    const badge = document.createElement('span')
    badge.textContent = label
    Object.assign(badge.style, {
      position: 'fixed', inset: '21px auto auto 50%', transform: 'translateX(-50%)', zIndex: '20',
      padding: '7px 12px', borderRadius: '6px', background: tint, color: '#20202b',
      font: '700 11px system-ui, sans-serif', letterSpacing: '.08em', pointerEvents: 'none',
    })
    document.body.append(badge)
  }, { label, tint })
  await page.locator('body').click({ position: { x: 550, y: 35 } })
}

async function waitForPixel(page, x, y, color) {
  await page.waitForFunction(({ x, y, color }) => {
    const canvas = document.querySelector('canvas[aria-label="Pixel canvas"]')
    const pixels = canvas.getContext('2d').getImageData(x, y, 1, 1).data
    return ((pixels[0] << 16) | (pixels[1] << 8) | pixels[2]) === color
  }, { x, y, color }, { timeout: 5000 })
}

try {
  server = await startServer({ port: 0, host: '127.0.0.1', dataDir: join(scratch, 'data'), publicOrigin: null })
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM ?? '/usr/bin/chromium', args: ['--no-sandbox'] })
  const settings = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 }
  const [contextA, contextB] = await Promise.all([browser.newContext(settings), browser.newContext(settings)])
  const [pageA, pageB] = await Promise.all([contextA.newPage(), contextB.newPage()])
  const url = `http://127.0.0.1:${server.port}`
  await Promise.all([setUp(pageA, url, 'BROWSER A', '#eae2fb'), setUp(pageB, url, 'BROWSER B', '#f8eadc')])
  const [idA, idB] = await Promise.all([contextA, contextB].map(async context => (await context.request.get(`${url}/api/me`)).json()))
  assert.notEqual(idA.id, idB.id)
  await capture(pageA, 1.6)

  await pageB.getByRole('button', { name: 'Terracotta', exact: true }).click()
  const bounds = await canvas(pageB).boundingBox()
  assert.ok(bounds)
  const pointer = (x, y) => [bounds.x + (x + .5) * bounds.width / 144, bounds.y + (y + .5) * bounds.height / 96]
  async function line(x1, x2, y) {
    await pageB.mouse.move(...pointer(x1, y))
    await pageB.mouse.down()
    if (x1 !== x2) await pageB.mouse.move(...pointer(x2, y), { steps: Math.abs(x2 - x1) })
    await pageB.mouse.up()
  }
  for (const [x, y] of [[85, 16], [84, 13], [81, 10], [76, 8], [73, 6]]) {
    await pageB.mouse.move(...pointer(x, y))
    await pause(125)
    await capture(pageA, .14)
  }
  const heart = [
    [[72, 74], [78, 80]], [[71, 75], [77, 81]], [[70, 82]], [[70, 82]],
    [[71, 81]], [[72, 80]], [[73, 79]], [[74, 78]], [[75, 77]], [[76, 76]],
  ]
  for (const [row, segments] of heart.entries()) {
    const y = row + 4
    for (const [start, end] of segments) {
      await line(start, end, y)
      await waitForPixel(pageA, end, y, 0xc76d66)
      await capture(pageA, row < 2 ? .22 : .3)
    }
  }
  await pageB.getByRole('button', { name: 'Apricot', exact: true }).click()
  await line(72, 74, 6)
  await waitForPixel(pageA, 73, 6, 0xe8a278)
  await capture(pageA, .48)
  await line(72, 72, 7)
  await waitForPixel(pageA, 72, 7, 0xe8a278)
  await capture(pageA, .55)
  await pageB.mouse.move(1100, 100)
  await pageA.locator('.remote-cursor--live').waitFor({ state: 'hidden' })
  await capture(pageA, .65)

  const text = 'The sunset needed a little heart.'
  const chat = pageA.getByRole('textbox', { name: 'Message', exact: true })
  await chat.focus()
  await capture(pageA, .26)
  for (const character of text) {
    await pageA.keyboard.type(character)
    await capture(pageA, character === ' ' ? .12 : .067)
  }
  await capture(pageA, .28)
  await chat.press('Enter')
  await pageB.getByText(text, { exact: true }).waitFor()
  await capture(pageA, .85)

  const messageB = pageB.locator('article').filter({ hasText: text })
  await capture(pageB, .65)
  await messageB.hover()
  await capture(pageB, .36)
  await messageB.getByRole('button', { name: 'Add reaction' }).click()
  await capture(pageB, .78)
  await messageB.getByRole('button', { name: '❤️', exact: true }).click()
  await pageA.locator('article').filter({ hasText: text }).getByRole('button', { name: /^❤️/ }).waitFor()
  await capture(pageB, .78)
  await capture(pageA, 2.0)

  const list = clips.flatMap(({ name, duration }) => [`file '${name}'`, `duration ${duration}`])
  list.push(`file '${clips.at(-1).name}'`)
  await writeFile(join(scratch, 'frames.txt'), list.join('\n') + '\n')
  execFileSync('ffmpeg', ['-hide_banner', '-loglevel', 'error', '-y', '-f', 'concat', '-safe', '0', '-i', join(scratch, 'frames.txt'),
    '-vf', 'fps=30', '-an', '-c:v', 'libx264', '-preset', 'fast', '-crf', '17', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', output],
  { stdio: 'inherit' })
  console.log(`Recorded verified live drawing, chat and reaction to ${output}`)
} finally {
  await browser?.close()
  await server?.close()
  await rm(scratch, { recursive: true, force: true })
}
