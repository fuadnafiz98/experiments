import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { mkdtemp, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { promisify } from 'node:util'
import { chromium } from 'playwright-core'
import { startServer } from './server.mjs'

const run = promisify(execFile)
const output = resolve(process.argv[2] ?? '/workspace/shared/downloads/pixelroom-offline.mp4')
const workspace = await mkdtemp(join(tmpdir(), 'pixelroom-offline-'))
const viewport = { width: 1440, height: 900 }
const frames = []
const queued = 'Added a bird above the ridge.'
const reply = 'I see the bird and your message!'
const button = (page, name) => page.getByRole('button', { name, exact: true })
const message = (page, value) => page.getByText(value, { exact: true })
const canvas = page => page.getByLabel('Pixel canvas', { exact: true })
const status = (page, value) => page.locator(`button[data-status="${value}"]`).waitFor()
const colorAt = page => canvas(page).evaluate(element =>
  [...element.getContext('2d').getImageData(60, 23, 1, 1).data].join(','))
const ink = '37,40,58,255'

async function open(page, url, label) {
  await page.goto(url)
  await status(page, 'synced')
  await button(page, 'Demo collaborators').click()
  if (!await page.getByRole('textbox', { name: 'Message', exact: true }).isVisible()) {
    await button(page, 'Toggle room chat').click()
  }
  await page.evaluate(async browserLabel => {
    const css = document.createElement('style')
    css.textContent = `
      .app { height: calc(100dvh - 72px); }
      #recording-caption { height: 72px; background: #261b3b; color: white; display: flex;
        align-items: center; gap: 20px; padding: 0 25px; }
      #recording-caption b { color: #e4d7ff; background: #473363; font-size: 15px;
        padding: 7px 12px; border-radius: 6px; white-space: nowrap; }
      #recording-caption span { font-size: 22px; font-weight: 625; }
      #recording-pointer { background: white; border: 2px solid #6a3bd1; border-radius: 50%;
        width: 13px; height: 13px; position: fixed; z-index: 100; translate: -50% -50%;
        box-shadow: 0 0 0 2px #fff8, 0 2px 6px #0005; pointer-events: none; }
    `
    document.head.append(css)
    const caption = document.createElement('footer')
    caption.id = 'recording-caption'
    const tag = document.createElement('b')
    tag.textContent = browserLabel
    caption.append(tag, document.createElement('span'))
    document.body.append(caption)
    const pointer = document.createElement('div')
    pointer.id = 'recording-pointer'
    pointer.hidden = true
    document.body.append(pointer)
    window.addEventListener('pointermove', ({ clientX, clientY }) => {
      pointer.style.left = clientX + 'px'
      pointer.style.top = clientY + 'px'
      pointer.hidden = false
    }, { capture: true })
    await document.fonts.ready
  }, label)
}

async function shot(page, caption, duration) {
  if (caption) await page.locator('#recording-caption span').evaluate((node, value) => {
    node.textContent = value
  }, caption)
  const name = `frame-${frames.length}.png`
  await page.screenshot({ path: join(workspace, name), animations: 'disabled' })
  frames.push({ name, duration })
}

async function compose(page, content, caption) {
  const box = page.getByRole('textbox', { name: 'Message', exact: true })
  await box.click()
  for (const word of content.split(' ')) {
    await box.pressSequentially(word + ' ')
    await shot(page, caption, 0.16)
  }
  await button(page, 'Send message').click()
  await message(page, content).waitFor()
}

async function draw(page) {
  const bounds = await canvas(page).boundingBox()
  assert.ok(bounds)
  const points = [[54, 22], [56, 20], [58, 21], [60, 23], [62, 21], [64, 20], [66, 22]]
  const move = ([x, y]) => page.mouse.move(
    bounds.x + (x + 0.5) * bounds.width / 144,
    bounds.y + (y + 0.5) * bounds.height / 96,
  )
  const caption = 'Draw a bird on the canvas while sync is paused.'
  await button(page, 'Pencil').click()
  await button(page, 'Charcoal').click()
  await move(points[0])
  await shot(page, caption, 0.27)
  await page.mouse.down()
  for (const point of points.slice(1)) {
    await move(point)
    await shot(page, caption, 0.12)
  }
  await page.mouse.up()
  assert.equal(await colorAt(page), ink)
  await shot(page, caption, 0.9)
}

let server
let browser
try {
  server = await startServer({ port: 0, host: '127.0.0.1', dataDir: join(workspace, 'data'), publicOrigin: null })
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM ?? '/usr/bin/chromium', args: ['--no-sandbox'] })
  const contexts = await Promise.all(['A', 'B'].map(() => browser.newContext({ viewport, deviceScaleFactor: 1 })))
  const [a, b] = await Promise.all(contexts.map(context => context.newPage()))
  const base = `http://127.0.0.1:${server.port}`
  const url = `${base}/?room=cabin`
  await Promise.all([open(a, url, 'Browser A'), open(b, url, 'Browser B')])
  const identities = await Promise.all(contexts.map(async context => (await context.request.get(`${base}/api/me`)).json()))
  assert.notEqual(identities[0].id, identities[1].id)
  const originalColor = await colorAt(b)
  assert.notEqual(originalColor, ink)

  await shot(a, 'Start in a shared Pixelroom canvas.', 1.15)
  await button(a, 'Sync status').click()
  await shot(a, 'Pause syncing from the status menu.', 0.9)
  await button(a, 'Pause syncing').click()
  await status(a, 'offline')
  await shot(a, 'Browser A is now offline.', 1.1)

  const writeCaption = 'Send a chat message while sync is paused.'
  await compose(a, queued, writeCaption)
  await shot(a, writeCaption, 0.6)
  await draw(a)
  await button(a, 'Sync status').click()
  await a.getByText('2 edits are queued on this device.').waitFor()
  await shot(a, 'The chat message and the drawing are queued locally.', 1.6)
  assert.equal(await message(b, queued).count(), 0)
  assert.equal(await colorAt(b), originalColor)
  await shot(b, 'Browser B is online and is still showing the original canvas and chat.', 1.45)

  await shot(a, 'Resume syncing to send both queued changes.', 0.8)
  await button(a, 'Resume syncing').click()
  await Promise.all([
    status(a, 'synced'),
    message(b, queued).waitFor(),
    b.waitForFunction(expected => {
      const element = document.querySelector('canvas[aria-label="Pixel canvas"]')
      return [...element.getContext('2d').getImageData(60, 23, 1, 1).data].join(',') === expected
    }, ink),
  ])
  assert.equal(await message(b, queued).count(), 1)
  await shot(b, 'Browser B receives the bird and the queued chat message.', 1.5)
  await compose(b, reply, 'Send a reply from Browser B.')
  await message(a, reply).waitFor()
  await shot(b, 'Browser B sends its reply.', 0.7)
  await shot(a, 'Browser A receives the reply. Both browsers are synced.', 1.75)

  const concat = frames.map(({ name, duration }) => `file ${name}\nduration ${duration}`).join('\n')
  const manifest = join(workspace, 'frames.ffconcat')
  await writeFile(manifest, `ffconcat version 1.0\n${concat}\nfile ${frames.at(-1).name}\n`)
  await run('ffmpeg', ['-y', '-hide_banner', '-loglevel', 'error', '-f', 'concat', '-safe', '0',
    '-i', manifest, '-vf', 'fps=25', '-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p',
    '-movflags', '+faststart', '-an', output])
  console.log(output)
} finally {
  await browser?.close()
  await server?.close()
  await rm(workspace, { recursive: true, force: true })
}
