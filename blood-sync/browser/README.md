# Blood Sync browser client

`@blood-sync/browser` is a dependency-free browser module for an ordered stream of JSON actions. Your application supplies a deterministic reducer and an initial value. The client stores each room's materialized state, sequence cursor and pending writes together in IndexedDB.

## Use the client

```ts
import { createReplica } from '@blood-sync/browser'

const replica = createReplica({
  endpoint: '/socket',
  room: 'example',
  key: currentUser.id,
  initial: { items: [] as string[] },
  reduce: (state, action: { text: string }) => ({ items: [...state.items, action.text] }),
})

const unsubscribe = replica.subscribe(() => render(replica.getSnapshot()))
await replica.start()
render(replica.getSnapshot())

// Call from an input handler once the replica is ready for edits.
async function addItem(text: string) {
  return replica.send({ text })
}

// When leaving the room:
unsubscribe()
replica.stop()
```

- Use a storage `key` scoped to the current authenticated identity and reducer schema. The key stays local. The server authenticates and authorizes the socket. `endpoint` accepts a relative path, HTTP(S) URL or WS(S) URL. The client appends the validated room ID as a path segment.
- `getSnapshot()` returns `{ value, status, cursor, pending }`. The `cursor` is a decimal string, which preserves 64-bit sequence values. `value` includes optimistic pending actions. Keep inputs and reducer results immutable, and use stable React subscription callbacks if building your own hook.
- `start()` opens local storage and starts the connection. Subscribe to observe `connecting`, `syncing`, `synced` and `offline`. `start()` resolves once local storage is loaded. On the first visit, wait for the connection to establish a room binding before calling `send()`.
- `send(action)` returns the write ID after persistence in the outbox. The write stays queued until the authenticated writer receives its commit sequence and the local cursor covers that sequence. An edit from another writer with the same packet ID cannot clear the queue. If an exact payload appears before its receipt, the client suppresses its duplicate optimistic projection while it checks ownership by replaying the original write. Use JSON-serializable actions. A serialized packet can be at most 64 KiB, and each replica stores up to 128 pending actions. Tabs sharing an identity and storage key share the local outbox and cursor.
- `pause()` closes the socket and keeps the local replica available. `resume()` reconnects. A temporarily disconnected replica retries automatically and replays its outbox using the original write IDs. `stop()` closes the replica instance. Create a fresh instance when reopening.
- `live(value)` sends an optional ephemeral JSON frame if the connected socket can accept it. Its return value indicates local acceptance. Supply `presence(value, source)` to receive others' frames. The gateway may drop these frames and the client limits the send rate. Give transient UI such as cursors an expiry. A serialized live payload can be at most 2 KiB.
- The client stops on `resync`, `denied` or `error`. `resync` means the gateway reports a different durable history or an invalid cursor. The client preserves cached state and queued writes for recovery. Restart with a fresh storage key after resolving the history change and deciding what to do with those writes.

## Transport

Connect through an authenticated same-origin WebSocket endpoint or an adapter for the Blood Sync gateway. The browser sends the v1 room envelope and expects `hello`, `ack`, `page`, `changed`, `event`, `live` and `error` frames. The `hello` tenant, user, device, room and generation bind the local replica. Each durable append encodes `{ id, action }` as UTF-8 JSON in base64. The client handles `event` and `changed` as pull hints and periodically polls to catch missed notifications. Each socket retries explicit busy, overload and unavailable replies up to eight times using the same request bytes and randomized exponential backoff capped at eight seconds. A further refusal or a 15-second reply timeout triggers a reconnect. Safety polls use a randomized interval between 4.5 and 5.5 seconds.

After committing a page to IndexedDB, it sends `applied` with the page's next cursor.

The Pixelroom demo includes a same-origin WebSocket adapter and a browser test against the native Blood/SQLite worker. Build the client bundle and TypeScript declarations with `npm run build` in `pixelroom`.

## Offline replay in 0.1.1

The client collects up to eight writer-scoped receipts before pulling the ordered history. Each write still has its own ID and acknowledgment. Only one request is outstanding at a time. A disconnect discards the in-memory receipt window. The IndexedDB outbox remains available for idempotent retry. Applications may see remote edits later during a backlog because the client can send up to eight writes between reads. Update all tabs sharing a replica together since older clients still retire writes by packet ID alone.

## Sequence validation in 0.1.2

Receipt and page sequences must fit the nonnegative signed 64-bit SQLite range and use canonical decimal strings. The client preserves pending edits on a protocol error. Reconnect using a fresh replica after resolving the underlying error.
