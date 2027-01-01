import assert from 'node:assert/strict'
import { once } from 'node:events'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { WebSocket } from 'ws'
import { startServer } from './server.mjs'

const dataDir = await mkdtemp(join(tmpdir(), 'pulse-test-'))
const options = { host: '127.0.0.1', port: 0, publicOrigin: null, dataDir, feed: '200' }
const errors = []
let server
let browser

async function open(base, settings) {
  const context = await browser.newContext(settings)
  const page = await context.newPage()
  page.setDefaultTimeout(9000)
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`${base}/pulse`)
  await synced(page)
  return page
}
const synced = page => page.locator('#status[data-status=synced]').waitFor()
const sum = page => page.evaluate(() => window.replica.getSnapshot().value.totals.reduce((a, b) => a + b, 0))
const reaches = (page, total) => page.waitForFunction(total => {
  const { value, pending } = window.replica.getSnapshot()
  return pending === 0 && value.totals.reduce((a, b) => a + b, 0) === total
}, total)
const people = (page, count) => page.waitForFunction(count => document.querySelector('#people').textContent === count, String(count))
const tap = (page, count) => page.evaluate(async count => {
  await Promise.all(Array.from({ length: count }, (_, i) => window.replica.send({ vote: i % 4 })))
}, count)
const drained = page => page.waitForFunction(() => window.replica.getSnapshot().pending === 0)

async function visitor(base, path = 'pulse/world') {
  const cookie = (await fetch(`${base}/api/me`)).headers.get('set-cookie').split(';')[0]
  const socket = new WebSocket(`${base.replace('http', 'ws')}/${path}`, { headers: { Cookie: cookie, Origin: base } })
  const [first] = await Promise.race([once(socket, 'message'), once(socket, 'error').then(([error]) => { throw error })])
  const hello = JSON.parse(first)
  return { socket, say: body => socket.send(JSON.stringify({ v: 1, room: 'world', g: hello.g, ...body })) }
}

try {
  server = await startServer(options)
  let base = `http://127.0.0.1:${server.port}`
  browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
  const a = await open(base, { viewport: { width: 1200, height: 900 } })
  const b = await open(base, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  await Promise.all([people(a, 2), people(b, 2)])
  await Promise.all([a, b].map(page => page.waitForFunction(() => Number(document.querySelector('#total').textContent.replace(',', '')) > 100 && document.querySelectorAll('#sites li').length === 7)))
  assert.match(await a.locator('#about').textContent(), /^Simulated/)
  for (const page of [a, b]) assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
  await b.locator('#votes button').first().tap()
  await reaches(a, 1)
  for (let i = 0; i < 10; i++) { await tap(a, 60); await drained(a) }
  await Promise.all([reaches(a, 601), reaches(b, 601)])
  console.log('PASS live values, people and rapid taps on two screens')

  const read = server.stats().snapshotReads
  const c = await open(base)
  assert.equal(await sum(c), 601)
  assert.ok(server.stats().snapshotReads > read)
  await people(a, 3)
  await c.close()
  await people(a, 2)
  console.log('PASS a newcomer opens from a snapshot and is counted in and out')

  const lost = await browser.newContext()
  let deaf = false
  let swallowed = 0
  await lost.routeWebSocket(/pulse/, route => {
    const up = route.connectToServer()
    up.onMessage(message => {
      if (deaf && /"op":"(acks?|event|page)"/.test(message)) { swallowed++; return }
      route.send(message)
    })
  })
  const d = await lost.newPage()
  d.on('pageerror', error => errors.push(error.message))
  await d.goto(`${base}/pulse`)
  await synced(d)
  deaf = true
  await d.evaluate(() => { for (let i = 0; i < 20; i++) void window.replica.send({ vote: 0 }) })
  await a.waitForFunction(() => window.replica.getSnapshot().cursor === '602' || Number(window.replica.getSnapshot().cursor) > 602)
  await d.evaluate(() => window.replica.pause())
  assert.ok(swallowed > 0)
  deaf = false
  await tap(d, 5)
  assert.equal(await d.evaluate(() => window.replica.getSnapshot().pending), 25)
  for (let i = 0; i < 8; i++) { await tap(a, 60); await drained(a) }
  await d.evaluate(() => window.replica.resume())
  await Promise.all([a, b, d].map(page => reaches(page, 601 + 25 + 480)))
  console.log('PASS returning after lost receipts and a long absence counts every tap once')

  await assert.rejects(visitor(base, 'pulse/other'), /404/)
  for (const body of [{ op: 'live', data: Buffer.from('{}').toString('base64') },
    ...[{ vote: 4 }, { vote: 0, extra: 1 }].map(action => ({ op: 'push', id: 'x', data: Buffer.from(JSON.stringify({ id: 'x', action })).toString('base64') }))]) {
    const bad = await visitor(base)
    bad.say(body)
    assert.equal((await once(bad.socket, 'close'))[0], 1008)
  }
  await lost.close()
  console.log('PASS other rooms, presence frames and invalid votes are refused')

  const { port } = server
  await server.close()
  await a.locator('#status[data-status=offline]').waitFor()
  server = await startServer({ ...options, port })
  await Promise.all([synced(a), synced(b)])
  await tap(b, 1)
  await Promise.all([a, b].map(page => reaches(page, 1107)))
  await people(a, 2)
  const e = await open(base)
  assert.equal(await sum(e), 1107)
  assert.deepEqual(errors, [])
  console.log('PASS totals, people and live values return after a server restart')
} finally {
  await browser?.close()
  await server?.close()
  await rm(dataDir, { recursive: true, force: true })
}
