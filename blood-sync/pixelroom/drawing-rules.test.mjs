import test from 'node:test'
import assert from 'node:assert/strict'
import { begin, cells, change, keep, local, over, pack, part, parted, reduce, seeds, unpack, withLate } from './drawing-rules.mjs'

const initial = { pixels: Int32Array.from({ length: cells }, (_, i) => i * 7 % 999), messages: seeds.map((seed, i) => ({ ...seed, time: 1000 + i })), gone: 0, late: {} }
const people = [1, 2, 3].map(n => ({ id: 'person-' + n, name: 'Häzel ' + n, color: '#427E9F', avatar: n }))

// The rules before parts: every message stays in the state.
function whole(state, action, id) {
  if (action.kind === 'draw') {
    const pixels = state.pixels.slice()
    for (let i = 0; i < action.pixels.length; i += 2) pixels[action.pixels[i]] = action.pixels[i + 1]
    return { ...state, pixels }
  }
  if (action.kind === 'chat') return { ...state, messages: [...state.messages, { ...action.message, id }] }
  if (action.kind === 'react') return { ...state, messages: state.messages.map(message => {
    if (message.id !== action.messageId) return message
    const users = message.reactions[action.emoji] ?? []
    return { ...message, reactions: { ...message.reactions, [action.emoji]: users.includes(action.user) ? users.filter(user => user !== action.user) : [...users, action.user] } }
  }) }
  return state
}

function history(count, colors, chatty = 9) {
  let seed = 11
  const dice = limit => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return Math.floor(seed / 4294967296 * limit) }
  return Array.from({ length: count }, (_, i) => {
    const id = 'e' + i
    if (i % chatty === 4 || (chatty < 9 && i % 3 === 0)) return [{ kind: 'chat', message: { id: 'claimed', author: people[dice(3)], text: 'Hi 🎨 ' + i, time: i, reactions: {} } }, id]
    if (i % chatty === 7 || (chatty < 9 && i % 3 === 1)) return [{ kind: 'react', messageId: ['demo-1', 'demo-4', 'missing', 'e' + (i - 3), 'e' + 3 * dice(Math.ceil(i / 3))][dice(5)], emoji: ['❤️', '👍'][dice(2)], user: people[dice(3)].id }, id]
    return [{ kind: 'draw', pixels: Array.from({ length: 40 }, (_, j) => j % 2 ? dice(colors) - 1 : dice(cells)) }, id]
  })
}

// Everything a visitor can see after scrolling all the way back.
function everything(state, parts) {
  const old = []
  for (let n = 0; n < state.gone / part; n++) old.push(...local(initial, parts.get(String(n))).map(message => withLate(message, state.late)))
  return [...old, ...state.messages]
}
const shown = messages => messages.map(message => ({ ...message, reactions: Object.fromEntries(Object.entries(message.reactions)
  .filter(([, users]) => users.length).map(([emoji, users]) => [emoji, [...users].sort()])) }))

for (const colors of [12, 0x1000000]) {
  test(`the server's state opens exactly like the full history with up to ${colors} colors`, () => {
    const edits = history(3000, colors)
    const own = edits.reduce((state, [action, id]) => change(state, action, id), begin())
    const replayed = edits.reduce((state, [action, id]) => reduce(state, action, id), initial)
    const wire = JSON.stringify(pack(own))
    assert.deepEqual(over(initial, JSON.parse(wire)), replayed)
    assert.deepEqual(unpack(JSON.parse(wire)), own)
  })
}

test('messages that left the state and their reactions are all still there, as in the full history', () => {
  for (const count of [575, 576, 577, 6000]) {
    const edits = history(count, 12, 3)
    const parts = new Map()
    const put = (name, messages) => { assert.ok(!parts.has(name)); parts.set(name, JSON.parse(JSON.stringify(messages))) }
    const own = edits.reduce((state, [action, id]) => change(state, action, id, put), begin())
    const replayed = edits.reduce((state, [action, id]) => reduce(state, action, id), initial)
    const full = edits.reduce((state, [action, id]) => whole(state, action, id), { pixels: initial.pixels, messages: initial.messages })
    assert.deepEqual(over(initial, JSON.parse(JSON.stringify(pack(own)))), replayed)
    assert.ok(replayed.messages.length >= keep && replayed.messages.length < keep + part)
    assert.equal(parts.size, replayed.gone / part)
    assert.deepEqual(shown(everything(replayed, parts)), shown(full.messages))
    assert.deepEqual(replayed.pixels, full.pixels)
    assert.equal(parted(replayed, String(parts.size - 1)), parts.size > 0)
    assert.ok(count < 6000 || parts.size > 10)
    assert.equal(parted(replayed, String(parts.size)), false)
    assert.equal(parted(replayed, '-1'), false)
  }
})

test('a reaction taken back leaves nothing behind, and a visitor who joins later sees the same', () => {
  const edits = history(3000, 12, 3)
  const extra = [[{ kind: 'react', messageId: 'e3', emoji: '🔥', user: 'a' }, 'x1'], [{ kind: 'react', messageId: 'e3', emoji: '🔥', user: 'a' }, 'x2']]
  const before = edits.reduce((state, [action, id]) => reduce(state, action, id), initial)
  const one = reduce(before, ...extra[0])
  assert.deepEqual(one.late.e3['🔥'], ['a'])
  assert.deepEqual(reduce(one, ...extra[1]), before)
  // Joining from the server's state and then following gives what following from the start gives.
  const own = edits.slice(0, 2000).reduce((state, [action, id]) => change(state, action, id), begin())
  const joined = edits.slice(2000).reduce((state, [action, id]) => reduce(state, action, id), over(initial, JSON.parse(JSON.stringify(pack(own)))))
  assert.deepEqual(joined, before)
})

test('reduce leaves the old state alone and ignores reactions to unknown messages while nothing has left', () => {
  const before = structuredClone(initial)
  for (const [action, id] of history(900, 12, 3)) reduce(initial, action, id)
  assert.deepEqual(initial, before)
  assert.equal(reduce(initial, { kind: 'react', messageId: 'missing', emoji: '👍', user: 'a' }, 'x'), initial)
  assert.deepEqual(begin().messages, seeds)
})
