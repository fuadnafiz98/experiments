// Opens chat rooms with a long history in the real app. HISTORY=1500,10000 PROFILE=typical|long|reactions ROW=1 SLOW=1
import { rm } from 'node:fs/promises'
import { chatEdit, seedRoom, startServer, chromium } from './lib.mjs'
const histories = (process.env.HISTORY ?? '1500,2000').split(',').map(Number)
const profile = process.env.PROFILE ?? 'typical'
const room = 'long-chat'
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
async function visit(base, lastText, slow) {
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
  await page.goto(`${base}/?room=${room}`)
  const assets = httpKB
  await page.waitForFunction(text => Array.from(document.querySelectorAll('.pr-chat-message p')).some(node => node.textContent === text), lastText, { timeout: 590000 })
  const shownAt = (performance.now() - began) / 1000
  await page.locator('button[data-status="synced"]').waitFor({ timeout: 590000 })
  const seconds = (performance.now() - began) / 1000
  const result = { seconds: +seconds.toFixed(2), lastShown: +shownAt.toFixed(2), socketKB: Math.round(socketKB), httpKB: Math.round(httpKB - assets), errors: errors.length ? errors : undefined }
  if (process.env.ROW && !slow) Object.assign(result, await page.evaluate(async () => {
    const db = await new Promise(r => { const q = indexedDB.open('blood-browser-v1', 1); q.onsuccess = () => r(q.result) })
    const run = (mode, work) => new Promise((resolve, reject) => { const tx = db.transaction('replicas', mode); let out; work(tx.objectStore('replicas'), v => out = v); tx.oncomplete = () => resolve(out); tx.onerror = () => reject(tx.error) })
    const key = await run('readonly', (s, set) => { s.getAllKeys().onsuccess = e => set(e.target.result[0]) })
    const times = []
    let row
    for (let i = 0; i < 12; i++) {
      const t = performance.now()
      await run('readwrite', (s, set) => { s.get(key).onsuccess = e => { row = e.target.result; s.put(row, key) } })
      times.push(performance.now() - t)
    }
    times.sort((a, b) => a - b)
    return { rowMessages: row.state.messages.length, rowWriteMs: +times[6].toFixed(1), rowJsonKB: Math.round(JSON.stringify({ ...row.state, pixels: 0 }).length / 1000) }
  }))
  await context.close()
  return result
}
try {
  for (const history of histories) {
    const { dataDir, seedSeconds } = await seedRoom('pixelroom', room, history, n => chatEdit(n, profile))
    let lastText
    for (let n = history - 1; !lastText; n--) { const e = chatEdit(n, profile); if (e.action.kind === 'chat') lastText = e.action.message.text }
    const server = await startServer({ feed: 'off', host: '127.0.0.1', port: 0, publicOrigin: null, dataDir })
    const base = `http://127.0.0.1:${server.port}`
    for (const [visitor, slow] of [['first', false], ['second', false], ...process.env.SLOW ? [['slow phone', true]] : []]) {
      console.log(JSON.stringify({ profile, history, visitor, ...await visit(base, lastText, slow), rssMB: Math.round(server.stats().rss / 1e6) }))
    }
    await server.close()
    await rm(dataDir, { recursive: true, force: true })
  }
} finally { await browser.close() }
