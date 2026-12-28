import { checkRecovery } from './recovery-check.mjs'
import assert from 'node:assert/strict'
import { once } from 'node:events'
import { mkdir, mkdtemp, readFile, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { WebSocket } from 'ws'
import { startServer } from './server.mjs'

const dataDir = await mkdtemp(join(tmpdir(), 'pixelroom-test-'))
const screenshotDir = process.env.PIXELROOM_SCREENSHOTS
let browser
let server
const pageErrors = []
const desktop = { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 }
const canvas = page => page.getByLabel('Pixel canvas', { exact: true })
const synced = page => page.locator('button[data-status="synced"]').waitFor()
const message = (page, text) => page.getByText(text, { exact: true })
const row = (page, text) => page.locator('article').filter({ hasText: text })

async function sendChat(page, text) {
  const textbox = page.getByRole('textbox', { name: 'Message', exact: true })
  if (!await textbox.isVisible()) await page.getByRole('button', { name: 'Toggle room chat' }).click()
  await textbox.fill(text)
  await page.getByRole('button', { name: 'Send message' }).click()
  await message(page, text).waitFor()
}

async function stateAt(page, x, y) {
  return canvas(page).evaluate((element, [x, y]) => JSON.stringify([
    ...element.getContext('2d').getImageData(x * element.width / 144, y * element.height / 96, 1, 1).data,
  ]), [x, y])
}

async function canvasMatches(page, x, y, expected) {
  await page.waitForFunction(([x, y, expected]) => {
    const canvas = document.querySelector('canvas[aria-label="Pixel canvas"]')
    if (!canvas) return false
    const color = canvas.getContext('2d').getImageData(x * canvas.width / 144, y * canvas.height / 96, 1, 1).data
    return JSON.stringify([...color]) === expected
  }, [x, y, expected])
}

async function checkProxy(base) {
  const response = await fetch(`${base}/api/me`)
  assert.equal(response.status, 200)
  const me = await response.json()
  const header = response.headers.get('set-cookie')
  assert.match(header, /HttpOnly; SameSite=Strict/)
  const cookie = header.split(';')[0]
  const socketUrl = `${base.replace('http:', 'ws:')}/socket/proxy-check`
  for (const headers of [{ Cookie: cookie, Origin: 'https://other.invalid' }, { Origin: base }]) {
    const socket = new WebSocket(socketUrl, { headers })
    assert.match((await once(socket, 'error'))[0].message, /403/)
  }
  const socket = new WebSocket(socketUrl, { headers: { Cookie: cookie, Origin: base } })
  const hello = JSON.parse((await once(socket, 'message'))[0])
  assert.equal(hello.user, me.id)
  const id = 'proxy-test'
  const packet = { id, action: { kind: 'react', messageId: 'demo-1', emoji: '👍', user: 'someone_else' } }
  socket.send(JSON.stringify({ v: 1, g: hello.g, room: hello.room, op: 'push', id,
    data: Buffer.from(JSON.stringify(packet)).toString('base64') }))
  assert.equal((await once(socket, 'close'))[0], 1008)
  assert.equal((await fetch(`${base}/api/me`, { headers: { Cookie: cookie } }).then(res => res.json())).id, me.id)
  console.log('Same-origin upgrade, signed guest identity and app frame validation passed')
}

async function checkHelloRace(page) {
  const source = await readFile(new URL('../browser/dist/index.js', import.meta.url), 'utf8')
  await page.route('**/__test/replica.js', route => route.fulfill({ contentType: 'text/javascript', body: source }))
  const envelope = { v: 1, room: 'hello-race', g: 'test-generation' }
  const delta = Buffer.from(JSON.stringify({ id: 'existing', action: 2 })).toString('base64')
  await page.routeWebSocket('**/socket/hello-race', socket => {
    socket.onMessage(text => {
      const frame = JSON.parse(text)
      if (frame.op === 'pull') {
        socket.send(JSON.stringify({ ...envelope, op: 'page', id: frame.id, after: frame.after,
          next: '1', head: '1', deltas: frame.after === '0' ? [delta] : [] }))
      }
    })
    socket.send(JSON.stringify({ ...envelope, op: 'hello', tenant: 'demo', user: 'guest', device: 'browser' }))
    socket.send(JSON.stringify({ ...envelope, op: 'changed', head: '1' }))
  })
  const snapshot = await page.evaluate(async () => {
    const { createReplica } = await import('/__test/replica.js')
    const replica = createReplica({ endpoint: '/socket', room: 'hello-race', key: 'race', initial: 0,
      reduce: (value, delta) => value + delta })
    try {
      return await new Promise((resolve, reject) => {
        const timeout = setTimeout(() => reject(Error('Hello race timed out')), 5000)
        replica.subscribe(() => {
          const view = replica.getSnapshot()
          if (['error', 'resync', 'denied', 'synced'].includes(view.status)) { clearTimeout(timeout); resolve(view) }
        })
        void replica.start()
      })
    } finally { replica.stop() }
  })
  assert.deepEqual(snapshot, { value: 2, status: 'synced', cursor: '1', pending: 0 })
  console.log('Change delivered immediately after hello passed')
}

async function screenshots(browser, base) {
  if (!screenshotDir) return
  await mkdir(screenshotDir, { recursive: true })
  for (const [filename, options] of [
    ['pixelroom.png', desktop],
    ['pixelroom-mobile.png', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 }],
  ]) {
    const context = await browser.newContext(options)
    try {
      const page = await context.newPage()
      await page.goto(base)
      await synced(page)
      await page.evaluate(() => document.fonts.ready)
      await page.screenshot({ path: join(screenshotDir, filename), fullPage: true, animations: 'disabled' })
    } finally { await context.close() }
  }
}

try {
  server = await startServer({ port: 0, host: '127.0.0.1', dataDir, publicOrigin: null })
  const { port } = server
  const base = `http://127.0.0.1:${port}`
  await checkProxy(base)
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM ?? '/usr/bin/chromium', args: ['--no-sandbox'] })
  const contextA = await browser.newContext(desktop)
  const contextB = await browser.newContext(desktop)
  const pageA = await contextA.newPage()
  const pageB = await contextB.newPage()
  for (const page of [pageA, pageB]) page.on('pageerror', error => pageErrors.push(error))
  const peerRoom = `${base}/?room=browser-check`
  await Promise.all([pageA.goto(peerRoom), pageB.goto(peerRoom)])
  await Promise.all([synced(pageA), synced(pageB)])
  await checkHelloRace(pageA)
  await checkRecovery(pageA,base)
  const [idA, idB] = await Promise.all([contextA, contextB].map(async context => (await context.request.get(`${base}/api/me`)).json()))
  assert.notEqual(idA.id, idB.id)
  assert.equal(await pageA.evaluate(() => document.cookie.includes('pixelroom=')), false)

  await sendChat(pageA, 'A message from the first browser')
  await message(pageB, 'A message from the first browser').waitFor()
  const reactionRow = row(pageB, 'A message from the first browser')
  await reactionRow.hover()
  await reactionRow.getByRole('button', { name: 'Add reaction' }).click()
  await reactionRow.getByRole('button', { name: '👍', exact: true }).click()
  await row(pageA, 'A message from the first browser').getByRole('button', { name: /^👍/ }).waitFor()

  await pageA.getByRole('button', { name: 'Pencil', exact: true }).click()
  const x = 10, y = 10
  const before = await stateAt(pageA, x, y)
  const bounds = await canvas(pageA).boundingBox()
  assert.ok(bounds)
  await pageA.mouse.click(bounds.x + (x + 0.5) * bounds.width / 144, bounds.y + (y + 0.5) * bounds.height / 96)
  await synced(pageA)
  const after = await stateAt(pageA, x, y)
  assert.notEqual(after, before)
  await canvasMatches(pageB, x, y, after)
  console.log('Cross-browser chat, reactions and canvas propagation passed')

  const tab = await contextA.newPage()
  tab.on('pageerror', error => pageErrors.push(error))
  await tab.goto(peerRoom)
  await message(tab, 'A message from the first browser').waitFor()
  await Promise.all([sendChat(tab, 'Concurrent write from a second tab'), sendChat(pageA, 'Concurrent write from the first tab')])
  for (const target of [pageA, tab, pageB]) {
    for (const text of ['Concurrent write from a second tab', 'Concurrent write from the first tab']) {
      await message(target, text).waitFor()
      assert.equal(await message(target, text).count(), 1)
    }
  }
  console.log('Concurrent writes from tabs sharing an identity and IndexedDB passed')

  await pageA.getByRole('button', { name: 'Sync status' }).click()
  await pageA.getByRole('button', { name: 'Pause syncing' }).click()
  await tab.close()
  await sendChat(pageA, 'Queued on disk while syncing was paused')
  assert.equal(await message(pageB, 'Queued on disk while syncing was paused').count(), 0)
  await pageA.reload()
  await message(pageB, 'Queued on disk while syncing was paused').waitFor()
  assert.equal(await message(pageB, 'Queued on disk while syncing was paused').count(), 1)
  console.log('IndexedDB pending writes survived reload and replayed once')

  await contextA.setOffline(true)
  await sendChat(pageA, 'Queued during browser network loss')
  assert.equal(await message(pageB, 'Queued during browser network loss').count(), 0)
  await contextA.setOffline(false)
  await message(pageB, 'Queued during browser network loss').waitFor()
  console.log('Browser network loss and automatic reconnect passed')

  const retryPage = await contextA.newPage()
  retryPage.on('pageerror', error => pageErrors.push(error))
  let dropped = false
  await retryPage.routeWebSocket('**/socket/receipt-check', socket => {
    const upstream = socket.connectToServer()
    upstream.onMessage(data => {
      const frame = JSON.parse(data)
      if (!dropped && frame.op === 'ack') { dropped = true; socket.close(); return }
      socket.send(data)
    })
  })
  await retryPage.goto(`${base}/?room=receipt-check`)
  await synced(retryPage)
  await sendChat(retryPage, 'Committed before the acknowledgment was lost')
  const observer = await contextB.newPage()
  await observer.goto(`${base}/?room=receipt-check`)
  await message(observer, 'Committed before the acknowledgment was lost').waitFor()
  assert.equal(dropped, true)
  await retryPage.reload()
  await message(retryPage, 'Committed before the acknowledgment was lost').waitFor()
  await synced(retryPage)
  assert.equal(await message(observer, 'Committed before the acknowledgment was lost').count(), 1)
  console.log('Dropped acknowledgment and durable replay passed')

  await server.close()
  server = await startServer({ port, host: '127.0.0.1', dataDir, publicOrigin: null })
  const contextC = await browser.newContext(desktop)
  const pageC = await contextC.newPage()
  pageC.on('pageerror', error => pageErrors.push(error))
  await pageC.goto(peerRoom)
  await message(pageC, 'Queued during browser network loss').waitFor()
  await canvasMatches(pageC, x, y, after)
  await sendChat(pageA, 'Delivered after restarting the native workers')
  await message(pageC, 'Delivered after restarting the native workers').waitFor()
  const stable = await (await contextA.request.get(`${base}/api/me`)).json()
  assert.equal(stable.id, idA.id)
  console.log('Persistent identity, durable history and reconnect across server restart passed')

  assert.deepEqual(pageErrors.map(error => error.message), [])
  await screenshots(browser, base)
} finally {
  await browser?.close()
  await server?.close()
  await rm(dataDir, { recursive: true, force: true })
}
