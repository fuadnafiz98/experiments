export type Options<S, A> = {
  endpoint: string
  room: string
  key: string
  initial: S
  reduce: (state: S, action: A, id: string) => S
  presence?: (value: unknown, source: string) => void
}

export type Status = 'connecting' | 'synced' | 'syncing' | 'offline' | 'resync' | 'denied' | 'error'
export type Snapshot<S> = { value: S; status: Status; cursor: string; pending: number }
type Packet<A> = { id: string; action: A }
type Row<S, A> = { binding: string; cursor: string; state: S; outbox: Packet<A>[]; ambiguous?: string[] }

const utf8 = new TextEncoder()
const decoder = new TextDecoder('utf-8', { fatal: true })
const identifier = /^[A-Za-z0-9_-]{1,64}$/
const sequence = /^(0|[1-9][0-9]{0,18})$/
class Resync extends Error {}

function encode(value: unknown, limit: number) {
  const bytes = utf8.encode(JSON.stringify(value))
  if (!bytes.length || bytes.length > limit) throw Error('Invalid payload size')
  let text = ''
  for (let i = 0; i < bytes.length; i += 4096) text += String.fromCharCode(...bytes.subarray(i, i + 4096))
  return btoa(text)
}

function decode(text: string) {
  return JSON.parse(decoder.decode(Uint8Array.from(atob(text), character => character.charCodeAt(0))))
}

function validId(value: unknown): value is string {
  return typeof value === 'string' && identifier.test(value)
}

function validSequence(value: unknown): value is string {
  return typeof value === 'string' && sequence.test(value) && BigInt(value) <= 9223372036854775807n
}

function requestId() {
  return crypto.randomUUID?.() ?? Array.from(crypto.getRandomValues(new Uint8Array(16)),
    value => value.toString(16).padStart(2, '0')).join('')
}

function openDatabase() {
  return new Promise<IDBDatabase>((resolve, reject) => {
    const request = indexedDB.open('blood-browser-v1', 1)
    request.onupgradeneeded = () => request.result.createObjectStore('replicas')
    request.onerror = () => reject(request.error)
    request.onsuccess = () => resolve(request.result)
  })
}

function notify(callback: () => void) {
  try { callback() } catch (error) { window.reportError(error) }
}

export function createReplica<S, A>(options: Options<S, A>) {
  if (!validId(options.room) || !options.key) throw Error('Room and identity key required')
  const endpoint = new URL(options.endpoint, location.href)
  if (endpoint.protocol === 'http:') endpoint.protocol = 'ws:'
  if (endpoint.protocol === 'https:') endpoint.protocol = 'wss:'
  if (!['ws:', 'wss:'].includes(endpoint.protocol) || endpoint.search || endpoint.hash || endpoint.username || endpoint.password) {
    throw Error('Invalid socket endpoint')
  }
  endpoint.pathname = endpoint.pathname.replace(/\/$/, '') + '/' + options.room
  const key = JSON.stringify([endpoint.href, options.key])
  const initialRow = (): Row<S, A> => ({ binding: '', cursor: '0', state: options.initial, outbox: [] })
  const listeners = new Set<() => void>()
  let row = initialRow()
  let view: Snapshot<S> = { value: options.initial, status: 'connecting', cursor: '0', pending: 0 }
  let database: IDBDatabase | undefined
  let channel: BroadcastChannel | undefined
  let startup: Promise<void> | undefined
  let transactions = Promise.resolve()
  let stopped = false
  let paused = false
  let terminal = false
  let retry = 0
  let retryDelay = 250
  let connection: { close: () => void; pump: () => void; live: (value: unknown) => boolean } | undefined

  function project(record: Row<S, A>) {
    // A lost receipt may leave the exact edit in both state and outbox.
    // Avoid projecting twice while replay verifies ownership with the server.
    return record.outbox.reduce((state, packet) => record.ambiguous?.includes(packet.id)
      ? state : options.reduce(state, packet.action, packet.id), record.state)
  }

  function publish(status = view.status) {
    if (stopped) return
    view = { value: project(row), status, cursor: row.cursor, pending: row.outbox.length }
    for (const listener of listeners) notify(listener)
  }

  // Read-modify-write inside one transaction, including when several tabs share the key.
  function update(edit?: (record: Row<S, A>) => boolean) {
    const result = transactions.then(() => new Promise<void>((resolve, reject) => {
      if (!database || stopped) { reject(Error('Replica is closed')); return }
      const tx = database.transaction('replicas', edit ? 'readwrite' : 'readonly')
      const table = tx.objectStore('replicas')
      const request = table.get(key)
      let next: Row<S, A>
      let changed = false
      request.onsuccess = () => {
        next = request.result ?? initialRow()
        try {
          changed = edit?.(next) ?? false
          if (changed) table.put(next, key)
        } catch (error) {
          reject(error)
          tx.abort()
        }
      }
      tx.oncomplete = () => {
        row = next
        if (changed) channel?.postMessage(key)
        resolve()
      }
      tx.onabort = () => reject(tx.error)
    }))
    transactions = result.catch(() => {})
    return result
  }

  function disconnect() {
    clearTimeout(retry)
    connection?.close()
  }

  function fail(status: Status) {
    if (stopped || terminal) return
    terminal = true
    disconnect()
    view = { ...view, status }
    for (const listener of listeners) notify(listener)
  }

  async function refresh() {
    if (stopped || terminal) return
    try {
      await update()
      publish(view.status === 'synced' && row.outbox.length ? 'syncing' : view.status)
      connection?.pump()
    } catch (error) {
      fail(error instanceof Resync ? 'resync' : 'error')
    }
  }

  function connect() {
    if (paused || stopped || terminal || !database || connection) return
    clearTimeout(retry)
    let socket: WebSocket
    try { socket = new WebSocket(endpoint) } catch { fail('error'); return }
    let binding = ''
    let generation = ''
    let pending: { op: 'pull'; id: string; after: string } | { op: 'push'; id: string; data: string } | undefined
    let dirty = true
    let firstPull = true
    // Keep at most eight receipts in memory. A disconnect replays the durable
    // outbox with the same IDs, so losing this window cannot lose an edit.
    const receipts = new Map<bigint, string>()
    let refusals = 0
    let alarm = 0
    let pace = 0
    let poll = 0
    let earliest = 0
    let nextLive = 0
    let messages = Promise.resolve()
    const current = { close, pump, live }
    connection = current
    const active = () => connection === current
    const ready = () => active() && socket.readyState === WebSocket.OPEN
    publish('connecting')
    if (!active()) return

    function close() {
      if (!active()) return
      connection = undefined
      clearTimeout(alarm)
      clearTimeout(pace)
      clearInterval(poll)
      socket.close()
    }

    function retryAfterDisconnect() {
      if (!active()) return
      close()
      if (paused || stopped || terminal) return
      publish('offline')
      retry = window.setTimeout(connect, retryDelay * (0.5 + Math.random() * 0.5))
      retryDelay = Math.min(15000, retryDelay * 2)
    }

    function timeout() {
      clearTimeout(alarm)
      alarm = window.setTimeout(retryAfterDisconnect, 15000)
    }

    function send(body: object) {
      if (!ready()) return false
      try {
        socket.send(JSON.stringify({ v: 1, room: options.room, g: generation, ...body }))
        return true
      } catch {
        retryAfterDisconnect()
        return false
      }
    }

    function retire(record: Row<S, A>, id: string) {
      const index = record.outbox.findIndex(p => p.id === id)
      if (index < 0) return false
      record.outbox.splice(index, 1)
      record.ambiguous = record.ambiguous?.filter(key => key !== id)
      return true
    }

    function pump() {
      if (!ready() || !binding || pending) return
      if (row.binding !== binding) { fail('resync'); return }
      const cursor = BigInt(row.cursor)
      let needsCleanup = false
      for (const [seq, id] of receipts) {
        if (cursor < seq) continue
        if (row.outbox.some(p => p.id === id)) needsCleanup = true
        else receipts.delete(seq)
      }
      if (!dirty && !row.outbox.length && !receipts.size) {
        if (view.status !== 'synced' || view.pending) publish('synced')
        return
      }
      if (performance.now() < earliest) {
        clearTimeout(pace)
        pace = window.setTimeout(pump, Math.ceil(earliest - performance.now()))
        return
      }
      earliest = performance.now() + 120
      // Amortize replay over a bounded batch. Keep only one request on the wire.
      const confirmed = Array.from(receipts.values())
      const packet = !firstPull && !needsCleanup && receipts.size < 8
        ? row.outbox.find(p => !confirmed.includes(p.id)) : undefined
      if (packet) {
        pending = { op: 'push', id: packet.id, data: encode(packet, 65536) }
        if (send(pending)) timeout()
      } else {
        dirty = false
        firstPull = false
        pending = { op: 'pull', id: requestId(), after: row.cursor }
        if (send(pending)) timeout()
      }
    }

    function live(value: unknown) {
      if (!binding || !ready() || socket.bufferedAmount > 4096 || performance.now() < nextLive) return false
      const data = encode(value, 2048)
      nextLive = performance.now() + 125
      return send({ op: 'live', data })
    }

    timeout()
    socket.onclose = event => {
      if (!active()) return
      if (event.code === 4009) fail('resync')
      else if (event.code === 1008 || event.code === 4003) fail('denied')
      else retryAfterDisconnect()
    }

    async function receive(event: MessageEvent) {
      if (!active()) return
      const frame = JSON.parse(event.data)
      if (frame.v !== 1 || frame.room !== options.room || !validId(frame.g)) throw Error('Protocol mismatch')
      if (!binding) {
        if (frame.op !== 'hello' || !validId(frame.tenant) || !validId(frame.user) || !validId(frame.device)) {
          throw Error('Missing hello')
        }
        const identity = JSON.stringify([frame.tenant, frame.user, frame.device, frame.room, frame.g])
        await update(record => {
          if (record.binding && record.binding !== identity) throw new Resync()
          if (record.binding) return false
          record.binding = identity
          return true
        })
        if (!active()) return
        binding = identity
        generation = frame.g
        clearTimeout(alarm)
        publish('syncing')
        if (!active()) return
        poll = window.setInterval(() => { dirty = true; pump() }, 4500 + Math.random() * 1000)
        pump()
        return
      }
      if (frame.g !== generation) throw new Resync()
      if (frame.op === 'live') {
        if (!validId(frame.source)) throw Error('Invalid live source')
        const value = decode(frame.data)
        if (options.presence) notify(() => options.presence!(value, frame.source))
        return
      }
      if (frame.op === 'event' || frame.op === 'changed') {
        dirty = true
        pump()
        return
      }
      if (!pending || frame.id !== pending.id) throw Error('Unmatched reply')
      clearTimeout(alarm)
      if (frame.op === 'error') {
        if (['busy', 'overload', 'unavailable'].includes(frame.error)) {
          // Keep the request outstanding so hints and new edits cannot bypass backoff.
          if (++refusals > 8) { retryAfterDisconnect(); return }
          const delay = Math.min(8000, 250 * 2 ** (refusals - 1))
          pace = window.setTimeout(() => {
            if (pending && send(pending)) timeout()
          }, delay * (0.5 + Math.random() * 0.5))
        }
        else fail(frame.error === 'resync' ? 'resync' : frame.error === 'forbidden' ? 'denied' : 'error')
        return
      }
      retryDelay = 250
      refusals = 0
      if (pending.op === 'push') {
        if (frame.op !== 'ack' || !validSequence(frame.seq) || frame.seq === '0') throw Error('Bad receipt')
        if (receipts.has(BigInt(frame.seq))) throw new Resync()
        receipts.set(BigInt(frame.seq), pending.id)
        dirty = true
      } else {
        const { after } = pending
        if (frame.op !== 'page' || frame.after !== after || !Array.isArray(frame.deltas) ||
            !validSequence(frame.next) || !validSequence(frame.head) ||
            BigInt(frame.next) !== BigInt(after) + BigInt(frame.deltas.length) || BigInt(frame.next) > BigInt(frame.head) ||
            (!frame.deltas.length && frame.next !== frame.head)) throw Error('Bad page')
        const packets: Packet<A>[] = frame.deltas.map(decode)
        await update(record => {
          if (record.binding !== binding) throw new Resync()
          if (record.cursor !== after) { dirty = true; return false }
          let retired = false
          for (const [seq, id] of receipts) {
            if (seq <= BigInt(after) && retire(record, id)) retired = true
          }
          if (!packets.length) return retired
          const local = record.outbox.length ? new Map(record.outbox.map(p => [p.id, p])) : undefined
          let seq = BigInt(after)
          for (const packet of packets) {
            if (!packet || typeof packet !== 'object' || !validId(packet.id) || !('action' in packet)) throw Error('Bad action')
            record.state = options.reduce(record.state, packet.action, packet.id)
            seq++
            const queued = local?.get(packet.id)
            const confirmed = receipts.get(seq)
            if (confirmed) {
              if (packet.id !== confirmed || (queued && JSON.stringify(queued) !== JSON.stringify(packet))) throw new Resync()
              retire(record, confirmed)
              local?.delete(confirmed)
            } else if (queued && JSON.stringify(queued) === JSON.stringify(packet)) {
              // Packet IDs are scoped to a writer. Even identical bytes do not prove ownership.
              const ids = record.ambiguous ??= []
              if (!ids.includes(packet.id)) ids.push(packet.id)
            }
          }
          record.cursor = frame.next
          return true
        })
        if (!active()) return
        if (!send({ op: 'applied', next: frame.next })) return
        dirty ||= frame.next !== frame.head
        publish(row.outbox.length || dirty ? 'syncing' : 'synced')
      }
      pending = undefined
      pump()
    }

    // WebSocket events may arrive while the asynchronous hello or page transaction is running.
    socket.onmessage = event => {
      messages = messages.then(() => receive(event)).catch(error => {
        if (active()) fail(error instanceof Resync ? 'resync' : 'error')
      })
    }
  }

  function online() { connect() }
  function offline() {
    if (stopped || terminal) return
    disconnect()
    publish('offline')
  }

  return {
    subscribe(listener: () => void) {
      listeners.add(listener)
      return () => { listeners.delete(listener) }
    },
    getSnapshot: () => view,
    start() {
      startup ??= (async () => {
        if (stopped) return
        try {
          database = await openDatabase()
          if (stopped) { database.close(); return }
          database.onversionchange = () => { database?.close(); fail('error') }
          if (typeof BroadcastChannel !== 'undefined') {
            channel = new BroadcastChannel('blood-browser-v1')
            channel.onmessage = event => { if (event.data === key) void refresh() }
          }
          await update()
          if (stopped) return
          window.addEventListener('online', online)
          window.addEventListener('offline', offline)
          publish(paused || !navigator.onLine ? 'offline' : view.status)
          connect()
        } catch {
          if (!stopped) fail('error')
        }
      })()
      return startup
    },
    async send(action: A) {
      const binding = row.binding
      if (stopped || terminal || !binding) throw Error('Room unavailable')
      const wire = encode({ id: requestId(), action }, 65536)
      const packet: Packet<A> = decode(wire)
      if (!validId(packet?.id) || !('action' in packet)) throw Error('Action must be JSON serializable')
      await update(record => {
        if (terminal) throw Error('Room unavailable')
        if (record.binding !== binding) throw new Resync()
        if (record.outbox.length >= 128) throw Error('Outbox full')
        record.outbox.push(packet)
        project(record)
        return true
      }).catch(error => {
        if (error instanceof Resync) fail('resync')
        throw error
      })
      publish(view.status === 'synced' ? 'syncing' : view.status)
      connection?.pump()
      return packet.id
    },
    live(value: unknown) { return connection?.live(value) ?? false },
    pause() {
      if (stopped || terminal) return
      paused = true
      disconnect()
      publish('offline')
    },
    resume() {
      if (stopped || terminal) return
      paused = false
      connect()
    },
    stop() {
      stopped = true
      disconnect()
      window.removeEventListener('online', online)
      window.removeEventListener('offline', offline)
      channel?.close()
      channel = undefined
      database?.close()
      listeners.clear()
    },
  }
}
