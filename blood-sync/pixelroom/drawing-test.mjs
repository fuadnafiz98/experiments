import assert from 'node:assert/strict'
import { createHash, randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { mkdtemp, readdir, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { WebSocket } from 'ws'
import { startServer } from './server.mjs'

// Returns to a long drawing with offline work, while others draw and after a server restart.
const dataDir = await mkdtemp(join(tmpdir(), 'drawing-test-'))
const open = (port = 0) => startServer({ feed: 'off', host: '127.0.0.1', port, publicOrigin: null, dataDir })
let server = await open()
const base = `http://127.0.0.1:${server.port}`
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
const room = 'returning'
const errors = []

async function visitor() {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()
  page.setDefaultTimeout(8000)
  page.on('pageerror', error => errors.push(error.message))
  let received = 0
  page.on('websocket', socket => socket.on('framereceived', ({ payload }) => { received += payload.length }))
  await page.goto(`${base}/?room=${room}`)
  await page.locator('button[data-status="synced"]').waitFor()
  return { context, page, received: () => received }
}

const view = async page => createHash('sha256').update(await page.evaluate(() => {
  const canvas = document.querySelector('canvas[aria-label="Pixel canvas"]')
  const chat = Array.from(document.querySelectorAll('.pr-chat-message')).map(node => node.textContent)
  return canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data.join() + JSON.stringify(chat)
})).digest('hex')

async function same(pages) {
  let views
  for (let i = 0; i < 50; i++) {
    views = await Promise.all(pages.map(view))
    if (new Set(views).size === 1) return
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  assert.fail('visitors disagree: ' + views.map(value => value.slice(0, 8)))
}

async function writer() {
  const response = await fetch(`${base}/api/me`)
  const me = await response.json()
  const socket = new WebSocket(`${base.replace('http:', 'ws:')}/socket/${room}`, { headers: { Cookie: response.headers.get('set-cookie').split(';')[0], Origin: base } })
  const hello = JSON.parse((await once(socket, 'message'))[0])
  let count = 0
  let failed
  socket.on('close', (code, reason) => failed?.(Error(`writer closed: ${code} ${reason}`)))
  return {
    stop: () => socket.close(),
    async write(total) {
      for (let done = 0; done < total; done += 32) {
        const edits = Array.from({ length: Math.min(32, total - done) }, () => {
          const id = randomUUID()
          const n = count++
          const action = n % 25 === 24
            ? { kind: 'chat', message: { id, author: me, text: 'Note ' + n + ' é🎨', time: Date.now(), reactions: {} } }
            : { kind: 'draw', pixels: [(n * 37) % 13824, n % 3 ? 0x8b64e8 : -1, (n * 101) % 13824, 0x77a968] }
          return { id, data: Buffer.from(JSON.stringify({ id, action })).toString('base64') }
        })
        const [first, ...more] = edits
        const id = first.id
        const answered = new Promise((resolve, reject) => {
          failed = reject
          const listen = data => {
            const frame = JSON.parse(data)
            if (frame.id !== id) return
            socket.off('message', listen)
            if (['ack', 'acks'].includes(frame.op)) resolve()
            else reject(Error(frame.error ?? frame.op))
          }
          socket.on('message', listen)
        })
        socket.send(JSON.stringify({ v: 1, g: hello.g, room, op: 'push', ...first, ...more.length && { more } }))
        await answered
        await new Promise(resolve => setTimeout(resolve, 70))
      }
    },
  }
}

// The server allows each person about 30 messages a second, so several people share the work.
async function crowdOf(size) {
  const writers = await Promise.all(Array.from({ length: size }, writer))
  return {
    write: total => Promise.all(writers.map(each => each.write(total / size))),
    stop: () => writers.forEach(each => each.stop()),
  }
}

async function chat(page, text) {
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill(text)
  await page.getByRole('button', { name: 'Send message' }).click()
  await page.getByText(text, { exact: true }).waitFor()
}

try {
  const [ann, bob] = await Promise.all([visitor(), visitor()])
  const crowd = await crowdOf(8)
  await crowd.write(200)
  await chat(ann.page, 'Before the trip')
  await same([ann.page, bob.page])

  await ann.context.setOffline(true)
  await ann.page.locator('button[data-status="offline"]').waitFor()
  await chat(ann.page, 'Written on the train')
  const box = await ann.page.getByLabel('Pixel canvas', { exact: true }).boundingBox()
  await ann.page.mouse.move(box.x + 50, box.y + 50)
  await ann.page.mouse.down()
  await ann.page.mouse.move(box.x + 200, box.y + 90, { steps: 8 })
  await ann.page.mouse.up()
  await crowd.write(3000)
  const before = ann.received()
  const writing = crowd.write(600)
  await ann.context.setOffline(false)
  await writing
  await ann.page.locator('button[data-status="synced"]').waitFor()
  await same([ann.page, bob.page])
  assert.equal(await bob.page.getByText('Written on the train', { exact: true }).count(), 1)
  const cost = ann.received() - before
  assert.ok(cost < 600000, `coming back took ${cost} bytes`)
  console.log('PASS came back to 3,600 missed edits with offline work', cost, 'bytes')

  const late = await Promise.all([visitor(), visitor(), visitor()])
  await same([ann.page, ...late.map(({ page }) => page)])
  await late[0].page.getByLabel('Add reaction').first().click()
  console.log('PASS newcomers see the same drawing and chat')
  for (const { context } of late) await context.close()

  const stuck = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await stuck.newPage()
  let tries = 0
  await page.route('**/socket/*?state=*', route => tries++ ? route.continue() : undefined)
  await page.goto(`${base}/?room=${room}`)
  await page.locator('button[data-status="synced"]').waitFor({ timeout: 40000 })
  assert.equal(tries, 2)
  await same([ann.page, page])
  await stuck.close()
  console.log('PASS a download that stops moving is given up and tried again')

  await crowd.write(2000)
  crowd.stop()
  for (let i = 0; !(await readdir(join(dataDir, 'snapshots')).catch(() => [])).some(name => name.endsWith('.json')) && i < 20; i++) {
    const { context } = await visitor()
    await context.close()
  }
  assert.ok((await readdir(join(dataDir, 'snapshots'))).some(name => name.endsWith('.json')))
  const { port } = server
  await server.close()
  server = await open(port)
  const after = await visitor()
  assert.ok(after.received() < 200000)
  await chat(after.page, 'After the restart')
  await ann.page.getByText('After the restart', { exact: true }).waitFor()
  await same([ann.page, bob.page, after.page])
  await after.page.reload()
  await after.page.locator('button[data-status="synced"]').waitFor()
  await same([ann.page, after.page])
  assert.deepEqual(errors, [])
  console.log('PASS the drawing opens fast after a server restart')
} finally {
  await browser.close()
  await server.close()
  await rm(dataDir, { recursive: true, force: true })
}
