// The server and every browser run this same file, so they always agree on the drawing.
export const schema = 'drawing-2'
export const cells = 144 * 96
const untouched = -2

const mina = { id: 'demo-mina', name: 'Mina', color: '#b174ed', avatar: 1 }
const theo = { id: 'demo-theo', name: 'Theo', color: '#f1a05a', avatar: 2 }
export const seeds = [
  { id: 'demo-1', author: mina, text: 'I gave the cabin a little red roof. What do you think? 🏡', time: 0, reactions: { '❤️': [theo.id] } },
  { id: 'demo-2', author: theo, text: 'Love it. I’m adding a few pines along the lake.', time: 0, reactions: {} },
  { id: 'demo-3', author: theo, text: 'The mountains look so good reflected in the water!', time: 0, reactions: {} },
  { id: 'demo-4', author: mina, text: 'A few birds over the peaks and we’re there. 🐦', time: 0, reactions: { '✨': [theo.id] } },
]

// The state holds only the latest messages. Each time the chat reaches keep + part messages, the
// oldest `part` of them leave as one part that never changes again: its number is gone / part at
// that moment. The server saves the parts and browsers fetch one when somebody scrolls back.
// A reaction to a message that has left is kept in `late`, as the people to add to or take from
// what the part says, so a part stays the same for ever and everybody still agrees.
export const keep = 64
export const part = 128

function toggled(users = [], user) {
  return users.includes(user) ? users.filter(other => other !== user) : [...users, user]
}

// Changes the state it is given. Only its owner may call this. put(name, messages) receives each part that leaves.
export function change(state, action, id, put) {
  const { pixels, messages } = state
  if (action.kind === 'draw') {
    for (let i = 0; i < action.pixels.length; i += 2) pixels[action.pixels[i]] = action.pixels[i + 1]
  } else if (action.kind === 'chat') {
    messages.push({ ...action.message, id })
    // Only messages that have left have late reactions, and this one is here.
    if (state.late[id]) delete state.late[id]
    while (messages.length >= keep + part) {
      const left = messages.splice(0, part)
      put?.(String(state.gone / part), left)
      state.gone += part
    }
  } else if (action.kind === 'react') {
    let here = false
    for (let i = messages.length; i--;) {
      const message = messages[i]
      if (message.id !== action.messageId) continue
      here = true
      messages[i] = { ...message, reactions: { ...message.reactions, [action.emoji]: toggled(message.reactions[action.emoji], action.user) } }
    }
    if (!here && state.gone) {
      const users = toggled(state.late[action.messageId]?.[action.emoji], action.user)
      const entry = { ...state.late[action.messageId], [action.emoji]: users }
      if (!users.length) delete entry[action.emoji]
      if (Object.keys(entry).length) state.late[action.messageId] = entry
      else delete state.late[action.messageId]
    }
  }
  return state
}

export function reduce(state, action, id) {
  if (action.kind === 'draw') return change({ ...state, pixels: state.pixels.slice() }, action, id)
  if (action.kind === 'chat') return change({ ...state, messages: state.messages.slice(), late: { ...state.late } }, action, id)
  if (action.kind === 'react') {
    if (state.messages.some(message => message.id === action.messageId)) return change({ ...state, messages: state.messages.slice() }, action, id)
    if (state.gone) return change({ ...state, late: { ...state.late } }, action, id)
  }
  return state
}

// What a message from a part shows now: what the part says, changed by the reactions that came later.
export function withLate(message, late) {
  const changes = late[message.id]
  if (!changes) return message
  const reactions = { ...message.reactions }
  for (const emoji in changes) reactions[emoji] = changes[emoji].reduce(toggled, reactions[emoji])
  return { ...message, reactions }
}

// The server knows nothing about the artwork people start from, only what they changed.
export function begin() {
  return { pixels: new Int32Array(cells).fill(untouched), messages: seeds.slice(), gone: 0, late: {} }
}

function toText(bytes) {
  let text = ''
  for (let i = 0; i < bytes.length; i += 4096) text += String.fromCharCode(...bytes.subarray(i, i + 4096))
  return btoa(text)
}

function toBytes(text) {
  return Uint8Array.from(atob(text), character => character.charCodeAt(0))
}

export function pack({ pixels, messages, gone, late }) {
  const colors = [...new Set(pixels)]
  const places = new Map(colors.map((color, index) => [color, index]))
  const few = colors.length <= 256
  const people = new Map()
  const person = value => {
    const key = JSON.stringify(value)
    if (!people.has(key)) people.set(key, people.size)
    return people.get(key)
  }
  const chat = messages.map(({ id, author, text, time, reactions }) => {
    const entries = Object.entries(reactions).map(([emoji, users]) => [emoji, users.map(person)])
    return [id, person(author), text, time, ...entries.length ? [entries] : []]
  })
  return {
    ...few && { colors },
    pixels: toText(few ? Uint8Array.from(pixels, color => places.get(color)) : new Uint8Array(pixels.buffer, pixels.byteOffset, pixels.byteLength)),
    people: Array.from(people.keys(), key => JSON.parse(key)),
    chat,
    gone,
    late,
  }
}

export function unpack({ colors, pixels, people, chat, gone, late }) {
  const bytes = toBytes(pixels)
  if (bytes.length !== (colors ? cells : cells * 4)) throw Error('Invalid drawing')
  return {
    pixels: colors ? Int32Array.from(bytes, index => colors[index]) : new Int32Array(bytes.buffer),
    messages: chat.map(([id, author, text, time, reactions = []]) => ({ id, author: people[author], text, time,
      reactions: Object.fromEntries(reactions.map(([emoji, users]) => [emoji, users.map(index => people[index])])) })),
    gone,
    late,
  }
}

// Puts the server's changes on top of what a new visitor starts with.
export function over(initial, packed) {
  const { pixels, messages, gone, late } = unpack(packed)
  if (!Number.isSafeInteger(gone) || gone < 0 || gone % part || !late || typeof late !== 'object') throw Error('Invalid drawing')
  return {
    pixels: pixels.map((color, index) => color === untouched ? initial.pixels[index] : color),
    messages: local(initial, messages),
    gone,
    late,
  }
}

// The messages everybody starts with carry the visitor's own time of day.
export function local(initial, messages) {
  const times = new Map(initial.messages.map(({ id, time }) => [id, time]))
  return messages.map(message => times.has(message.id) ? { ...message, time: times.get(message.id) } : message)
}

// Whether the part with this name has left the state.
export function parted(state, name) {
  return /^(0|[1-9][0-9]{0,8})$/.test(name) && Number(name) < state.gone / part
}
