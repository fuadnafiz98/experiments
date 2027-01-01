# Pixelroom

Pixelroom is a shared pixel canvas with room chat, reactions and live cursors. The browser keeps an optimistic replica in IndexedDB. A Node server hosts the UI and forwards authorized WebSocket frames to the Blood Sync gateway. The native Blood workers persist ordered room actions in SQLite.

## Run locally

Use Node.js 20 or newer, npm, OpenSSL and the Blood/SQLite build toolchain described in [`sync/adapters`](../sync/adapters/README.md). From the repository root, install the adapter's Node dependencies and build its native worker if `sync/adapters/build/worker` is absent:

```sh
npm ci --prefix sync/adapters
source env.sh
bash sync/adapters/build.sh
```

Install and build the demo, then start the server:

```sh
cd pixelroom
npm ci
npm run build
npm start
```

Open `http://127.0.0.1:3000`. Press **Share** to copy the current room URL. Open the link in a separate browser profile to join as another guest. Add `?room=study` to open a different room. Room names use up to 64 ASCII letters, numbers, underscores or hyphens. **Sync status** lets you pause and resume sync while testing local edits. **Export PNG** saves the current room canvas.

Set `PORT`, `HOST` or `DATA_DIR` to change the listener and data location. Defaults are port `3000`, loopback, and `pixelroom/.data`. Keep the data directory between restarts to retain chat, drawing history and guest cookies. The gateway listens on an ephemeral private loopback port using a server-generated certificate. The Node proxy verifies that certificate and keeps gateway credentials server-side.

The guest cookie is signed, HttpOnly and scoped to the demo's origin. The public WebSocket upgrade checks the exact origin and the cookie before opening a room connection. Room URLs are shareable with guests who can reach the demo. When serving behind HTTPS ingress, set `PUBLIC_ORIGIN` to the public scheme and host. If `CODEX_PREVIEW_HOST` is present, the demo defaults to the exact HTTPS preview origin and listens on all interfaces for the authenticated preview ingress.

## Live strokes

While someone draws, their cursor message also carries the last 64 points of the stroke, about 15 times a second. Other screens paint them as a preview. The edit is saved once, when the stroke ends, and replaces the preview. Previews that are never saved disappear about 3 seconds after the stroke ends, or 8 seconds after the last message.

## Updating open pages

Open pages check `/api/version` every 20 seconds, when they become visible and after reconnecting. They reload once for a new build, but not during a stroke, a save or an unsent message. The server closes connections from pages too old to send live strokes, and those need a manual reload.

## Put it on a server

`deploy/` holds a systemd unit and a Caddyfile. Caddy gets the certificate and is the only public listener. Copy `server.mjs`, `dist`, `node_modules/ws` and `../sync/adapters` with its built worker, keeping their relative paths, then set the host name in both files. `98-blood-network.conf` is optional and makes lost packets hurt less. Pages and API replies are sent with `no-store`. Scripts and styles with the current `?v=` and hashed chunks are cached for a year and the font for a week, only by the browser. The build writes Brotli and gzip copies beside each script and style, and the server picks one. `VISITOR_LIMIT` caps open connections per address (an IPv6 /64 counts as one). It trusts the last `X-Forwarded-For` entry, so set it only behind a proxy such as Caddy. Load tests from one address need a higher limit. If the name is on Cloudflare, use a DNS-only record so nothing is proxied or cached. The server accepts 512 connections.

The app calls the sync gateway in the same process. It sends each saved edit and live stroke to a room as one shared packet, and bundles live messages about 30 times a second.

On one rented vCPU with 1 GB, 16 ms away, with 200 visitors in rooms of 20 making 100 saved edits a second (single 8-second runs):

| Drawing at once | Edit p95 | Live stroke p95 | CPU | App + Caddy memory |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 30 ms | | 29% | 30 + 45 MiB |
| 20 | 60 ms | 64 ms | 62% | 36 + 46 MiB |
| 40 | 54 ms | 70 ms | 64% | 35 + 46 MiB |
| 60 | 145 ms | 170 ms | 63% | 39 + 46 MiB |

Repeated on 1 January 2027 in three sittings of 8 to 10 second runs. The server also lost up to 13% of its CPU to other machines on the same host:

| Drawing at once | Runs | Edit p95 | CPU |
| ---: | ---: | ---: | ---: |
| 0 | 4 | 34 to 130 ms | 34 to 38% |
| 10 | 1 | 80 ms | 64% |
| 20 | 2 | 67 to 96 ms | 70% |
| 40 | 6 | 88 to 162 ms, and once 2,065 ms | 71 to 76% |

The stall of about two seconds came from lost network packets, see below. On a laptop the same crowd cost the same CPU and delay before and after the fast opening of long rooms.

### Stalls under a crowd

Now and then an edit took a second or more to arrive. Every step was timed at once until it happened again. Two visitors on the server itself, one of them through Caddy, never waited more than 150 ms, while the edits that arrived late over the internet did so in the seconds when the server was resending hundreds of lost packets. TCP holds back everything behind a lost packet and doubles its wait each time it is lost again. The losses are on the network between the server and the test laptop, where all 200 visitors shared one Wi-Fi link, so visitors on networks of their own should see this less.

Plain TCP without the app or Caddy does the same. In three runs, 200 streams of 1,400 bytes every 33 ms were split between the default, cubic, and BBR at the same moment. Each half is two groups of 50 streams, with and without `tcp_thin_linear_timeouts`, which made no clear difference:

| Run | Later than 400 ms, cubic | Later than 400 ms, BBR |
| --- | ---: | ---: |
| Evenly spread | 622 | 76 |
| In bursts of 20 | 2,036 | 106 |
| In bursts of 20, groups swapped | 1,538 | 222 |

With lighter traffic, 400 bytes every 22 ms, both were alike (41 and 44). The server now uses BBR, set in [`deploy/98-blood-network.conf`](deploy/98-blood-network.conf). It makes stalls rarer and shorter but cannot stop packets from getting lost. In seven pairs of live runs with 200 visitors and 40 drawing, one setting after the other, BBR had fewer edits later than 400 ms in five and more in two: 5,370 against 12,292 in all. Three of those pairs also changed two other TCP settings, which are not in use now.

## Page cost

Measured on 31 December 2026 in Chromium. Sizes are compressed bytes sent. The slow phone is simulated: 1.6 Mbit/s, 150 ms delay and a CPU slowed four times. Medians of three loads from a server on the same laptop.

| Page | Sent on a first visit | Page memory | First paint, fast | First paint, slow phone |
|---|---:|---:|---:|---:|
| Plain HTML with the sync client | 6 KiB | 0.8 MiB | 28 ms | 0.2 s |
| Drawing app, with chat built on Effect | 231 KiB | 3.1 MiB | 148 ms | 1.8 s |
| Drawing app now, chat in React | 142 KiB | 2.4 MiB | 124 ms | 1.3 s |

The sync client alone is 13.5 KB, or 5.0 KB with Brotli. It adds about 0.15 MiB to an empty page. On the plain page it was synced 35 ms after opening, or 0.8 s on the slow phone.

On the 1 vCPU server, ten first visits a second over the internet took 12% of the CPU (Caddy 8%, app 3%) with a p95 of 176 ms for the page and its files. Ten repeat visits a second took 8% and 114 ms, and sent about 1 KiB each. Most of that cost is setting up the encrypted connection. Letting Caddy serve the files itself handled only about 4% more first visits in a local test, so the app serves them.

## Browser tests

Build first and install Chromium. From `pixelroom`, run:

```sh
npm test
```

The test uses `/usr/bin/chromium` by default. Set `CHROMIUM` to use another installed Chromium executable. Set `PIXELROOM_SCREENSHOTS` to a directory to capture desktop and mobile screenshots. The test starts the actual gateway and worker on temporary local ports and keeps its SQLite data in a temporary directory.

## Weak-link recovery

After the browser build, run `node weak-link.mjs` from this directory. Pass a path to another browser ESM bundle to compare both versions concurrently in isolated contexts and rooms. Each uses the native gateway, eight offline edits, a 30-second outage, three simulated server refusals and a dropped receipt. The script checks the exact ordered state and empty queue. It measures recovery from the moment connectivity is restored. The 400 ms round trip and 64/256 kbit/s upload/download limits apply to WebSocket payloads. HTTP, handshakes, TCP behavior and mobile radio effects are outside the model. The injected lost acknowledgment is counted in downstream bytes.

The included comparison can be repeated with `node weak-link.mjs comparison/browser-before.js`. One paired run in `comparison/weak-link.json` took 12.68 seconds to recover with 0.1.0 and 8.94 seconds with 0.1.1. Both clients applied all eight edits once. The updated client opened three sockets including initial connection, outage recovery and lost-receipt recovery. The original opened six. This single synthetic run does not estimate tail latency or CPU and RAM at scale.

## Opening long drawings

Someone who is more than 256 edits behind gets the finished drawing and chat from the server instead of every past edit. The server and the browser share the rules in `drawing-rules.mjs`. Measured in the real app on one laptop, one run each, with the same pixels and chat shown before and after:

| Past edits | Before | After | Received before | Received after |
|---:|---:|---:|---:|---:|
| 300 | 1.0 s | 0.2 s | 138 KB | 20 KB |
| 2,000 | 5.4 s | 0.2 s | 935 KB | 26 KB |
| 10,000 | 26.0 s | 0.2 s | 4,646 KB | 52 KB |

- `node drawing-limits.mjs` repeats the table. `node drawing-test.mjs` checks offline work, newcomers, a stalled download and a server restart. `node --test drawing-rules.test.mjs` checks the rules.

## Long chats and notes

The state is downloaded over HTTP, so it has no size limit and a slow link only makes it slower. A room's state holds its latest 64 to 191 messages. Older ones leave in pieces of 128 that never change, and the browser fetches a piece when someone scrolls back. Notes send the finished document. Times until synced in Chromium on one laptop, single runs, second visitor:

| Room | Before | After | After, CPU slowed 4x |
|---|---:|---:|---:|
| Chat, 10,000 messages | 19.9 s | 0.2 s | 0.7 s |
| Chat, 100,000 messages | not run | 0.2 s (first visitor 0.7 s) | 0.7 s |
| Chat, 10,000 messages of about 500 characters | not run | 0.5 s | 2.0 s |
| Notes, 10,000 edits | 26.0 s | 0.5 s | 0.8 s |
| Notes, 50,000 edits | 547 s | 0.5 s | 1.0 s |

- A reaction to a message that has left the state is kept in the state, about 90 bytes each. Many of them make the room slower to open.
- Older messages need a connection unless the browser already has that piece.
- The full history is still kept on disk.
- `long-rooms/chat-open.mjs` and `long-rooms/notes-open.mjs` repeat the table (`HISTORY=10000,100000`, `PROFILE=long`, `SLOW=1`). `chat-history-test.mjs`, `notes-history-test.mjs` and `upgrade-test.mjs` (`OLD=<older checkout>`) check correctness.

On the rented server, a room with 10,000 chat and drawing edits opened in 0.4 to 1.1 s and a note with 10,000 edits in 1.3 to 1.9 s (three runs each, Chromium). With the browser's CPU slowed 4x they took 0.8 to 1.6 s and 1.4 to 1.5 s. Someone who wrote offline while others made 2,000 edits was back in 0.8 s, and everyone had the same drawing and chat.

## Live data demo

`/pulse` shows Wikipedia being edited right now, how many people are watching, and four counters anyone can tap. It uses the public Wikimedia feed, read only while someone has the page open. `PULSE_FEED=500` replaces it with 500 made-up edits a second, and `PULSE_FEED=off` turns it off.

- `pulse-rules.mjs` holds the reducer that both the server and the browsers run.
- `node pulse-test.mjs` runs its browser tests.
- `node limits.mjs` measures joining a long room and tapping fast. Set `APP=pulse` for the demo, and `SDK=/path/to/index.js` to compare another build.
- `node crowd.mjs <people> <joins a second> <taps a second>` puts a crowd on a server that has one CPU core. `BROWSER=1` adds a real browser and reports its frame rate.
- `node pulse-film.mjs` records the video.

Before and after snapshots and batches, in Chromium on one laptop, single runs:

| | Before | After |
|---|---:|---:|
| Open a room with 10,000 edits | 4.9 s | 0.03 s |
| Open a room with 50,000 edits | 24.9 s | 0.08 s |
| 20 taps a second for 10 s, wait for the last to be saved | 4.8 s | 0.03 s |
| 50 taps a second for 10 s | 233 of 500 refused | all saved |

Crowds on one laptop core, unencrypted, 10 s each, single runs. Every tap was counted once and every visitor agreed on the totals and the number of people:

| People | Joining and leaving a second | Taps a second | Server CPU | Tap to other screens, p95 |
|---:|---:|---:|---:|---:|
| 500 | 50 | 200 | 17% | 12 ms |
| 2,000 | 200 | 200 | 50% | 45 ms |
| 2,000 | 200 | 500 | 58% | 48 ms |
| 4,000 | 400 | 200 | 65% | 109 ms |

At 2,000 people and 1,000 taps a second the test crowd itself could not keep up, so its delays say nothing about the server. The counts were still exact.

Every tap goes to every viewer. At 200 taps a second that is about 40 KB a second for each person, so bandwidth runs out before the CPU on a small server.
