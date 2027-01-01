import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { mkdtemp, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { WebSocket } from 'ws'
import * as Y from '../sync/adapters/node_modules/yjs/dist/yjs.mjs'
import { noteRules, noteStart } from '../sync/adapters/document.mjs'
import { Rooms } from '../sync/adapters/rooms.mjs'
import { digest } from '../sync/adapters/service/gateway.mjs'
import { startServer } from './server.mjs'

// A note with a long history opens from the server's document. What people see is checked against
// the whole history, through offline edits on both sides, undo, a newcomer and a server restart.
const dataDir = await mkdtemp(join(tmpdir(), 'notes-history-'))
const room = 'long-note'
let seed = 5
const dice = limit => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return Math.floor(seed / 4294967296 * limit) }

// Three people typing in turns, with deletions, each seeing the others between turns.
function typed(count) {
  const docs = [0, 1, 2].map(() => { const doc = new Y.Doc(); Y.applyUpdate(doc, Y.encodeStateAsUpdate(noteStart())); return doc })
  const updates = []
  for (const doc of docs) doc.on('update', (update, origin) => { if (origin !== 'sync') updates.push(update) })
  let at = 0
  for (let n = 0; updates.length < count; n++) {
    const who = docs[Math.floor(n / 300) % 3], text = who.getText('note')
    if (n % 300 === 0) { for (const a of docs) for (const b of docs) if (a !== b) Y.applyUpdate(a, Y.encodeStateAsUpdate(b), 'sync'); at = dice(text.length + 1) }
    at = Math.min(at, text.length)
    const roll = dice(100)
    if (roll < 75) text.insert(at++, roll < 10 ? ' ' : String.fromCharCode(97 + dice(26)))
    else if (roll < 93 && at > 0) text.delete(--at, 1)
    else at = dice(text.length + 1)
  }
  return updates.slice(0, count)
}

{
  const store = await Rooms.open(join(dataDir, 'rooms'), 1)
  const topic = digest(JSON.stringify(['notes', room]))
  const updates = typed(3000)
  for (let done = 0; done < updates.length; done += 250) {
    await store.append(topic, updates.slice(done, done + 250).map((update, i) => {
      const id = 'seed-' + (done + i)
      return [id, Buffer.from(JSON.stringify({ id, action: { update: Buffer.from(update).toString('base64') } }))]
    }))
  }
  await store.close()
}

const open = (port = 0) => startServer({ feed: 'off', host: '127.0.0.1', port, publicOrigin: null, dataDir })
let server = await open()
const base = `http://127.0.0.1:${server.port}`
const browser = await chromium.launch({ executablePath: '/usr/bin/chromium', args: ['--no-sandbox'] })
const errors = []

async function visitor() {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  const page = await context.newPage()
  page.setDefaultTimeout(15000)
  page.on('pageerror', error => errors.push(error.message))
  const asked = { state: 0, socket: 0 }
  page.on('request', request => { if (new URL(request.url()).searchParams.has('state')) asked.state++ })
  page.on('websocket', socket => socket.on('framereceived', ({ payload }) => { asked.socket += payload.length }))
  await page.goto(`${base}/studio.html?room=${room}&mode=notes`)
  await page.locator('[data-status=synced]').waitFor()
  return { context, page, asked, note: page.getByLabel('Journal', { exact: true }) }
}

async function member() {
  const response = await fetch(`${base}/api/me`)
  const Cookie = response.headers.get('set-cookie').split(';')[0]
  const socket = new WebSocket(`${base.replace('http:', 'ws:')}/notes/${room}`, { headers: { Cookie, Origin: base } })
  const hello = JSON.parse((await once(socket, 'message'))[0])
  const answer = async id => { for (;;) { const frame = JSON.parse((await once(socket, 'message'))[0]); if (frame.id === id) return frame } }
  const say = body => socket.send(JSON.stringify({ v: 1, g: hello.g, room, ...body }))
  return { Cookie, hello, socket, answer, say }
}

// Reads the whole history the way a client without any of this does.
async function history() {
  const { socket, answer, say } = await member()
  const doc = noteStart()
  for (let after = '0'; ;) {
    const id = randomUUID()
    say({ op: 'pull', id, after })
    const page = await answer(id)
    assert.equal(page.op, 'page')
    for (const data of page.deltas) Y.applyUpdate(doc, Buffer.from(JSON.parse(Buffer.from(data, 'base64')).action.update, 'base64'))
    say({ op: 'applied', next: page.next })
    after = page.next
    if (page.next === page.head) break
    await new Promise(resolve => setTimeout(resolve, 80))
  }
  socket.close()
  return doc.getText('note').toString()
}

// Somebody who opens the note from the server's state, as browsers do, and types at its end.
async function typist() {
  const { Cookie, hello, socket, answer, say } = await member()
  const response = await fetch(`${base}/notes/${room}?state=${noteRules.schema}`, { headers: { Cookie } })
  assert.equal(response.status, 200)
  const { g, seq, state } = await response.json()
  assert.equal(g, hello.g)
  assert.ok(BigInt(seq) >= 3000n)
  const doc = noteRules.unpack(state)
  const updates = []
  doc.on('update', update => updates.push(update))
  return {
    stop: () => socket.close(),
    async type(count) {
      for (let i = 0; i < count; i++) doc.getText('note').insert(doc.getText('note').length, String.fromCharCode(65 + i % 26))
      while (updates.length) {
        const [first, ...more] = updates.splice(0, 32).map(update => {
          const id = randomUUID()
          return { id, data: Buffer.from(JSON.stringify({ id, action: { update: Buffer.from(update).toString('base64') } })).toString('base64') }
        })
        say({ op: 'push', ...first, ...more.length && { more } })
        const frame = await answer(first.id)
        assert.ok(['ack', 'acks'].includes(frame.op), frame.error)
        await new Promise(resolve => setTimeout(resolve, 70))
      }
    },
  }
}

async function agree(visitors, label) {
  let last
  for (let i = 0; i < 60; i++) {
    const expected = await history()
    last = [expected, ...await Promise.all(visitors.map(({ note }) => note.inputValue()))]
    if (last.every(text => text === expected)) return expected
    await new Promise(resolve => setTimeout(resolve, 250))
  }
  assert.fail(`${label}: lengths ${last.map(text => text.length)}, the first is the history`)
}

try {
  const [ann, bob] = await Promise.all([visitor(), visitor()])
  assert.equal(ann.asked.state, 1)
  assert.ok(ann.asked.socket < 4000, `opening used ${ann.asked.socket} bytes of the socket`)
  const first = await agree([ann, bob], 'on opening')
  assert.ok(first.length > 1000)
  console.log('PASS a note with 3,000 edits opens from one state of', first.length, 'characters')

  const other = await typist()
  await ann.page.locator('[data-status]').click()
  await ann.page.locator('[data-status=offline]').waitFor()
  await ann.note.fill('ANN WAS HERE ' + first)
  await bob.page.locator('[data-status]').click()
  await bob.page.locator('[data-status=offline]').waitFor()
  await bob.note.fill(first.slice(0, 200) + ' BOB TOO ' + first.slice(200))
  await other.type(400)
  await Promise.all([ann, bob].map(({ page }) => page.locator('[data-status=offline]').click()))
  await Promise.all([ann, bob].map(({ page }) => page.locator('[data-status=synced]').waitFor()))
  const merged = await agree([ann, bob], 'after offline edits on both sides')
  assert.ok(merged.startsWith('ANN WAS HERE ') && merged.includes(' BOB TOO ') && merged.length === first.length + 13 + 9 + 400)
  assert.equal(ann.asked.state, 2, 'came back through the state')
  console.log('PASS offline edits on both sides merge with 400 edits made meanwhile')

  // The server's document forgets deleted text. Undo still brings it back, for a newcomer too.
  await ann.note.fill(merged.replace('ANN WAS HERE ', ''))
  await ann.page.locator('[data-status=synced]').waitFor()
  await other.type(300)
  const cat = await visitor()
  assert.ok(!(await agree([ann, bob, cat], 'after deleting')).includes('ANN WAS HERE'))
  await ann.note.focus()
  await ann.page.keyboard.press('Control+z')
  const undone = await agree([ann, bob, cat], 'after undo')
  assert.ok(undone.startsWith('ANN WAS HERE '))
  await cat.note.fill(undone + ' CAT')
  await agree([ann, bob, cat], 'after the newcomer typed')
  console.log('PASS undo restores text the server had dropped, and a newcomer can go on typing')

  const { port } = server
  other.stop()
  await server.close()
  server = await open(port)
  const dan = await visitor()
  await agree([ann, bob, cat, dan], 'after a restart')
  await dan.note.fill((await dan.note.inputValue()).replace(' BOB TOO ', ' DAN '))
  const last = await agree([ann, bob, cat, dan], 'typing after a restart')
  assert.ok(last.includes(' DAN ') && !last.includes('BOB TOO'))
  assert.deepEqual(errors, [])
  console.log('PASS the note is the same after a server restart')
} finally {
  await browser.close()
  await server.close()
  await rm(dataDir, { recursive: true, force: true })
}
