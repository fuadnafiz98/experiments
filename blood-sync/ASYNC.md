# Async in Blood and in Blood Sync

Checked with Blood 0.0.26 on 29 December 2026, on a laptop with 14 threads.

## Is async weak in Blood?

Partly. A Blood task holds a whole system thread while it waits, so 10,000 waiting tasks took 4 seconds where goroutines and Tokio took 0.11. Blood's event loop does not have that problem, and lightweight tasks can be built on it. [`lab/async/tasks`](sync/adapters/lab/async/tasks/) does that: each connection is ordinary step-by-step code, and a waiting one keeps only its live stack.

The same echo server on one core, 256-byte messages, five runs each on 30 December. CPU is the server's own time per message, without the kernel's network work. The small-buffers row is from three earlier runs, and one Go event loop run failed to start and is left out.

| Server | Most messages per second | CPU at 50,000/s | CPU when each reply waits 100 ms | Memory, 10,000 connected |
| --- | ---: | ---: | ---: | ---: |
| Blood, lightweight tasks | 266,000 to 280,000 | 4.2 to 4.5 µs | 7.6 to 8.1 µs | 7.8 MiB |
| Rust, Tokio | 239,000 to 259,000 | 4.1 to 4.3 µs | 5.9 to 6.3 µs | 89 MiB |
| Rust, Tokio tuned for memory | 240,000 to 256,000 | 4.3 to 4.4 µs | 6.0 to 6.3 µs | 13 MiB |
| Go, goroutines | 194,000 to 203,000 | 5.9 to 6.2 µs | 8.9 to 9.2 µs | 82 MiB |
| Go, goroutines with small buffers | 196,000 to 199,000 | 6.1 to 6.4 µs | 9.5 to 9.6 µs | 42 MiB |
| Go, own event loop | 254,000 to 268,000 | 4.2 to 4.3 µs | 7.4 to 7.7 µs | 10 MiB |
| Blood, own event loop | 280,000 to 308,000 | 3.9 to 4.0 µs | 7.1 to 7.7 µs | 3.1 MiB |
| Rust, own event loop | 286,000 to 313,000 | 3.8 to 4.0 µs | 6.4 to 6.8 µs | 3.0 MiB |

Lightweight tasks in Blood beat goroutines on every measure here. Against Tokio they win on top speed and memory and lose on CPU, most of all with timers, partly because Tokio rounds timers to 1 ms and so wakes less often. Tokio's 89 MiB is mostly an 8 KB read buffer per connection. With an event loop in each language, Blood and Rust are level on speed and memory, and Rust uses slightly less CPU.

The Blood servers are test programs, not a library. They use io_uring, while Tokio and Go use epoll. Both could stop answering when a timer came due just before the server went to sleep. That is fixed. After that fix the event loop server failed one check in 15 for a reason that was not recorded. A second flaw, a timer lost when the send queue was full, was then found by reading the code and fixed, but the failure never came back in 22 strict checks of the old build, so it is not proven to be the cause. The fixed builds passed 22 of 22 each. The lightweight tasks server also passes [`hostile.py`](sync/adapters/lab/async/hostile.py). The event loop one does not: it keeps buffering for a client that sends without reading, so it is a speed reference only.

Rerun with [`lab/async/compare.sh`](sync/adapters/lab/async/compare.sh). The table comes from [lab/results/audit](sync/adapters/lab/results/audit/), stage `languages` of [`audit.sh`](sync/adapters/lab/audit.sh). Earlier runs are in [lab/results/rivals](sync/adapters/lab/results/rivals/).

## Does it slow Blood Sync down?

Not through its tasks. The 10,000 connections live in the C++ relay, which is already an event loop. Blood runs the storage worker, where SQLite blocks a thread in any language. Go and Rust would also use one writer thread and a few reader threads.

The worker did have an async problem of our own making. Node sent it one request at a time, so catch-up reads waited behind each save of about 8 ms.

## What changed

- **Worker:** one writer task and one reader task (the worker's third argument allows up to 16), each with its own SQLite connection, joined by bounded channels. Requests carry an id and replies may arrive in any order. Pushes that queue up during a save share the next one. A conflict refuses only the request that caused it.
- **Node:** `rooms.mjs` sends requests as they come and matches replies by id. Reads and writes have separate limits, so a crowd catching up cannot refuse saves.
- **Relay:** new connections are set up on a low-priority thread and handed to the delivery threads when ready. `DOOR=0` turns this off.

## Results

Storage worker alone on one thread, 3,000 catch-up reads while saves continue, three runs:

| | All reads done | Save p50 | CPU | Peak memory |
| --- | ---: | ---: | ---: | ---: |
| One request at a time | 146 to 193 ms | 11.8 to 15.5 ms | 60 to 70 ms | 7 MiB |
| One reader task | 70 to 75 ms | 6.8 to 9.5 ms | 70 to 80 ms | 12 MiB |
| Two reader tasks | 89 to 95 ms | 9.2 to 11.8 ms | 70 to 90 ms | 16 MiB |

More readers did not help on one thread, so one is the default.

In the full 10,000-person test the new worker made no clear difference. Reconnecting takes 2.7 to 3.5 seconds p95 when 3,000 people return, and reading the missed edits adds about 0.1 to 0.3 seconds more. Connection setup is the wait, so the relay change went after its effect on everyone else:

| Scenario | Small edits p95, shared then separate setup | Slowest save | Caught up p95 |
| --- | ---: | ---: | ---: |
| One thread, 3,000 return, 3 runs | 81 to 93, 68 to 76 ms | 1.7 to 2.3, 0.9 to 1.8 s | 2.8 to 3.3, 3.2 to 3.4 s |
| One thread, nobody drops, 2 runs | 83 to 85, 73 ms | 0.16 to 0.21, 0.13 s | none |
| Two threads, all 10,000 return, 2 runs | 59 to 83, 85 to 86 ms | 5.8 to 9.0, 7.2 to 7.9 s | 8.4 to 8.6, 7.3 to 8.3 s |

On one thread small edits get faster for about 2 MiB and 1 to 3 points of a core. On two threads it does not help. Returning people do not get back sooner.

Raw results are in [lab/results/async](sync/adapters/lab/results/async/).

### Replaying what people missed

The relay can send returning people the events they missed instead of making them ask the gateway for pages. Three runs each, alternating. "Sliced" also limits how long the relay spends letting people in before it goes back to delivering edits, and is what the relay does now.

| Scenario | | Caught up p50 | Caught up p95 | Small edits p95 | Core use | Peak memory |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| One thread, 3,000 return | No replay | 1.34 to 1.58 s | 2.4 to 3.1 s | 72 to 89 ms | 54 to 56% | 245 to 259 MiB |
| | Replay | 0.83 to 0.90 s | 1.50 to 1.55 s | 77 to 83 ms | 50 to 53% | 224 to 239 MiB |
| | Replay, sliced | 0.91 to 0.96 s | 1.57 to 1.63 s | 65 to 68 ms | 51 to 52% | 213 to 225 MiB |
| Two threads, all 10,000 return | No replay | 1.95 to 1.97 s | 4.6 to 7.2 s | 79 to 88 ms | 91 to 96% | 291 to 315 MiB |
| | Replay | 1.33 to 1.36 s | 3.4 to 5.6 s | 81 to 93 ms | 71 to 73% | 221 to 228 MiB |
| | Replay, sliced | 1.33 to 1.39 s | 3.4 to 4.5 s | 80 to 87 ms | 71 to 75% | 216 to 229 MiB |

A few saves and small edits still take seconds when everyone returns. An earlier pair of runs suggested replay slowed small edits when everyone returns. These runs do not show it.

These runs let 1,000 people reconnect at a time. The earlier ones allowed 200, which made the wait look longer.

## Plan

1. **Use replay in the browser SDK.** Only the load generator asks for it today.
2. **Cut the cost of a handshake.** Setting up 10,000 connections takes about 2.3 s of processor time. Resuming TLS sessions does not help: `openssl s_server` spent about 0.25 ms per connection either way.
3. **Move the relay's event loop to Blood only if the C++ becomes a burden.** The measurements above say it would match it, not beat it.
4. **Keep the lightweight tasks as an experiment.** They rely on a small piece of assembly for Linux on x86-64, and a task may not wait inside an arena or a scope.
