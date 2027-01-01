import assert from 'node:assert/strict'
import { randomUUID } from 'node:crypto'
import { once } from 'node:events'
import { mkdtemp, readdir, rm } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { chromium } from 'playwright-core'
import { WebSocket } from 'ws'
import { Rooms } from '../sync/adapters/rooms.mjs'
import { digest } from '../sync/adapters/service/gateway.mjs'
import { seeds } from './drawing-rules.mjs'
import { startServer } from './server.mjs'

// A long chat opens from its latest messages. Everything older stays reachable by scrolling back,
// and reactions to old messages agree for everybody, checked against the whole history.
const dataDir = await mkdtemp(join(tmpdir(), 'chat-history-'))
const room = 'long-talk'
const author = { id: '0a1b2c3d-0000-4000-8000-000000000000', name: 'Hazel 0A1', color: '#427E9F', avatar: 3 }
const emoji = ['❤️', '👍', '✨', '🎨', '😂', '🔥']

{
  const store = await Rooms.open(join(dataDir, 'rooms'), 1)
  const topic = digest(JSON.stringify(['pixelroom', room]))
  const edit = n => {
    const id = 'seed-' + n
    if (n % 4 === 3) return { id, action: { kind: 'react', messageId: n % 12 === 3 ? 'seed-' + 4 * (n * 7 % Math.ceil(n / 4)) : 'seed-' + (n - 3), emoji: emoji[n % 5], user: author.id } }
    if (n % 4 === 2) return { id, action: { kind: 'draw', pixels: [n % 13824, 0x8b64e8] } }
    return { id, action: { kind: 'chat', message: { id, author, text: 'Message ' + n + ' é🎨', time: 1798000000000 + n * 1000, reactions: {} } } }
  }
  for (let done = 0; done < 1600; done += 200) {
    await store.append(topic, Array.from({ length: 200 }, (_, i) => edit(done + i)).map(packet => [packet.id, Buffer.from(JSON.stringify(packet))]))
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
  const asked = { state: 0, parts: 0, socket: 0 }
  page.on('request', request => {
    const url = new URL(request.url())
    if (url.searchParams.has('part')) asked.parts++
    else if (url.searchParams.has('state')) asked.state++
  })
  page.on('websocket', socket => socket.on('framereceived', ({ payload }) => { asked.socket += payload.length }))
  await page.goto(`${base}/?room=${room}`)
  await page.locator('button[data-status="synced"]').waitFor()
  return { context, page, asked }
}

// What the chat shows, oldest first: the text and the reactions of every message on the page.
const shown = page => page.evaluate(() => Array.from(document.querySelectorAll('.pr-chat-message'), node =>
  node.querySelector('p').textContent + ' ' + Array.from(node.querySelectorAll('.pr-chat-reaction'), button => button.textContent).sort().join(' ')))

async function scrollBack(page) {
  const done = await page.evaluate(async () => {
    for (let i = 0; i < 1500; i++) {
      const button = document.querySelector('.pr-chat-earlier')
      if (!button) return true
      button.click()
      await new Promise(resolve => setTimeout(resolve, 20))
    }
    return false
  })
  assert.ok(done, 'the start of the chat was not reached')
}

// Reads the whole history the way a client without any of this does, and folds it with every message kept.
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
    assert.equal(page.op, 'page')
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

async function writer() {
  const response = await fetch(`${base}/api/me`)
  const me = await response.json()
  const socket = new WebSocket(`${base.replace('http:', 'ws:')}/socket/${room}`, { headers: { Cookie: response.headers.get('set-cookie').split(';')[0], Origin: base } })
  const hello = JSON.parse((await once(socket, 'message'))[0])
  let count = 0
  return {
    stop: () => socket.close(),
    async write(total, old = []) {
      for (let done = 0; done < total; done += 32) {
        const edits = Array.from({ length: Math.min(32, total - done) }, () => {
          const id = randomUUID()
          const n = count++
          const action = n % 8 === 7 && old.length ? { kind: 'react', messageId: old[n % old.length], emoji: emoji[n % 6], user: me.id }
            : { kind: 'chat', message: { id, author: me, text: 'Later ' + n, time: Date.now(), reactions: {} } }
          return { id, data: Buffer.from(JSON.stringify({ id, action })).toString('base64') }
        })
        const [first, ...more] = edits
        socket.send(JSON.stringify({ v: 1, g: hello.g, room, op: 'push', ...first, ...more.length && { more } }))
        for (;;) {
          const frame = JSON.parse((await once(socket, 'message'))[0])
          if (frame.id !== first.id) continue
          assert.ok(['ack', 'acks'].includes(frame.op), frame.error)
          break
        }
        await new Promise(resolve => setTimeout(resolve, 70))
      }
    },
  }
}

// The page shows the end of the history. How far back depends on how far somebody scrolled.
async function agrees(page, least, label) {
  let last
  for (let i = 0; i < 60; i++) {
    const [expected, seen] = [await history(), await shown(page)]
    last = [expected.slice(-seen.length), seen]
    if (seen.length >= Math.min(least, expected.length) && JSON.stringify(last[0]) === JSON.stringify(last[1])) return seen.length
    await new Promise(resolve => setTimeout(resolve, 250))
  }
  const at = last[1].findIndex((line, i) => line !== last[0][i])
  assert.fail(`${label}: ${last[1].length} shown, first difference at ${at}: shown ${JSON.stringify(last[1][at])}, history ${JSON.stringify(last[0][at])}`)
}

// The button under a message that shows one reaction and how many people gave it, such as 🔥2.
const reaction = (page, text, label) => page.locator('.pr-chat-message', { has: page.getByText(text, { exact: true }) })
  .locator('.pr-chat-reaction').filter({ hasText: new RegExp('^' + label + '$', 'u') })

async function react(page, text, choice) {
  const message = page.locator('.pr-chat-message', { has: page.getByText(text, { exact: true }) })
  await message.getByLabel('Add reaction').click()
  await message.getByRole('group', { name: 'Choose an emoji' }).getByRole('button', { name: choice, exact: true }).click()
}

try {
  const ann = await visitor()
  assert.deepEqual([ann.asked.state, ann.asked.parts], [1, 0], 'one state and no old messages to open')
  assert.ok(ann.asked.socket < 4000, `opening used ${ann.asked.socket} bytes of the socket`)
  assert.equal((await shown(ann.page)).length, 60)
  await agrees(ann.page, 60, 'on opening')
  await scrollBack(ann.page)
  const all = await agrees(ann.page, 804, 'scrolled back')
  assert.equal(all, 804)
  console.log('PASS opens from the latest messages and scrolls back through all', all, 'with', ann.asked.parts, 'parts')

  // A second tab shares what the first one saved.
  const tab = await ann.context.newPage()
  await tab.goto(`${base}/?room=${room}`)
  await tab.locator('button[data-status="synced"]').waitFor()
  await agrees(tab, 60, 'a second tab')
  await tab.close()

  const bob = await visitor()
  await scrollBack(bob.page)
  await react(ann.page, 'Message 4 é🎨', '🔥')
  await reaction(bob.page, 'Message 4 é🎨', '🔥1').click()
  await reaction(ann.page, 'Message 4 é🎨', '🔥2').waitFor()
  await react(bob.page, 'Message 4 é🎨', '🔥')
  await reaction(ann.page, 'Message 4 é🎨', '🔥1').waitFor()
  await agrees(ann.page, 804, 'after reacting to an old message')
  await agrees(bob.page, 804, 'the other visitor')
  const cat = await visitor()
  await scrollBack(cat.page)
  await agrees(cat.page, 804, 'somebody who came later')
  console.log('PASS reactions to old messages reach everybody, and somebody who comes later')

  const crowd = await writer()
  const old = ['seed-0', 'seed-4', 'seed-400', 'seed-1201', 'demo-1', 'missing']
  await crowd.write(330, old)
  await agrees(ann.page, 804, 'while the chat grows under a reader')
  await agrees(cat.page, 60, 'at the latest messages')

  await scrollBack(ann.page)
  await ann.context.setOffline(true)
  await ann.page.locator('button[data-status="offline"]').waitFor()
  await ann.page.getByRole('textbox', { name: 'Message', exact: true }).fill('Written on the train')
  await ann.page.getByRole('button', { name: 'Send message' }).click()
  await ann.page.getByText('Written on the train', { exact: true }).waitFor()
  await react(ann.page, 'Message 8 é🎨', '✨')
  await crowd.write(500, old)
  const writing = crowd.write(200, old)
  await ann.context.setOffline(false)
  await writing
  await ann.page.locator('button[data-status="synced"]').waitFor()
  await agrees(ann.page, 804, 'back from offline')
  await scrollBack(bob.page)
  await agrees(bob.page, 1700, 'the other visitor, all the way back')
  assert.equal(await bob.page.getByText('Written on the train', { exact: true }).count(), 1)
  assert.equal(await reaction(bob.page, 'Message 8 é🎨', '✨[12]').count(), 1)
  console.log('PASS offline work comes back once to a chat that grew by 700')

  // A reload reads the parts it already has from the browser, and a restarted server makes lost ones again.
  const before = bob.asked.parts
  let served = 0
  const network = await bob.context.newCDPSession(bob.page)
  await network.send('Network.enable')
  network.on('Network.responseReceived', ({ response }) => { if (new URL(response.url).searchParams.has('part') && !response.fromDiskCache) served++ })
  await bob.page.reload()
  await bob.page.locator('button[data-status="synced"]').waitFor()
  await scrollBack(bob.page)
  await agrees(bob.page, 1700, 'after a reload')
  assert.ok(bob.asked.parts > before && served === 0, `${served} parts were fetched again`)
  const { port } = server
  crowd.stop()
  await server.close()
  const kept = await readdir(join(dataDir, 'snapshots'))
  for (const name of kept) if (name.endsWith('.parts')) await rm(join(dataDir, 'snapshots', name), { recursive: true })
  server = await open(port)
  const dan = await visitor()
  await scrollBack(dan.page)
  await agrees(dan.page, 1700, 'after a restart without the saved parts')
  await agrees(ann.page, 804, 'a visitor from before the restart')
  assert.deepEqual(errors, [])
  console.log('PASS parts are kept by the browser and made again by a server that lost them')
} finally {
  await browser.close()
  await server.close()
  await rm(dataDir, { recursive: true, force: true })
}
