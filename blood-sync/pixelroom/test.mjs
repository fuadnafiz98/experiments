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
  const old = new WebSocket(socketUrl, { headers: { Cookie: cookie, Origin: base } })
  const greeting = JSON.parse((await once(old, 'message'))[0])
  old.send(JSON.stringify({ v: 1, g: greeting.g, room: greeting.room, op: 'live',
    data: Buffer.from(JSON.stringify({ ...me, x: null, y: null })).toString('base64') }))
  assert.equal((await once(old, 'close'))[0], 1008)
  const talk = async path => {
    const socket = new WebSocket(`${base.replace('http:', 'ws:')}/${path}`, { headers: { Cookie: cookie, Origin: base } })
    const seen = []
    socket.on('message', data => { const frame = JSON.parse(data); if (frame.op === 'live') seen.push(frame) })
    const hello = JSON.parse((await once(socket, 'message'))[0])
    return { socket, seen, say: value => socket.send(JSON.stringify({ v: 1, g: hello.g, room: hello.room, op: 'live',
      data: Buffer.from(JSON.stringify({ ...me, ...value })).toString('base64') })) }
  }
  const [one, two, apart] = await Promise.all([talk('socket/live-check'), talk('socket/live-check'), talk('socket/live-apart')])
  for (let x = 0; x < 20; x++) one.say({ tab: '0000000a', x, y: 0 })
  two.say({ tab: '0000000b', x: 5, y: 5 })
  await new Promise(resolve => setTimeout(resolve, 300))
  assert.deepEqual(two.seen.map(frame => JSON.parse(Buffer.from(frame.data, 'base64')).x), Array.from({ length: 20 }, (_, x) => x))
  assert.equal(new Set(two.seen.map(frame => frame.source)).size, 1)
  assert.equal(one.seen.length, 1)
  assert.equal(apart.seen.length, 0)
  for (let x = 0; x < 300; x++) one.say({ tab: '0000000a', x: x % 144, y: 0 })
  assert.equal((await once(one.socket, 'close'))[0], 4008)
  assert.ok(two.seen.length <= 85)
  for (const { socket } of [two, apart]) socket.close()
  const notes = await Promise.all([talk('notes/live-notes'), talk('notes/live-notes')])
  notes[0].say({ x: null, y: null })
  await new Promise(resolve => setTimeout(resolve, 200))
  assert.equal(notes[1].seen.length, 1)
  for (const { socket } of notes) socket.close()
  const socket = new WebSocket(socketUrl, { headers: { Cookie: cookie, Origin: base } })
  const hello = JSON.parse((await once(socket, 'message'))[0])
  assert.equal(hello.user, me.id)
  assert.notEqual(hello.live, false)
  const id = 'proxy-test'
  const packet = { id, action: { kind: 'react', messageId: 'demo-1', emoji: '👍', user: 'someone_else' } }
  socket.send(JSON.stringify({ v: 1, g: hello.g, room: hello.room, op: 'push', id,
    data: Buffer.from(JSON.stringify(packet)).toString('base64') }))
  assert.equal((await once(socket, 'close'))[0], 1008)
  assert.equal((await fetch(`${base}/api/me`, { headers: { Cookie: cookie } }).then(res => res.json())).id, me.id)
  console.log('Same-origin upgrade, signed guest identity and app frame validation passed')
}

async function checkLimits() {
  const limitedDir = await mkdtemp(join(tmpdir(), 'pixelroom-limit-'))
  const limited = await startServer({ port: 0, host: '127.0.0.1', dataDir: limitedDir, publicOrigin: null, visitorLimit: 3 })
  try {
    const base = `http://127.0.0.1:${limited.port}`
    const cookie = (await fetch(`${base}/api/me`)).headers.get('set-cookie').split(';')[0]
    const join = address => new Promise(resolve => {
      const socket = new WebSocket(`${base.replace('http:', 'ws:')}/socket/limit`, { headers: { Cookie: cookie, Origin: base, 'X-Forwarded-For': address } })
      socket.once('open', () => resolve(socket))
      socket.once('error', error => resolve(error.message))
    })
    const first = [await join('203.0.113.5'), await join('9.9.9.9, 203.0.113.5'), await join('203.0.113.5')]
    assert.ok(first.every(socket => socket instanceof WebSocket))
    assert.match(await join('1.2.3.4, 203.0.113.5'), /429/)
    assert.ok(await join('203.0.113.6') instanceof WebSocket)
    for (const end of ['1', '2:3', 'ffff:1:2:3']) assert.ok(await join(`2001:db8:1:2:${end.includes('ffff') ? end : ':' + end}`) instanceof WebSocket)
    assert.match(await join('2001:0db8:1:2::99'), /429/)
    assert.ok(await join('2001:db8:1:3::1') instanceof WebSocket)
    first[0].close()
    await once(first[0], 'close')
    await new Promise(resolve => setTimeout(resolve, 100))
    assert.ok(await join('203.0.113.5') instanceof WebSocket)
    const { version } = await (await fetch(`${base}/api/version`)).json()
    const page = await (await fetch(base)).text()
    const cached = async path => (await fetch(base + path)).headers.get('cache-control')
    const studio = await (await fetch(`${base}/studio.html`)).text()
    const studioVersion = studio.match(/\/studio\.js\?v=([a-f0-9]{16})"/)[1]
    for (const [accept, encoding] of [['gzip, deflate, br', 'br'], ['gzip', 'gzip'], ['identity', null]]) {
      const response = await fetch(`${base}/app.js`, { headers: { 'Accept-Encoding': accept } })
      assert.equal(response.headers.get('content-encoding'), encoding)
      assert.equal(await response.text(), await readFile(new URL('dist/app.js', import.meta.url), 'utf8'))
    }
    assert.equal((await fetch(`${base}/app.js.br`)).status, 404)
    for (const name of ['studio.js', 'studio.css']) {
      assert.ok(studio.includes(`"/${name}?v=${studioVersion}"`))
      assert.match(await cached(`/${name}?v=${studioVersion}`), /immutable$/)
      assert.equal(await cached(`/${name}?v=${version}`), 'no-store')
    }
    for (const name of ['app.js', 'app.css']) {
      assert.ok(page.includes(`"/${name}?v=${version}"`))
      assert.match(await cached(`/${name}?v=${version}`), /^private, .*immutable$/)
      assert.equal(await cached(`/${name}?v=0000000000000000`), 'no-store')
      assert.equal(await cached(`/${name}`), 'no-store')
    }
    for (const path of ['/', '/index.html', '/studio.html', '/api/me', '/api/version']) assert.equal(await cached(path), 'no-store')
  } finally {
    await limited.close()
    await rm(limitedDir, { recursive: true, force: true })
  }
  console.log('Visitor limit and cache rules passed')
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
  server = await startServer({ port: 0, host: '127.0.0.1', dataDir, publicOrigin: null, visitorLimit: 0 })
  const { port } = server
  const base = `http://127.0.0.1:${port}`
  await checkProxy(base)
  await checkLimits()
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

  for (const target of [pageA, tab, pageB]) {
    assert.equal(await target.locator('[class*="demo-cursor-"]').count(), 0)
    const area = await canvas(target).boundingBox()
    await target.mouse.move(area.x + area.width / 2, area.y + area.height / 2)
    await target.mouse.move(area.x + area.width / 3, area.y + area.height / 3)
    await target.mouse.move(2, 2)
  }
  for (const target of [pageA, tab, pageB]) await target.waitForFunction(() => {
    const cursors = [...document.querySelectorAll('.remote-cursor--live')]
    return cursors.length === 2 && cursors.every(cursor => /^33\./.test(cursor.style.left))
  }, null, { timeout: 5000 })
  for (const [target, own] of [[pageA, 1], [tab, 1], [pageB, 0]]) {
    assert.equal(await target.locator('.remote-cursor--live').filter({ hasText: '(you)' }).count(), own)
  }
  console.log('Every tab shows the others, and cursors stay when the pointer leaves')

  const area = await canvas(pageA).boundingBox()
  const at = (x, y) => [area.x + (x + .5) * area.width / 144, area.y + (y + .5) * area.height / 96]
  const cells = [[20, 30], [35, 30], [50, 40], [65, 30]]
  const blank = await Promise.all(cells.map(([x, y]) => stateAt(pageB, x, y)))
  const cursorBefore = await pageB.evaluate(() => document.querySelector('canvas').toDataURL())
  await pageA.getByRole('button', { name: 'Terracotta', exact: true }).click()
  await pageA.mouse.move(...at(...cells[0]))
  await pageA.mouse.down()
  for (const cell of cells) {
    await pageA.mouse.move(...at(...cell), { steps: 5 })
    for (const target of [pageB, tab]) await canvasMatches(target, ...cell, JSON.stringify([0xc7, 0x6d, 0x66, 255]))
  }
  const late = await contextB.newPage()
  await late.routeWebSocket('**/socket/**', socket => {
    const server = socket.connectToServer()
    server.onMessage(text => { if (JSON.parse(text).op !== 'live') socket.send(text) })
  })
  await late.goto(peerRoom)
  await synced(late)
  assert.equal(await stateAt(late, ...cells[0]), blank[0], 'the stroke must not be saved before it ends')
  await late.close()
  const during = await pageB.evaluate(() => document.querySelector('canvas').toDataURL())
  assert.notEqual(during, cursorBefore)
  await pageA.mouse.up()
  await synced(pageA)
  await pageB.waitForTimeout(3600)
  const [endA, endB] = await Promise.all([pageA, pageB].map(page => canvas(page).evaluate(element => element.toDataURL())))
  assert.equal(endA, endB)
  assert.equal(endB, during)
  await pageB.reload()
  await synced(pageB)
  await canvasMatches(pageB, ...cells[1], JSON.stringify([0xc7, 0x6d, 0x66, 255]))
  console.log('Strokes appear on other screens while they are drawn, then stay once saved')

  await pageA.getByRole('button', { name: 'Sky', exact: true }).click()
  const rows = [60, 63, 66, 69, 72, 75, 78, 81]
  for (const y of rows) {
    await pageA.mouse.move(...at(10, y))
    await pageA.mouse.down()
    await pageA.mouse.move(...at(40, y), { steps: 3 })
    await pageA.mouse.up()
  }
  await pageB.waitForTimeout(3600)
  await synced(pageA)
  for (const target of [pageA, pageB]) for (const y of rows) await canvasMatches(target, 25, y, JSON.stringify([0x74, 0xbc, 0xe4, 255]))
  const undo = pageA.getByRole('button', { name: 'Undo', exact: true })
  await undo.click()
  await pageB.waitForFunction(() => {
    const canvas = document.querySelector('canvas[aria-label="Pixel canvas"]')
    const color = canvas.getContext('2d').getImageData(25 * canvas.width / 144, 81 * canvas.height / 96, 1, 1).data
    return color[0] !== 0x74 || color[1] !== 0xbc
  })
  await canvasMatches(pageB, 25, 78, JSON.stringify([0x74, 0xbc, 0xe4, 255]))
  console.log('Quick strokes are all kept, and undo removes only the last one')

  const { version } = await (await contextB.request.get(`${base}/api/version`)).json()
  const open = await contextB.newPage()
  let loads = 0
  open.on('load', () => loads++)
  await open.goto(peerRoom)
  await synced(open)
  assert.ok(await open.evaluate(version => document.querySelector(`script[src$="v=${version}"]`), version) !== null)
  await open.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await open.waitForTimeout(400)
  assert.equal(loads, 1)
  await open.route('**/api/version', route => route.fulfill({ json: { version: 'newer' } }))
  const spot = await canvas(open).boundingBox()
  await open.mouse.move(spot.x + 40, spot.y + 40)
  await open.mouse.down()
  await open.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await open.waitForTimeout(400)
  assert.equal(loads, 1, 'an update must not interrupt a stroke')
  await open.mouse.up()
  await synced(open)
  await open.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await open.waitForTimeout(1500)
  await synced(open)
  await open.evaluate(() => document.dispatchEvent(new Event('visibilitychange')))
  await open.waitForTimeout(500)
  assert.equal(loads, 2, 'an open page must reload exactly once for a new version')
  await open.close()
  console.log('Open pages update themselves once, but never during a stroke')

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
