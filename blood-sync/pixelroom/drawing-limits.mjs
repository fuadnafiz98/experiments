import { createHash } from 'node:crypto'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { Rooms } from '../sync/adapters/rooms.mjs'
import { digest } from '../sync/adapters/service/gateway.mjs'
import { startServer } from './server.mjs'

// Opens drawings with a long history in the real app and times the first and later visitors.
const histories = (process.env.HISTORY ?? '300,2000,10000').split(',').map(Number)
const room = 'long-drawing'
const colors = [0x25283a, 0x8b64e8, 0x74bce4, 0x77a968, 0xf2d795, 0xc76d66, 0xf6f0e2, -1]
const author = { id: '0a1b2c3d-0000-4000-8000-000000000000', name: 'Hazel 0A1', color: '#427E9F', avatar: 3 }
let seed = 7
const dice = limit => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return Math.floor(seed / 4294967296 * limit) }

function edit(number) {
  const id = 'seed-' + number
  if (number % 20 === 19) return { id, action: { kind: 'chat', message: { id, author, text: 'Message ' + number + ' about the drawing', time: 1798000000000 + number, reactions: {} } } }
  if (number % 50 === 30 && number > 50) return { id, action: { kind: 'react', messageId: 'seed-' + (number - 11), emoji: '👍', user: author.id } }
  const color = colors[dice(colors.length)]
  const pixels = []
  let x = dice(144), y = dice(96)
  for (let i = 4 + dice(40); i--;) {
    pixels.push(y * 144 + x, color)
    x = Math.min(143, Math.max(0, x + dice(3) - 1))
    y = Math.min(95, Math.max(0, y + dice(3) - 1))
  }
  return { id, action: { kind: 'draw', pixels } }
}

async function seeded(history) {
  const dataDir = await mkdtemp(join(tmpdir(), 'drawing-'))
  seed = 7
  const store = await Rooms.open(join(dataDir, 'rooms'), 1)
  const topic = digest(JSON.stringify(['pixelroom', room]))
  for (let done = 0; done < history;) {
    const entries = Array.from({ length: Math.min(256, history - done) }, (_, i) => edit(done + i))
      .map(packet => [packet.id, Buffer.from(JSON.stringify(packet))])
    await store.append(topic, entries)
    done += entries.length
  }
  await store.close()
  return dataDir
}

const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
async function visit(base, history, slow) {
  const context = await browser.newContext({ viewport: { width: 1400, height: 900 } })
  const page = await context.newPage()
  const network = await context.newCDPSession(page)
  let received = 0
  await network.send('Network.enable')
  network.on('Network.webSocketFrameReceived', ({ response }) => { received += response.payloadData.length })
  if (slow) await network.send('Emulation.setCPUThrottlingRate', { rate: 4 })
  const began = performance.now()
  await page.goto(`${base}/?room=${room}`)
  await page.waitForFunction(text => Array.from(document.querySelectorAll('.room-chat-host *')).some(node => node.textContent === text),
    'Message ' + (history - 1 - history % 20) + ' about the drawing', { timeout: 110000 })
  await page.waitForFunction(() => document.body.innerText.includes('Synced'), undefined, { timeout: 60000 })
  const seconds = (performance.now() - began) / 1000
  await page.waitForTimeout(200)
  const shown = await page.evaluate(() => {
    const canvas = document.querySelector('canvas')
    return Array.from(canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data).join() +
      Array.from(document.querySelectorAll('.room-chat-host *')).filter(node => !node.children.length).map(node => node.textContent).join('|')
  })
  await context.close()
  return { seconds: +seconds.toFixed(2), receivedKB: Math.round(received / 1000), shown: createHash('sha256').update(shown).digest('hex').slice(0, 12) }
}

try {
  for (const history of histories) {
    const dataDir = await seeded(history)
    const server = await startServer({ feed: 'off', host: '127.0.0.1', port: 0, publicOrigin: null, dataDir })
    const base = `http://127.0.0.1:${server.port}`
    for (const [visitor, slow] of [['first', false], ['second', false], ['slow phone', true]]) {
      console.log(JSON.stringify({ history, visitor, ...await visit(base, history, slow) }))
    }
    await server.close()
    await rm(dataDir, { recursive: true, force: true })
  }
} finally {
  await browser.close()
}
