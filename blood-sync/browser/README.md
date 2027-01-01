# Blood Sync browser client

`@blood-sync/browser` is a dependency-free browser module for an ordered stream of JSON actions. Your application supplies a deterministic reducer and an initial value. The client stores each room's materialized state, sequence cursor and pending writes together in IndexedDB.

The module is 15.0 KB, or 5.5 KB with Brotli, and adds about 0.15 MiB of memory to an empty page.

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
- `send(action)` returns the write ID after persistence in the outbox. When nothing else is waiting, the edit also leaves for the server while that local write runs. If the local write fails, `send()` waits for the server: it succeeds if the edit was saved there, and otherwise throws. After such an error the edit may still have reached the server, so check before sending it again. The write stays queued until the authenticated writer receives its commit sequence and the local cursor covers that sequence. An edit from another writer with the same packet ID cannot clear the queue. If an exact payload appears before its receipt, the client suppresses its duplicate optimistic projection while it checks ownership by replaying the original write. Use JSON-serializable actions. A serialized packet can be at most 64 KiB, and each replica stores up to 128 pending actions. Tabs sharing an identity and storage key share the local outbox and cursor.
- `pause()` closes the socket and keeps the local replica available. `resume()` reconnects. A temporarily disconnected replica retries automatically and replays its outbox using the original write IDs. `stop()` closes the replica instance. Create a fresh instance when reopening.
- `live(value)` sends an optional ephemeral JSON frame if the connected socket can accept it. Its return value indicates local acceptance. Supply `presence(value, source)` to receive others' frames. The gateway may drop these frames and the client limits the send rate. Give transient UI such as cursors an expiry. A serialized live payload can be at most 2 KiB.
- The client stops on `resync`, `denied` or `error`. `resync` means the gateway reports a different durable history or an invalid cursor. The client preserves cached state and queued writes for recovery. Restart with a fresh storage key after resolving the history change and deciding what to do with those writes.

## Open long rooms quickly

Without a snapshot, a newcomer replays every edit the room ever had. Give the reducer a `schema` name, and give the server the same reducer under the same name. The server can then send the finished state instead:

```ts
createReplica({ ...options, schema: 'totals-1' })
```

```js
import { snapshots } from '../sync/adapters/service/snapshots.mjs'
gateway({ ...options, snapshots: snapshots({ store, dir, reducer: topic => ({ schema: 'totals-1', initial, reduce }) }) })
```

- If the state is not plain JSON, give the server `pack` and `unpack`, and the client `unpack`. The server may also have `begin()`, which makes a state of its own that its `reduce` can change in place. `pixelroom/drawing-rules.mjs` shows all of them.
- A server that says `fetch` in its hello gives the state over HTTP, at the socket's address with `?state=<schema>`. It is compressed, has no size limit, and a slow link only makes it slow. The page that serves the socket must answer that request, with `gateway.whole()`. Without it the state comes in one socket message of at most 128 KiB (`limit`, up to about 180,000 bytes), and a larger room replays its edits as before.
- A state can leave old pieces behind, so that it stays small however long the room lives. The server's `reduce` gets `put(name, value)` as its fourth argument and the rules say with `parted(state, name)` which pieces exist. A piece never changes. `replica.part(name)` fetches one, and the browser keeps it. `pixelroom/drawing-rules.mjs` keeps the latest chat messages this way and leaves the older ones in pieces of 128.
- A state saved in the browser under another `schema` name is dropped and read again. Edits waiting to be sent are kept.
- `initial` and `reduce` must be the same on both sides. Change the name whenever either changes. A client with another name replays the edits as before.
- The server sends a snapshot only when a client is more than 256 edits behind and the missing edits do not fit in one page. Over HTTP also when the missing edits need more than four pages.
- Queued edits that may already be in the snapshot are hidden until the server confirms them, so none is counted twice.
- Snapshots shorten joining. The server still keeps the full history on disk.

## Show live data and who is here

Set `stage: true` to receive values the server shows in the room, and who is in it. None of this is stored.

```ts
const replica = createReplica({ ...options, stage: true })
replica.stage.subscribe(() => {
  const { people, values } = replica.stage.getSnapshot()
})
```

```js
app.stage(tenant, room, { price: 42 })    // undefined removes a value
app.people(tenant, room)                  // { connections, users, joined, left }
```

- `people.users` counts identities and `people.connections` counts tabs. `people` is `undefined` while disconnected.
- Updates go out at most ten times a second and carry only the values that changed, each at its latest. A slow client skips updates and then gets everything at once. Use saved edits for anything that must not be skipped.
- React apps can use `useStage(replica)` from the `react` module.
- An embedding server that calls `attach()` must pass `raw` to offer this. The C++ relay does not offer it, or batches or snapshots, yet.

## Batches

Queued edits leave together, up to 32 at a time, when the server offers it. They are saved in order, and one answer covers them all. If the server refuses one, it saves none after it, and the client sends the batch again. The outbox still holds at most 128 edits, so someone offline for long can fill it.

## Show edits before they are saved

Set `early: true` to see other people's edits while the server is still saving them. The server must have the mode on too: `early` in the gateway options. Without it, or without `early` in the client, everything works as before.

```ts
const replica = createReplica({ ...options, early: true })
const { value, pending, unsaved } = replica.getSnapshot()
```

- `value` includes edits from others that are not on disk yet. `unsaved` counts them, so you can mark them. `pending` still counts your own edits without a receipt.
- An unsaved edit disappears if its save fails, if this client disconnects, or if no answer comes within about 20 to 25 seconds. A server crash can take back an edit people have already seen. The author's outbox sends it again when the author returns.
- Only saved edits reach IndexedDB. A reload shows the durable history and then whatever is new.
- An edit that only applies because of someone's unsaved edit, such as a like on an unsaved message, waits until that edit is saved. The client recognises it when the reducer throws or returns the same state object without the unsaved edit, so do one of those when the target is missing. If the target never comes back, the edit stays in `pending`. Remove it with `discard(id)`.
- Return the same state rather than throwing. An error on a saved edit goes to `window.reportError` and that edit is skipped.
- An edit that arrives next in order appears before this browser has written it to IndexedDB.
- Do not treat the reducer's `id` as unique across writers. Others can see and copy it before the edit is saved.
- The relay holds each "saved" notice for up to a second (`CONFIRM_MS`) so it can share a frame with the room's next message. `unsaved` can stay above zero for that long. A client with an edit waiting on an unsaved one asks the server instead.
- Saved copies of edits that are already on screen go to IndexedDB in groups, at most every 120 ms. `cursor` can trail the screen by that much.
- Do not use this where a vanished edit would do harm, such as orders or payments.

The client also reads the relay's binary frames, so a same-origin adapter can pass a relay connection through unchanged. Over the relay `live()` returns `false`, and `presence` is not called yet.

`FANOUT=/path/to/fanout node --test early.test.mjs` runs the browser tests. Install and build in `pixelroom` first.

## Broken edits

Any member who can write can send bytes that are not a valid edit. Clients skip those and move on, so one broken edit cannot stop a room now or for people who join later. The same goes for an edit that makes your reducer throw. Every client must run the same reducer, or they may skip different edits and stop agreeing.

## Transport

Connect through an authenticated same-origin WebSocket endpoint or an adapter for the Blood Sync gateway. The browser sends the v1 room envelope and expects `hello`, `ack`, `page`, `changed`, `event`, `live` and `error` frames. It ignores notices it does not know. The `hello` tenant, user, device, room and generation bind the local replica. Each durable append encodes `{ id, action }` as UTF-8 JSON in base64. The client applies an `event` directly when it follows the local cursor. It pulls a page for `changed`, for a gap, and periodically to catch missed notifications. Each socket retries explicit busy, overload and unavailable replies up to eight times using the same request bytes and randomized exponential backoff capped at eight seconds. A further refusal or a 15-second reply timeout triggers a reconnect. Safety polls use a randomized interval between 4.5 and 5.5 seconds.

After committing a page to IndexedDB, it sends `applied` with the page's next cursor.

The Pixelroom demo includes a same-origin WebSocket adapter and a browser test against the native Blood/SQLite worker. Build the client bundle and TypeScript declarations with `npm run build` in `pixelroom`.

## Direct delivery

A saved edit goes into the local row as soon as it arrives, with no request to the server. This covers `event` frames, the relay's binary frames, saved notices for edits already shown, and the client's own acknowledged edits.

- **Order:** only the edit right after the local cursor is applied. Later ones wait in memory, up to 256 edits or 1 MiB, while the gap is pulled. Lost, late and repeated notices are safe.
- **Pace:** pulls keep their 120 ms spacing. Pushes skip it, ten at once and then five a second, which keeps the client under the gateway's 30 messages a second.
- **Busy rooms:** edits that arrive during an IndexedDB transaction share the next one. A transaction longer than 8 ms is followed by an equal rest, up to 120 ms.
- **Relay frames carry no generation.** A relay must close its connections when the durable history behind them changes. The one here stops with its gateway.

## Offline replay in 0.1.1

The client collects up to eight writer-scoped receipts before pulling the ordered history. Receipts only collect behind a gap, because a confirmed edit that follows the cursor is applied at once. Each write still has its own ID and acknowledgment. Only one request is outstanding at a time. A disconnect discards the in-memory receipt window. The IndexedDB outbox remains available for idempotent retry. Applications may see remote edits later during a backlog because the client can send up to eight writes between reads. Update all tabs sharing a replica together since older clients still retire writes by packet ID alone.

## Sequence validation in 0.1.2

Receipt and page sequences must fit the nonnegative signed 64-bit SQLite range and use canonical decimal strings. The client preserves pending edits on a protocol error. Reconnect using a fresh replica after resolving the underlying error.
