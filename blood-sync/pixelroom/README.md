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

## Put it on a server

`deploy/` holds a systemd unit and a Caddyfile. Caddy gets the certificate and is the only public listener. Copy `server.mjs`, `dist`, `node_modules/ws` and `../sync/adapters` with its built worker, keeping their relative paths, then set the host name in both files. Responses are sent with `no-store`. If the name is on Cloudflare, use a DNS-only record so nothing is proxied or cached. The server accepts 512 connections.

On one rented vCPU with 1 GB, 200 visitors making 100 edits a second used 52% CPU and about 115 MiB for the app and Caddy. Edits reached others with a p95 of 46 ms, 16 ms away.

## Browser tests

Build first and install Chromium. From `pixelroom`, run:

```sh
npm test
```

The test uses `/usr/bin/chromium` by default. Set `CHROMIUM` to use another installed Chromium executable. Set `PIXELROOM_SCREENSHOTS` to a directory to capture desktop and mobile screenshots. The test starts the actual gateway and worker on temporary local ports and keeps its SQLite data in a temporary directory.

## Weak-link recovery

After the browser build, run `node weak-link.mjs` from this directory. Pass a path to another browser ESM bundle to compare both versions concurrently in isolated contexts and rooms. Each uses the native gateway, eight offline edits, a 30-second outage, three simulated server refusals and a dropped receipt. The script checks the exact ordered state and empty queue. It measures recovery from the moment connectivity is restored. The 400 ms round trip and 64/256 kbit/s upload/download limits apply to WebSocket payloads. HTTP, handshakes, TCP behavior and mobile radio effects are outside the model. The injected lost acknowledgment is counted in downstream bytes.

The included comparison can be repeated with `node weak-link.mjs comparison/browser-before.js`. One paired run in `comparison/weak-link.json` took 12.68 seconds to recover with 0.1.0 and 8.94 seconds with 0.1.1. Both clients applied all eight edits once. The updated client opened three sockets including initial connection, outage recovery and lost-receipt recovery. The original opened six. This single synthetic run does not estimate tail latency or CPU and RAM at scale.
