// Opens notes with a long history in the real app. HISTORY=300,2000
import { rm } from 'node:fs/promises'
import { noteEdits, seedRoom, startServer, chromium } from './lib.mjs'
const histories = (process.env.HISTORY ?? '300,2000').split(',').map(Number)
const room = 'long-note'
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
async function visit(base, expected, slow) {
  const context = await browser.newContext({ viewport: { width: 1400, height: 900 } })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  const network = await context.newCDPSession(page)
  let socketKB = 0, httpKB = 0
  await network.send('Network.enable')
  network.on('Network.webSocketFrameReceived', ({ response }) => { socketKB += response.payloadData.length / 1000 })
  network.on('Network.loadingFinished', ({ encodedDataLength }) => { httpKB += encodedDataLength / 1000 })
  if (slow) await network.send('Emulation.setCPUThrottlingRate', { rate: 4 })
  const began = performance.now()
  await page.goto(`${base}/studio.html?room=${room}&mode=notes`)
  const assets = httpKB
  await page.waitForFunction(text => document.querySelector('textarea')?.value === text, expected, { timeout: 590000, polling: 50 })
  const shownAt = (performance.now() - began) / 1000
  await page.locator('[data-status=synced]').waitFor({ timeout: 590000 })
  const seconds = (performance.now() - began) / 1000
  const result = { seconds: +seconds.toFixed(2), textShown: +shownAt.toFixed(2), socketKB: Math.round(socketKB), httpKB: Math.round(httpKB - assets), errors: errors.length ? errors : undefined }
  if (process.env.ROW && !slow) Object.assign(result, await page.evaluate(async () => {
    const db = await new Promise(r => { const q = indexedDB.open('blood-browser-v1', 1); q.onsuccess = () => r(q.result) })
    const run = (mode, work) => new Promise((resolve, reject) => { const tx = db.transaction('replicas', mode); let out; work(tx.objectStore('replicas'), v => out = v); tx.oncomplete = () => resolve(out); tx.onerror = () => reject(tx.error) })
    const key = await run('readonly', (s, set) => { s.getAllKeys().onsuccess = e => set(e.target.result[0]) })
    const row = await run('readonly', (s, set) => { s.get(key).onsuccess = e => set(e.target.result) })
    return { stateKB: +(row.state.length / 1000).toFixed(1) }
  }))
  await context.close()
  return result
}
try {
  for (const history of histories) {
    const began = performance.now()
    const { updates, text } = noteEdits(history)
    const expected = text()
    const { dataDir } = await seedRoom('notes', room, history, n => ({ id: 'seed-' + n, action: { update: Buffer.from(updates[n]).toString('base64') } }))
    const server = await startServer({ feed: 'off', host: '127.0.0.1', port: 0, publicOrigin: null, dataDir })
    const base = `http://127.0.0.1:${server.port}`
    for (const [visitor, slow] of [['first', false], ['second', false], ...process.env.SLOW ? [['slow phone', true]] : []]) {
      console.log(JSON.stringify({ history, characters: expected.length, visitor, ...await visit(base, expected, slow), rssMB: Math.round(server.stats().rss / 1e6) }))
    }
    await server.close()
    await rm(dataDir, { recursive: true, force: true })
  }
} finally { await browser.close() }
