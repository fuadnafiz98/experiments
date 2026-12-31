# Live wall

Hundreds of simulated people draw together in real browsers while the page shows the CPU, memory and throughput of the server behind them. Every screen is a separate WebSocket connection with its own identity. An edit is written to disk through the Blood Sync gateway before the [fan-out edge](../sync/adapters/lab/edge/INSTANCE.md) sends it to the room. Cursor moves go through the edge only.

## Run

Use Linux with systemd, Node 24, g++, OpenSSL development headers and Chromium. Recording also needs ffmpeg.

```sh
(cd ../sync/adapters && npm ci)
npm install
npm run build
npm start
```

The server prints two addresses. The edge uses a temporary self-signed certificate, so open them in a throwaway browser profile.

```sh
chromium --user-data-dir="$(mktemp -d)" --ignore-certificate-errors "http://127.0.0.1:3100/?view=monitor" "http://127.0.0.1:3100/?count=12&columns=4&labels"
```

Move the pointer over any screen to take over that person. Hold the button to paint. Chromium allows about 255 WebSockets per profile, so spread larger walls over several profiles with `from` and `count`.

| Variable | Default | Meaning |
| --- | --- | --- |
| `CORES` | `2` | Cores reserved for the instance, one edge thread each |
| `LOAD` | `0,1,4-13` | Cores for browsers, watchers and the web server |
| `MEM` | `1024` | Memory limit of the instance in MiB |
| `WALL` | `40x12` | Interactive rooms by people per room |
| `AUDIENCE` | `100x99` | Extra watching rooms by people per room |

The core numbers fit a 14-thread laptop. Change them for other machines. Start the extra audience with `curl -X POST 'http://127.0.0.1:3100/api/audience?seconds=20'`.

## Record

```sh
node record.mjs room
node record.mjs wall
node record.mjs crowd
```

`room` shows 12 screens with one driven by a real mouse. `wall` shows 512 screens on one core and adds 5,000 watchers. `crowd` adds 9,900 watchers on two threads. Each video has a JSON file with the measurements shown in it.

`outside.mjs` films 1,000 browser connections against a remote server prepared as in [INSTANCE.md](../sync/adapters/lab/edge/INSTANCE.md). It needs `BOX=user@host` and `REMOTE=address`, uses four ports from `DOOR`, checks that every room ends identical, and saves each server reply in `videos/outside-replies.csv.gz`.

## Read the numbers

- CPU is the busy time of the instance's cores from `/proc/stat`. The cgroup counter leaves out kernel network interrupts, which are up to 40% of the work here.
- Memory is the whole cgroup, including kernel socket buffers.
- Paint delay runs from the edit in one page to its arrival in another page's script. Both pages share one machine and one clock. It includes time spent waiting for the browser. It does not include internet latency.
- Browsers slow down before the server does. If delay rises while server CPU is low, give the browsers more cores.
