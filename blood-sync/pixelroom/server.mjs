import { execFileSync } from 'node:child_process'
import { createHmac, randomBytes, randomUUID, timingSafeEqual } from 'node:crypto'
import { once } from 'node:events'
import { mkdir, mkdtemp, readFile, realpath, rm, stat, writeFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { isIP } from 'node:net'
import { tmpdir } from 'node:os'
import { extname, join, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { brotliCompressSync, gzipSync } from 'node:zlib'
import { Sender, WebSocket, WebSocketServer } from 'ws'
import { noteRules, validNote } from '../sync/adapters/document.mjs'
import { Rooms } from '../sync/adapters/rooms.mjs'
import { binary, digest, gateway } from '../sync/adapters/service/gateway.mjs'
import { snapshots } from '../sync/adapters/service/snapshots.mjs'
import * as drawing from './drawing-rules.mjs'
import * as pulse from './pulse-rules.mjs'
import { pulseSource } from './pulse-source.mjs'

const here = fileURLToPath(new URL('.', import.meta.url))
const cookieName = 'pixelroom'
const identityPattern = /^[a-f0-9-]{36}$/
const roomPattern = /^[A-Za-z0-9_-]{1,64}$/
const cursorPattern = /^(0|[1-9][0-9]{0,18})$/
const decoder = new TextDecoder('utf-8', { fatal: true })
const colors = ['#7C66C8', '#BB5747', '#427E9F', '#99702B', '#357764', '#B85686']
const names = ['Juniper', 'Orion', 'Hazel', 'River', 'Clover', 'Rowan', 'Ash', 'Wren']
const reactions = new Set(['❤️', '👍', '✨', '🎨', '😂', '🔥'])
const mime = new Map([
  ['.html', 'text/html; charset=utf-8'], ['.js', 'text/javascript; charset=utf-8'],
  ['.css', 'text/css; charset=utf-8'], ['.json', 'application/json'], ['.map', 'application/json'],
  ['.woff2', 'font/woff2'], ['.webp', 'image/webp'], ['.png', 'image/png'],
  ['.jpg', 'image/jpeg'], ['.jpeg', 'image/jpeg'], ['.svg', 'image/svg+xml'], ['.ico', 'image/x-icon'],
])

function sign(secret, id) {
  return createHmac('sha256', secret).update(id).digest('base64url')
}

function readIdentity(req, secret) {
  const cookie = (req.headers.cookie ?? '').split(';').map(value => value.trim())
    .find(value => value.startsWith(`${cookieName}=`))?.slice(cookieName.length + 1)
  const [id, signature, extra] = cookie?.split('.') ?? []
  if (extra !== undefined || !identityPattern.test(id) || !/^[\w-]{43}$/.test(signature)) return
  if (timingSafeEqual(Buffer.from(signature), Buffer.from(sign(secret, id)))) return id
}

function personFor(id) {
  const code = Number.parseInt(id.slice(0, 8), 16)
  return {
    id,
    name: `${names[code % names.length]} ${id.slice(0, 3).toUpperCase()}`,
    color: colors[code % colors.length],
    avatar: code % 6,
  }
}

async function getSecret(dir) {
  const path = join(dir, 'identity.key')
  try {
    await writeFile(path, randomBytes(32), { flag: 'wx', mode: 0o600 })
  } catch (error) {
    if (error.code !== 'EEXIST') throw error
  }
  const secret = await readFile(path)
  if (secret.length !== 32) throw Error('Invalid Pixelroom identity key')
  return secret
}

function record(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function samePerson(value, person) {
  return record(value) && Object.keys(value).length === 4 && value.id === person.id && value.name === person.name &&
    value.color === person.color && value.avatar === person.avatar
}

function validateAction(value, person, app) {
  if (!record(value)) return false
  if (app === 'pulse') return pulse.validVote(value)
  if (app === 'notes') return Object.keys(value).length === 1 && validNote(binary(value.update, 24000))
  if (app === 'meadow') return Object.keys(value).length === 3 && value.team === person.avatar &&
    value.name === person.name && Number.isInteger(value.cell) && value.cell >= 0 && value.cell < 500
  if (value.kind === 'draw') {
    const { pixels } = value
    return Object.keys(value).length === 2 && Array.isArray(pixels) &&
      pixels.length >= 2 && pixels.length <= 1400 && pixels.length % 2 === 0 &&
      pixels.every((value, index) => Number.isInteger(value) &&
        (index % 2 === 0 ? value >= 0 && value < 144 * 96 : value >= -1 && value <= 0xffffff))
  }
  if (value.kind === 'chat') {
    const { message } = value
    return Object.keys(value).length === 2 && record(message) && Object.keys(message).length === 5 &&
      typeof message.id === 'string' && roomPattern.test(message.id) && !message.id.startsWith('demo-') &&
      samePerson(message.author, person) && typeof message.text === 'string' &&
      message.text.trim().length > 0 && message.text.length <= 500 && Number.isSafeInteger(message.time) &&
      message.time >= 0 && message.time <= 8640000000000000 &&
      record(message.reactions) && Object.keys(message.reactions).length === 0
  }
  if (value.kind === 'react') {
    return Object.keys(value).length === 4 && typeof value.messageId === 'string' && roomPattern.test(value.messageId) &&
      value.messageId !== '__proto__' && reactions.has(value.emoji) && value.user === person.id
  }
  return false
}

function validStroke(stroke) {
  return record(stroke) && Object.keys(stroke).length === 2 && Number.isInteger(stroke.color) &&
    stroke.color >= -1 && stroke.color <= 0xffffff && Array.isArray(stroke.path) &&
    stroke.path.length > 0 && stroke.path.length <= 64 &&
    stroke.path.every(index => Number.isInteger(index) && index >= 0 && index < 13824)
}

function validatePresence(value, person, app) {
  if (!record(value) || app === 'pulse') return false
  const { x, y, tab, stroke, ...identity } = value
  return samePerson(identity, person) && (app === 'socket' ? typeof tab === 'string' && /^[a-f0-9]{8}$/.test(tab) : tab === undefined) &&
    (stroke === undefined || (app === 'socket' && validStroke(stroke))) && ((x === null && y === null) ||
    (Number.isInteger(x) && x >= 0 && x < 144 && Number.isInteger(y) && y >= 0 && y < 96))
}

function validateFrame(data, room, generation, person, app) {
  const frame = JSON.parse(data)
  if (!record(frame) || frame.v !== 1 || frame.room !== room || frame.g !== generation || !generation) throw Error('Invalid envelope')
  const envelope = { v: 1, room, g: generation, op: frame.op }
  if (frame.op === 'live') {
    if (!validatePresence(JSON.parse(decoder.decode(binary(frame.data, 2048))), person, app)) throw Error('Invalid presence')
    return { ...envelope, data: frame.data }
  }
  if (frame.op === 'applied' && typeof frame.next === 'string' && cursorPattern.test(frame.next)) {
    return { ...envelope, next: frame.next }
  }
  if (frame.op === 'watch') return envelope
  if (typeof frame.id !== 'string' || !roomPattern.test(frame.id)) throw Error('Invalid request ID')
  if (frame.op === 'pull' && typeof frame.after === 'string' && cursorPattern.test(frame.after)) {
    if (frame.schema !== undefined && !(typeof frame.schema === 'string' && roomPattern.test(frame.schema))) throw Error('Invalid schema')
    if (frame.fetch !== undefined && frame.fetch !== true) throw Error('Invalid fetch')
    return { ...envelope, id: frame.id, after: frame.after, ...frame.schema && { schema: frame.schema }, ...frame.fetch && { fetch: true } }
  }
  if (frame.op === 'push') {
    const good = edit => {
      if (!record(edit) || typeof edit.id !== 'string' || !roomPattern.test(edit.id)) return false
      const packet = JSON.parse(decoder.decode(binary(edit.data)))
      return record(packet) && Object.keys(packet).length === 2 && packet.id === edit.id && validateAction(packet.action, person, app)
    }
    const { more = [] } = frame
    if (good(frame) && Array.isArray(more) && more.length < 32 && more.every(good)) {
      return { ...envelope, id: frame.id, data: frame.data, ...more.length && { more: more.map(({ id, data }) => ({ id, data })) } }
    }
  }
  throw Error('Invalid request')
}

function answer(res, status, body = '', headers = {}) {
  res.writeHead(status, { 'X-Content-Type-Options': 'nosniff', ...headers })
  res.end(body)
}

function visitorAddress(req) {
  const address = String(req.headers['x-forwarded-for'] ?? '').split(',').at(-1).trim()
  const family = isIP(address)
  if (family !== 6) return family ? address : req.socket.remoteAddress
  if (address.includes('.')) return address.slice(address.lastIndexOf(':') + 1)
  const [head, tail] = address.split('%')[0].split('::').map(part => part ? part.split(':') : [])
  const groups = tail ? [...head, ...Array(8 - head.length - tail.length).fill('0'), ...tail] : head
  return groups.slice(0, 4).map(group => Number.parseInt(group, 16).toString(16)).join(':')
}

function rejectUpgrade(socket, status) {
  socket.end(`HTTP/1.1 ${status}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n`)
}

export async function startServer({
  port = Number(process.env.PORT ?? 3000),
  host = process.env.HOST ?? (process.env.CODEX_PREVIEW_HOST ? '0.0.0.0' : '127.0.0.1'),
  dataDir = process.env.DATA_DIR ?? join(here, '.data'),
  publicOrigin = process.env.PUBLIC_ORIGIN ??
    (process.env.CODEX_PREVIEW_HOST ? `https://${process.env.CODEX_PREVIEW_HOST}` : undefined),
  visitorLimit = Number(process.env.VISITOR_LIMIT ?? 0),
  feed = process.env.PULSE_FEED ?? 'wikipedia',
  peopleLimit = 512,
} = {}) {
  if (!Number.isInteger(visitorLimit) || visitorLimit < 0) throw Error('VISITOR_LIMIT must be a whole number')
  const visitors = new Map()
  const origin = publicOrigin == null ? undefined : new URL(publicOrigin)
  if (origin && (!['http:', 'https:'].includes(origin.protocol) || origin.href !== `${origin.origin}/`)) {
    throw Error('PUBLIC_ORIGIN must be an HTTP(S) origin')
  }
  await mkdir(dataDir, { recursive: true, mode: 0o700 })
  const dist = await realpath(join(here, 'dist'))
  const secret = await getSecret(dataDir)
  const versionOf = async name => digest(Buffer.concat(await Promise.all(['js', 'css'].map(kind => readFile(join(dist, `${name}.${kind}`)))))).slice(0, 16)
  const version = await versionOf('app')
  const versions = { app: version, studio: await versionOf('studio'), pulse: await versionOf('pulse') }
  const roomsDir = join(dataDir, 'rooms')
  const existing = await stat(roomsDir).then(() => true, error => {
    if (error.code === 'ENOENT') return false
    throw error
  })
  const store = await Rooms.open(roomsDir, existing ? undefined : 1)
  store.supervise()
  const pulseTopic = digest(JSON.stringify(['pulse', 'world']))
  // The rules of the rooms in use, by topic. The gateway only knows topics.
  const ruled = new Map()
  const rules = { socket: { ...drawing, reduce: drawing.change }, notes: noteRules }
  const tenantOf = app => app === 'socket' ? 'pixelroom' : app
  function rule(app, room) {
    if (!rules[app]) return () => {}
    const topic = digest(JSON.stringify([tenantOf(app), room]))
    const entry = ruled.get(topic) ?? { rules: rules[app], count: 0 }
    ruled.set(topic, entry)
    entry.count++
    return () => { if (!--entry.count) ruled.delete(topic) }
  }
  const upstream = gateway({ store, entries: [], capacity: peopleLimit, catchupBytes: 16384, relayed: () => true, early: { saved },
    snapshots: snapshots({ store, dir: join(dataDir, 'snapshots'), limit: 180000,
      reducer: topic => topic === pulseTopic ? pulse : ruled.get(topic)?.rules }) })
  const peers = new WebSocketServer({ noServer: true, maxPayload: 90000, perMessageDeflate: false })
  const credentials = new Map()
  const staticCache = new Map()
  const tokenExpiry = Date.now() + 365 * 86400 * 1000

  const audiences = new Map()

  function pack(text) {
    return Buffer.concat(Sender.frame(Buffer.from(text), { fin: true, mask: false, opcode: 1, rsv1: false }))
  }

  function flush(audience) {
    clearTimeout(audience.timer)
    clearImmediate(audience.soon)
    audience.timer = audience.soon = undefined
    audience.flushed = performance.now()
    const batch = audience.waiting
    audience.waiting = []
    if (!batch.length) return
    const senders = new Set(batch.map(({ sender }) => sender))
    const join = items => Buffer.concat(items.map(({ packet }) => packet))
    const everything = join(batch)
    const edits = batch.filter(({ sender }) => !sender)
    const editsOnly = edits.length === batch.length ? everything : join(edits)
    for (const [client, stream] of audience.members) {
      if (client.readyState !== WebSocket.OPEN) continue
      const slow = client.bufferedAmount > 4096
      const packet = slow ? editsOnly : senders.has(client) ? join(batch.filter(({ sender }) => sender !== client)) : everything
      if (!packet.length) continue
      if (client.bufferedAmount + packet.length > 262144) client.terminate()
      else stream.write(packet)
    }
  }

  function broadcast(audience, sender, text) {
    audience.waiting.push({ sender, packet: pack(text) })
    if (!sender) { audience.soon ??= setImmediate(flush, audience); return }
    if (audience.timer || audience.soon) return
    const rest = 33 - (performance.now() - audience.flushed)
    if (rest <= 0) flush(audience)
    else audience.timer = setTimeout(flush, rest, audience)
  }

  function saved(topic, tag, seq, data, replayed) {
    const audience = audiences.get(topic)
    if (!audience || replayed) return
    broadcast(audience, undefined, JSON.stringify({ v: 1, room: audience.room, g: audience.generation, op: 'event',
      after: String(seq - 1n), next: String(seq), data: data.toString('base64') }))
  }

  function acquire(id, room, app) {
    const key = `${app}/${id}/${room}`
    let credential = credentials.get(key)
    if (!credential) {
      const entry = { hash: digest(randomBytes(32)), tenant: tenantOf(app), user: id, device: 'browser',
        rooms: [room], expires: tokenExpiry, write: true }
      credential = { entry, connections: 0, expiry: undefined }
      credentials.set(key, credential)
      upstream.grant(entry)
    }
    clearTimeout(credential.expiry)
    credential.connections++
    const unrule = rule(app, room)
    return {
      hash: credential.entry.hash,
      tenant: credential.entry.tenant,
      release() {
        unrule()
        if (--credential.connections) return
        // Edits already received are still saved, so the access outlives the tab for a moment.
        credential.expiry = setTimeout(() => {
          credentials.delete(key)
          upstream.revoke(credential.entry.hash)
        }, 1000)
      },
    }
  }

  const server = createServer({ headersTimeout: 10000, requestTimeout: 12000 }, (req, res) => {
    void respond(req, res).catch(() => {
      if (res.headersSent) res.destroy()
      else answer(res, 500)
    })
  })
  async function respond(req, res) {
    if (!['GET', 'HEAD'].includes(req.method)) return answer(res, 405, '', { Allow: 'GET, HEAD' })
    const url = new URL(req.url, 'http://localhost')
    if (url.pathname === '/api/me' && req.method === 'GET') {
      let id = readIdentity(req, secret)
      const headers = { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' }
      if (!id) {
        id = randomUUID()
        headers['Set-Cookie'] = `${cookieName}=${id}.${sign(secret, id)}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000` +
          (origin?.protocol === 'https:' ? '; Secure' : '')
      }
      return answer(res, 200, JSON.stringify(personFor(id)), headers)
    }
    if (url.pathname === '/api/version' && req.method === 'GET') {
      return answer(res, 200, JSON.stringify({ version }), { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
    }
    if (url.pathname === '/health' && req.method === 'GET') return answer(res, store.healthy ? 200 : 503)
    // The state of a long room, or a piece that state left behind, for the people who may open its socket.
    const asked = url.searchParams.has('state') && req.method === 'GET' && url.pathname.match(/^\/(socket|notes|pulse)\/([A-Za-z0-9_-]{1,64})$/)
    if (asked) {
      if (!readIdentity(req, secret)) return answer(res, 403)
      const [, app, room] = asked
      const unrule = rule(app, room)
      try {
        const found = await upstream.whole(tenantOf(app), room, url.searchParams.get('state'), req.headers['accept-encoding'],
          url.searchParams.get('part') ?? undefined, url.searchParams.get('g'), url.searchParams.get('head'))
        if (!found) return answer(res, 404, '', { 'Cache-Control': 'no-store' })
        return answer(res, 200, found.body, { 'Content-Type': 'application/json', 'Content-Length': found.body.length,
          'Cache-Control': found.lasting ? 'private, max-age=31536000, immutable' : 'no-store', Vary: 'Accept-Encoding',
          ...found.encoding && { 'Content-Encoding': found.encoding } })
      } finally { unrule() }
    }
    const path = url.pathname === '/' ? '/index.html' : url.pathname === '/pulse' ? '/pulse.html' : url.pathname
    const contentType = mime.get(extname(path))
    if (!contentType || !/^\/(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*\/)*[A-Za-z0-9_-][A-Za-z0-9_.-]*$/.test(path)) {
      return answer(res, 404)
    }
    let asset = staticCache.get(path)
    if (!asset) {
      const file = await realpath(join(dist, path)).catch(error => {
        if (error.code === 'ENOENT' || error.code === 'ENOTDIR') return
        throw error
      })
      if (!file?.startsWith(`${dist}${sep}`) || !(await stat(file)).isFile()) return answer(res, 404)
      let body = await readFile(file)
      if (path.endsWith('.html')) {
        body = Buffer.from(body.toString().replace(/"\/(app|studio|pulse)\.(js|css)"/g, (_, name, kind) => `"/${name}.${kind}?v=${versions[name]}"`))
        asset = { body, br: brotliCompressSync(body), gzip: gzipSync(body) }
      } else {
        const [br, gzip] = await Promise.all(['br', 'gz'].map(kind => readFile(`${file}.${kind}`).catch(() => undefined)))
        asset = { body, br, gzip }
      }
      staticCache.set(path, asset)
    }
    const accepted = (req.headers['accept-encoding'] ?? '').split(',').map(value => value.trim())
    const encoding = ['br', 'gzip'].find(name => asset[name] && accepted.includes(name))
    const body = encoding ? asset[encoding] : asset.body
    const [, named] = path.match(/^\/(app|studio|pulse)\.(?:js|css)$/) ?? []
    const lasting = /^\/(?:chunk|notes)-[A-Z0-9]{8}\.js$/.test(path) ||
      (named !== undefined && url.searchParams.get('v') === versions[named])
    const headers = { 'Content-Type': contentType, 'Content-Length': body.length,
      'Cache-Control': lasting ? 'private, max-age=31536000, immutable' : path === '/inter.woff2' ? 'private, max-age=604800' : 'no-store',
      Vary: 'Accept-Encoding' }
    if (encoding) headers['Content-Encoding'] = encoding
    answer(res, 200, req.method === 'HEAD' ? undefined : body, headers)
  }

  const source = feed === 'off' ? undefined : pulseSource({
    mode: feed === 'wikipedia' ? feed : Number(feed),
    watching: () => upstream.people('pulse', 'world').connections > 0,
    show: values => upstream.stage('pulse', 'world', values),
  })
  let heartbeat
  try {
    server.on('upgrade', (req, socket, head) => {
      socket.on('error', () => socket.destroy())
      const match = req.url.match(/^\/(?:(socket|notes|meadow)\/([A-Za-z0-9_-]{1,64})|(pulse)\/(world))$/)?.filter(Boolean)
      const id = readIdentity(req, secret)
      const expectedOrigin = origin?.origin ?? `http://${req.headers.host}`
      if (!match) return rejectUpgrade(socket, '404 Not Found')
      if (!id || req.headers.origin !== expectedOrigin) {
        return rejectUpgrade(socket, '403 Forbidden')
      }
      if (peers.clients.size >= peopleLimit) return rejectUpgrade(socket, '503 Service Unavailable')
      const visitor = visitorLimit && visitorAddress(req)
      if (visitor) {
        const open = visitors.get(visitor) ?? 0
        if (open >= visitorLimit) return rejectUpgrade(socket, '429 Too Many Requests')
        visitors.set(visitor, open + 1)
        socket.once('close', () => {
          const left = visitors.get(visitor) - 1
          if (left) visitors.set(visitor, left)
          else visitors.delete(visitor)
        })
      }
      peers.handleUpgrade(req, socket, head, client => {
        const [, app, room] = match
        const person = personFor(id)
        const { hash, tenant, release } = acquire(id, room, app)
        const topic = digest(JSON.stringify([tenant, room]))
        const source = randomUUID()
        let audience
        let allowance = 60
        let counted = performance.now()
        let generation
        let link
        client.alive = true
        client.on('pong', () => { client.alive = true })
        client.on('error', () => client.terminate())
        client.on('close', () => {
          link?.terminate()
          release()
          audience?.members.delete(client)
          if (audience && !audience.members.size) {
            clearTimeout(audience.timer)
            clearImmediate(audience.soon)
            audiences.delete(topic)
          }
        })
        const reply = text => {
          if (client.readyState !== WebSocket.OPEN) return
          if (!generation) {
            const { early, live, ...hello } = JSON.parse(text)
            text = JSON.stringify(hello)
            generation = hello.g
            audience = audiences.get(topic)
            if (!audience) {
              audience = { room, generation, members: new Map(), waiting: [], timer: undefined, soon: undefined, flushed: 0 }
              audiences.set(topic, audience)
            }
            audience.members.set(client, socket)
          }
          if (client.bufferedAmount + text.length > 262144) client.terminate()
          else client.send(text, { binary: false }, error => { if (error) client.terminate() })
        }
        link = upstream.attach(hash, room, { reply, close: () => client.terminate(),
          raw: { buffered: () => client.bufferedAmount, write: packet => socket.write(packet) } })
        if (!link) { client.terminate(); return }
        client.on('message', (data, isBinary) => {
          try {
            if (isBinary) throw Error('Text only')
            const frame = validateFrame(data, room, generation, person, app)
            if (frame.op === 'live') {
              const now = performance.now()
              allowance = Math.min(60, allowance + (now - counted) * .03)
              counted = now
              if (--allowance < -120) { client.close(4008, 'rate'); return }
              if (allowance >= 0) broadcast(audience, client, JSON.stringify({ ...frame, source }))
              return
            }
            upstream.receive(link, JSON.stringify(frame))
          } catch {
            client.close(1008, 'Invalid Pixelroom frame')
          }
        })
      })
    })
    heartbeat = setInterval(() => {
      for (const client of peers.clients) {
        if (!client.alive) client.terminate()
        else if (client.readyState === WebSocket.OPEN) {
          client.alive = false
          client.ping()
        }
      }
    }, 15000)
    server.listen(port, host)
    await once(server, 'listening')
  } catch (error) {
    clearInterval(heartbeat)
    source?.stop()
    peers.close()
    await upstream.stop()
    await store.close()
    throw error
  }

  let closing
  return {
    port: server.address().port,
    stats: () => upstream.stats(),
    close() {
      closing ??= (async () => {
        clearInterval(heartbeat)
        source?.stop()
        for (const { expiry } of credentials.values()) clearTimeout(expiry)
        const closed = new Promise((resolve, reject) => server.close(error => error ? reject(error) : resolve()))
        for (const client of peers.clients) client.terminate()
        peers.close()
        await upstream.stop()
        await store.close()
        await closed
      })()
      return closing
    },
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const app = await startServer()
  console.log(`Pixelroom listening on port ${app.port}`)
  for (const signal of ['SIGINT', 'SIGTERM']) {
    process.once(signal, () => { void app.close().catch(error => { console.error(error); process.exitCode = 1 }) })
  }
}
