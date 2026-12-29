import { execFileSync } from 'node:child_process'
import { createHmac, randomBytes, randomUUID, timingSafeEqual } from 'node:crypto'
import { once } from 'node:events'
import { mkdir, mkdtemp, readFile, realpath, rm, stat, writeFile } from 'node:fs/promises'
import { createServer } from 'node:http'
import { tmpdir } from 'node:os'
import { extname, join, resolve, sep } from 'node:path'
import { fileURLToPath } from 'node:url'
import { gzipSync } from 'node:zlib'
import { WebSocket, WebSocketServer } from 'ws'
import { validNote } from '../sync/adapters/document.mjs'
import { Rooms } from '../sync/adapters/rooms.mjs'
import { binary, digest, gateway } from '../sync/adapters/service/gateway.mjs'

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

async function makeCertificate() {
  const dir = await mkdtemp(join(tmpdir(), 'pixelroom-tls-'))
  try {
    const keyPath = join(dir, 'key.pem')
    const certPath = join(dir, 'cert.pem')
    execFileSync('openssl', ['req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:prime256v1',
      '-nodes', '-days', '30', '-subj', '/CN=localhost', '-addext', 'subjectAltName=IP:127.0.0.1',
      '-keyout', keyPath, '-out', certPath], { stdio: 'ignore' })
    const [key, cert] = await Promise.all([readFile(keyPath), readFile(certPath)])
    return { key, cert }
  } finally {
    await rm(dir, { recursive: true, force: true })
  }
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
      reactions.has(value.emoji) && value.user === person.id
  }
  return false
}

function validatePresence(value, person) {
  if (!record(value)) return false
  const { x, y, ...identity } = value
  return samePerson(identity, person) && ((x === null && y === null) ||
    (Number.isInteger(x) && x >= 0 && x < 144 && Number.isInteger(y) && y >= 0 && y < 96))
}

function validateFrame(data, room, generation, person, app) {
  const frame = JSON.parse(data)
  if (!record(frame) || frame.v !== 1 || frame.room !== room || frame.g !== generation || !generation) throw Error('Invalid envelope')
  const envelope = { v: 1, room, g: generation, op: frame.op }
  if (frame.op === 'live') {
    if (!validatePresence(JSON.parse(decoder.decode(binary(frame.data, 2048))), person)) throw Error('Invalid presence')
    return { ...envelope, data: frame.data }
  }
  if (frame.op === 'applied' && typeof frame.next === 'string' && cursorPattern.test(frame.next)) {
    return { ...envelope, next: frame.next }
  }
  if (typeof frame.id !== 'string' || !roomPattern.test(frame.id)) throw Error('Invalid request ID')
  if (frame.op === 'pull' && typeof frame.after === 'string' && cursorPattern.test(frame.after)) {
    return { ...envelope, id: frame.id, after: frame.after }
  }
  if (frame.op === 'push') {
    const packet = JSON.parse(decoder.decode(binary(frame.data)))
    if (record(packet) && Object.keys(packet).length === 2 && packet.id === frame.id && validateAction(packet.action, person, app)) {
      return { ...envelope, id: frame.id, data: frame.data }
    }
  }
  throw Error('Invalid request')
}

function answer(res, status, body = '', headers = {}) {
  res.writeHead(status, { 'X-Content-Type-Options': 'nosniff', ...headers })
  res.end(body)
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
} = {}) {
  const origin = publicOrigin == null ? undefined : new URL(publicOrigin)
  if (origin && (!['http:', 'https:'].includes(origin.protocol) || origin.href !== `${origin.origin}/`)) {
    throw Error('PUBLIC_ORIGIN must be an HTTP(S) origin')
  }
  await mkdir(dataDir, { recursive: true, mode: 0o700 })
  const dist = await realpath(join(here, 'dist'))
  const [secret, certificate] = await Promise.all([getSecret(dataDir), makeCertificate()])
  const roomsDir = join(dataDir, 'rooms')
  const existing = await stat(roomsDir).then(() => true, error => {
    if (error.code === 'ENOENT') return false
    throw error
  })
  const store = await Rooms.open(roomsDir, existing ? undefined : 2)
  store.supervise()
  const upstream = gateway({ store, ...certificate, entries: [], capacity: 512, catchupBytes: 16384 })
  const peers = new WebSocketServer({ noServer: true, maxPayload: 90000, perMessageDeflate: false })
  const credentials = new Map()
  const staticCache = new Map()
  const tokenExpiry = Date.now() + 365 * 86400 * 1000
  const syncPolicy = () => upstream.reload([...credentials.values()].map(({ entry }) => entry))

  function acquire(id, room, app) {
    const key = `${app}/${id}/${room}`
    let credential = credentials.get(key)
    if (!credential) {
      const token = randomBytes(32).toString('base64url')
      const entry = { hash: digest(token), tenant: app === 'socket' ? 'pixelroom' : app, user: id, device: 'browser',
        rooms: [room], expires: tokenExpiry, write: true }
      credential = { token, entry, connections: 0 }
      credentials.set(key, credential)
      syncPolicy()
    }
    credential.connections++
    return {
      token: credential.token,
      release() {
        credential.connections--
        if (!credential.connections) {
          credentials.delete(key)
          syncPolicy()
        }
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
    if (url.pathname === '/health' && req.method === 'GET') return answer(res, store.healthy ? 200 : 503)
    const path = url.pathname === '/' ? '/index.html' : url.pathname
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
      const body = await readFile(file)
      asset = { body, gzip: body.length > 256 && /^text\//.test(contentType) ? gzipSync(body) : undefined }
      staticCache.set(path, asset)
    }
    const acceptsGzip = (req.headers['accept-encoding'] ?? '').split(',').some(value => /^\s*gzip\s*$/.test(value))
    const compressed = acceptsGzip && Boolean(asset.gzip)
    const body = compressed ? asset.gzip : asset.body
    const headers = { 'Content-Type': contentType, 'Content-Length': body.length, 'Cache-Control': 'no-cache',
      Vary: 'Accept-Encoding' }
    if (compressed) headers['Content-Encoding'] = 'gzip'
    answer(res, 200, req.method === 'HEAD' ? undefined : body, headers)
  }

  let heartbeat
  try {
    const privatePort = await upstream.listen()
    server.on('upgrade', (req, socket, head) => {
      socket.on('error', () => socket.destroy())
      const match = req.url.match(/^\/(socket|notes|meadow)\/([A-Za-z0-9_-]{1,64})$/)
      const id = readIdentity(req, secret)
      const expectedOrigin = origin?.origin ?? `http://${req.headers.host}`
      if (!match) return rejectUpgrade(socket, '404 Not Found')
      if (!id || req.headers.origin !== expectedOrigin) {
        return rejectUpgrade(socket, '403 Forbidden')
      }
      if (peers.clients.size >= 512) return rejectUpgrade(socket, '503 Service Unavailable')
      peers.handleUpgrade(req, socket, head, client => {
        const [, app, room] = match
        const person = personFor(id)
        const { token, release } = acquire(id, room, app)
        const link = new WebSocket(`wss://127.0.0.1:${privatePort}/v1/${room}`, {
          ca: certificate.cert, minVersion: 'TLSv1.3', headers: { Authorization: `Bearer ${token}` },
          handshakeTimeout: 5000, perMessageDeflate: false, maxPayload: 90000,
        })
        let generation
        client.alive = true
        client.on('pong', () => { client.alive = true })
        client.on('error', () => client.terminate())
        client.on('close', () => { link.terminate(); release() })
        link.on('error', () => client.terminate())
        link.on('close', code => {
          if (client.readyState !== WebSocket.OPEN) return
          if ([1008, 4008, 4009].includes(code)) client.close(code)
          else client.terminate()
        })
        link.on('message', data => {
          if (client.readyState !== WebSocket.OPEN) return
          if (!generation) {
            const hello = JSON.parse(data)
            if (hello.op !== 'hello') { client.terminate(); return }
            generation = hello.g
          }
          if (client.bufferedAmount + data.length > 262144) client.terminate()
          else client.send(data, { binary: false }, error => { if (error) client.terminate() })
        })
        client.on('message', (data, isBinary) => {
          try {
            if (isBinary || link.readyState !== WebSocket.OPEN) throw Error('Socket is not ready')
            if (link.bufferedAmount + data.length > 262144) { client.terminate(); return }
            link.send(JSON.stringify(validateFrame(data, room, generation, person, app)), error => {
              if (error) client.terminate()
            })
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
    peers.close()
    await upstream.stop()
    await store.close()
    throw error
  }

  let closing
  return {
    port: server.address().port,
    close() {
      closing ??= (async () => {
        clearInterval(heartbeat)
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
