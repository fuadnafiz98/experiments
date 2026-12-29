import * as Effect from 'effect/Effect'
import * as Exit from 'effect/Exit'
import * as Schema from 'effect/Schema'
import * as Scope from 'effect/Scope'
import * as Command from 'effect/ui/Command'
import { noop } from 'effect/ui/Component'
import * as UiSchema from 'effect/ui/UiSchema'
import * as BrowserHost from 'effect/ui/html/BrowserHost'
import * as Html from 'effect/ui/html/Html'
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

const personSchema = Schema.Struct({ id: Schema.String, name: Schema.String, color: Schema.String, avatar: Schema.Number })
const messageSchema = Schema.Struct({
  id: Schema.String,
  author: personSchema,
  text: Schema.String,
  time: Schema.Number,
  reactions: Schema.Record(Schema.String, Schema.Array(Schema.String)),
})
const ChatModel = Schema.Struct({
  limit: Schema.Number,
  messages: Schema.Array(messageSchema),
  draft: Schema.String,
  picker: Schema.String,
  sending: Schema.Boolean,
  error: Schema.String,
})
const ChatEvent = UiSchema.TaggedEnum({
  MessagesChanged: { messages: Schema.Array(messageSchema), followLatest: Schema.Boolean },
  DraftChanged: { value: Schema.String },
  PickerToggled: { key: Schema.String },
  PickerDismissed: {},
  EmojiInserted: { emoji: Schema.String },
  MessageSubmitted: {},
  MessageSent: { draft: Schema.String },
  MessageFailed: {},
  ReactionToggled: { messageId: Schema.String, emoji: Schema.String },
  ReactionFailed: {},
  Closed: {},
  Earlier: {},
})
type ChatEvent = typeof ChatEvent.Type

type ChatOptions = {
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

function icon(h: Html.Tags<ChatEvent>, name: keyof typeof iconPaths, size: number) {
  return h.svg.attrs({
    'aria-hidden': 'true', viewBox: '0 0 24 24', width: String(size), height: String(size),
    fill: 'none', stroke: 'currentColor', 'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round',
  }).children(...iconPaths[name].map(d => h.path.attr('d', d)))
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

function avatar(h: Html.Tags<ChatEvent>, author: Person) {
  const sprite = sprites[author.id === mina.id ? 0 : author.id === theo.id ? 1 : Math.abs(Math.trunc(author.avatar)) % sprites.length] ?? sprites[0]
  const pixels = sprite.rows.flatMap((row, y) => Array.from(row).flatMap((point, x) => {
    const color = sprite.colors[Number(point)]
    return color ? [`${x * 3}px ${y * 3}px ${color}`] : []
  }))
  return h.span.class('pr-chat-avatar').attr('aria-hidden', 'true').style({ backgroundColor: sprite.background }).children(
    h.span.style({ boxShadow: pixels.join(',') }),
  )
}

const timeFormat = new Intl.DateTimeFormat('en', { hour: 'numeric', minute: '2-digit' })
const dayFormat = new Intl.DateTimeFormat('en', { month: 'short', day: 'numeric' })
const dayKey = (time: number) => new Date(time).toDateString()

function emojiPicker(h: Html.Tags<ChatEvent>, choose: (emoji: string) => ChatEvent) {
  return h.div.class('pr-chat-emoji-picker').attr('role', 'group').attr('aria-label', 'Choose an emoji').children(
    ...emojiChoices.map(emoji => h.button.attr('type', 'button').on('click', choose(emoji)).children(emoji)),
  )
}

export function mountChat(el: HTMLElement, options: ChatOptions): () => void {
  let snapshot = options.messages()
  let scrollFrame = 0
  const today = dayKey(Date.now())
  const scroll = () => {
    cancelAnimationFrame(scrollFrame)
    scrollFrame = requestAnimationFrame(() => {
      const log = el.querySelector('.pr-chat-log')
      if (log) log.scrollTop = log.scrollHeight
    })
  }

  const scrollToLatest = Command.make('ScrollChatToLatest', {}, () => Effect.sync(() => {
    scroll()
    return noop
  }))
  const sendMessage = Command.make('SendChatMessage', { args: { draft: Schema.String } }, ({ draft }) =>
    Effect.tryPromise(() => options.send({
      kind: 'chat',
      message: {
        id: globalThis.crypto?.randomUUID?.() ?? `${options.me.id}-${Date.now()}-${Math.random().toString(36).slice(2)}`,
        author: options.me,
        text: draft.trim(),
        time: Date.now(),
        reactions: {},
      },
    })).pipe(Effect.match({ onSuccess: () => ChatEvent.MessageSent({ draft }), onFailure: ChatEvent.MessageFailed })),
  )
  const toggleReaction = Command.make('ToggleChatReaction', { args: { messageId: Schema.String, emoji: Schema.String } }, ({ messageId, emoji }) =>
    Effect.tryPromise(() => options.send({ kind: 'react', messageId, emoji, user: options.me.id }))
      .pipe(Effect.match({ onSuccess: () => noop, onFailure: ChatEvent.ReactionFailed })),
  )
  const closeChat = Command.make('CloseChat', {}, () => Effect.sync(() => {
    options.close()
    return noop
  }))

  const Chat = Html.component({ name: 'RoomChat', model: ChatModel, message: ChatEvent }).make({
    init: () => ({ limit: 60, messages: snapshot, draft: '', picker: '', sending: false, error: '' }),
    update: {
      MessagesChanged: ($, { messages, followLatest }) => followLatest
        ? $.evolve({ messages }).run(scrollToLatest.make()) : $.evolve({ messages }),
      DraftChanged: ($, { value }) => $.evolve({ draft: value, error: '' }),
      PickerToggled: ($, { key }) => $.evolve({ picker: $.model.picker === key ? '' : key }),
      PickerDismissed: $ => $.evolve({ picker: '' }),
      EmojiInserted: ($, { emoji }) => $.evolve({
        draft: draft => draft.length + emoji.length <= maxLength ? draft + emoji : draft,
        picker: '',
      }),
      MessageSubmitted: $ => {
        const { draft, sending } = $.model
        if (sending || !draft.trim()) return $.model
        return $.evolve({ sending: true, error: '', picker: '' }).run(sendMessage.make({ draft }))
      },
      MessageSent: ($, { draft }) => $.evolve({ sending: false, draft: current => current === draft ? '' : current }).run(scrollToLatest.make()),
      MessageFailed: $ => $.evolve({ sending: false, error: 'Couldn’t send. Try again.' }),
      ReactionToggled: ($, { messageId, emoji }) => $.evolve({ picker: '', error: '' }).run(toggleReaction.make({ messageId, emoji })),
      ReactionFailed: $ => $.evolve({ error: 'Couldn’t add reaction. Try again.' }),
      Earlier: $ => $.evolve({ limit: n => n + 60 }),
      Closed: $ => $.run(closeChat.make()),
    },
    view: (h, model) => h.section.class('pr-chat').attr('aria-label', 'Room chat').on('keydown', ({ key }) =>
      key === 'Escape' && model.picker ? ChatEvent.PickerDismissed() : undefined,
    ).children(
      h.header.class('pr-chat-header').children(
        h.span.class('pr-chat-header-icon').children(icon(h, 'chat', 19)),
        h.h2('Room chat'),
        h.button.class('pr-chat-icon-button pr-chat-close').attr('type', 'button').attr('aria-label', 'Close chat')
          .on('click', ChatEvent.Closed()).children(icon(h, 'close', 17)),
      ),
      h.div.class('pr-chat-log').attr('role', 'log').attr('aria-label', 'Room messages').children(
        model.messages.length > model.limit && h.button.class('pr-chat-earlier').attr('type','button')
          .on('click', ChatEvent.Earlier()).children('Show earlier messages'),
        ...model.messages.slice(-model.limit).flatMap((message, index, visible) => {
          const previous = visible[index - 1]
          const demo = message.id.startsWith('demo-')
          const date = dayKey(message.time)
          const firstOfSection = !previous || dayKey(previous.time) !== date || previous.id.startsWith('demo-') !== demo
          const grouped = !firstOfSection && previous.author.id === message.author.id && Math.abs(previous.time - message.time) < 120_000
          const reaction = (emoji: string) => ChatEvent.ReactionToggled({ messageId: message.id, emoji })
          const choosingReaction = model.picker === message.id
          const label = date === today ? 'Today' : dayFormat.format(message.time)
          return [
            firstOfSection && h.div.class('pr-chat-day').key(`day-${message.id}`).children(demo ? 'Today · Demo chat' : label),
            h.article.class('pr-chat-message', grouped && 'pr-chat-grouped').key(message.id).children(
              !grouped && avatar(h, message.author),
              h.div.class('pr-chat-message-content').children(
                !grouped && h.div.class('pr-chat-message-meta').children(
                  h.strong(message.author.name), h.time(timeFormat.format(message.time)),
                ),
                h.p(message.text),
                Object.values(message.reactions).some(users => users.length > 0) && h.div.class('pr-chat-reactions').children(
                  ...Object.entries(message.reactions).map(([emoji, users]) => users.length > 0 && h.button
                    .class('pr-chat-reaction').attr('type', 'button').attr('aria-pressed', users.includes(options.me.id) ? 'true' : 'false')
                    .on('click', reaction(emoji)).children(emoji, h.span(String(users.length)))),
                ),
              ),
              h.button.class('pr-chat-icon-button pr-chat-add-reaction', choosingReaction && 'pr-chat-reacting')
                .attr('type', 'button').attr('aria-label', 'Add reaction').attr('aria-expanded', choosingReaction ? 'true' : 'false')
                .on('click', ChatEvent.PickerToggled({ key: message.id })).children(icon(h, 'smile', 16)),
              choosingReaction && emojiPicker(h, reaction),
            ),
          ]
        }),
        model.messages.length === 0 && h.p.class('pr-chat-empty').children('Say hello to the room.'),
      ),
      h.footer.class('pr-chat-footer').children(
        model.error && h.p.class('pr-chat-error').attr('role', 'alert').children(model.error),
        h.form.class('pr-chat-compose').on('submit', ChatEvent.MessageSubmitted(), { preventDefault: true }).children(
          h.input.attr('type', 'text').attr('aria-label', 'Message').attr('placeholder', 'Type a message…').attr('maxlength', String(maxLength))
            .value(model.draft).on('input', ({ value }) => ChatEvent.DraftChanged({ value })),
          h.button.class('pr-chat-icon-button pr-chat-compose-emoji').attr('type', 'button').attr('aria-label', 'Insert emoji')
            .attr('aria-expanded', model.picker === 'compose' ? 'true' : 'false').on('click', ChatEvent.PickerToggled({ key: 'compose' }))
            .children(icon(h, 'smile', 18)),
          h.button.class('pr-chat-send').attr('type', 'submit').attr('aria-label', 'Send message').disabled(model.sending || !model.draft.trim())
            .children(icon(h, 'send', 17)),
          model.picker === 'compose' && emojiPicker(h, emoji => ChatEvent.EmojiInserted({ emoji })),
        ),
      ),
    ),
  })

  const scope = Scope.makeUnsafe()
  const root = Effect.runSync(BrowserHost.mountEffect(Chat, {}, el, { head: false }).pipe(Scope.provide(scope)))
  const changed = () => {
    const messages = options.messages()
    if (messages === snapshot || (messages.length === snapshot.length && messages.every((message, i) => message === snapshot[i]))) return
    const latest = messages.at(-1)
    const log = el.querySelector('.pr-chat-log')
    const following = !log || log.scrollHeight - log.scrollTop - log.clientHeight < 60
    const followLatest = latest?.id !== snapshot.at(-1)?.id && (following || latest?.author.id === options.me.id)
    snapshot = messages
    root.send(ChatEvent.MessagesChanged({ messages, followLatest }))
  }
  const unsubscribe = options.subscribe(changed)
  scroll()
  return () => {
    unsubscribe()
    cancelAnimationFrame(scrollFrame)
    Effect.runFork(Scope.close(scope, Exit.void))
  }
}
