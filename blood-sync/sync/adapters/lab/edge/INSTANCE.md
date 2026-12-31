# One small instance under 100 ms

`fanout.cpp` replaces the lab relay. It delivers committed room events to WebSocket clients over TLS 1.3. `drive.mjs` measures it together with the gateway and storage workers inside a cgroup that stands in for a small server.

| Instance | Result | p95 of each burst, ms | Highest p99, ms | Core time per 100 ms | Peak memory, MiB |
| --- | --- | ---: | ---: | ---: | ---: |
| [Half a performance core, 128 MB](../results/instance/half-core-128m.jsonl) | Pass | 60 to 75 | 84 | 50 ms | 123 |
| [One performance core, 1 GB](../results/instance/p-core.jsonl) | Pass | 58 to 67 | 76 | 50 ms | 125 |
| [Same, with this host's firewall and Docker hooks](../results/instance/p-core-firewall.jsonl) | Pass | 77 to 86 | 97 | 70 ms | 125 |
| [One efficiency core, 1 GB](../results/instance/e-core.jsonl) | Pass | 86 to 92 | 105 | 77 ms | 145 |
| [Same, with firewall and Docker hooks](../results/instance/e-core-firewall.jsonl) | Miss | 127 to 173 | 250 | 114 ms | 144 |
| [Two threads of one core, 1 GB](../results/instance/two-threads.jsonl) | Pass | 50 to 62 | 69 | 70 ms | 137 |
| [Four threads of two cores, 1 GB](../results/instance/four-threads.jsonl) | Pass | 43 to 52 | 56 | 71 ms | 127 |
| [All 14 threads, 8 GB](../results/instance/full-machine.jsonl) | Pass | 41 to 56 | 60 | not measured | 128 |
| [One performance core that also runs all readers and writers](../results/instance/shared-p-core.jsonl) | Miss | 80 to 103 | 119 | 80 ms | 806 |
| [Same, with firewall and Docker hooks](../results/instance/shared-p-core-firewall.jsonl) | Miss | 97 to 126 | 155 | 100 ms | 799 |
| [One performance core, ten bursts without a pause](../results/instance/p-core-sustained.jsonl) | Pass | 59 to 75 | 83 | 41 ms | 146 |
| [One efficiency core, ten bursts without a pause](../results/instance/e-core-sustained.jsonl) | Pass | 74 to 90 | 102 | 68 ms | 159 |
| [Original relay, shared core with firewall and Docker hooks](../results/instance/original-shared-p-core-firewall.jsonl) | Miss | 104 to 185 | 192 | not measured | relay alone 276 |

Measured on 28 December 2026 on an Intel Core Ultra 5 125U. Each profile ran three times with two bursts per run, except the sustained ones, which ran once. The slowest cores of this chip missed at 271 to 391 ms in one earlier trial, and a run with 112 MB of memory did not complete.

## What each profile measures

The load is the [handoff](../../../../HANDOFF.md) burst. It has 100 rooms, 100 people per room, 256 byte events and a new round every 100 ms. Each run has a first and a warm burst of 100,000 deliveries. Latency runs from the scheduled send time to receipt, after the event is durable. The reader checks room, order and every byte. A profile passes when every burst of every run has a p95 below 100 ms.

- The instance holds the gateway, two SQLite workers and the edge. Readers and writers run on other cores, except in the shared profiles.
- Storage is a real disk with `synchronous=FULL`. `/tmp` is often memory, which hides the cost of `fsync`. Set `TMPDIR` to a disk path.
- Memory is the peak of the whole cgroup, with kernel sockets. Swap is off.
- Core time is the busy time of the reserved cores per 100 ms round. The cgroup CPU counter leaves out network interrupts and reads about 35% low here. A CPU quota does not limit them either, so half a core means a 50% quota plus about 16 ms of interrupt time per round.
- The clean profiles use `netns.sh`, a network namespace without the host's firewall and Docker NAT hooks. Those hooks add 35 to 60% to every send on this host.
- Everything uses loopback, so the instance also pays for the readers' packet reception. Internet latency is not included here, see the next section. A cloud vCPU is usually one hardware thread with a busy neighbour. Measure there before choosing a size.

## Simulated internet

`internet.sh` puts the server and the clients in separate network namespaces joined by a virtual cable. The kernel's `netem` adds delay, jitter and loss in both directions. `clients.cpp` opens 9,900 real TLS connections and timestamps each one on its own. The server keeps one performance core and 1 GB.

Each row covers two separate sweeps of three runs with two bursts, 12 bursts in all, plugged in, on a real disk. The range is the p95 of every burst.

| Scenario | p95 from edit to reader | Under 100 ms |
| --- | --- | --- |
| Everyone 20 ms away, one thread | 85 to 103 ms | 9 of 12 bursts |
| Same, two threads of one core | 80 to 99 ms | 12 of 12, but 12 of 30 later that day |
| Same, two cores | 88 to 98 ms | 12 of 12 |
| Same, one thread with noisy neighbours | 98 to 109 ms | 3 of 12 |
| Mixed world, editors near | 117 to 130 ms | Near readers only |
| Same, efficiency core | 130 to 142 ms | Near readers, except one sweep at 103 ms |
| Same, performance core with noisy neighbours | 128 to 138 ms | Near readers only |
| Mixed world, editors everywhere, eight edits in flight | 129 to 145 ms | No |
| Same, one edit in flight | 429 to 552 ms | No |
| Everyone on bad mobile, 100 ms, 30 ms jitter, 3% loss | 298 to 332 ms | No |

The mixed world by reader distance, editors near. Each value is the worst run.

| Round trip, loss | Readers | p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: |
| 20 ms | 40% | 61 ms | 88 ms | 99 ms |
| 45 ms, 0.1% | 30% | 78 ms | 101 ms | 112 ms |
| 70 ms, 1% | 20% | 101 ms | 121 ms | 241 ms |
| 150 ms, 0.3% | 10% | 126 ms | 155 ms | 207 ms |

These runs do not use `linger`, described in the next section.

The noisy neighbours are one program that keeps the other thread of the core fully busy and one that takes the server's own thread for about 20% of the time.

`scenarios.sh` refuses to run on battery, where this laptop's core drops to 1.0 to 1.7 GHz under load and p95 roughly doubles.

Loss is per direction. A reader 150 ms away spends about 75 ms on the wire before the server does any work, plus the editor's own trip. Only a server closer to those people fixes that.

- `window` in the gateway lets one client have several edits in flight. With one, an editor far away waits a full round trip per edit and a queue forms. It is off by default and needs a client that supports it. The bundled `Session` client still sends one at a time.
- The edge closes a connection that has not finished its setup after 10 seconds. At 3% loss each way about one client in 10,000 reaches that, so clients must reconnect. The load generator gives up after 5 seconds and tries again.
- This is still a namespace, not a virtual machine. It leaves out hypervisor overhead, a cloud provider's network limits and its disk.

```sh
./scenarios.sh ../results/internet-again
./scenarios.sh /tmp/one same-region
```

## A real small server

Measured on 31 December 2026 on a rented virtual machine with 1 vCPU (AMD EPYC 7763) and 1 GB of memory, over TLS 1.3. Rooms hold 50 people and edits carry 256 bytes. Runs last 10 seconds including a 3-second warm-up. Most rows are one run, so treat small differences as noise. Every edit arrived in every run below.

The simulated people ran on the same single core, because the router on the network we tested from gives each device only 256 outgoing connections to one server port. The server itself was not the limit. Their CPU is listed apart, but they compete with the server, so the busiest rows understate what it could do alone. No internet delay is included.

| People | Edits/s | Mode | p95 | Our CPU | Load program | Idle memory with networking |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 10,000 | 100 | No save | 3.7–4.1 ms | 12% | 11% | 56 MiB |
| 10,000 | 100 | Saved first | 8.1 ms | 20% | 10% | 111 MiB |
| 10,000 | 100 | Parallel save | 8.4 ms | 26% | 14% | 112 MiB |
| 5,000 | 100 | No save | 3.4–3.5 ms | 12% | 10% | 29 MiB |
| 5,000 | 100 | Saved first | 7.0 ms | 18% | 9% | 76 MiB |
| 5,000 | 100 | Parallel save | 7.6 ms | 24% | 13% | 77 MiB |
| 2,500 | 250 | No save | 5.8 ms | 28% | 22% | 16 MiB |
| 2,500 | 250 | Saved first | 16.1 ms | 41% | 21% | 56 MiB |
| 2,500 | 250 | Parallel save | 25.4 ms | 50% | 24% | 56 MiB |
| 2,500 | 500 | No save | 16.8 ms | 50% | 38% | 16 MiB |
| 2,500 | 500 | Saved first | 89.2 ms | 62% | 32% | 55 MiB |
| 2,500 | 500 | Parallel save | 109.0 ms | 64% | 32% | 56 MiB |
| 2,500 | 1,000 | No save | 89.1 ms | 49% | 50% | 16 MiB |
| 2,500 | 1,000 | Saved first | 234.3 ms | 65% | 32% | 54 MiB |
| 2,500 | 1,000 | Parallel save | 377.5 ms | 68% | 28% | 55 MiB |

At 500 edits a second the core was 90 to 99% busy, and at 1,000 it was full. Parallel save is no faster than saving first here. One flush takes about 1.5 ms on this disk, and the extra messages cost more on one core than the wait they avoid.

### 1,000 people over the internet

Measured on 31 December from a laptop on Wi-Fi about 16 ms away, in rooms of 50, one 12-second run each. The router there allows 256 connections per server port, so people were spread over four ports with a temporary redirect on the server.

| Edits/s | Mode | p50 | p95 | Our CPU | CPU taken by the host | Delivered | Ping during run |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 50 | Saved first | 22 ms | 34 ms | 15% | 2% | 100% | 16 ms |
| 250 | No save | 19 ms | 30 ms | 20% | 2% | 100% | 16 ms |
| 250 | Saved first | 32 ms | 72 ms | 44% | 4% | 100% | 18 ms |
| 500 | No save | 24 ms | 141 ms | 34% | 2% | 100% | 20 ms |
| 500 | Saved first | 48 ms | 96 ms | 64% | 20% | 100% | 26 ms |
| 500 | Parallel save | 101 ms | 268 ms | 78% | 29% | 100% | 41 ms |
| 1,000 | No save | 333 ms | 3,599 ms | 42% | 6% | 74% | 52 ms |
| 1,000 | Saved first | 980 ms | 5,171 ms | 67% | 24% | 99% | 63 ms |
| 1,000 | Parallel save | 696 ms | 3,621 ms | 77% | 21% | 57% | 64 ms |

Up to 500 edits a second everything arrived. At 1,000 the laptop carried 133 to 143 Mbit/s, ping rose from 16 to 52 to 64 ms and connections dropped, so those rows do not show the server's own limit. Four further runs could not connect because the router's connection table was full: parallel save at 250, and all three modes at 50 in the last pass.

**Missing edits.** Earlier runs sometimes ended with edits missing although the server had saved them. The cause below was shown with 800 and more connections. It probably explains the earlier runs with 250 people too, but that was not shown. With about 800 connections open, that router stops passing server messages to a connection whose own side has been quiet. In a test without Blood Sync, 398 of 398 quiet connections lost a message after 70 seconds, and 199 of 199 that sent a byte every 20 seconds received it. With 60 connections open nothing was lost. The load program now sends a ping every 5 seconds (`BEAT`). The browser SDK already asks for news about every 5 seconds, which costs the server more than a ping, so real clients would use more CPU than shown here. A server ping alone did not help.

`remote.sh` reruns the server table and `remote.mjs` runs one case. Both need `BOX` and `REMOTE`. Raw rows are in `results/server`.

## Lightweight VMs and web servers

`vms.sh` runs the whole server, with storage, gateway and relay, inside three kinds of VM that need no KVM. The load, network and disk are the same as above, with 10,000 connections 20 ms away unless noted. `LINGER=4` is on. Each row is three runs of two bursts, except the soaks, which are one run of 60 seconds with 6 million deliveries, and QEMU and User-mode Linux, which are two runs.

| Setup | Threads | p95 per burst | Under 100 ms | Core time per 100 ms | Peak memory |
| --- | ---: | ---: | ---: | ---: | ---: |
| No VM | 1 | 86 to 96 ms | 6 of 6 | 44 ms | 167 MiB |
| No VM, soak | 1 | 67 to 102 ms | 58 of 60 | 41 ms | 211 MiB |
| No VM | 2 | 85 to 94 ms | 6 of 6 | 59 ms | 172 MiB |
| gVisor, 5,000 people | 1 | 71 to 92 ms | 6 of 6 | 48 ms | 132 MiB |
| gVisor, 7,500 people | 2 | 83 to 86 ms | 6 of 6 | 114 ms | 167 MiB |
| gVisor | 1 | 179 to 214 ms | 0 of 6 | 89 ms | 190 MiB |
| gVisor | 2 | 99 to 106 ms | 1 of 6 | 169 ms | 188 MiB |
| gVisor, soak | 2 | 95 to 126 ms | 12 of 60 | 143 ms | 236 MiB |
| gVisor | 4 | 91 to 97 ms | 6 of 6 | 159 ms | 202 MiB |
| gVisor, soak | 4 | 70 to 99 ms | 60 of 60 | 134 ms | 244 MiB |
| gVisor, noisy neighbours | 2 | 160 to 188 ms | 0 of 6 | 223 ms | 184 MiB |
| gVisor with its own network stack | 2 | 240 to 299 ms | 0 of 6 | 182 ms | 235 MiB |
| User-mode Linux, 2,000 people | 1 | 354 to 1260 ms | 0 of 4 | 39 ms | 162 MiB |
| Same, data on a memory disk | 1 | 58 to 62 ms | 4 of 4 | 50 ms | 150 MiB |
| QEMU without KVM, 500 people | 2 | 273 to 503 ms | 0 of 4 | 139 ms | 628 MiB |

- gVisor is the one to use without KVM. Unless noted it uses the host's network stack (`GVISOR_NET=host`), which is faster and isolates less.
- Four threads also passed on the soak. That profile uses three relay lanes on two physical cores.
- User-mode Linux is fast, but its virtual disk stalls on every durable write. The memory disk only shows where the time goes. It loses data on a crash. The guest needs `io_uring` off, a multiprocessor kernel must use the `raw` network transport, and `clients.cpp` has to connect slowly.
- QEMU without KVM translates every instruction, so it says nothing about a real cloud VM.

Web servers in front of the relay, one thread, no VM:

| Front | p95 per burst | Core time per 100 ms | Peak memory |
| --- | ---: | ---: | ---: |
| None | 86 to 96 ms | 44 ms | 167 MiB |
| nginx, passing TLS through | 129 to 151 ms | 107 ms | 347 MiB |
| nginx, ending TLS | 193 to 200 ms | 110 ms | 600 MiB |
| nginx, HTTP proxy | 192 to 202 ms | 109 ms | 719 MiB |
| HAProxy, TCP | 218 to 236 ms | 118 ms | 549 MiB |
| HAProxy, HTTP | 299 to 334 ms | 114 ms | 567 MiB |
| nginx, ending TLS, two threads | 109 to 113 ms | 148 ms | 606 MiB |

None of them helps. Every message crosses the kernel's network path twice more, and that path is the main cost. Use a proxy on the same machine only for ordinary web pages. `BEHIND_PROXY=1` makes the relay speak plain WebSocket for such a setup and only works on a loopback address.

The runs in this file used two storage writers and, for the heavy and VM tests, a 4 ms `linger`. `heavy-serve.mjs` now defaults to one writer and no linger. Set `SHARDS=2 LINGER=4` to repeat them.

`linger` in the gateway waits a few milliseconds before a save so that edits arriving together share it. Without it, two threads with no VM passed 12 of 30 bursts later the same day, because half the rounds needed a second save. With 4 ms they passed 6 of 6 in a direct comparison and 6 of 6 in this suite. It is off by default and needs `gather`.

```sh
QEMU=1 ./tools.sh ~/.cache/blood-vm
./vms.sh ../results/vms ~/.cache/blood-vm
./vms.sh /tmp/one ~/.cache/blood-vm gvisor-four-threads
```

`tools.sh` works on Arch Linux. It downloads signed packages and gVisor into that folder, checks them and installs nothing. User-mode Linux runs only if a guest kernel is at `uml/linux` there. The tested one is Linux 7.3.11, `ARCH=um`, with `SMP`, `UML_NET_VECTOR` and `EXT4_FS`.

## Ten thousand people editing

`heavy.sh` runs a crowd in which everyone can edit over a single connection. There are 10,000 people in 361 rooms: one of 2,000, ten of 200, a hundred of 40 and 250 of 8. They are 20 ms away and make about 845 edits a second: 70% up to 400 bytes, 20% up to 4 KB, 8% up to 16 KB and 2% up to 60 KB. 500 people move a cursor ten times a second. A third of the way through, 3,000 people drop at once and come back. The server has 1 GB.

`crowd.cpp` checks every byte, the order in each room, that every edit is applied exactly once and that everyone in a room ends with the same history. Every run in the table passed those checks. Runs take 15 seconds and ranges cover the runs.

| Scenario | Runs | Core use | Small edits p95 | Edits over 4 KB p95 | Cursors p95 | Peak memory |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| One thread, nobody drops | 3 | 43 to 44% | 87 to 108 ms | 137 to 406 ms | 72 to 106 ms | 246 MiB |
| One thread | 3 | 51% | 88 to 110 ms | 179 to 460 ms | 72 to 95 ms | 278 MiB |
| Two threads | 3 | 64 to 66% | 84 to 102 ms | 192 to 503 ms | 75 to 93 ms | 300 MiB |
| Four threads | 3 | 78 to 91% | 84 to 101 ms | 163 to 368 ms | 71 to 83 ms | 281 MiB |
| Two threads, twice the edits | 2 | 102 to 104% | 190 to 227 ms | 513 to 632 ms | 122 to 123 ms | 349 MiB |
| Two threads, all 10,000 drop | 2 | 86 to 90% | 89 to 94 ms | 147 to 173 ms | 72 ms | 286 MiB |
| Two threads, worldwide with loss | 2 | 65 to 69% | 153 to 155 ms | 416 to 611 ms | 135 ms | 291 MiB |
| Two threads, 60 seconds | 1 | 58% | 91 ms | 269 ms | 77 ms | 400 MiB |

Core use is the sum over the reserved threads, so 100% is one busy thread. Idle memory with everyone connected is about 107 MiB: 95 for the gateway process and 25 for the relay, less what they share. Edit times cover people who are connected and up to date. Coming back and catching up takes 0.6 to 1 second at the median and up to 3.5 seconds when 3,000 people return, and up to 10 seconds when all 10,000 do.

What changed for this:

- The relay used to exit when an edit was larger than 6,000 bytes, which disconnected everyone. The gateway accepts 64 KB. Edits now go out in records of at most 16,000 bytes, and rooms take turns.
- Clients can send edits and catch-up requests over the relay connection. The relay passes them to the gateway (`attach` and `receive`), which applies the same checks as for a socket. The old way needs a second connection to the gateway for everyone who edits. A run with all 10,000 people connected to the gateway did not finish within its 50 second limit.
- Handshakes wait while there are edits to deliver. Without this, others saw delays of over a second when 3,000 people returned.
- One cipher state per thread is loaded with each connection's keys, instead of two states per connection. A room's log is freed once everyone has it. The relay fell from 43 to about 25 MiB in the light test, and its core time did not rise.

The table above used random data, before compression was added. The heavy crowd has not been run inside gVisor.

### Storage and connection setup beside delivery

Saves no longer block catch-up reads, and new connections are set up on their own low-priority thread. On one core this lowers small-edit delay but not the time to come back. See [Async](../../../../ASYNC.md).

### Returning without the gateway

The relay keeps each room's committed events for a minute, up to `PAST_MIB` (16 by default, 0 turns it off) across all rooms. A returning client asks for `/live?after=SEQ`, where `SEQ` is the last event it has. The relay answers `{"v":1,"op":"resumed","head":"N"}` and sends the events after it, or `{"v":1,"op":"missed"}` when it no longer has them all. The client then pulls from the saved log as before. Events are the same shared, compressed bytes everyone else got. See [Async](../../../../ASYNC.md) for results.

Returning clients are let in for at most 0.25 ms at a time while there are edits to deliver. A client that arrives before the relay has read its ticket from the gateway waits up to a second instead of being refused. This matters because connections are set up on their own thread, so the two can arrive in either order.

The browser SDK and the service client connect to the gateway and do not ask for a replay yet. Only the load generator does.

### With compression

The relay offers `permessage-deflate`, which browsers support. It compresses an event of 512 bytes or more once and sends the same bytes to everyone in the room who accepts them. Clients that do not offer it get plain frames.

`heavy.sh` now cuts its edits from the Markdown files in this repository. One edit in five is random data, standing in for images and other content that does not compress. Compressed and uncompressed runs alternate. Each cell reads uncompressed, then compressed.

| Scenario | Runs each | Relay traffic, MiB/s | Edits over 4 KB p95, ms | Small edits p95, ms | Core use |
| --- | ---: | ---: | ---: | ---: | ---: |
| One thread, nobody drops | 3 | 79 to 84, 48 to 50 | 142 to 170, 134 to 175 | 63 to 68, 64 to 67 | 44 to 45%, 46 to 47% |
| One thread | 3 | 77 to 94, 49 to 52 | 139 to 470, 111 to 266 | 67 to 107, 67 to 91 | 51 to 54%, 54 to 56% |
| Two threads | 3 | 81 to 94, 49 to 58 | 238 to 446, 139 to 196 | 93 to 105, 86 to 94 | 65 to 66%, 67 to 72% |
| Two threads, 60 seconds | 1 | 91, 51 | 423, 156 | 100, 88 | 59%, 61% |
| Two threads, all 10,000 drop | 1 | 71, 44 | 439, 168 | 106, 83 | 98%, 94% |
| Two threads, twice the edits | 2 | 147 to 159, 95 to 99 | 224 to 1150, 311 to 400 | 132 to 1116, 245 to 368 | 101 to 115%, 116 to 119% |
| Two threads, worldwide with loss | 2 | 81 to 99, 46 to 52 | 632 to 709, 483 to 669 | 173 to 300, 147 to 254 | 68 to 73%, 71 to 103% |

Traffic falls by about 40%. Core use does not fall: compressing, and unpacking what clients send, costs slightly more than the smaller sends save. Large edits still miss 100 ms at p95, and random data still goes out at full size. The last two rows vary too much between runs to show a gain in delay.

Each event is compressed on its own, so one person's text never affects the size of another's. Compressed messages from clients are unpacked up to the same limits as plain ones, and anything larger or damaged closes that connection only. Replies to one person, including catch-up pages, are not compressed. They hold base64, which compresses poorly, and there is nobody to share the work with.

`DEFLATE_LEVEL` sets the zlib level from 1 to 9. The default is 4 and 0 turns compression off. Building now needs `-lz`.

```sh
./heavy.sh ../results/compression
./heavy.sh /tmp/one one-thread
```

## Why it is faster

The kernel's TCP path took about 85% of the old relay's time, at 3 µs per send on a performance core and 7 µs on an efficiency core. Encryption was minor. `io_uring` did not help in a separate test.

- Each room has one bounded log and each connection has a cursor. A pass sends everything a peer is missing as one record. Under overload the relay merges the backlog, so the cost per event falls as the queue grows.
- OpenSSL performs the handshake. The connection then keeps only its traffic keys, which cuts relay memory from 276 MiB to about 25 MiB for 9,900 clients.
- Sends never block. A stalled reader keeps at most one partial record. It is dropped when it falls out of the room log of 256 events or 2 MiB (256 KiB when all logs together pass 64 MiB), or after 10 seconds without progress. It must then catch up from the durable log.
- Live messages such as cursors wait up to 40 ms and leave together. Set `LIVE_MS` to change this. Committed events are never held back. The 16 byte notice that confirms an edit already on screen waits up to a second for the room's next frame. Set `CONFIRM_MS` to change this.
- `gather` in the gateway lets writes that arrive during a commit share the next one. This cut commits per run from about 110 to 65. It is off by default.
- `relayed` in the gateway names topics whose events the edge delivers, so they are not sent twice.

## Run

```sh
./certify.sh ../results/instance
./certify.sh /tmp/one p-core
FANOUT=/path/to/fanout node --test fanout.test.mjs
TMPDIR=$HOME/.cache node early-crash.mjs /path/to/fanout 60 1
WORKERS=1 TMPDIR=$HOME/.cache node early-crash.mjs /path/to/fanout 30 1
```

The core numbers in `certify.sh` fit an Intel Core Ultra 5 125U, where 2 is a performance core and 5 an efficiency core. Run the tests with `LANES=3` as well, and, with `SANITIZED=1`, against builds with `-fsanitize=address,undefined` and `-fsanitize=thread`.

## Without saving

Off by default. `NO_SAVE` turns the relay into a complete server in one process, with no gateway, storage worker or disk. It checks tokens, orders edits, recognises repeats and lets people catch up, all from memory.

```sh
NO_SAVE=access.txt ./fanout cert.pem key.pem 8443 0.0.0.0
```

Each line of the access file is one token: `sha256(token) tenant user device room1,room2 expires read|write`, with the expiry in milliseconds since 1970. Send `SIGHUP` after changing it. People who lost access are disconnected. Browsers use the normal SDK with `early: true`.

- **A restart loses every room.** Clients then stop with `resync`, and your app has to start the room again.
- Memory grows with every edit. `ROOMS_MIB` caps all rooms together, 256 by default. One room can use a quarter of that, and one tenant half when there are several. Past a cap, edits are refused with `overload`.
- A room is forgotten after an hour with nobody in it, or `ROOM_IDLE_S`.
- `BEHIND_PROXY=1` turns encryption off and listens on loopback only.

## Security review

Reviewed in December 2026 by a second AI model that attacked a running copy. This is not a review by a person.

| Problem found | Now |
| --- | --- |
| One broken edit stopped every browser in a room for good | Browsers skip it |
| Removed or expired tokens still worked at the relay | They are disconnected, and refused afterwards |
| Idle connections used up every file descriptor | Unfinished connections are limited and the oldest dropped |
| One token could open enough connections to push others out | 16 connections per token |
| Members could send messages that looked like saved edits, or disconnect others with invalid text | Marked as live messages, and only the sender is disconnected |
| Floods of requests reached the gateway | Cut off in the relay |
| No-save mode: a request shorter than four bytes crashed the server, with no login | Refused like any other bad request |
| No-save mode: one tenant could use all the memory | Limited to half |

Each has a test. The no-save request parser also ran about 1.5 million fuzzed requests under the address checker without a failure. The review found no flaw in the relay's own TLS record code, but a person who knows cryptography should still check it before customers depend on it.

## Protocol

The parent process writes frames to the edge's standard input. Each has a little endian `u32` length, a type byte and a body.

| Type | Body |
| --- | --- |
| `G` | `u32` room, `u8` access, SHA-256 of the token, then optionally `u64` expiry in milliseconds since 1970 |
| `X` | SHA-256 of a token to revoke |
| `E` | `u32` room, `u8` WebSocket opcode, payload |
| `A` | `u64` connection, text to send to it |
| `K` | `u64` connection to close |

Access is a sum of 1 for live messages, 2 for requests and 4 when the room's `E` frames carry saved edits. A connection closes within seconds of its expiry. With `TUNNEL_FD` set, the edge writes frames of the same shape to that descriptor, each with a `u64` connection: `O` when a connection with access 2 opens, followed by its room and token hash, `T` for each text message it sends and `Q` when it closes. Its live messages reach the room with eight zero bytes in front, so they cannot pass for a saved edit, which `heavy-serve.mjs` prefixes with its sequence number.

Clients connect to `/live` with `Authorization: Bearer` or `?t=` in the address. Only clients allowed to write may send live messages, at up to 60 per second and 2 KiB each. `LANES` sets the number of threads.

## Limits

- Tokens in an address can end up in logs. Use short-lived ones.
- Replay covers the last minute only, see above. A client that was away longer must pull from the gateway.
- One token can hold 16 connections. One address can have a quarter of the connections that are still being set up, at most 1,024, or `SETUP_SHARE`. Raise it, and the file limit, if many people share one address.
- TLS key updates close the connection, as do 8 million records on one key.
- The record layer is new code built on OpenSSL's AES-GCM. Have a person review it before customers depend on it.
