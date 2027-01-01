const stream = 'https://stream.wikimedia.org/v2/stream/recentchange'
const pretend = ['en', 'de', 'fr', 'es', 'ja', 'it', 'pt', 'nl', 'sv', 'pl', 'uk', 'ar']

// Counts live Wikipedia edits, or made-up ones for load tests, and shows the result
// to a room. It reads the feed only while someone is watching.
export function pulseSource({ mode, watching, show }) {
  let started = Date.now()
  let total = 0
  let shown = -1
  let seconds = []
  let feed = []
  let feedChanged = false
  let state = 'connecting'
  let abort
  let idle = 0
  let retry = 1000
  let retryAt = 0
  let owed = 0
  let beats = 0
  let stopped = false
  const simulated = Number.isFinite(mode)

  function count(site, title, change) {
    total++
    const now = seconds.at(-1)
    if (now) { now.count++; now.sites.set(site, (now.sites.get(site) ?? 0) + 1) }
    if (title) { feed.unshift([total, site, title.slice(0, 90), change]); feed.length = Math.min(8, feed.length); feedChanged = true }
  }

  function line(text) {
    if (!text.startsWith('data:')) return
    let event
    try { event = JSON.parse(text.slice(5)) } catch { return }
    if (event?.type !== 'edit' && event?.type !== 'new') return
    if (typeof event.server_name !== 'string' || event.server_name.length > 60) return
    const article = event.namespace === 0 && event.server_name.endsWith('.wikipedia.org') && typeof event.title === 'string'
    count(event.server_name, article ? event.title : undefined, (Number(event.length?.new) || 0) - (Number(event.length?.old) || 0))
  }

  async function read() {
    abort = new AbortController()
    const { signal } = abort
    state = 'connecting'
    let quiet
    const heard = () => { clearTimeout(quiet); quiet = setTimeout(() => abort?.abort(), 30000) }
    try {
      heard()
      const reply = await fetch(stream, { signal, headers: { Accept: 'text/event-stream', 'User-Agent': 'live-edit-demo/1.0' } })
      if (!reply.ok) throw Error('Feed refused')
      const decoder = new TextDecoder()
      let rest = ''
      for await (const chunk of reply.body) {
        heard()
        state = 'live'
        retry = 1000
        const lines = (rest + decoder.decode(chunk, { stream: true })).split('\n')
        rest = lines.pop()
        if (rest.length > 1048576) throw Error('Feed line too long')
        for (const text of lines) line(text)
      }
    } catch { /* Try again below. */ }
    clearTimeout(quiet)
    if (abort?.signal === signal) abort = undefined
    state = 'reconnecting'
    retryAt = Date.now() + retry
    retry = Math.min(60000, retry * 2)
  }

  function second() {
    seconds.push({ count: 0, sites: new Map() })
    if (seconds.length > 61) seconds.shift()
    const sites = new Map()
    for (const { sites: some } of seconds) for (const [site, n] of some) sites.set(site, (sites.get(site) ?? 0) + n)
    const top = [...sites].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 7)
    show({ rate: seconds.slice(0, -1).map(({ count }) => count), top, ...feedChanged && { feed }, about: { state, simulated, started } })
    feedChanged = false
  }

  const timer = setInterval(() => {
    if (stopped) return
    if (!watching()) {
      if (++idle === 120) { abort?.abort(); abort = undefined }
      if (idle >= 120) { seconds = []; return }
    } else {
      if (idle >= 120) { total = 0; shown = -1; feed = []; started = Date.now() }
      idle = 0
    }
    if (simulated) {
      state = 'live'
      owed += mode / 4
      for (; owed >= 1; owed--) {
        const site = pretend[Math.floor(Math.random() ** 2 * pretend.length)] + '.wikipedia.org'
        count(site, total % 5 ? undefined : `Made-up article ${total}`, Math.floor(Math.random() * 400 - 100))
      }
    } else if (!abort && Date.now() >= retryAt) void read()
    if (beats++ % 4 === 0 || !seconds.length) second()
    if (total !== shown) { show({ total }); shown = total }
  }, 250)

  return { stop() { stopped = true; clearInterval(timer); abort?.abort() } }
}
