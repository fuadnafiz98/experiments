import { JellyDownload, JellyShare, JellyCopy, JellyEdit } from 'madeofjelly'
import { useCallback, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import type { CSSProperties, KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent, RefObject } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ChevronDown, Copy, Download, Eraser, Grid2X2, Hand, Keyboard, Link2, Maximize, MessageSquare,
  Minus, MousePointer2, PaintBucket, Pause, Pencil, Pipette, Play, Plus, Redo2, Scan, Undo2, X
} from 'lucide-react'
import { createReplica } from '../../browser/src/index'
import { useReplica } from '../../browser/src/react'
import type { Options, Status } from '../../browser/src/index'
import { createArtwork, HEIGHT, WIDTH } from './art'
import { Chat, seedMessages } from './chat'
import { drawLine, flood, raster } from './painting'
import type { Cell, Point } from './painting'
import type { Action, Message, Person } from './types'
import './styles.css'

type RoomState = { pixels: Int32Array; messages: Message[] }
type Stroke = { color: number; path: number[] }
type Presence = Person & { tab: string; x: number | null; y: number | null; stroke?: Stroke }
type Visitor = Presence & { seen: number }
type Tool = 'pencil' | 'eraser' | 'fill' | 'eyedropper' | 'pan'
type Popup = 'status' | 'share' | 'shortcuts' | null

const swatches = [
  ['Charcoal','#25283a'], ['Slate','#5f6c91'], ['Indigo','#58448a'], ['Lavender','#8b64e8'],
  ['Periwinkle','#9ba3eb'], ['Sky','#74bce4'], ['Turquoise','#58c5ba'], ['Pine','#367767'],
  ['Fern','#77a968'], ['Lime','#b0c871'], ['Sunlight','#f2d795'], ['Apricot','#e8a278'],
  ['Terracotta','#c76d66'], ['Cloud','#f6f0e2']
]
const tools = [
  { id: 'pencil', label:'Pencil', key:'B', Icon:JellyEdit },
  { id: 'eraser', label:'Eraser', key:'E', Icon:Eraser },
  { id: 'fill', label:'Fill', key:'F', Icon:PaintBucket },
  { id: 'eyedropper', label:'Eyedropper', key:'I', Icon:Pipette },
  { id: 'pan', label:'Pan', key:'H', Icon:Hand }
] as const
const demos = [
  { id:'demo-mina', tab:'demo', name:'Mina', color:'#7651d6', avatar:0, x:49, y:37, seen:0 },
  { id:'demo-theo', tab:'demo', name:'Theo', color:'#f19c73', avatar:1, x:102, y:65, seen:0 }
]
const statusLabels: Record<Status,string> = {
  synced:'Synced', syncing:'Syncing', connecting:'Connecting', offline:'Offline',
  resync:'Out of date', denied:'Unavailable', error:'Sync error'
}

const query = new URLSearchParams(location.search)
const tab = Array.from(crypto.getRandomValues(new Uint8Array(4)), byte => byte.toString(16).padStart(2, '0')).join('')
const inviteRoom = query.get('room')
const room = inviteRoom && /^[-_a-zA-Z0-9]{1,64}$/.test(inviteRoom) ? inviteRoom : 'cabin'
const projectName = room === 'cabin' ? 'Lakeside Cabin' : room.replace(/[-_]+/g, ' ')
const initial: RoomState = { pixels: createArtwork(), messages: seedMessages }
const script = document.querySelector<HTMLScriptElement>('script[src*="/app.js?v="]')
const version = script && new URL(script.src).searchParams.get('v')
document.title = 'Pixelroom · ' + projectName

function reduce(state: RoomState, action: Action, id: string): RoomState {
  switch (action.kind) {
    case 'draw': {
      const pixels = state.pixels.slice()
      for (let i = 0; i < action.pixels.length; i += 2) pixels[action.pixels[i]] = action.pixels[i + 1]
      return { ...state, pixels }
    }
    case 'chat': {
      const message = { ...action.message, id }
      return { ...state, messages: [...state.messages, message] }
    }
    case 'react': {
      const messages = state.messages.map(message => {
        if (message.id !== action.messageId) return message
        const users = message.reactions[action.emoji] ?? []
        const membership = users.includes(action.user)
          ? users.filter(user => user !== action.user)
          : [...users, action.user]
        return { ...message, reactions: { ...message.reactions, [action.emoji]: membership } }
      })
      return { ...state, messages }
    }
  }
  return state
}

function store(me: Person) {
  let visitors: Visitor[] = []
  const latest = new Map<string, Visitor>()
  const strokes = new Map<string, { cells: Map<number, number>; until: number }>()
  let strokeVersion = 0
  let refresh = 0
  const listeners = new Set<() => void>()
  const publish = () => listeners.forEach(fn => fn())
  const follow = (place: string, stroke?: Stroke) => {
    const known = strokes.get(place)
    if (!stroke) {
      if (known) known.until = Math.min(known.until, Date.now() + 3000)
      return
    }
    const { color, path } = stroke
    if (!Number.isInteger(color) || !Array.isArray(path) || !path.length || path.length > 64
      || path.some(index => !Number.isInteger(index) || index < 0 || index >= WIDTH * HEIGHT)) return
    const cells = known?.cells ?? new Map<number, number>()
    const at = (index: number) => ({ x:index % WIDTH, y:Math.floor(index / WIDTH) })
    path.forEach((index, i) => drawLine(at(path[Math.max(0, i - 1)]), at(index), (x, y) => cells.set(y * WIDTH + x, color)))
    strokes.set(place, { cells, until:Date.now() + 8000 })
    strokeVersion++
  }
  const presence: Options<RoomState,Action>['presence'] = value => {
    if (!value || typeof value !== 'object') return
    const candidate = value as Presence
    const { id, tab: source = 'tab', name, color, avatar, x, y, stroke } = candidate
    if (!id || (id === me.id && source === tab) || typeof source !== 'string' || typeof id !== 'string' || typeof name !== 'string'
      || typeof color !== 'string' || !/^#[0-9a-f]{6}$/i.test(color) || !Number.isInteger(avatar)
      || (x !== null && (!Number.isInteger(x) || x < 0 || x >= WIDTH))
      || (y !== null && (!Number.isInteger(y) || y < 0 || y >= HEIGHT))) return
    const place = `${id}/${source}`
    const visitor = { id, tab: source, name: name.slice(0, 48) + (id === me.id ? ' (you)' : ''), color, avatar, x, y, seen: Date.now() }
    latest.delete(place)
    latest.set(place, visitor)
    const tabs = Array.from(latest.keys()).filter(key => key.startsWith(id + '/'))
    if (tabs.length > 8) { latest.delete(tabs[0]); strokes.delete(tabs[0]) }
    follow(place, stroke)
    if (!refresh) refresh = requestAnimationFrame(() => {
      refresh = 0
      visitors = Array.from(latest.values())
      publish()
    })
  }
  const replica = createReplica<RoomState,Action>({ endpoint:'/socket', room, key:me.id, initial, reduce, presence })
  return {
    replica,
    subscribe(fn: () => void) {
      listeners.add(fn)
      return () => { listeners.delete(fn) }
    },
    get: () => visitors,
    strokeVersion: () => strokeVersion,
    paintStrokes(pixels: Int32Array) {
      for (const [place, { cells }] of strokes) {
        for (const [index, color] of cells) if (pixels[index] === color) cells.delete(index)
        if (!cells.size) strokes.delete(place)
      }
      for (const { cells } of strokes.values()) for (const [index, color] of cells) pixels[index] = color
    },
    expire() {
      for (const [place, visitor] of latest) if (Date.now() - visitor.seen >= 11_000) latest.delete(place)
      const current = visitors.filter(visitor => latest.has(`${visitor.id}/${visitor.tab}`))
      let ended = false
      for (const [place, { until }] of strokes) if (Date.now() >= until) ended = strokes.delete(place)
      if (ended) strokeVersion++
      if (ended || current.length !== visitors.length) {
        visitors = current
        publish()
      }
    },
    clear() {
      cancelAnimationFrame(refresh)
      refresh = 0
      latest.clear()
      if (strokes.size) strokeVersion++
      strokes.clear()
      if (!visitors.length) return
      visitors = []
      publish()
    }
  }
}

type Session = ReturnType<typeof store>

const creatureShapes = [
  'M6 4h3v3h6V4h3v3h3v3h2v9h-5v-3H6v3H1v-9h2V7h3V4Zm1 6v3h3v-3H7Zm7 0v3h3v-3h-3Z',
  'M4 3h4v4h8V3h4v8h2v7h-3v3H5v-3H2v-7h2V3Zm2 9v3h3v-3H6Zm9 0v3h3v-3h-3Zm-5 4v2h4v-2h-4Z',
  'M8 3h8v2h4v3h2v8h-2v4h-5v-2H9v2H4v-4H2V8h2V5h4V3Zm-2 7v4h4v-4H6Zm8 0v4h4v-4h-4Z',
  'M7 3h3v3h4V3h3v3h4v4h2v7h-4v3h-4v-2H9v2H5v-3H1v-7h2V6h4V3Zm0 7v4h3v-4H7Zm7 0v4h3v-4h-3Z'
]

function Creature({ variant = 0, className }: { variant?: number; className?: string }) {
  return <svg className={className} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d={creatureShapes[Math.abs(variant) % creatureShapes.length]} fillRule="evenodd" shapeRendering="crispEdges" />
  </svg>
}

function Avatar({ person, self }: { person: Person; self?: boolean }) {
  const title = person.id.startsWith('demo-') ? person.name + ' · demo collaborator' : person.name + (self ? ' (you)' : '')
  return <div className="avatar-pixel" title={title} aria-label={title} role="img"
    style={{'--avatar-bg':person.color + '2d','--avatar-ink':person.color} as CSSProperties}>
    <Creature variant={person.avatar} />
  </div>
}

function Cursor({ visitor, demo = false }: { visitor: Visitor; demo?: boolean }) {
  if (visitor.x === null || visitor.y === null) return null
  return <div aria-hidden="true" className={'remote-cursor ' + (demo
    ? 'demo-cursor-' + visitor.name.toLowerCase() : 'remote-cursor--live') + (visitor.id === 'demo-theo' ? ' remote-cursor--warm' : '')}
    style={{'--cursor-color':visitor.color,left:visitor.x / WIDTH * 100 + '%',top:visitor.y / HEIGHT * 100 + '%'} as CSSProperties}>
    <svg viewBox="0 0 18 21" fill="currentColor" aria-hidden="true"><path d="M2 1.6 16 11l-6.8 1.4-3 6.9L2 1.6Z" /></svg>
    <span><strong>{visitor.name}</strong></span>
  </div>
}

function ChatHost({ me, replica, close }: { me: Person; replica: Session['replica']; close: () => void }) {
  const messages = useCallback(() => replica.getSnapshot().value.messages, [replica])
  return <div className="room-chat-host"><Chat me={me} subscribe={replica.subscribe} messages={messages} send={replica.send} close={close} /></div>
}

function useFit(scene: RefObject<HTMLDivElement | null>) {
  const [fit, setFit] = useState(0)
  useLayoutEffect(() => {
    if (!scene.current) return
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect
      if (width > 0 && height > 0) setFit(Math.floor(Math.min(846, width, Math.max(height - 79, 120) * WIDTH / HEIGHT)))
    })
    observer.observe(scene.current)
    return () => observer.disconnect()
  }, [scene])
  return fit
}

function App({ me, session, connected = true, ready = true }: { me: Person; session: Session; connected?: boolean; ready?: boolean }) {
  const { replica } = session
  const state = useReplica(replica)
  const visitors = useSyncExternalStore(session.subscribe, session.get)
  const strokeVersion = session.strokeVersion()
  const [tool, setTool] = useState<Tool>('pencil')
  const [spaceHeld, setSpaceHeld] = useState(false)
  const [color, setColor] = useState(swatches[3][1])
  const [custom, setCustom] = useState('#cf8acf')
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState<Point>({ x:0, y:0 })
  const [grid, setGrid] = useState(false)
  const [demo, setDemo] = useState(false)
  const [chat, setChat] = useState(() => matchMedia('(min-width: 931px)').matches)
  const closeChat = useRef(() => setChat(false))
  const [popup, setPopup] = useState<Popup>(null)
  const [notice, setNotice] = useState('')
  const [hover, setHover] = useState<Point | null>(null)
  const [keyboardPoint, setKeyboardPoint] = useState<Point | null>(null)
  const [panning, setPanning] = useState(false)
  const [historyVersion, renderHistory] = useState(0)
  const [previewVersion, renderPreview] = useState(0)
  const [working, setWorking] = useState(false)
  const history = useRef({ undo: [] as Cell[][], redo: [] as Cell[][] })
  const active = useRef<{ pointer:number; previous:Point; color:number; path:number[]; changes:Map<number,Cell> } | null>(null)
  const drag = useRef<{ pointer:number; mouse:Point; pan:Point } | null>(null)
  const overlay = useRef<Cell[]>([])
  const jobs = useRef(0)
  const saving = useRef(Promise.resolve())
  const localPixels = useRef(initial.pixels.slice())
  const lastPresence = useRef(0)
  const trailing = useRef(0)
  const cursorPoint = useRef<Point | null>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const scene = useRef<HTMLDivElement>(null)
  const liveTool = spaceHeld ? 'pan' : tool
  const fit = useFit(scene)
  const roomUrl = new URL(location.pathname, location.origin)
  if (room !== 'cabin') roomUrl.searchParams.set('room', room)
  const status = !ready ? 'connecting' : connected ? state.status : 'error'
  const inviteUrl = roomUrl.href
  const participants = Array.from(new Map([...(demo ? demos : []), ...visitors].filter(({ id }) => id !== me.id).map(person => [person.id, person])).values())

  useEffect(() => {
    if (!connected) return
    void replica.start()
    const cleanup = window.setInterval(session.expire, 1500)
    return () => {
      clearInterval(cleanup)
      replica.stop()
    }
  }, [session, replica, connected])

  useEffect(() => {
    if (status !== 'synced' && status !== 'syncing') { session.clear(); return }
    const broadcast = () => {
      replica.live(presenceFrame())
    }
    broadcast()
    const timer = window.setInterval(broadcast, 3200)
    return () => clearInterval(timer)
  }, [me, replica, session, status === 'synced' || status === 'syncing'])

  useEffect(() => {
    if (!connected || !version) return
    let checking = false
    const check = async () => {
      if (checking || document.hidden) return
      checking = true
      try {
        const response = await fetch('/api/version', { cache:'no-store', signal:AbortSignal.timeout(6000) })
        const current = response.ok ? (await response.json()).version : version
        const typing = Array.from(document.querySelectorAll<HTMLTextAreaElement | HTMLInputElement>('.room-chat-host textarea, .room-chat-host input')).some(field => field.value)
        if (typeof current !== 'string' || current === version || active.current || jobs.current || typing) return
        if (sessionStorage.getItem('pixelroom-version') === current) return
        sessionStorage.setItem('pixelroom-version', current)
        location.reload()
      } catch { /* The next check tries again. */ } finally { checking = false }
    }
    void check()
    const timer = window.setInterval(check, 20_000)
    document.addEventListener('visibilitychange', check)
    window.addEventListener('pageshow', check)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', check)
      window.removeEventListener('pageshow', check)
    }
  }, [connected, status === 'synced' || status === 'syncing', status === 'denied'])

  useEffect(() => {
    if (!popup) return
    function outside(event: globalThis.PointerEvent) {
      if (event.target instanceof Element && !event.target.closest('.popover-anchor')) setPopup(null)
    }
    document.addEventListener('pointerdown', outside)
    return () => document.removeEventListener('pointerdown', outside)
  }, [popup])

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3400)
    return () => clearTimeout(timer)
  }, [notice])

  useLayoutEffect(() => {
    if (!canvas.current) return
    const pixels = (connected ? state.value.pixels : localPixels.current).slice()
    session.paintStrokes(pixels)
    for (const cell of overlay.current) pixels[cell.index] = cell.after
    for (const cell of active.current?.changes.values() ?? []) pixels[cell.index] = cell.after
    raster(canvas.current, pixels)
  }, [connected, state.value.pixels, previewVersion, strokeVersion])

  function record(changes: Cell[]) {
    history.current.undo.push(changes)
    if (history.current.undo.length > 35) history.current.undo.shift()
    history.current.redo = []
    renderHistory(value => value + 1)
  }

  function settle(cells: Cell[]) {
    const gone = new Set(cells)
    overlay.current = overlay.current.filter(cell => !gone.has(cell))
    renderPreview(value => value + 1)
  }

  function apply(changes: Cell[], done: (saved: Cell[]) => void) {
    if (!changes.length) { done([]); return }
    if (!connected) {
      for (const cell of changes) localPixels.current[cell.index] = cell.after
      renderPreview(value => value + 1)
      done(changes)
      return
    }
    overlay.current = [...overlay.current, ...changes]
    jobs.current++
    setWorking(true)
    renderPreview(value => value + 1)
    saving.current = saving.current.then(() => save(changes, done))
  }

  async function save(changes: Cell[], done: (saved: Cell[]) => void) {
    const sent: Cell[] = []
    try {
      for (let i = 0; i < changes.length; i += 700) {
        const part = changes.slice(i, i + 700)
        await replica.send({ kind:'draw', pixels:part.flatMap(cell => [cell.index, cell.after]) })
        sent.push(...part)
        settle(part)
      }
    } catch (error) {
      const reason = error instanceof Error ? error.message : ''
      setNotice(reason === 'Outbox full' ? 'Sync the queued edits to make room for more.' : 'The room is unavailable. Try again after reconnecting.')
    } finally {
      settle(changes)
      if (!--jobs.current) setWorking(false)
      done(sent)
    }
  }

  function currentPixels() {
    if (!connected) return localPixels.current
    const saved = replica.getSnapshot().value.pixels
    if (!overlay.current.length) return saved
    const pixels = saved.slice()
    for (const cell of overlay.current) pixels[cell.index] = cell.after
    return pixels
  }

  function editHistory(redo = false) {
    if (working || active.current) return
    const from = redo ? history.current.redo : history.current.undo
    const to = redo ? history.current.undo : history.current.redo
    const original = from[from.length - 1]
    if (!original) return
    const pixels = currentPixels()
    const eligible = original.filter(cell => pixels[cell.index] === (redo ? cell.before : cell.after))
    const changes = redo ? eligible : eligible.map(cell => ({ index:cell.index, before:cell.after, after:cell.before }))
    apply(changes, sent => {
      if (!sent.length && changes.length) return
      from.pop()
      const saved = new Set(sent.map(cell => cell.index))
      const moved = eligible.filter(cell => saved.has(cell.index))
      if (moved.length) to.push(moved)
      renderHistory(value => value + 1)
      if (!moved.length) setNotice('A collaborator already changed those pixels.')
    })
  }

  function resetView() { setPan({ x:0, y:0 }); setZoom(1) }
  function adjustZoom(direction: number) {
    setZoom(value => Math.min(4, Math.max(.5, Math.round((value + direction * .25) * 100) / 100)))
  }
  function selectColor(next: string) {
    setColor(next)
    if (tool !== 'pencil' && tool !== 'fill') setTool('pencil')
  }

  useEffect(() => {
    function keyboard(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        if (popup) setPopup(null)
        else if (chat && matchMedia('(max-width: 930px)').matches) setChat(false)
        return
      }
      if (event.target instanceof Element && event.target.closest('input,textarea,[contenteditable="true"]')) return
      if (event.code === 'Space' && !(event.target instanceof Element && event.target.closest('button'))) {
        event.preventDefault()
        setSpaceHeld(true)
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z') {
        event.preventDefault()
        editHistory(event.shiftKey)
      } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'y') {
        event.preventDefault()
        editHistory(true)
      } else if (!event.ctrlKey && !event.metaKey && !event.altKey) {
        const choice = tools.find(item => item.key.toLowerCase() === event.key.toLowerCase())
        if (choice) setTool(choice.id)
        else if (event.key.toLowerCase() === 'g') setGrid(value => !value)
        else if (event.key === '+' || event.key === '=') adjustZoom(1)
        else if (event.key === '-') adjustZoom(-1)
        else if (event.key === '0') resetView()
        else if (event.key === '?') setPopup(value => value === 'shortcuts' ? null : 'shortcuts')
      }
    }
    function release(event: KeyboardEvent) { if (event.code === 'Space') setSpaceHeld(false) }
    function blur() { setSpaceHeld(false) }
    window.addEventListener('keydown', keyboard)
    window.addEventListener('keyup', release)
    window.addEventListener('blur', blur)
    return () => {
      window.removeEventListener('keydown', keyboard)
      window.removeEventListener('keyup', release)
      window.removeEventListener('blur', blur)
    }
  })

  function getPoint(event: ReactPointerEvent<HTMLCanvasElement>, clamp = false): Point | null {
    const bounds = event.currentTarget.getBoundingClientRect()
    const x = Math.floor((event.clientX - bounds.left) / bounds.width * WIDTH)
    const y = Math.floor((event.clientY - bounds.top) / bounds.height * HEIGHT)
    if (clamp) return { x:Math.min(WIDTH - 1, Math.max(0, x)), y:Math.min(HEIGHT - 1, Math.max(0, y)) }
    return x < 0 || y < 0 || x >= WIDTH || y >= HEIGHT ? null : { x, y }
  }

  function presenceFrame(): Presence {
    const stroke = active.current
    return { ...me, tab, x:cursorPoint.current?.x ?? null, y:cursorPoint.current?.y ?? null,
      ...stroke && { stroke:{ color:stroke.color, path:stroke.path.slice(-64) } } }
  }

  function presenceAt(point: Point) {
    cursorPoint.current = point
    if (!connected) return
    const now = performance.now()
    const rest = (active.current ? 65 : 110) - (now - lastPresence.current)
    if (rest > 0) {
      trailing.current ||= window.setTimeout(() => {
        trailing.current = 0
        if (cursorPoint.current) presenceAt(cursorPoint.current)
      }, rest)
      return
    }
    lastPresence.current = now
    replica.live(presenceFrame())
  }

  function brush(point: Point) {
    const stroke = active.current
    if (!stroke) return
    const pixels = currentPixels()
    drawLine(stroke.previous, point, (x, y) => {
      const index = y * WIDTH + x
      const before = pixels[index]
      if (!stroke.changes.has(index) && before !== stroke.color) stroke.changes.set(index, { index, before, after:stroke.color })
    })
    stroke.previous = point
    const place = point.y * WIDTH + point.x
    if (stroke.path[stroke.path.length - 1] !== place) stroke.path.push(place)
    renderPreview(value => value + 1)
  }

  function editSinglePixel(point: Point) {
    if (!ready) {
      setNotice('Joining the room…')
      return
    }
    if (active.current) return
    const pixels = currentPixels()
    const index = point.y * WIDTH + point.x
    const before = pixels[index]
    const after = liveTool === 'eraser' ? -1 : Number.parseInt(color.slice(1), 16)
    if (liveTool === 'eyedropper') {
      if (before >= 0) {
        const sampled = '#' + before.toString(16).padStart(6, '0')
        setColor(sampled)
        if (!swatches.some(([, swatch]) => swatch === sampled)) setCustom(sampled)
        setTool('pencil')
      }
    } else if (liveTool === 'fill') {
      apply(flood(pixels, point, after), saved => { if (saved.length) record(saved) })
    } else if (liveTool !== 'pan' && before !== after) {
      apply([{ index, before, after }], saved => { if (saved.length) record(saved) })
    }
  }

  function keyboardCanvas(event: ReactKeyboardEvent<HTMLCanvasElement>) {
    const point = keyboardPoint ?? { x:Math.floor(WIDTH / 2), y:Math.floor(HEIGHT / 2) }
    const directions: Record<string, Point> = {
      ArrowLeft:{ x:-1, y:0 }, ArrowRight:{ x:1, y:0 }, ArrowUp:{ x:0, y:-1 }, ArrowDown:{ x:0, y:1 }
    }
    const movement = directions[event.key]
    if (movement) {
      event.preventDefault()
      const increment = event.shiftKey ? 5 : 1
      const next = {
        x:Math.min(WIDTH - 1, Math.max(0, point.x + movement.x * increment)),
        y:Math.min(HEIGHT - 1, Math.max(0, point.y + movement.y * increment))
      }
      setKeyboardPoint(next)
      setHover(next)
      presenceAt(next)
    } else if (event.key === 'Enter') {
      event.preventDefault()
      setKeyboardPoint(point)
      setHover(point)
      presenceAt(point)
      editSinglePixel(point)
    }
  }

  function startStroke(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (!event.isPrimary || (event.button !== 0 && event.button !== 1)) return
    const point = getPoint(event)
    if (!point) return
    if (liveTool === 'pan' || event.button === 1) {
      event.preventDefault()
      event.currentTarget.setPointerCapture(event.pointerId)
      drag.current = { pointer:event.pointerId, mouse:{x:event.clientX,y:event.clientY}, pan }
      setPanning(true)
      return
    }
    setKeyboardPoint(null)
    if (!ready || liveTool === 'eyedropper' || liveTool === 'fill') {
      editSinglePixel(point)
      return
    }
    const ink = liveTool === 'eraser' ? -1 : Number.parseInt(color.slice(1), 16)
    event.currentTarget.setPointerCapture(event.pointerId)
    active.current = { pointer:event.pointerId, previous:point, color:ink, path:[], changes:new Map() }
    brush(point)
    presenceAt(point)
  }

  function moveStroke(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (!event.isPrimary) return
    if (drag.current?.pointer === event.pointerId) {
      const current = drag.current
      const maxX = Math.max(100, fit * zoom * .6)
      const maxY = Math.max(100, fit * HEIGHT / WIDTH * zoom * .6)
      setPan({
        x:Math.max(-maxX, Math.min(maxX, current.pan.x + event.clientX - current.mouse.x)),
        y:Math.max(-maxY, Math.min(maxY, current.pan.y + event.clientY - current.mouse.y))
      })
      return
    }
    const point = getPoint(event)
    setHover(point)
    const drawn = active.current?.pointer === event.pointerId ? point ?? getPoint(event, true)! : null
    if (drawn) brush(drawn)
    if (drawn ?? point) presenceAt((drawn ?? point)!)
  }

  function endStroke(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (drag.current?.pointer === event.pointerId) {
      drag.current = null
      setPanning(false)
    }
    if (active.current?.pointer !== event.pointerId) return
    const changes = [...active.current.changes.values()]
    active.current = null
    if (cursorPoint.current) presenceAt(cursorPoint.current)
    apply(changes, saved => { if (saved.length) record(saved) })
  }

  function exportPNG() {
    canvas.current?.toBlob(blob => {
      if (!blob) { setNotice('Could not export this canvas.'); return }
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = (room === 'cabin' ? 'lakeside-cabin' : room) + '.png'
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), 10_000)
      setNotice('PNG exported')
    })
  }

  async function copyInvite() {
    try {
      await navigator.clipboard.writeText(inviteUrl)
      setNotice('Invite link copied')
      setPopup(null)
    } catch {
      const field = document.querySelector<HTMLInputElement>('.share-field input')
      field?.focus()
      field?.select()
      setNotice('Select and copy the invite link.')
    }
  }

  function togglePopup(value: Popup) { setPopup(open => value === open ? null : value) }
  const showPause = connected && (status === 'synced' || status === 'syncing' || status === 'connecting')
  const showResume = status === 'offline'
  const toolsDisabled = working || panning

  return <div className="app">
    <header className="topbar">
      <div className="top-group">
        <details className="switcher"><summary className="brand"><Creature className="brand-mark" /><span className="brand-word">Pixelroom</span><ChevronDown size={16}/></summary>
          <nav><strong>Canvas & chat</strong><a href={'/studio.html?mode=notes&room='+room}>Field notes</a><a href={'/studio.html?mode=meadow&room='+room}>Meadow rush</a></nav>
        </details>
        <span className="header-rule" />
        <div className="project-details">
          <h1 className="project-title" title={projectName}>{projectName}</h1>
          <div className="popover-anchor">
            <button type="button" className="status-button" title={'Sync status: ' + statusLabels[status]}
              data-status={status} aria-label="Sync status" aria-expanded={popup === 'status'} onClick={() => togglePopup('status')}>
              <span className="status-dot" /><span className="status-text">{statusLabels[status]}</span><ChevronDown />
            </button>
            {popup === 'status' && <div className="popover status-popover">
              <h2>{statusLabels[status]}</h2>
              <p>{!ready ? 'Joining the room…' : !connected ? 'The collaboration service is unavailable. You can still edit and export this canvas.'
                : state.pending ? `${state.pending} ${state.pending === 1 ? 'edit is' : 'edits are'} queued on this device.`
                : status === 'synced' ? 'Your changes are saved in this room.'
                : status === 'offline' ? 'Edits are queued on this device until you reconnect.'
                : status === 'connecting' || status === 'syncing' ? 'Connecting to the room and checking for changes.'
                : 'Reconnect to the room to resume collaboration.'}</p>
              {(showPause || showResume) && <button type="button" className="regular-button popover-action"
                onClick={() => { showPause ? replica.pause() : replica.resume(); setPopup(null) }}>
                {showPause ? <><Pause /> Pause syncing</> : <><Play /> Resume syncing</>}
              </button>}
              {ready && !showPause && !showResume && <button type="button" className="regular-button popover-action" onClick={() => location.reload()}>Reload room</button>}
            </div>}
          </div>
        </div>
      </div>
      <div className="top-actions">
        <div className="presence-stack" aria-label="Room collaborators">
          {participants.slice(0, 4).map(person => <Avatar key={person.id} person={person} />)}
          {participants.length > 4 && <span className="avatar-pixel avatar-extra" title={participants.slice(4).map(person => person.name).join(', ')}>+{participants.length - 4}</span>}
          <Avatar person={me} self />
        </div>
        <button type="button" className="regular-button export-button" aria-label="Export PNG" title="Export PNG" onClick={exportPNG}><JellyDownload size={18} color="#242323" /><span>Export</span></button>
        <div className="popover-anchor">
          <button type="button" className="share-button" title="Share" aria-label="Share" aria-expanded={popup === 'share'} onClick={() => togglePopup('share')}>
            <JellyShare size={18} color="#ffffff" /><span>Share</span>
          </button>
          {popup === 'share' && <div className="popover">
            <h2>Share this room</h2>
            <p>Open this link in another browser with access to Pixelroom to draw together.</p>
            <div className="share-field">
              <input aria-label="Invite link" readOnly value={inviteUrl} onFocus={event => event.currentTarget.select()} />
              <button type="button" className="regular-button" onClick={() => void copyInvite()}><JellyCopy size={17} color="#242323" />Copy</button>
            </div>
          </div>}
        </div>
        <button type="button" className="chat-toggle" title="Toggle room chat" aria-label="Toggle room chat" aria-controls="room-chat" aria-expanded={chat} onClick={() => setChat(value => !value)}><MessageSquare /></button>
      </div>
    </header>
    <div className="body-grid">
      <main className="workspace" aria-label="Pixel editor">
        <span className="visually-hidden" id="canvas-keyboard">Move across pixels with the arrow keys. Paint the selected pixel with Enter.</span>
        <div className="workspace-area">
          <div className="scene" ref={scene} style={{'--fit-width':fit ? fit + 'px' : undefined} as CSSProperties}>
            <div className="artboard-slot">
              <div className="artboard-header"><span className="artboard-name"><Scan /> Canvas</span><span className="artboard-meta">{WIDTH} × {HEIGHT} px</span></div>
              <div className="artboard-group">
                <div className="artboard" data-tool={liveTool} data-panning={panning}
                  style={{'--zoom':zoom,'--pan-x':pan.x + 'px','--pan-y':pan.y + 'px'} as CSSProperties}>
                  <canvas ref={canvas} width={WIDTH} height={HEIGHT} aria-label="Pixel canvas" aria-describedby="canvas-keyboard" tabIndex={0}
                    onKeyDown={keyboardCanvas} onBlur={() => { setKeyboardPoint(null); setHover(null) }}
                    onPointerDown={startStroke} onPointerMove={moveStroke} onPointerUp={endStroke}
                    onPointerCancel={endStroke} onLostPointerCapture={endStroke}
                    onPointerLeave={() => setHover(null)} />
                  {grid && <div className="pixel-grid" aria-hidden="true" />}
                  {keyboardPoint && <div className="keyboard-pixel" aria-hidden="true"
                    style={{left:keyboardPoint.x / WIDTH * 100 + '%',top:keyboardPoint.y / HEIGHT * 100 + '%'}} />}
                  {demo && demos.map(visitor => <Cursor key={visitor.id} visitor={visitor} demo />)}
                  {visitors.filter(v => v.x !== null && v.y !== null).slice(-64).map(visitor => <Cursor key={`${visitor.id}/${visitor.tab}`} visitor={visitor} />)}
                </div>
              </div>
            </div>
            <div className="palette" aria-label="Color palette">
              <span className="palette-label">Palette</span>
              <div className="palette-colors">
                {swatches.map(([name, value]) => <button type="button" key={value} className="swatch"
                  title={name + ' ' + value} aria-label={name} aria-pressed={color === value}
                  style={{'--swatch':value} as CSSProperties} onClick={() => selectColor(value)} />)}
              </div>
              <span className="palette-rule" />
              <label className="custom-picker" aria-label="Custom color" title={'Custom color ' + custom} data-selected={color === custom}
                style={color === custom ? {background:custom,color:'#27212e'} : undefined}>
                <Plus />
                <input type="color" aria-label="Custom color" value={custom} onChange={event => { setCustom(event.currentTarget.value); selectColor(event.currentTarget.value) }} />
              </label>
            </div>
          </div>
          <div className="toolrail" role="toolbar" aria-label="Drawing tools">
            {tools.map(({id, label, key, Icon}) => <button type="button" key={id} className="icon-button" aria-pressed={liveTool === id}
              aria-label={label} title={label + ' (' + key + ')'} onClick={() => setTool(id)}><Icon /></button>)}
            <span className="toolrule" />
            <button type="button" className="icon-button" title="Undo (Ctrl or ⌘ Z)" aria-label="Undo"
              disabled={toolsDisabled || !history.current.undo.length} onClick={() => editHistory()}><Undo2 /></button>
            <button type="button" className="icon-button" title="Redo (Ctrl or ⌘ Shift Z)" aria-label="Redo"
              disabled={toolsDisabled || !history.current.redo.length} onClick={() => editHistory(true)}><Redo2 /></button>
          </div>
        </div>
        <footer className="workspace-footer">
          <div className="footer-left">
            <div className="popover-anchor">
              <button type="button" className="keyboard-button" aria-label="Keyboard shortcuts" title="Keyboard shortcuts (?)"
                aria-expanded={popup === 'shortcuts'} onClick={() => togglePopup('shortcuts')}><Keyboard /></button>
              {popup === 'shortcuts' && <div className="popover shortcuts-popover">
                <h2>Keyboard shortcuts</h2>
                <dl>
                  {tools.map(({ key, label }) => <Shortcut key={key} label={label} code={key} />)}
                  <Shortcut label="Hold to pan" code="Space" />
                  <Shortcut label="Undo" code="Ctrl / ⌘ Z" />
                  <Shortcut label="Redo" code="Ctrl / ⌘ Shift Z" />
                  <Shortcut label="Zoom" code="+ / −" />
                  <Shortcut label="Fit canvas" code="0" />
                  <Shortcut label="Move across pixels" code="Arrow keys" />
                  <Shortcut label="Apply drawing tool" code="Enter" />
                  <Shortcut label="Toggle grid" code="G" />
                </dl>
              </div>}
            </div>
            {hover && <span className="coordinates" aria-hidden="true">{hover.x}, {hover.y}</span>}
          </div>
          <div className="view-controls" role="toolbar" aria-label="Canvas view">
            <button type="button" className="flat-button" title="Zoom out (−)" aria-label="Zoom out" disabled={zoom <= .5} onClick={() => adjustZoom(-1)}><Minus /></button>
            <button type="button" className="zoom-value" title="Reset zoom (0)" aria-label={'Reset zoom (' + Math.round(zoom * 100) + '%)'} onClick={resetView}>{Math.round(zoom * 100)}%</button>
            <button type="button" className="flat-button" title="Zoom in (+)" aria-label="Zoom in" disabled={zoom >= 4} onClick={() => adjustZoom(1)}><Plus /></button>
            <span className="zoom-rule" />
            <button type="button" className="flat-button" title="Fit canvas (0)" aria-label="Fit canvas" onClick={resetView}><Maximize /></button>
            <button type="button" className="flat-button" title="Grid (G)" aria-label="Grid" aria-pressed={grid} onClick={() => setGrid(value => !value)}><Grid2X2 /></button>
            <button type="button" className="flat-button demo-toggle" title="Demo collaborators" aria-label="Demo collaborators" aria-pressed={demo}
              onClick={() => setDemo(value => !value)}><MousePointer2 /></button>
          </div>
        </footer>
        {notice && <div className="toast" role="status">{notice}</div>}
      </main>
      <aside className="room-pane" id="room-chat" aria-label="Room chat" hidden={!chat}>
        {connected
          ? <ChatHost me={me} replica={replica} close={closeChat.current} />
          : <div className="room-fallback"><strong>Room chat</strong><button className="flat-button" aria-label="Close chat" onClick={closeChat.current}><X /></button><p role="status">Chat will be available when you reconnect.</p></div>}
      </aside>
    </div>
  </div>
}

function Shortcut({ label, code }: { label:string; code:string }) {
  return <><dt>{label}</dt><dd><kbd>{code}</kbd></dd></>
}

const root = createRoot(document.getElementById('root')!)
async function boot() {
  const fallback: Person = { id:'local', name:'You', color:'#7650e5', avatar:2 }
  // Display the canvas immediately while the server assigns this browser its room identity.
  const loadingSession = store(fallback)
  root.render(<App key="loading" me={fallback} session={loadingSession} connected={false} ready={false} />)
  try {
    const response = await fetch('/api/me', { cache:'no-store', signal:AbortSignal.timeout(6000) })
    if (!response.ok) throw new Error('Identity unavailable')
    const me: Person = await response.json()
    if (!me.id || !me.name || !me.color || !Number.isInteger(me.avatar)) throw Error('Invalid identity')
    root.render(<App key={me.id} me={me} session={store(me)} />)
  } catch {
    root.render(<App key="local" me={fallback} session={loadingSession} connected={false} />)
  }
}
void boot()
