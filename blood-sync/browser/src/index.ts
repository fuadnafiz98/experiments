export type Options<S, A> = {
  endpoint: string
  room: string
  key: string
  initial: S
  reduce: (state: S, action: A, id: string) => S
  presence?: (value: unknown, source: string) => void
  early?: boolean
  /** Names this reducer and its state. A server with the same name can send the state instead of a long history.
   * A state saved here under another name is dropped and read again. Edits waiting to be sent are kept. */
  schema?: string
  /** Turns the state the server sent into the one this reducer uses. Without it, the state is used as it came. */
  unpack?: (state: unknown) => S
  /** Ask the server who is in the room and for the live values it shows there. */
  stage?: boolean
}

export type People = { connections: number; users: number; joined: number; left: number }
/** Not stored anywhere. `people` is undefined while disconnected. */
export type Stage = { people?: People; values: Record<string, unknown> }

export type Status = 'connecting' | 'synced' | 'syncing' | 'offline' | 'resync' | 'denied' | 'error'
export type Snapshot<S> = { value: S; status: Status; cursor: string; pending: number; unsaved?: number }
type Packet<A> = { id: string; action: A }
type Row<S, A> = { binding: string; cursor: string; state: S; outbox: Packet<A>[]; ambiguous?: string[]; recent?: string[]; held?: string[]; schema?: string }
type Arrival<A> = { packet: Packet<A>; size: number; shown: boolean }
type Early<A> = { packet: Packet<A>; size: number; born: number; seq?: bigint }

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

function validPacket(value: any) {
  return Boolean(value) && typeof value === 'object' && validId(value.id) && 'action' in value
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
  if (options.schema !== undefined && !validId(options.schema)) throw Error('Invalid schema name')
  const endpoint = new URL(options.endpoint, location.href)
  if (endpoint.protocol === 'http:') endpoint.protocol = 'ws:'
  if (endpoint.protocol === 'https:') endpoint.protocol = 'wss:'
  if (!['ws:', 'wss:'].includes(endpoint.protocol) || endpoint.search || endpoint.hash || endpoint.username || endpoint.password) {
    throw Error('Invalid socket endpoint')
  }
  endpoint.pathname = endpoint.pathname.replace(/\/$/, '') + '/' + options.room
  const key = JSON.stringify([endpoint.href, options.key])
  // The state, and the pieces it left behind, come from the same address over HTTP.
  const whole = endpoint.href.replace(/^ws/, 'http') + '?state=' + options.schema
  const initialRow = (): Row<S, A> => ({ binding: '', cursor: '0', state: options.initial, outbox: [] })
  const listeners = new Set<() => void>()
  let row = initialRow()
  let view: Snapshot<S> = { value: options.initial, status: 'connecting', cursor: '0', pending: 0, ...options.early && { unsaved: 0 } }
  const watchers = new Set<() => void>()
  let stage: Stage = { values: {} }
  const early = new Map<string, Early<A>>()
  let earlyBytes = 0
  let database: IDBDatabase | undefined
  let channel: BroadcastChannel | undefined
  let startup: Promise<void> | undefined
  let transactions = Promise.resolve()
  let stopped = false
  let paused = false
  let terminal = false
  let retry = 0
  let retryDelay = 250
  let sending = 0
  let writing = ''
  let connection: {
    close: () => void
    pump: () => void
    live: (value: unknown) => boolean
    ahead: (id: string, data: string) => Promise<boolean> | undefined
  } | undefined

  function forget(tag: string) {
    const entry = early.get(tag)
    if (!entry) return false
    earlyBytes -= entry.size
    return early.delete(tag)
  }

  function forgetAll() {
    early.clear()
    earlyBytes = 0
  }

  function present(next: Stage) {
    stage = next
    for (const listener of watchers) notify(listener)
  }

  function preview(record: Row<S, A>) {
    const cursor = BigInt(record.cursor)
    for (const [tag, { packet, seq }] of early) {
      if ((seq !== undefined && seq <= cursor) || record.recent?.includes(packet.id)) forget(tag)
    }
    const own = new Map(record.outbox.map(packet => [packet.id, packet]))
    return Array.from(early.values())
      .filter(({ packet }) => packet.id !== writing && (!own.has(packet.id) || JSON.stringify(own.get(packet.id)) !== JSON.stringify(packet)))
      .sort((a, b) => a.seq === b.seq ? 0 : a.seq === undefined ? 1 : b.seq === undefined ? -1 : a.seq < b.seq ? -1 : 1)
  }

  // An unsaved edit can be withdrawn, so an edit built on it may stop applying.
  function attempt(state: S, packet: Packet<A>) {
    try { return options.reduce(state, packet.action, packet.id) } catch { return state }
  }

  function applies(state: S, packet: Packet<A>) {
    try { return options.reduce(state, packet.action, packet.id) !== state } catch { return false }
  }

  // The state the server is sure to have before the next push: saved edits,
  // including those not pulled yet, then this outbox up to the given packet.
  function settled(record: Row<S, A>, before?: string) {
    const saved = preview(record).filter(({ seq }) => seq !== undefined)
    const end = record.outbox.findIndex(packet => packet.id === before)
    const outbox = end < 0 ? record.outbox : record.outbox.slice(0, end)
    return project({ ...record, outbox }, saved.reduce((state, { packet }) => attempt(state, packet), record.state))
  }

  // Pushing an edit before the unsaved edit it builds on could save them in the wrong order for good.
  function waits(packet: Packet<A>) {
    return Boolean(row.held?.includes(packet.id)) && !applies(settled(row, packet.id), packet)
  }

  function project(record: Row<S, A>, base = record.state, strict = false) {
    // A lost receipt may leave the exact edit in both state and outbox.
    // Avoid projecting twice while replay verifies ownership with the server.
    return record.outbox.reduce((state, packet) => record.ambiguous?.includes(packet.id)
      ? state : strict ? options.reduce(state, packet.action, packet.id) : attempt(state, packet), base)
  }

  function publish(status = view.status) {
    if (stopped) return
    const shown = early.size ? preview(row) : []
    view = {
      value: project(row, shown.reduce((state, { packet }) => attempt(state, packet), row.state)), status,
      cursor: row.cursor, pending: row.outbox.length,
      ...options.early && { unsaved: shown.filter(({ seq }) => seq === undefined).length },
    }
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
    if (options.early) {
      try { view = { ...view, value: project(row), unsaved: 0 } } catch { /* Keep the last value. */ }
    }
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
    try { socket = new WebSocket(endpoint); socket.binaryType = 'arraybuffer' } catch { fail('error'); return }
    let binding = ''
    let generation = ''
    let mayLive = true
    let pending: { op: 'pull'; id: string; after: string; schema?: string; fetch?: true } |
      { op: 'push'; id: string; data: string; more?: { id: string; data: string }[] } | undefined
    let mostPushes = 1
    let schema: string | undefined
    let mayFetch = false
    const fetching = new AbortController()
    let dirty = true
    let firstPull = true
    // Push only while fewer than eight receipts are held. A disconnect replays the durable
    // outbox with the same IDs, so losing this window cannot lose an edit.
    const receipts = new Map<bigint, string>()
    // Saved edits that are not in the local row yet, by sequence. A gap in front
    // of them is filled by a pull, so losing or refusing one is harmless.
    const arrived = new Map<bigint, Arrival<A>>()
    let arrivedBytes = 0
    let applying = false
    let earliestApply = 0
    let settling = 0
    let nudge = 0
    let patience = 60
    let flight: { id: string; settle: (saved: boolean) => void } | undefined
    let refusals = 0
    let alarm = 0
    let pace = 0
    let poll = 0
    let earliest = 0
    // Edits may skip the pace: ten at once, then five a second. With paced
    // pulls and live frames this stays under the gateway's 30 messages a second.
    let credit = 10
    let credited = performance.now()
    let nextLive = 0
    let messages = Promise.resolve()
    const current = { close, pump, live, ahead }
    connection = current
    const active = () => connection === current
    const ready = () => active() && socket.readyState === WebSocket.OPEN
    publish('connecting')
    if (!active()) return

    function close() {
      if (!active()) return
      connection = undefined
      fetching.abort()
      forgetAll()
      clearTimeout(alarm)
      clearTimeout(pace)
      clearTimeout(settling)
      clearTimeout(nudge)
      clearInterval(poll)
      flight?.settle(false)
      socket.close()
      if (stage.people) present({ values: stage.values })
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
      record.held = record.held?.filter(key => key !== id)
      return true
    }

    function retireConfirmed(record: Row<S, A>) {
      const cursor = BigInt(record.cursor)
      let retired = false
      for (const [seq, id] of receipts) if (seq <= cursor && retire(record, id)) retired = true
      return retired
    }

    // Move the row past the saved edits that directly follow its cursor.
    function advance(record: Row<S, A>, packets: (Packet<A> | undefined)[]) {
      const local = record.outbox.length ? new Map(record.outbox.map(p => [p.id, p])) : undefined
      let seq = BigInt(record.cursor)
      for (const packet of packets) {
        seq++
        // One member's broken edit must not stop the room for everyone. All
        // clients skip the same edit, so they still agree on the result.
        if (!packet || !validPacket(packet)) continue
        try { record.state = options.reduce(record.state, packet.action, packet.id) }
        catch (error) { window.reportError(error) }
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
      record.cursor = String(seq)
      record.recent = [...record.recent ?? [], ...packets.filter(validPacket).map(packet => packet!.id)].slice(-64)
    }

    function forgetApplied(packets: (Packet<A> | undefined)[]) {
      if (!early.size) return
      const applied = new Set(packets.filter(validPacket).map(packet => packet!.id))
      for (const [tag, { packet }] of early) if (applied.has(packet.id)) forget(tag)
    }

    function progress() {
      const queued = row.held?.length ? row.outbox.some(p => !waits(p)) : row.outbox.length
      return queued || dirty ? 'syncing' : 'synced'
    }

    function hold(seq: bigint, packet?: Packet<A>, size = 0, shown = false) {
      if (seq > BigInt(row.cursor) && !arrived.has(seq)) {
        if (validPacket(packet) && arrived.size < 256 && arrivedBytes + size <= 1048576) {
          arrived.set(seq, { packet: packet!, size, shown })
          arrivedBytes += size
        } else dirty = true
      }
    }

    function arrive(seq: bigint, packet?: Packet<A>, size = 0, shown = false) {
      hold(seq, packet, size, shown)
      pump()
    }

    // Edits that arrive during the transaction join the next one, and a slow
    // transaction is followed by a rest, so a busy room cannot occupy the page.
    async function apply() {
      applying = true
      clearTimeout(settling)
      const started = performance.now()
      earliestApply = started + 120
      let packets: Packet<A>[] = []
      try {
        await update(record => {
          if (record.binding !== binding) throw new Resync()
          const retired = retireConfirmed(record)
          for (let seq = BigInt(record.cursor) + 1n; arrived.has(seq); seq++) packets.push(arrived.get(seq)!.packet)
          if (packets.length) advance(record, packets)
          return retired || packets.length > 0
        })
        if (!active()) return
        forgetApplied(packets)
        publish(progress())
      } catch (error) {
        if (active()) fail(error instanceof Resync ? 'resync' : 'error')
        return
      }
      if (!active()) return
      const spent = performance.now() - started
      const resume = () => { applying = false; pump() }
      if (spent > 8) window.setTimeout(resume, Math.min(120, spent))
      else resume()
    }

    function pump() {
      if (!ready() || !binding || applying) return
      if (row.binding !== binding) { fail('resync'); return }
      const cursor = BigInt(row.cursor)
      for (const [seq, { size }] of arrived) if (seq <= cursor && arrived.delete(seq)) arrivedBytes -= size
      let confirmable = false
      for (const [seq, id] of receipts) {
        if (cursor < seq) continue
        if (row.outbox.some(p => p.id === id)) confirmable = true
        else receipts.delete(seq)
      }
      // A page must land on the cursor it was asked for, so wait for a pull in flight.
      const follows = arrived.has(cursor + 1n)
      if (pending?.op !== 'pull' && (confirmable || follows)) {
        // Edits already on screen can share a transaction. Anything new goes in at once.
        const rest = earliestApply - performance.now()
        if (confirmable || rest <= 0 || Array.from(arrived.values()).some(({ shown }) => !shown)) { void apply(); return }
        clearTimeout(settling)
        settling = window.setTimeout(pump, Math.ceil(rest))
      }
      if (pending) return
      const queue = row.held?.length ? row.outbox.filter(p => !waits(p)) : row.outbox
      // The notice that frees a waiting edit can be up to a second late, so ask for it.
      const waiting = queue.length < row.outbox.length && Array.from(early.values()).some(({ seq }) => seq === undefined)
      if (!waiting) patience = 60
      else if (!nudge) {
        nudge = window.setTimeout(() => { nudge = 0; dirty = true; pump() }, patience)
        patience = Math.min(4000, patience * 2)
      }
      if (!dirty && !queue.length && !receipts.size && (!arrived.size || follows)) {
        if (view.status !== 'synced' || view.pending !== row.outbox.length) publish('synced')
        return
      }
      // Amortize replay over a bounded batch. Keep only one request on the wire.
      const confirmed = Array.from(receipts.values())
      const packet = !firstPull && receipts.size < 8
        ? queue.find(p => !confirmed.includes(p.id)) : undefined
      const time = performance.now()
      credit = Math.min(10, credit + (time - credited) * 0.005)
      credited = time
      if (packet && credit >= 1) credit--
      else if (time < earliest) {
        clearTimeout(pace)
        pace = window.setTimeout(pump, Math.ceil(earliest - time))
        return
      } else earliest = time + 120
      if (packet) {
        const data = encode(packet, 65536)
        const more: { id: string; data: string }[] = []
        let size = data.length
        // Edits leave in outbox order, so stop at the first one that does not fit.
        for (let i = queue.indexOf(packet) + 1; i < queue.length && more.length < mostPushes - 1; i++) {
          if (confirmed.includes(queue[i].id)) break
          const next = encode(queue[i], 65536)
          if ((size += next.length + 96) > 64000) break
          more.push({ id: queue[i].id, data: next })
        }
        pending = { op: 'push', id: packet.id, data, ...more.length && { more } }
        if (send(pending)) timeout()
      } else {
        dirty = false
        firstPull = false
        pending = { op: 'pull', id: requestId(), after: row.cursor, ...schema && { schema }, ...mayFetch && { fetch: true } }
        if (send(pending)) timeout()
      }
    }

    // Send a new edit while its outbox write is still running. Only when nothing is
    // queued or in flight, so this writer's edits keep their order. The promise tells
    // whether the server saved it, or undefined if the edit has to wait for its turn.
    function ahead(id: string, data: string) {
      if (!ready() || !binding || pending || applying || firstPull || row.binding !== binding) return
      if (row.outbox.length || receipts.size) return
      const time = performance.now()
      credit = Math.min(10, credit + (time - credited) * 0.005)
      credited = time
      if (credit < 1) return
      credit--
      const saved = new Promise<boolean>(settle => { flight = { id, settle } })
      pending = { op: 'push', id, data }
      if (send(pending)) timeout()
      return saved
    }

    function live(value: unknown) {
      if (!binding || !mayLive || !ready() || socket.bufferedAmount > 4096 || performance.now() < nextLive) return false
      const data = encode(value, 2048)
      nextLive = performance.now() + 60
      return send({ op: 'live', data })
    }

    // Takes the state the server folded in place of the history up to `next`.
    async function adopt(packed: unknown, next: string) {
      const state: S = options.unpack ? options.unpack(packed) : packed as S
      await update(record => {
        if (record.binding !== binding) throw new Resync()
        if (BigInt(record.cursor) < BigInt(next)) {
          record.state = state
          record.cursor = next
          record.recent = []
          // The state may already contain queued edits whose receipts were lost.
          // Sending them again tells, so do not show them twice until then.
          record.ambiguous = record.outbox.map(packet => packet.id)
        }
        retireConfirmed(record)
        return true
      })
    }

    // The pull stays outstanding meanwhile, so nothing else is asked and no edit is applied
    // under the state. A slow link only makes this slow: the socket is idle and stays open.
    async function download(after: string, head: string) {
      let body: any
      // However slow the link, something must arrive now and then.
      let quiet = window.setTimeout(retryAfterDisconnect, 20000)
      try {
        const response = await fetch(whole + '&head=' + head, { cache: 'no-store', signal: fetching.signal })
        if (response.status >= 500) throw Error('Unavailable')
        if (response.ok) {
          const reader = response.body!.getReader()
          const chunks: Uint8Array<ArrayBuffer>[] = []
          for (let chunk; !(chunk = await reader.read()).done;) {
            clearTimeout(quiet)
            quiet = window.setTimeout(retryAfterDisconnect, 20000)
            chunks.push(chunk.value)
          }
          body = await new Response(new Blob(chunks)).json()
        }
      } catch {
        if (active()) retryAfterDisconnect()
        return
      } finally {
        clearTimeout(quiet)
      }
      if (!active()) return
      try {
        if (body && body.g !== generation) throw new Resync()
        if (body && validSequence(body.seq) && BigInt(body.seq) > BigInt(after)) {
          await adopt(body.state, body.seq)
          dirty ||= BigInt(body.seq) < BigInt(head)
        } else throw Error('No state')
      } catch (error) {
        if (error instanceof Resync) { if (active()) fail('resync'); return }
        // A server without this state still has the history.
        mayFetch = false
        dirty = true
      }
      if (!active()) return
      pending = undefined
      publish(progress())
      pump()
    }

    timeout()
    socket.onclose = event => {
      if (!active()) return
      if (event.code === 4009) fail('resync')
      else if (event.code === 1008 || event.code === 4003) fail('denied')
      else retryAfterDisconnect()
    }

    function show(tag: string, packet: Packet<A>, size: number) {
      if (!options.early || early.size >= 256 || earlyBytes + size > 1048576) return
      if (!validPacket(packet)) return
      if (early.has(tag) || row.recent?.includes(packet.id)) return
      early.set(tag, { packet, size, born: performance.now() })
      earlyBytes += size
      publish()
    }

    function settle(tag: string, seq: bigint) {
      const entry = early.get(tag)
      if (entry) entry.seq = seq
      if (seq <= BigInt(row.cursor)) { if (forget(tag)) publish(); return }
      if (entry) publish()
      arrive(seq, entry?.packet, entry?.size, true)
    }

    // A saved edit that directly follows what is on screen need not wait for the local write.
    function reveal(seq: bigint, packet: Packet<A> | undefined, size: number) {
      if (!options.early || !validPacket(packet) || early.size >= 256 || earlyBytes + size > 1048576) return false
      if (seq !== BigInt(row.cursor) + 1n && !arrived.has(seq - 1n)) return false
      if (row.recent?.includes(packet!.id)) return false
      const entry = Array.from(early.values()).find(({ packet: { id } }) => id === packet!.id)
      if (entry) entry.seq = seq
      else {
        early.set('s' + seq, { packet: packet!, size, seq, born: performance.now() })
        earlyBytes += size
      }
      publish()
      return true
    }

    // The relay sends edits as binary frames. The top two bits of the first
    // number say whether an edit is shown early, saved, withdrawn or complete.
    function receiveBinary(buffer: ArrayBuffer) {
      // Frames can overtake the hello. The first pull covers them.
      if (!binding || buffer.byteLength < 8) return
      const frame = new DataView(buffer)
      const head = frame.getBigUint64(0, true)
      const number = head & 0x3fffffffffffffffn
      const kind = head >> 62n
      if (kind === 2n) {
        if (!options.early) return
        let packet
        try { packet = JSON.parse(decoder.decode(new Uint8Array(buffer, 8))) } catch { return }
        show(String(number), packet, buffer.byteLength)
      } else if (kind === 3n) {
        if (forget(String(number))) publish()
      } else if (kind === 1n) {
        if (buffer.byteLength !== 16) return
        settle(String(frame.getBigUint64(8, true)), number)
      } else if (number > BigInt(row.cursor)) {
        let packet
        try { packet = JSON.parse(decoder.decode(new Uint8Array(buffer, 8))) } catch { /* Pull it instead. */ }
        arrive(number, packet, buffer.byteLength, !arrived.has(number) && reveal(number, packet, buffer.byteLength))
      }
    }

    async function receive(event: MessageEvent) {
      if (!active()) return
      if (typeof event.data !== 'string') { receiveBinary(event.data); return }
      const frame = JSON.parse(event.data)
      if (frame.v !== 1 || frame.room !== options.room || !validId(frame.g)) throw Error('Protocol mismatch')
      if (!binding) {
        if (frame.op === 'changed') return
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
        mayLive = frame.live !== false
        if (Number.isInteger(frame.batch)) mostPushes = Math.max(1, Math.min(32, frame.batch))
        if (options.schema && frame.schema === options.schema) schema = options.schema
        mayFetch = Boolean(schema) && frame.fetch === true
        clearTimeout(alarm)
        publish('syncing')
        if (!active()) return
        poll = window.setInterval(() => {
          dirty = true
          let stale = false
          for (const [tag, { born }] of early) if (performance.now() - born > 20000) stale = forget(tag) || stale
          if (stale) publish()
          pump()
        }, 4500 + Math.random() * 1000)
        if (options.early && frame.early === true && !send({ op: 'early' })) return
        if (options.stage && frame.stage === true && !send({ op: 'watch' })) return
        pump()
        return
      }
      if (frame.g !== generation) throw new Resync()
      if (frame.op === 'live') {
        if (!validId(frame.source)) throw Error('Invalid live source')
        let value: unknown
        try { value = decode(frame.data) } catch { return }
        if (options.presence) notify(() => options.presence!(value, frame.source))
        return
      }
      if (frame.op === 'stage') {
        const values = { ...frame.all ? {} : stage.values, ...frame.values }
        for (const name in values) if (values[name] === null) delete values[name]
        present({ people: frame.people ?? stage.people, values })
        return
      }
      if (frame.op === 'event' && validSequence(frame.after) && validSequence(frame.next) &&
          BigInt(frame.next) === BigInt(frame.after) + 1n && typeof frame.data === 'string') {
        let packet
        try { packet = decode(frame.data) } catch { /* Pull it instead. */ }
        arrive(BigInt(frame.next), packet, frame.data.length)
        return
      }
      if (frame.op === 'event' || frame.op === 'changed') {
        dirty = true
        pump()
        return
      }
      if (frame.op === 'shown' && typeof frame.data === 'string' && typeof frame.tag === 'string') {
        if (!options.early) return
        let packet
        try { packet = decode(frame.data) } catch { return }
        show(frame.tag, packet, frame.data.length)
        return
      }
      if (frame.op === 'withdrawn') {
        if (forget(frame.tag)) publish()
        return
      }
      if (frame.op === 'saved') {
        if (!validSequence(frame.seq)) throw Error('Bad receipt')
        settle(frame.tag, BigInt(frame.seq))
        return
      }
      // A newer server may send notices this version does not know.
      if (frame.id === undefined) return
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
        const edits = [{ id: pending.id, data: pending.data }, ...pending.more ?? []]
        const seqs: unknown = pending.more ? frame.op === 'acks' && frame.seqs : frame.op === 'ack' && [frame.seq]
        if (!Array.isArray(seqs) || seqs.length !== edits.length ||
            !seqs.every(seq => validSequence(seq) && seq !== '0')) throw Error('Bad receipt')
        const { id } = pending
        for (const [i, seq] of seqs.entries()) {
          if (receipts.has(BigInt(seq))) throw new Resync()
          receipts.set(BigInt(seq), edits[i].id)
        }
        if (flight?.id === id) flight.settle(true)
        pending = undefined
        for (const [i, seq] of seqs.entries()) hold(BigInt(seq), decode(edits[i].data), edits[i].data.length)
        pump()
        return
      } else {
        const { after } = pending
        if (frame.op === 'page' && frame.fetch === true) {
          if (!pending.fetch || frame.after !== after || !validSequence(frame.head)) throw Error('Bad page')
          void download(after, frame.head)
          return
        }
        if (frame.op === 'page' && 'state' in frame) {
          if (!pending.schema || frame.after !== after || !validSequence(frame.next) || !validSequence(frame.head) ||
              BigInt(frame.next) <= BigInt(after) || BigInt(frame.next) > BigInt(frame.head)) throw Error('Bad page')
          await adopt(frame.state, frame.next)
          if (!active() || !send({ op: 'applied', next: frame.next })) return
          dirty ||= frame.next !== frame.head
          publish(progress())
          pending = undefined
          pump()
          return
        }
        if (frame.op !== 'page' || frame.after !== after || !Array.isArray(frame.deltas) ||
            !validSequence(frame.next) || !validSequence(frame.head) ||
            BigInt(frame.next) !== BigInt(after) + BigInt(frame.deltas.length) || BigInt(frame.next) > BigInt(frame.head) ||
            (!frame.deltas.length && frame.next !== frame.head)) throw Error('Bad page')
        const packets = frame.deltas.map((data: unknown): Packet<A> | undefined => {
          if (typeof data !== 'string') throw Error('Bad page')
          try { return decode(data) } catch { return undefined }
        })
        await update(record => {
          if (record.binding !== binding) throw new Resync()
          const retired = retireConfirmed(record)
          // Another tab may have moved the shared row past the start of this page.
          const known = Number(BigInt(record.cursor) - BigInt(after))
          if (known < 0 || known > packets.length) { dirty = true; return retired }
          const rest = packets.slice(known)
          if (rest.length) advance(record, rest)
          return retired || rest.length > 0
        })
        forgetApplied(packets)
        if (!active()) return
        if (!send({ op: 'applied', next: frame.next })) return
        dirty ||= frame.next !== frame.head
        publish(progress())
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
          // A state kept under another schema name has another shape, so read the room again.
          await update(options.schema ? record => {
            if (record.schema === options.schema) return false
            record.schema = options.schema
            if (record.cursor !== '0') {
              record.state = options.initial
              record.cursor = '0'
              record.recent = []
              record.ambiguous = record.outbox.map(packet => packet.id)
            }
            return true
          } : undefined)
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
      const alone = sending++ === 0
      let saved: Promise<boolean> | undefined
      try {
        if (alone && connection && !row.outbox.length) {
          let sound = true
          try {
            if (options.early) {
              options.reduce(view.value, packet.action, packet.id)
              sound = !early.size || !applies(view.value, packet) || applies(settled(row), packet)
            } else project({ ...row, outbox: [packet] }, row.state, true)
          } catch { sound = false }
          if (sound) saved = connection.ahead(packet.id, wire)
          if (saved) writing = packet.id
        }
        await update(record => {
          if (terminal) throw Error('Room unavailable')
          if (record.binding !== binding) throw new Resync()
          if (record.outbox.length >= 128) throw Error('Outbox full')
          if (options.early && !saved) {
            options.reduce(view.value, packet.action, packet.id)
            if (early.size && applies(view.value, packet) && !applies(settled(record), packet)) record.held = [...record.held ?? [], packet.id]
          }
          if (!options.early) options.reduce(project(record), packet.action, packet.id)
          // Another tab may have applied the saved copy before this write ran.
          if (saved && record.recent?.includes(packet.id)) record.ambiguous = [...record.ambiguous ?? [], packet.id]
          record.outbox.push(packet)
          return true
        }).catch(async error => {
          if (error instanceof Resync) fail('resync')
          // The edit left before the local write failed, so the server's answer decides.
          if (!await saved) throw error
        })
      } finally {
        sending--
        if (writing === packet.id) writing = ''
      }
      publish(view.status === 'synced' ? 'syncing' : view.status)
      connection?.pump()
      return packet.id
    },
    discard(id: string) {
      return update(record => {
        const index = record.held?.includes(id) ? record.outbox.findIndex(p => p.id === id) : -1
        if (index < 0) throw Error('Only a waiting edit can be discarded')
        record.outbox.splice(index, 1)
        record.held = record.held!.filter(key => key !== id)
        return true
      }).then(() => publish())
    },
    /** Who is here and what the server is showing. React apps can use `useStage`. */
    stage: {
      subscribe(listener: () => void) {
        watchers.add(listener)
        return () => { watchers.delete(listener) }
      },
      getSnapshot: () => stage,
    },
    live(value: unknown) { return connection?.live(value) ?? false },
    /** A piece that the state left behind on the server. It never changes, so the browser may keep it. */
    async part(name: string): Promise<unknown> {
      const generation = row.binding && JSON.parse(row.binding)[4]
      if (!options.schema || !generation) throw Error('Room unavailable')
      const response = await fetch(`${whole}&g=${generation}&part=${encodeURIComponent(name)}`)
      if (!response.ok) throw Error('Part unavailable')
      return response.json()
    },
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
      watchers.clear()
    },
  }
}
