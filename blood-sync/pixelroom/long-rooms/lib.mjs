import { fileURLToPath } from 'node:url'
import { mkdtemp } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
export const TREE = process.env.TREE ?? fileURLToPath(new URL('../..', import.meta.url))
export const { Rooms } = await import(TREE + '/sync/adapters/rooms.mjs')
export const { digest } = await import(TREE + '/sync/adapters/service/gateway.mjs')
export const { startServer } = await import(TREE + '/pixelroom/server.mjs')
export const { chromium } = await import(TREE + '/pixelroom/node_modules/playwright-core/index.mjs')
export const Y = await import(TREE + '/sync/adapters/node_modules/yjs/dist/yjs.mjs')
const people = Array.from({ length: 6 }, (_, i) => ({ id: `0a1b2c3d-0000-4000-8000-00000000000${i}`, name: 'Hazel 0A' + i, color: '#427E9F', avatar: i }))
let seed = 7
export const dice = limit => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return Math.floor(seed / 4294967296 * limit) }
const words = 'the lake looks great with those pines maybe add a boat near dock I love colours on mountain can we fix roof sky sunset is too dark lol yes agreed nice'.split(' ')
const emoji = ['❤️', '👍', '✨', '🎨', '😂', '🔥']
// One chat log edit. Profiles: typical, long (500 characters of emoji and CJK), reactions (two reactions per message, some to old ones).
export function chatEdit(n, profile) {
  let state = Math.imul(n + 1, 2654435761) >>> 0
  const dice = limit => { state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return Math.floor(state / 4294967296 * limit) }
  const id = 'seed-' + n
  if (profile === 'reactions' && n % 3) {
    const back = n % 30 === 1 ? dice(Math.max(1, n)) : dice(12) + 1
    let target = n - back; while (target > 0 && target % 3) target--
    return { id, action: { kind: 'react', messageId: 'seed-' + Math.max(0, target), emoji: emoji[dice(6)], user: people[dice(6)].id } }
  }
  let text
  if (profile === 'long') { text = ''; while (text.length < 498) text += dice(2) ? '🎨' : String.fromCharCode(0x4e00 + dice(20000)); text = text.slice(0, 494) + ' #' + n % 10000 }
  else { text = 'Message ' + n; for (let i = 2 + dice(9); i--;) text += ' ' + words[dice(words.length)] }
  return { id, action: { kind: 'chat', message: { id, author: people[n % 6], text, time: 1798000000000 + n * 1000, reactions: {} } } }
}
export async function seedRoom(tenant, room, count, make) {
  const dataDir = await mkdtemp(join(tmpdir(), 'fable-bench-'))
  const store = await Rooms.open(join(dataDir, 'rooms'), 1)
  const topic = digest(JSON.stringify([tenant, room]))
  const began = performance.now()
  let last
  for (let done = 0; done < count;) {
    const entries = []
    let bytes = 0
    while (entries.length < 256 && done < count) {
      const packet = make(done)
      const data = Buffer.from(JSON.stringify(packet))
      if (bytes + data.length > 1000000) break
      bytes += data.length; entries.push([packet.id, data]); done++; last = packet
    }
    await store.append(topic, entries)
  }
  await store.close()
  return { dataDir, last, seedSeconds: +((performance.now() - began) / 1000).toFixed(1) }
}
// Simulated typing into the shared note: mostly appended characters, some edits in the middle and deletions.
export function noteEdits(count) {
  const doc = new Y.Doc(), text = doc.getText('note')
  const base = new Y.Doc(); base.clientID = 1
  base.getText('note').insert(0, 'Meet at the trailhead at 7 am. Follow the river through the pines until the path opens onto the lake.\n\nWhat to bring\n•  A sketchbook and a soft pencil\n•  A picnic for the dock\n•  A warm layer for sunset\n\nField observations\n')
  Y.applyUpdate(doc, Y.encodeStateAsUpdate(base))
  const updates = []
  doc.on('update', (update, origin) => { if (origin !== 'sync') updates.push(update) })
  const docs = [doc]
  for (let i = 1; i < 3; i++) { const other = new Y.Doc(); Y.applyUpdate(other, Y.encodeStateAsUpdate(base)); other.on('update', (update, origin) => { if (origin !== 'sync') updates.push(update) }); docs.push(other) }
  let at = text.length
  for (let n = 0; updates.length < count; n++) {
    // Writers take turns in runs, and see each other's work between runs.
    const who = docs[Math.floor(n / 400) % docs.length], t = who.getText('note')
    if (n % 400 === 0) { for (const d of docs) for (const e of docs) if (d !== e) Y.applyUpdate(d, Y.encodeStateAsUpdate(e), 'sync'); at = dice(t.length + 1) }
    at = Math.min(at, t.length)
    const roll = dice(100)
    if (roll < 78) { t.insert(at, roll < 12 ? ' ' : String.fromCharCode(97 + dice(26))); at++ }
    else if (roll < 92 && at > 0) { t.delete(at - 1, 1); at-- }
    else if (roll < 96) { t.insert(at, '\n'); at++ }
    else at = dice(t.length + 1)
  }
  updates.length = count
  for (const d of docs) for (const e of docs) if (d !== e) Y.applyUpdate(d, Y.encodeStateAsUpdate(e), 'sync')
  return { updates, text: () => { const final = new Y.Doc(); Y.applyUpdate(final, Y.encodeStateAsUpdate(base)); for (const u of updates) Y.applyUpdate(final, u); return final.getText('note').toString() } }
}
