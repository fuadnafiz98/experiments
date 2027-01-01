import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { WebSocket } from 'ws'
import { Rooms } from '../sync/adapters/rooms.mjs'
import { digest } from '../sync/adapters/service/gateway.mjs'
import { seeds } from './drawing-rules.mjs'
import { startServer } from './server.mjs'

// Moves a room from the previous version to this one under people who have it open or saved.
// Run with OLD=<a built checkout of the previous version>.
if (!process.env.OLD) throw Error('Set OLD to a built checkout of the previous version')
const previous = await import(join(process.env.OLD, 'pixelroom/server.mjs'))
const dataDir = await mkdtemp(join(tmpdir(), 'upgrade-'))
const room = 'moving'
const author = { id: '0a1b2c3d-0000-4000-8000-000000000000', name: 'Hazel 0A1', color: '#427E9F', avatar: 3 }
const topic = digest(JSON.stringify(['pixelroom', room]))
let written = 0
async function write(store, count) {
  for (let left = count; left > 0; left -= 200) {
    await store.append(topic, Array.from({ length: Math.min(200, left) }, () => {
      const n = written++, id = 'seed-' + n
      const action = n % 5 === 4 ? { kind: 'react', messageId: 'seed-' + (n % 10 === 9 ? 5 * (n % 7) : n - 4), emoji: '👍', user: author.id }
        : { kind: 'chat', message: { id, author, text: 'Message ' + n, time: 1798000000000 + n * 1000, reactions: {} } }
      return [id, Buffer.from(JSON.stringify({ id, action }))]
    }))
  }
}
{
  const store = await Rooms.open(join(dataDir, 'rooms'), 1)
  await write(store, 1000)
  await store.close()
}

let server = await previous.startServer({ feed: 'off', host: '127.0.0.1', port: 0, publicOrigin: null, dataDir })
const { port } = server
const base = `http://127.0.0.1:${port}`
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
const errors = []

async function visit(context) {
  const page = await context.newPage()
  page.setDefaultTimeout(20000)
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`${base}/?room=${room}`)
  return page
}
const synced = page => page.locator('button[data-status="synced"]').waitFor()
const shown = page => page.evaluate(() => Array.from(document.querySelectorAll('.pr-chat-message'), node =>
  node.querySelector('p').textContent + ' ' + Array.from(node.querySelectorAll('.pr-chat-reaction'), button => button.textContent).sort().join(' ')))
const version = page => page.evaluate(() => new URL(document.querySelector('script[src*="app.js"]').src).searchParams.get('v'))

async function history() {
  const response = await fetch(`${base}/api/me`)
  const socket = new WebSocket(`${base.replace('http:', 'ws:')}/socket/${room}`, { headers: { Cookie: response.headers.get('set-cookie').split(';')[0], Origin: base } })
  const hello = JSON.parse((await once(socket, 'message'))[0])
  const messages = seeds.map(seed => ({ ...seed }))
  for (let after = '0'; ;) {
    const id = randomUUID()
    socket.send(JSON.stringify({ v: 1, g: hello.g, room, op: 'pull', id, after }))
    let page
    do page = JSON.parse((await once(socket, 'message'))[0]); while (page.id !== id)
    for (const data of page.deltas) {
      const { id, action } = JSON.parse(Buffer.from(data, 'base64'))
      if (action.kind === 'chat') messages.push({ ...action.message, id })
      if (action.kind === 'react') for (const message of messages) if (message.id === action.messageId) {
        const users = message.reactions[action.emoji] ?? []
        message.reactions = { ...message.reactions, [action.emoji]: users.includes(action.user) ? users.filter(user => user !== action.user) : [...users, action.user] }
      }
    }
    socket.send(JSON.stringify({ v: 1, g: hello.g, room, op: 'applied', next: page.next }))
    after = page.next
    if (page.next === page.head) break
    await new Promise(resolve => setTimeout(resolve, 80))
  }
  socket.close()
  return messages.map(message => message.text + ' ' + Object.entries(message.reactions).filter(([, users]) => users.length)
    .map(([emoji, users]) => emoji + users.length).sort().join(' '))
}

async function agrees(page, label, least = 60) {
  let last
  for (let i = 0; i < 80; i++) {
    const [expected, seen] = [await history(), await shown(page)]
    last = [expected.slice(-seen.length), seen]
    if (seen.length >= least && JSON.stringify(last[0]) === JSON.stringify(last[1])) return expected
    await new Promise(resolve => setTimeout(resolve, 250))
  }
  const at = last[1].findIndex((line, i) => line !== last[0][i])
  assert.fail(`${label}: ${last[1].length} shown, first difference at ${at}: shown ${JSON.stringify(last[1][at])}, history ${JSON.stringify(last[0][at])}`)
}

async function chat(page, text) {
  await page.getByRole('textbox', { name: 'Message', exact: true }).fill(text)
  await page.getByRole('button', { name: 'Send message' }).click()
  await page.getByText(text, { exact: true }).waitFor()
}

try {
  // Ann closes her tab with unsent work. Bob keeps the old page open, and it is not told to reload.
  const [ann, bob] = await Promise.all([browser.newContext({ viewport: { width: 1440, height: 900 } }), browser.newContext({ viewport: { width: 1440, height: 900 } })])
  let annPage = await visit(ann)
  const bobPage = await visit(bob)
  await Promise.all([synced(annPage), synced(bobPage)])
  const old = await version(bobPage)
  await bob.route('**/api/version', route => route.fulfill({ json: { version: old } }))
  await ann.setOffline(true)
  await annPage.locator('button[data-status="offline"]').waitFor()
  await chat(annPage, 'Written under the old version')
  await annPage.waitForTimeout(300)
  await annPage.close()

  await server.close()
  const store = await Rooms.open(join(dataDir, 'rooms'))
  await write(store, 600)
  await store.close()
  server = await startServer({ feed: 'off', host: '127.0.0.1', port, publicOrigin: null, dataDir })

  await ann.setOffline(false)
  const states = []
  ann.on('request', request => { if (new URL(request.url()).searchParams.has('state')) states.push(request.url()) })
  annPage = await visit(ann)
  await synced(annPage)
  assert.notEqual(await version(annPage), old)
  assert.equal(states.length, 1, 'the saved state of the old shape was read again from the server')
  const expected = await agrees(annPage, 'the new page over the old saved state')
  assert.equal(expected.filter(line => line.startsWith('Written under the old version')).length, 1)
  for (let i = 0; i < 40 && await annPage.locator('.pr-chat-earlier').count(); i++) { await annPage.locator('.pr-chat-earlier').click(); await annPage.waitForTimeout(40) }
  await agrees(annPage, 'the new page, scrolled all the way back', expected.length)
  console.log('PASS a saved state from the old version is replaced and its unsent edit is sent once')

  await synced(bobPage)
  assert.equal(await version(bobPage), old)
  await agrees(bobPage, 'the old page on the new server')
  await chat(bobPage, 'From the old page')
  await chat(annPage, 'From the new page')
  await agrees(bobPage, 'the old page after both wrote')
  await agrees(annPage, 'the new page after both wrote')
  console.log('PASS a page of the old version keeps working beside the new one')

  // A server that cannot give the state, such as the previous version, leaves the history to read.
  const cat = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  await cat.route(url => url.searchParams.has('state'), route => route.fulfill({ status: 404 }))
  const catPage = await visit(cat)
  await synced(catPage)
  await agrees(catPage, 'a new page without the state')
  assert.deepEqual(errors, [])
  console.log('PASS without the state a new page reads the history')
} finally {
  await browser.close()
  await server.close()
  await rm(dataDir, { recursive: true, force: true })
}
