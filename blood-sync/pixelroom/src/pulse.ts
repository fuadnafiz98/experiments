import { createReplica } from '../../browser/src/index'
import { initial, reduce, schema, topics } from '../pulse-rules.mjs'
import './pulse.css'

type Totals = { totals: number[] }
type Values = {
  total?: number
  rate?: number[]
  top?: [string, number][]
  feed?: [number, string, string, number][]
  about?: { state: string; simulated: boolean; started: number }
}

const find = <T extends Element = HTMLElement>(id: string) => document.getElementById(id) as unknown as T
const number = new Intl.NumberFormat('en')
const languages = new Intl.DisplayNames('en', { type: 'language' })
const shape = 'http://www.w3.org/2000/svg'
const calm = matchMedia('(prefers-reduced-motion: reduce)')

function siteName(host: string) {
  const [code, project] = host.split('.')
  if (project === 'wikipedia') {
    try { return `${languages.of(code)} Wikipedia` } catch { return `${code} Wikipedia` }
  }
  if (host === 'www.wikidata.org') return 'Wikidata'
  if (host === 'commons.wikimedia.org') return 'Wikimedia Commons'
  return host.replace('.org', '')
}

const me: { id: string } = await (await fetch('/api/me')).json()
const replica = createReplica<Totals, { vote: number }>({ endpoint: '/pulse', room: 'world', key: `${me.id}-${schema}`, initial, reduce, schema, stage: true })
Object.assign(window, { replica })

const counts = topics.map((topic, vote) => {
  const button = document.createElement('button')
  const label = document.createElement('span')
  const count = document.createElement('b')
  label.textContent = topic
  button.append(label, count)
  button.onclick = () => {
    void replica.send({ vote }).catch(error => { find('saved').textContent = `That tap was not counted: ${error.message}` })
  }
  find('votes').append(button)
  return { button, count }
})

const words: Record<string, string> = { synced: 'Live', syncing: 'Live', connecting: 'Connecting', offline: 'Offline, reconnecting', resync: 'Reload needed', denied: 'No access', error: 'Something went wrong' }

function showVotes() {
  const { value, status, pending, cursor } = replica.getSnapshot()
  const label = find('status')
  if (label.dataset.status !== status) {
    label.dataset.status = status
    label.textContent = words[status]
  }
  const ready = cursor !== '0' || ['synced', 'syncing', 'offline'].includes(status)
  value.totals.forEach((total, index) => {
    counts[index].count.textContent = ready ? number.format(total) : '–'
    counts[index].button.disabled = !ready
  })
  if (pending) find('saved').textContent = `Saving ${number.format(pending)} ${pending === 1 ? 'tap' : 'taps'}…`
  else if (find('saved').textContent!.startsWith('Saving')) find('saved').textContent = 'All your taps are saved.'
}

const crowd = find<HTMLCanvasElement>('crowd')
const ages: number[] = []
const going: { place: number; at: number }[] = []
let painting = 0

function paintCrowd() {
  painting = 0
  const now = performance.now()
  const { width, height } = crowd.getBoundingClientRect()
  const scale = devicePixelRatio
  if (crowd.width !== Math.round(width * scale) || crowd.height !== Math.round(height * scale)) {
    crowd.width = Math.round(width * scale)
    crowd.height = Math.round(height * scale)
  }
  const context = crowd.getContext('2d')!
  const style = getComputedStyle(document.documentElement)
  let step = 22
  while (step > 3 && Math.floor(width / step) * Math.floor(height / step) < ages.length) step -= 0.5
  const across = Math.max(1, Math.floor(width / step))
  context.setTransform(scale, 0, 0, scale, 0, 0)
  context.clearRect(0, 0, width, height)
  let moving = false
  const dot = (place: number, size: number) => {
    context.beginPath()
    context.arc((place % across + 0.5) * step, (Math.floor(place / across) + 0.5) * step, step * 0.36 * size, 0, 7)
    context.fill()
  }
  context.fillStyle = style.getPropertyValue('--mark')
  ages.forEach((born, place) => {
    const grown = calm.matches ? 1 : Math.min(1, (now - born) / 300)
    if (grown < 1) moving = true
    dot(place, grown)
  })
  context.fillStyle = style.getPropertyValue('--axis')
  for (let i = going.length - 1; i >= 0; i--) {
    const left = calm.matches ? 0 : 1 - (now - going[i].at) / 400
    if (left <= 0) going.splice(i, 1)
    else { moving = true; dot(going[i].place, left) }
  }
  if (moving) painting = requestAnimationFrame(paintCrowd)
}

const drawCrowd = () => { painting ||= requestAnimationFrame(paintCrowd) }
new ResizeObserver(drawCrowd).observe(crowd)

let rate: number[] = []
const line = find<SVGSVGElement>('line')

function drawLine() {
  const { width, height } = line.getBoundingClientRect()
  const top = Math.max(4, ...rate)
  const rough = 10 ** Math.floor(Math.log10(top))
  const ceiling = [1, 2, 5, 10].map(n => n * rough).find(n => n >= top)!
  const left = String(number.format(ceiling)).length * 7 + 8
  const x = (index: number) => left + (index + 60 - rate.length) / 59 * (width - left - 6)
  const y = (value: number) => 8 + (1 - value / ceiling) * (height - 28)
  const parts: Element[] = []
  const add = (name: string, values: Record<string, string | number>, text?: string) => {
    const node = document.createElementNS(shape, name)
    for (const key in values) node.setAttribute(key, String(values[key]))
    if (text !== undefined) node.textContent = text
    parts.push(node)
  }
  for (const value of [0, ceiling / 2, ceiling]) {
    add('line', { class: value ? 'grid' : 'axis', x1: left, x2: width, y1: y(value), y2: y(value) })
    add('text', { x: left - 7, y: y(value) + 4, 'text-anchor': 'end' }, number.format(value))
  }
  add('text', { x: left, y: height - 3 }, '1 minute ago')
  add('text', { x: width, y: height - 3, 'text-anchor': 'end' }, 'now')
  if (rate.length) {
    add('path', { d: rate.map((value, index) => `${index ? 'L' : 'M'}${x(index).toFixed(1)} ${y(value).toFixed(1)}`).join('') })
    add('circle', { cx: x(rate.length - 1), cy: y(rate.at(-1)!), r: 5 })
  }
  line.replaceChildren(...parts)
  return { x, y }
}
new ResizeObserver(drawLine).observe(line)
line.onpointermove = event => {
  const box = line.getBoundingClientRect()
  const { x } = drawLine()
  if (!rate.length) return
  const near = Array.from(rate.keys()).reduce((best, index) => Math.abs(x(index) - event.clientX + box.left) < Math.abs(x(best) - event.clientX + box.left) ? index : best, 0)
  const tip = find('tip')
  tip.hidden = false
  tip.textContent = `${number.format(rate[near])} edits, ${rate.length - near} s ago`
  tip.style.left = `${Math.min(box.width - 70, Math.max(70, x(near)))}px`
}
line.onpointerleave = () => { find('tip').hidden = true }

function rows<T>(list: HTMLElement, items: T[], tags: string[], fill: (nodes: HTMLElement[], item: T) => void) {
  while (list.children.length > items.length) list.lastElementChild!.remove()
  while (list.children.length < items.length) {
    const row = document.createElement('li')
    row.append(...tags.map(tag => document.createElement(tag)))
    list.append(row)
  }
  items.forEach((item, index) => fill([...list.children[index].children] as HTMLElement[], item))
}

let before: Values = {}
let countedPeople = -1

function showStage() {
  const { people, values: latest } = replica.stage.getSnapshot()
  const values = latest as Values
  const users = people?.users ?? 0
  if (users !== countedPeople) {
    countedPeople = users
    const now = performance.now()
    while (ages.length > users) { ages.pop(); going.push({ place: ages.length, at: now }) }
    while (ages.length < users) ages.push(now)
    find('people').textContent = people ? number.format(users) : '–'
    find('noun').textContent = users === 1 ? 'person here, just you' : 'people here'
    drawCrowd()
  }
  find('moves').textContent = people ? `Tabs opened: ${number.format(people.joined)}. Closed: ${number.format(people.left)}.` : ''
  if (values.total !== before.total) find('total').textContent = number.format(values.total ?? 0)
  if (values.about !== before.about && values.about) {
    const { state, simulated, started } = values.about
    find('about').textContent = simulated ? 'Simulated edits, for testing' : state === 'live' ? 'Every edit to every Wikimedia site, as it happens' : 'Waiting for the Wikimedia feed…'
    find('since').textContent = new Date(started).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  }
  if (values.rate !== before.rate && values.rate) {
    rate = values.rate.slice(-60)
    const recent = rate.slice(-5)
    const pace = recent.length ? Math.round(recent.reduce((sum, value) => sum + value, 0) / recent.length) : 0
    find('rate').textContent = number.format(pace)
    line.setAttribute('aria-label', `About ${pace} edits a second now, at most ${Math.max(0, ...rate)} in the last minute`)
    drawLine()
  }
  if (values.top !== before.top && values.top) {
    const most = Math.max(1, ...values.top.map(([, count]) => count))
    rows(find('sites'), values.top, ['span', 'i', 'b'], ([name, bar, count], [host, edits]) => {
      name.textContent = name.title = siteName(host)
      bar.style.width = `${edits / most * 100}%`
      count.textContent = number.format(edits)
    })
  }
  if (values.feed !== before.feed && values.feed) {
    rows(find('feed'), values.feed.slice(0, 7), ['span', 'small'], ([title, detail], [, host, name, change]) => {
      title.textContent = name
      detail.textContent = `${host.split('.')[0]}, ${change < 0 ? '−' : '+'}${number.format(Math.abs(change))} bytes`
    })
  }
  before = values
}

replica.subscribe(showVotes)
replica.stage.subscribe(showStage)
showVotes()
showStage()
await replica.start()
