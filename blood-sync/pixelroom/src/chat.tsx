import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { FormEvent } from 'react'
import type { Action, Message, Person } from './types'
import './chat.css'

const mina: Person = { id: 'demo-mina', name: 'Mina', color: '#b174ed', avatar: 1 }
const theo: Person = { id: 'demo-theo', name: 'Theo', color: '#f1a05a', avatar: 2 }
const demoTime = (minutes: number) => new Date().setHours(14, minutes, 0, 0)

export const seedMessages: Message[] = [
  { id: 'demo-1', author: mina, text: 'I gave the cabin a little red roof. What do you think? 🏡', time: demoTime(41), reactions: { '❤️': [theo.id] } },
  { id: 'demo-2', author: theo, text: 'Love it. I’m adding a few pines along the lake.', time: demoTime(42), reactions: {} },
  { id: 'demo-3', author: theo, text: 'The mountains look so good reflected in the water!', time: demoTime(42), reactions: {} },
  { id: 'demo-4', author: mina, text: 'A few birds over the peaks and we’re there. 🐦', time: demoTime(43), reactions: { '✨': [theo.id] } },
]

const emojiChoices = ['❤️', '👍', '✨', '🎨', '😂', '🔥']
const maxLength = 500

type ChatProps = {
  me: Person
  subscribe: (listener: () => void) => () => void
  messages: () => Message[]
  send: (action: Action) => Promise<string>
  close: () => void
}

const iconPaths = {
  chat: ['M21 11.5a8.4 8.4 0 0 1-8.5 8.5H4l1.5-3.3A8.4 8.4 0 0 1 4 11.5 8.4 8.4 0 0 1 12.5 3 8.4 8.4 0 0 1 21 11.5Z', 'M8.5 11.5h8'],
  close: ['m6 6 12 12M18 6 6 18'],
  smile: ['M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z', 'M8 14a4 4 0 0 0 8 0M9 10h.01M15 10h.01'],
  send: ['m21 3-7 18-3.5-7.5L3 10l18-7ZM21 3 10.5 13.5'],
}

function Icon({ name, size }: { name: keyof typeof iconPaths; size: number }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" width={size} height={size} fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    {iconPaths[name].map(d => <path key={d} d={d} />)}
  </svg>
}

const sprites = [
  { background: '#e5daff', colors: ['#53387c', '#9c6adb', '#e5ad8a', '#39283c', '#d48579'], rows: [
    '............', '....0000....', '...011110...', '..01111110..', '..01122210..', '..01222220..', '..02232320..', '..02224220..', '...022220...', '....0220....', '...011110...', '..01111110..',
  ] },
  { background: '#ffead2', colors: ['#5b3734', '#985d46', '#edb589', '#3f2a28', '#668ac7'], rows: [
    '............', '.....000....', '...001110...', '..01111110..', '..01222220..', '..02222220..', '..02232320..', '..02222220..', '...022220...', '....0220....', '...044440...', '..04444440..',
  ] },
  { background: '#dcefe5', colors: ['#34544f', '#37776c', '#bf865f', '#322731', '#cf7288'], rows: [
    '............', '....0000....', '...011110...', '..01111110..', '..01111210..', '..01122220..', '..01232320..', '..01224220..', '...022220...', '....0220....', '...044440...', '..04444440..',
  ] },
]

const shadows = sprites.map(sprite => sprite.rows.flatMap((row, y) => Array.from(row).flatMap((point, x) => {
  const color = sprite.colors[Number(point)]
  return color ? [`${x * 3}px ${y * 3}px ${color}`] : []
})).join(','))

function Avatar({ author }: { author: Person }) {
  const index = author.id === mina.id ? 0 : author.id === theo.id ? 1 : Math.abs(Math.trunc(author.avatar)) % sprites.length || 0
  return <span className="pr-chat-avatar" aria-hidden="true" style={{ backgroundColor: sprites[index].background }}>
    <span style={{ boxShadow: shadows[index] }} />
  </span>
}

const timeFormat = new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit' })
const dayFormat = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric' })
const dayKey = (time: number) => new Date(time).toDateString()

function EmojiPicker({ choose }: { choose: (emoji: string) => void }) {
  return <div className="pr-chat-emoji-picker" role="group" aria-label="Choose an emoji">
    {emojiChoices.map(emoji => <button key={emoji} type="button" onClick={() => choose(emoji)}>{emoji}</button>)}
  </div>
}

export function Chat({ me, subscribe, messages: read, send, close }: ChatProps) {
  const last = useRef<Message[]>([])
  const messages = useSyncExternalStore(subscribe, useCallback(() => {
    const next = read()
    const { current } = last
    if (next.length !== current.length || next.some((message, i) => message !== current[i])) last.current = next
    return last.current
  }, [read]))
  const [limit, setLimit] = useState(60)
  const [draft, setDraft] = useState('')
  const [picker, setPicker] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(0)
  const log = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const latest = messages.at(-1)
  const today = dayKey(Date.now())

  useLayoutEffect(() => {
    if (log.current && (following.current || latest?.author.id === me.id)) log.current.scrollTop = log.current.scrollHeight
  }, [latest?.id, me.id])
  useEffect(() => {
    if (sent && log.current) log.current.scrollTop = log.current.scrollHeight
  }, [sent])

  const toggle = (key: string) => setPicker(current => current === key ? '' : key)
  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (sending || !draft.trim()) return
    setSending(true)
    setError('')
    setPicker('')
    try {
      await send({
        kind: 'chat',
        message: {
          id: globalThis.crypto?.randomUUID?.() ?? `${me.id}-${Date.now()}-${Math.random().toString(36).slice(2)}`,
          author: me,
          text: draft.trim(),
          time: Date.now(),
          reactions: {},
        },
      })
      setDraft(current => current === draft ? '' : current)
      setSent(count => count + 1)
    } catch {
      setError('Couldn’t send. Try again.')
    }
    setSending(false)
  }
  const react = (messageId: string, emoji: string) => {
    setPicker('')
    setError('')
    send({ kind: 'react', messageId, emoji, user: me.id }).catch(() => setError('Couldn’t add reaction. Try again.'))
  }

  const visible = messages.slice(-limit)
  return <section className="pr-chat" aria-label="Room chat" onKeyDown={({ key }) => { if (key === 'Escape') setPicker('') }}>
    <header className="pr-chat-header">
      <span className="pr-chat-header-icon"><Icon name="chat" size={19} /></span>
      <h2>Room chat</h2>
      <button className="pr-chat-icon-button pr-chat-close" type="button" aria-label="Close chat" onClick={close}><Icon name="close" size={17} /></button>
    </header>
    <div className="pr-chat-log" role="log" aria-label="Room messages" ref={log} onScroll={({ currentTarget: el }) => {
      following.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60
    }}>
      {messages.length > limit && <button className="pr-chat-earlier" type="button" onClick={() => setLimit(count => count + 60)}>Show earlier messages</button>}
      {visible.flatMap((message, index) => {
        const previous = visible[index - 1]
        const demo = message.id.startsWith('demo-')
        const date = dayKey(message.time)
        const firstOfSection = !previous || dayKey(previous.time) !== date || previous.id.startsWith('demo-') !== demo
        const grouped = !firstOfSection && previous.author.id === message.author.id && Math.abs(previous.time - message.time) < 120_000
        const reactions = Object.entries(message.reactions).filter(([, users]) => users.length > 0)
        const choosing = picker === message.id
        return [
          firstOfSection && <div className="pr-chat-day" key={`day-${message.id}`}>{demo ? 'Today · Demo chat' : date === today ? 'Today' : dayFormat.format(message.time)}</div>,
          <article className={'pr-chat-message' + (grouped ? ' pr-chat-grouped' : '')} key={message.id}>
            {!grouped && <Avatar author={message.author} />}
            <div className="pr-chat-message-content">
              {!grouped && <div className="pr-chat-message-meta"><strong>{message.author.name}</strong><time>{timeFormat.format(message.time)}</time></div>}
              <p>{message.text}</p>
              {reactions.length > 0 && <div className="pr-chat-reactions">
                {reactions.map(([emoji, users]) => <button key={emoji} className="pr-chat-reaction" type="button"
                  aria-pressed={users.includes(me.id)} onClick={() => react(message.id, emoji)}>{emoji}<span>{users.length}</span></button>)}
              </div>}
            </div>
            <button className={'pr-chat-icon-button pr-chat-add-reaction' + (choosing ? ' pr-chat-reacting' : '')} type="button"
              aria-label="Add reaction" aria-expanded={choosing} onClick={() => toggle(message.id)}><Icon name="smile" size={16} /></button>
            {choosing && <EmojiPicker choose={emoji => react(message.id, emoji)} />}
          </article>,
        ]
      })}
      {messages.length === 0 && <p className="pr-chat-empty">Say hello to the room.</p>}
    </div>
    <footer className="pr-chat-footer">
      {error && <p className="pr-chat-error" role="alert">{error}</p>}
      <form className="pr-chat-compose" onSubmit={submit}>
        <input type="text" aria-label="Message" placeholder="Type a message…" maxLength={maxLength} value={draft}
          onChange={({ target }) => { setDraft(target.value); setError('') }} />
        <button className="pr-chat-icon-button pr-chat-compose-emoji" type="button" aria-label="Insert emoji"
          aria-expanded={picker === 'compose'} onClick={() => toggle('compose')}><Icon name="smile" size={18} /></button>
        <button className="pr-chat-send" type="submit" aria-label="Send message" disabled={sending || !draft.trim()}><Icon name="send" size={17} /></button>
        {picker === 'compose' && <EmojiPicker choose={emoji => {
          setDraft(current => current.length + emoji.length <= maxLength ? current + emoji : current)
          setPicker('')
        }} />}
      </form>
    </footer>
  </section>
}
