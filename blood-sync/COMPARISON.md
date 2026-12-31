# Sync libraries compared

Features checked on 29 December 2026 against each project's documentation, repository and licence file. The first table is about what each one does. The next lists more systems. The rest is measured here.

## What each one does

| Project | What it is | Edits made offline | Who settles conflicts | After a dropped connection | Hosting | Licence |
| --- | --- | --- | --- | --- | --- | --- |
| Blood Sync | Ordered room log, browser SDK and relay | Kept on the device, sent later | Your app, for example with Yjs | Fetches what it missed from the saved log. The relay can replay the last minute | Your own | This repository |
| [Yjs](https://docs.yjs.dev/getting-started/allowing-offline-editing) with [Hocuspocus](https://tiptap.dev/docs/hocuspocus/guides/scalability) | Documents that merge, and a server for them | Kept with `y-indexeddb` | Merged automatically | Exchanges only what differs | Your own | MIT |
| [y-sweet](https://github.com/jamsocket/y-sweet) | Yjs server in Rust. Last commit December 2025 | As Yjs | Merged automatically | As Yjs | Your own | MIT |
| [Automerge Repo](https://automerge.org/docs/reference/repositories/) | Documents that merge, with storage and network adapters | Kept in a storage adapter | Merged automatically | Exchanges only what differs | Your own | MIT |
| [Jazz](https://jazz.tools/docs) | Relational database with a local-first client | Kept by the local-first client | Not checked | Not checked | Your own or hosted | MIT |
| [Zero](https://zero.rocicorp.dev/docs/offline) | Partial copy of Postgres in the client | Refused. Reads still work | Your server code | Not checked | Your own, with Postgres | Apache 2.0 |
| [ElectricSQL](https://electric.ax/docs/guides/writes) | Streams Postgres rows to clients. Reads only | Up to your app | Your API | Not checked | Your own, with Postgres | Apache 2.0 |
| [PowerSync](https://docs.powersync.com/architecture/consistency) | Copies database rows into SQLite on the client | Queued on the device | Your backend | Continues from a checkpoint | Your own or hosted | Apache 2.0 |
| [Convex](https://docs.convex.dev/client/react/optimistic-updates) | Backend with live queries | Not documented on that page | Server transactions | Not checked | Your own or hosted | FSL 1.1, later Apache 2.0 |
| [InstantDB](https://instantdb.com/essays/instant_team_joins_openai) | Backend with live queries. The hosted service closes on 31 August 2027 | Kept on the device | Not checked | Not checked | Your own from then on | Apache 2.0 |
| [Liveblocks](https://liveblocks.io/docs/platform/limits) | Hosted rooms and presence | Not checked | Not checked | Not checked | Hosted. Your own only on Enterprise | Apache 2.0 for most of the code |
| [Supabase Realtime](https://supabase.com/docs/guides/realtime) | Broadcast, presence and Postgres changes | Not documented on that page | None | Not documented on that page | Your own or hosted | Apache 2.0 |
| [Centrifugo](https://centrifugal.dev/docs/server/history_and_recovery) | Message server in Go | No | None | Replays recent history when turned on | Your own | Apache 2.0 |
| [Socket.IO](https://socket.io/docs/v4/connection-state-recovery) | Messages and rooms for Node | No | None | Replays missed events when turned on | Your own | MIT |
| [TanStack DB](https://tanstack.com/db/latest/docs/overview) | Client store that works with other sync engines | Through its offline transactions | Your API | Depends on the engine | No server | MIT |

"Not checked" means I did not find it in the pages I read, not that it is missing.

## More systems

Databases that live in the browser or app:

| Project | Edits made offline | Who settles conflicts | Server side | Licence |
| --- | --- | --- | --- | --- |
| [RxDB](https://rxdb.info/replication.html) | Kept, sent later | Your handler on the client | Any backend that implements its protocol | Apache 2.0, with paid add-ons |
| [Dexie](https://dexie.org/docs/cloud/consistency) | Kept, sent later with Dexie Cloud | Dexie Cloud's server, or Yjs for documents | Dexie Cloud, or write your own sync | Apache 2.0 for the client |
| [PouchDB](https://pouchdb.com/guides/conflicts.html) | Kept, sent later | Your app | CouchDB | Apache 2.0 |
| [WatermelonDB](https://github.com/Nozbe/WatermelonDB) | Kept, sent later | Not checked | Your own backend | MIT |
| [SignalDB](https://signaldb.js.org/sync/) | Queued on the device | Built-in rules | Your own backend | MIT |
| [Legend-State](https://legendapp.com/open-source/state/v3/sync/persist-sync/) | Kept and retried | Not checked | Plugins for several backends | MIT |
| [TinyBase](https://tinybase.org/guides/synchronization/) | Kept, merged later | Merged automatically with its mergeable store | Synchronizers over several transports | MIT |
| [LiveStore](https://docs.livestore.dev/reference/syncing/) | Kept as events, replayed on top of newer ones | Your event design. Its docs say merge conflict handling is not built yet | A sync backend that orders events | Apache 2.0 |
| [cr-sqlite](https://github.com/vlcn-io/cr-sqlite) | Kept in SQLite | Merged automatically, column by column | You move the changes | MIT |
| [SQLite Sync](https://github.com/sqliteai/sqlite-sync) | Kept in SQLite | Merged automatically | SQLite Cloud, PostgreSQL or Supabase | Apache 2.0 |

Complete platforms and libraries:

| Project | Edits made offline | Who settles conflicts | Notes | Licence |
| --- | --- | --- | --- | --- |
| [Couchbase Lite](https://docs.couchbase.com/couchbase-lite/current/swift/conflict.html) | Kept, sent later | Most revisions win when replicating, or your handler | Needs Sync Gateway and Couchbase Server | Apache 2.0 for the client |
| [Ditto](https://docs.ditto.live/home/about-ditto) | Kept, sent later | Merged automatically | Devices can sync with each other directly | Commercial |
| [Triplit](https://github.com/aspen-cloud/triplit) | Kept, sent later | Merged by property | Last commit January 2026 | AGPL 3.0 |
| [Evolu](https://github.com/evoluhq/evolu) | Not checked | Not checked | Local-first TypeScript library | MIT |
| [Loro](https://github.com/loro-dev/loro) | Up to your app | Merged automatically | Document library, no server | MIT |

Changes that older lists miss:

- Jazz now describes itself as a relational database that runs in your own backend. Its README marks Jazz Cloud as deprecated.
- InstantDB's hosted service closes on 31 August 2027.
- The Replicache repository is archived. Zero comes from the same company.
- PocketBase moved from GitHub to [its own host](https://ganigeorgiev.com/pocketbase/pocketbase). It offers live updates, not offline sync.

## Measured: real clients, small load

100 people in rooms of 10 make 50 edits a second between them, 256 bytes each, for 30 seconds, the first 10 as warm-up. Every system runs alone, on a clean start, through its own client in Node. Blood Sync, TinyBase, RxDB and Loro ran five times, Yjs ten, the rest three, all on 30 December 2026. Client data is in memory, except for PowerSync, which keeps its SQLite file on disk. The server and its database get two threads of one core. CPU is out of 200%. Delay runs from making an edit to another person's client showing it. Memory is the highest peak.

The parallel save rows and the default row are from three later runs the same day, after the changes under [saving in parallel](#measured-saving-in-parallel).

| System | Delay p50 | Delay p95 | CPU | Memory, peak | On disk before others see it? |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Blood Sync, parallel save, shipped settings** | 0.7 ms | 1.0 to 1.1 ms | 5% | 50 to 54 MiB | No, saved in 8 to 11 ms (p95) |
| **Blood Sync, parallel save, relay** | 0.7 ms | 1.1 ms | 4% | 45 to 47 MiB | No, saved in 8 to 10 ms (p95) |
| Yjs with Hocuspocus | 0.7 to 1.1 ms | 1.1 to 1.6 ms | 2% | 46 MiB | No, memory only here |
| RxDB | 1.2 to 1.5 ms | 1.7 to 1.9 ms | 3% | 53 MiB | No, memory only here |
| TinyBase | 0.9 to 1.3 ms | 1.4 to 2.0 ms | 1 to 2% | 28 MiB | No, memory only here |
| Loro | 2.1 to 2.5 ms | 2.8 to 3.3 ms | 6 to 7% | 49 MiB | No, saved every 60 s |
| **Blood Sync, saved first, shipped settings (default)** | 7 to 10 ms | 8 to 11 ms | 4% | 49 to 54 MiB | Yes |
| Jazz | 12 to 13 ms | 14 to 15 ms | 8% | 116 MiB | Yes |
| **Blood Sync, saved first, relay** | 12 to 14 ms | 12 to 15 ms | 3 to 4% | 49 MiB | Yes |
| Triplit | 28 ms | 31 to 32 ms | 19 to 20% | 160 MiB | Written, not forced to disk |
| LiveStore | 24 ms | 31 to 32 ms | 15% | 399 MiB | Written, forcing not confirmed |
| Electric with Postgres | 45 to 48 ms | 93 to 98 ms | 55 to 56% | 354 MiB | Yes |
| Couchbase | 74 to 78 ms | 94 to 99 ms | 14% | 895 MiB | No, confirmed from memory |
| Automerge | 11 to 12 ms | 102 to 103 ms | 28% | 134 MiB | Not checked |
| Zero with Postgres | 63 to 68 ms | 105 to 114 ms | 157 to 158% | 958 MiB | Yes |
| Convex | 241 to 386 ms | 404 to 590 ms | 67 to 72% | 495 MiB | Not checked |
| PowerSync with Postgres | 642 to 739 ms | 1.52 to 1.71 s | 101 to 114% | 604 MiB | Yes |
| PouchDB with CouchDB | 1.33 to 1.44 s | 2.28 to 2.50 s | 147 to 179% | 305 MiB | Not checked |
| InstantDB with Postgres | 4.68 to 5.42 s | 15.25 to 15.35 s | 197% | 1,789 MiB | Yes |
| Evolu | 5.93 to 11.43 s | 15.24 to 21.24 s | 6 to 7% | 149 MiB | Yes |

Blood Sync runs through its browser SDK, with `fake-indexeddb` standing in for the browser's database. "Relay" is the C++ relay with the tuned settings from `heavy-serve.mjs`. "Shipped settings" is the gateway alone with its defaults and encryption. The other systems run without encryption.

An earlier version of this table was wrong about Blood Sync. It used a bare socket, which gives 0.5 ms p95 in parallel and 11 to 14 ms saved first. The SDK of that time gave 1.1 to 1.2 ms and 211 to 225 ms, because it fetched each edit again at most once every 120 ms. It now [applies edits on arrival](browser/README.md#direct-delivery). The old table also had no warm-up, which made Jazz look slow.

All delivered every edit except two. LiveStore missed 2,746 of 40,500 deliveries, and the cause could be LiveStore or the local Cloudflare simulator it runs in. Evolu had 2,136 of 40,500 outstanding at the end because it fell behind. Their delays leave those edits out.

These systems do different jobs, so the order is not a ranking of quality. Several also keep a database, check permissions or merge documents.

- This load is small. A save takes 5 to 8 ms on this disk, and systems that save each edit on its own queue up behind it.
- Couchbase Lite has no Node client, so its row talks to Sync Gateway directly.
- PowerSync's client holds uploads back by default, and one of its test clients used up to 61% of a thread. LiveStore's used the same. Part of their delay may be the test.
- Electric is normally run behind a cache or proxy. Here it is not. Its writes go through a small Node API, as its docs describe.
- InstantDB and Evolu could not keep up with this load, so their delay grows with the length of the test. InstantDB used all the CPU it was given.
- Convex sends the latest 50 rows of the room after each change.
- Evolu has no ready-made Node client. This one is put together from its official parts. Loro's server is described as meant for local use. Jazz is a beta.
- RxDB's free version limits open collections per process, so its people are spread over more processes.
- Exact versions are in [`lab/systems/servers`](sync/adapters/lab/systems/servers/).

Not timed: Ditto refuses to sync without a licence token. Dexie, WatermelonDB, TanStack DB, SignalDB and Legend-State sync through a backend you choose, so a timing would mostly measure that backend. Dexie Cloud was not tried.

Rerun with [`audit.sh`](sync/adapters/lab/audit.sh), stages `systems` and `sdk`, which needs Docker. Raw results and the script that turns them into these tables are in [lab/results/audit](sync/adapters/lab/results/audit/).

## Measured: saving in parallel

With `EARLY=1` the server shows an edit while it is being saved. Readers that ask for it get it marked as unsaved, then a 16 byte frame that confirms or withdraws it. The author is still told "saved" only after the disk has it. The default is unchanged: save first, then show. Other clients in the same room keep getting saved edits only.

p95 from edit to screen, 30 December. The new version ran three times against the one before it. The saved first row through the relay is from five earlier runs with the old settings:

| | Saved first | Parallel save |
| --- | ---: | ---: |
| 100 people, SDK, shipped settings | 8 to 11 ms | 1.0 to 1.1 ms |
| 100 people, SDK through the relay | 12 to 15 ms | 1.1 ms |
| 10,000 people, 500 edits a second, load program | 19 to 33 ms | 0.7 ms |

Three changes made it faster:

| p95, three runs each | Before | After | Rivals in the same session |
| --- | ---: | ---: | ---: |
| Chromium, edit to another page | 4.1 to 4.5 ms | 2.3 to 2.6 ms | Yjs 2.7 to 3.2 ms |
| 10,000 people, 500 edits/s | 1.4 to 1.6 ms | 0.7 ms | uWebSockets.js 0.5 to 0.6, y-sweet 0.8, y-websocket 0.8 to 0.9 ms |
| Core use there | 44 to 47% | 34% | uWebSockets.js 21 to 22%, y-sweet 26%, y-websocket 27 to 29% |
| 10,000 people, 2,000 edits/s | 19 to 26 ms | 3.8 to 4.2 ms | Not repeated |
| Core use there | 98 to 100% | 85 to 86% | Not repeated |
| Saved first, 10,000 people, 500 edits/s | 27 to 48 ms | 19 to 33 ms | |

- **The SDK sends an edit while it writes it to IndexedDB.** It used to wait for that write, about 1.8 ms in Chromium. Only an edit with nothing queued before it goes ahead, so order is kept.
- **The relay holds "saved" notices for up to a second** and sends them with the room's next frame. Every reader used to get two frames for each edit. Withdrawals still go at once.
- **One storage writer is the default for new stores,** where it was two. The test server also no longer waits 4 ms before a save, as the gateway never did by default. If the only writer stops, all rooms wait for its restart.

[`ahead.sh`](sync/adapters/lab/ahead.sh) reruns this against an older build. Raw results are in [audit/ahead](sync/adapters/lab/results/audit/ahead/).

In an earlier comparison saved first gave 38 to 52 ms, and the code from before this change 27 to 51 ms, so the change did not slow the default.

The cost is what a crash can take back. [`early-crash.mjs`](sync/adapters/lab/edge/early-crash.mjs) kills the whole server at random moments during fast editing, reads the disk, restarts and compares every history:

| | Parallel save | Saved first |
| --- | ---: | ---: |
| Kills | 100 | 30 |
| Confirmed edits lost | 0 | 0 |
| Edits someone had seen that were not on disk | 339 | 0 |
| Same history for everyone afterwards | Yes | Yes |

This is the current version with one storage writer. The earlier 200 kills with two writers took back 1,012 such edits, about 5 per kill against 3.4 here. Counts depend on how busy the disk is. Authors who came back sent their unconfirmed edits again. Edits from authors who did not return were gone. With `WORKERS=1` it kills one storage worker while the server keeps running: 50 kills in parallel mode and 30 saved first lost nothing. These are killed programs, not power cuts.

A reader must keep unsaved edits apart from saved ones so it can take them back. [`early.mjs`](sync/adapters/service/early.mjs) does that for the tests, and the browser SDK does it with [`early: true`](browser/README.md#show-edits-before-they-are-saved). In Chromium, through the relay, an edit reaches the other screen in 1.7 to 2.1 ms (p50), against 2.1 to 2.3 ms for Yjs with Hocuspocus behind the same proxy, three runs of 60 edits each. Six runs before the change are in [chromium.jsonl](sync/adapters/lab/results/audit/chromium.jsonl). Yjs cannot undo an applied update, so a Yjs app has to rebuild the document or apply only confirmed edits.

A separate review of the server and the SDK then found these problems. Each was reproduced or read in the code, and is fixed:

- An edit made in answer to an unsaved one, such as a like, could be saved before it. With a reducer that throws, the room then failed to load for everyone. Such an edit now waits in the author's outbox.
- Clients that do not know the mode fell behind on the relay. Each connection now opts in.
- A save that reached the disk but was reported as failed stayed unknown to readers. They are now told to check the log.
- A writer with live-only rights could send frames that looked saved. The relay now marks them as live in any room with saved edits.
- A frame that overtook the greeting stopped a browser client for good.
- An error in a hook leaked server capacity, a repeated edit was shown twice, and an author who left at once had the edit withdrawn.

Two things remain. Update the relay before turning the mode on, because an older relay stops at the new messages. Each edit also travels to the relay twice, which is probably part of the higher CPU use.

Saving in several workers without showing anything early did not help with 100 people: 1, 2 and 6 workers gave 13.5 to 14.1, 13.5 to 13.9 and 11.8 to 13.5 ms.

## Measured: without saving

TinyBase, Yjs and uWebSockets.js do not save edits in these tests. Blood Sync has a mode that does not either, [off by default](sync/adapters/lab/edge/INSTANCE.md#without-saving). It still checks tokens, orders edits, recognises repeats and lets people catch up, all from memory. TinyBase's server keeps nothing and passes messages on. After a server restart, Blood Sync loses its rooms, while TinyBase and Yjs clients still hold the data and can send it back.

Three rounds in random order on 31 December, on the build that was committed. No run was discarded and every edit arrived. CPU is out of 100% for one thread.

| 100 people, 50 edits/s | Blood Sync | Same, encrypted | TinyBase | Yjs |
| --- | ---: | ---: | ---: | ---: |
| p95, Chromium page to page | 1.8 to 2.3 ms | Not run | 2.8 to 2.9 ms | 2.7 to 3.0 ms |
| p95, clients in Node | 0.9 to 1.4 ms | 1.0 to 1.4 ms | 1.5 to 1.9 ms | 1.2 to 1.6 ms |
| Server CPU | 0.5 to 0.8% | 0.5 to 0.9% | 1.2 to 1.7% | 1.7 to 2.3% |
| Server memory, peak | 2.7 MiB | 3.1 MiB | 27 to 28 MiB | 44 to 46 MiB |
| CPU of the busiest client program, 25 people | 7 to 8% | 7 to 8% | 4 to 5% | 2 to 3% |

| 10,000 people | Blood Sync p95 | uWebSockets.js p95 | Blood Sync CPU | uWebSockets.js CPU |
| --- | ---: | ---: | ---: | ---: |
| 500 edits/s | 0.53 to 0.55 ms | 0.51 to 0.56 ms | 20 to 21% | 20 to 21% |
| 2,000 edits/s | 0.96 to 1.01 ms | 1.06 to 1.24 ms | 67 to 68% | 67 to 68% |
| 500 edits/s, encrypted | 0.58 to 0.60 ms | 0.66 to 0.70 ms | 21 to 22% | 23% |
| 2,000 edits/s, encrypted | 1.12 to 1.23 ms | 1.77 to 1.98 ms | 70 to 71% | 74 to 75% |

At 2,000 edits a second without encryption, Blood Sync peaks at 33 MiB and uWebSockets.js at 25 MiB, because Blood Sync keeps each room's history. With encryption it is 33 to 34 against 56 to 58 MiB.

An earlier five-round set on a slightly older build is in `results/audit/nosave`. It agrees, apart from one crowd round in which the core was fully busy for both servers, so something else was running. `nosave.sh` reruns everything.

## Measured: servers under load

One thread for the server, 10,000 people in rooms of 50, 256-byte edits, no encryption, five runs each on 30 December. A small C++ program plays the people, so this measures servers, not client libraries. Both Blood Sync rows put every edit on disk. The others only pass edits on, or save later. Memory is with everyone connected and includes the kernel's network buffers.

| Server | p50 at 500 edits/s | p95 at 500 edits/s | Core use | p95 at 2,000 edits/s | Core use | Memory |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Our relay, passing on only | 0.28 to 0.31 ms | 0.5 ms | 20 to 22% | 0.9 to 1.1 ms | 66 to 67% | 44 MiB |
| uWebSockets.js | 0.30 to 0.33 ms | 0.5 to 0.6 ms | 20 to 23% | 1.1 ms | 67 to 68% | 62 to 63 MiB |
| y-sweet | 0.40 to 0.41 ms | 0.8 ms | 26 to 27% | 57 to 115 ms | 93 to 94% | 180 to 182 MiB |
| Centrifugo | 0.39 to 0.40 ms | 0.8 ms | 29 to 32% | 6.9 to 15.1 ms | 91 to 92% | 360 to 435 MiB |
| y-websocket | 0.41 to 0.42 ms | 0.8 ms | 27 to 28% | 6.0 to 34.3 ms | 88 to 89% | 153 to 161 MiB |
| Yjs with Hocuspocus | 0.45 to 0.46 ms | 0.9 to 1.0 ms | 30 to 31% | 16.5 to 39.4 ms | 96% | 229 to 242 MiB |
| Socket.IO | 0.45 to 0.48 ms | 1.0 ms | 30 to 31% | 15.8 to 58.5 ms | 97 to 99% | 231 to 249 MiB |
| **Blood Sync, parallel save** | 0.33 to 0.34 ms | 0.7 ms | 34% | 3.8 to 4.2 ms | 85 to 86% | 129 to 131 MiB |
| **Blood Sync, saved first** | 11 to 16 ms | 19 to 33 ms | 27 to 28% | 70 to 81 ms* | 74 to 76%* | 128 to 131 MiB |

The Blood Sync rows are from three later runs the same day, with the changes above. The two cells with a star were not repeated. At 500 edits a second only uWebSockets.js has a lower p95 than parallel save among the servers that show edits early, but parallel save uses the most CPU, because it also puts every edit on disk. At 2,000 it uses less than all of them except uWebSockets.js and our relay alone.

## Measured: our relay against uWebSockets.js

Both only pass edits on, encrypted with the same cipher, on one thread. Five runs each in random order.

| Load | Relay p95 | uWebSockets.js p95 | Relay core use | uWebSockets.js core use |
| --- | ---: | ---: | ---: | ---: |
| 2,000 people, 500 edits/s | 0.5 ms | 0.6 ms | 20 to 21% | 20 to 22% |
| 2,000 people, 2,000 edits/s | 0.5 ms | 0.7 to 0.8 ms | 51 to 53% | 57% |
| 2,000 people, 4,000 edits/s | 1.4 to 1.8 ms | 3.4 to 5.1 ms | 85 to 87% | 93 to 95% |
| 10,000 people, 500 edits/s | 0.6 ms | 0.6 to 0.7 ms | 21 to 23% | 22 to 26% |
| 10,000 people, 2,000 edits/s | 1.0 to 1.3 ms | 1.7 to 1.8 ms | 68 to 69% | 74 to 75% |

With 10,000 encrypted connections the relay process holds 7 MiB and uWebSockets.js 58 MiB. With the kernel's network buffers it is 45 and 96 MiB. Part of the gap is Node, which uWebSockets.js runs inside. Without encryption the two are about level, as the first two rows of the previous table show. The relay is not a general WebSocket server: it only does this job.

Earlier versions of these tables came from a load program that added about 1 ms to every delay.

Rerun with [`audit.sh`](sync/adapters/lab/audit.sh), stages `crowd`, `race`, `change` and `crashes`. Raw results and the script that turns them into these tables are in [lab/results/audit](sync/adapters/lab/results/audit/).
