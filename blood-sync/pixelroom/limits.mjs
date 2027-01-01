import { chromium } from 'playwright-core'
import { mkdtemp, readFile, rm, mkdir } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { Rooms } from '../sync/adapters/rooms.mjs'
import { digest } from '../sync/adapters/service/gateway.mjs'
import { startServer } from './server.mjs'

const sdk = await readFile(process.env.SDK ?? new URL('../browser/dist/index.js', import.meta.url), 'utf8')
const app = process.env.APP ?? 'meadow'
const room = app === 'pulse' ? 'world' : 'limits'
const histories = (process.env.HISTORY ?? '1000,10000,50000').split(',').map(Number)
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
const show = value => console.log(JSON.stringify(value))

async function site(history) {
  const dataDir = await mkdtemp(join(tmpdir(), 'limits-'))
  await mkdir(dataDir, { recursive: true })
  const store = await Rooms.open(join(dataDir, 'rooms'), 1)
  const topic = digest(JSON.stringify([app, room]))
  for (let done = 0; done < history;) {
    const entries = Array.from({ length: Math.min(256, history - done) }, (_, i) => {
      const id = 'seed-' + (done + i)
      const action = app === 'pulse' ? { vote: 0 } : { cell: (done + i) % 500, team: 0, name: 'Seed' }
      return [id, Buffer.from(JSON.stringify({ id, action }))]
    })
    await store.append(topic, entries)
    done += entries.length
  }
  await store.close()
  const server = await startServer({ feed: 'off', host: '127.0.0.1', port: 0, publicOrigin: null, dataDir })
  return { base: `http://127.0.0.1:${server.port}`, async close() { await server.close(); await rm(dataDir, { recursive: true, force: true }) } }
}

async function visit(base) {
  const context = await browser.newContext()
  const page = await context.newPage()
  await page.route('**/limits-sdk.js', route => route.fulfill({ contentType: 'text/javascript', body: sdk }))
  await page.goto(`${base}/health`)
  await page.evaluate(async ({ app, room }) => {
    const { createReplica } = await import('/limits-sdk.js')
    const me = await (await fetch('/api/me')).json()
    window.act = () => app === 'pulse' ? { vote: 0 } : { cell: 1, team: me.avatar, name: me.name }
    window.replica = createReplica({ endpoint: '/' + app, room, key: 'limits', schema: 'pulse-1',
      initial: app === 'pulse' ? { totals: [0, 0, 0, 0] } : { total: 0 },
      reduce: (state, action) => app === 'pulse' ? { totals: state.totals.map((n, i) => i === action.vote ? n + 1 : n) } : { total: state.total + 1 } })
    window.total = () => { const { value } = replica.getSnapshot(); return value.total ?? value.totals[0] }
    window.until = ok => new Promise(resolve => {
      const check = () => { if (ok(replica.getSnapshot())) { off(); resolve(performance.now()) } }
      const off = replica.subscribe(check)
      check()
    })
  }, { app, room })
  return { page, context }
}

try {
  for (const history of histories) {
    const s = await site(history)
    const { page, context } = await visit(s.base)
    show(await page.evaluate(async history => {
      const began = performance.now()
      void replica.start()
      const at = await Promise.race([until(v => v.status === 'synced' && total() >= history), new Promise(r => setTimeout(r, 100000))])
      return { test: 'join', history, seconds: at ? +((at - began) / 1000).toFixed(2) : 'over 100', total: total() }
    }, history))
    await context.close()
    await s.close()
  }
  const s = await site(0)
  for (const rate of [5, 20, 50]) {
    const a = await visit(s.base)
    const b = await visit(s.base)
    for (const { page } of [a, b]) await page.evaluate(async () => { await replica.start(); await until(v => v.status === 'synced') })
    show(await a.page.evaluate(async rate => {
      const before = total()
      const errors = {}
      const sends = []
      const began = performance.now()
      let sent = 0
      while (performance.now() - began < 10000) {
        while (sent < (performance.now() - began) / 1000 * rate) {
          sent++
          sends.push(replica.send(act()).catch(({ message }) => { errors[message] = (errors[message] ?? 0) + 1 }))
        }
        await new Promise(resolve => setTimeout(resolve, 5))
      }
      await Promise.all(sends)
      const stopped = performance.now()
      const done = await until(v => v.pending === 0)
      return { test: 'taps', rate, sent, errors, drained: +((done - stopped) / 1000).toFixed(2), added: total() - before, status: replica.getSnapshot().status }
    }, rate))
    await a.context.close()
    await b.context.close()
  }
  await s.close()
} finally {
  await browser.close()
}
