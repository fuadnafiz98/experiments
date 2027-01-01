# A multiplayer game in Blood and in Rust

Does optimised Rust beat Blood on something harder than passing messages on? **Yes.** On 1 January 2027 Rust was ahead in every scene. The game's own code takes 18 to 24% longer in tuned Blood than in tuned Rust. Over the network that shrinks to 3 to 7% per tick, because most of the work is the kernel's. Both keep 4,000 players at 30 ticks a second on one core, and neither keeps 6,000.

## The game

An arena shooter with one authoritative server. Each tick it reads everyone's input, moves players, pushes apart those who overlap, flies bullets, and scores hits and respawns. Then it finds for every player the nearest 64 others in sight and sends only what changed about them, packed in as few bytes as possible. Everything is integers, so both servers must produce the same bytes. They do, in every build.

`blood/world.blood` and `rust/src/world.rs` are the same plain code, step by step. `fast.blood` and `fast.rs` are the same hand-tuned version of the costly part: AVX2 distances, a bitmap instead of a sort, and a fixed output page. `serve.blood` and `serve.rs` are the same io_uring server with one thread. `load.cpp` plays every player over TCP, decodes every frame and rejects any that makes no sense.

## Over the network

30 ticks a second, 150 ticks, three runs each in alternating order. The server has a fast core to itself and the players share eight others over loopback. A tick has 33.3 ms. "Spread" has about 25 others in sight, "crowd" the full 64. Own CPU is the server's code, all CPU includes the kernel. No frame was wrong or missing.

| World | Players | Server | Tick p50, ms | Tick p99, ms | Own CPU per tick, ms | All CPU per tick, ms | Late p50, ms | Shutdown, ms | Memory, MiB |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| spread | 2,000 | blood | 9.6 to 9.8 | 10.9 to 13.9 | 1.20 to 1.20 | 6.8 to 6.9 | 0.0 to 0.0 | 151 to 162 | 12.0 to 13.6 |
| spread | 2,000 | rust | 9.3 to 9.4 | 10.8 to 14.4 | 1.00 to 1.13 | 6.6 to 6.7 | 0.0 to 0.0 | 4 to 17 | 12.5 to 13.6 |
| spread | 4,000 | blood | 19.5 to 19.8 | 20.8 to 26.3 | 2.27 to 2.53 | 14.9 to 15.1 | 0.0 to 0.0 | 650 to 661 | 12.5 to 13.6 |
| spread | 4,000 | rust | 18.8 to 19.0 | 19.9 to 20.7 | 2.07 to 2.13 | 14.0 to 14.2 | 0.0 to 0.0 | 11 to 13 | 12.5 to 13.6 |
| spread | 6,000 | blood | 29.8 to 30.1 | 31.2 to 32.1 | 3.67 to 3.73 | 23.3 to 23.5 | 177.0 to 200.0 | 1524 to 1545 | 14.8 to 16.2 |
| spread | 6,000 | rust | 28.2 to 28.8 | 29.9 to 43.9 | 3.20 to 3.40 | 21.5 to 22.3 | 28.1 to 171.3 | 5 to 8 | 16.0 to 17.5 |
| spread | 8,000 | blood | 40.9 to 41.2 | 42.7 to 48.0 | 4.80 to 5.07 | 40.5 to 41.0 | 2200.5 to 2215.5 | 3320 to 3558 | 19.8 to 19.8 |
| spread | 8,000 | rust | 39.1 to 39.4 | 40.4 to 42.3 | 4.40 to 4.67 | 38.3 to 38.7 | 2037.7 to 2067.8 | 15 to 19 | 21.8 to 21.9 |
| crowd | 1,000 | blood | 5.5 to 5.6 | 7.5 to 8.5 | 1.13 to 1.33 | 3.9 to 3.9 | 0.0 to 0.0 | 39 to 47 | 13.6 to 13.6 |
| crowd | 1,000 | rust | 5.3 to 5.4 | 7.3 to 8.2 | 1.13 to 1.33 | 3.7 to 3.9 | 0.0 to 0.0 | 8 to 15 | 13.6 to 13.6 |
| crowd | 2,000 | blood | 11.8 to 11.8 | 13.1 to 18.1 | 2.80 to 3.07 | 8.9 to 9.2 | 0.0 to 0.0 | 154 to 160 | 13.6 to 13.6 |
| crowd | 2,000 | rust | 11.2 to 11.3 | 13.5 to 15.7 | 2.60 to 2.67 | 8.4 to 8.5 | 0.0 to 0.0 | 13 to 21 | 13.6 to 13.6 |
| crowd | 4,000 | blood | 24.7 to 25.8 | 26.4 to 27.6 | 6.07 to 7.53 | 19.9 to 21.1 | 0.0 to 0.0 | 652 to 669 | 17.4 to 17.5 |
| crowd | 4,000 | rust | 22.8 to 23.3 | 24.5 to 25.2 | 5.53 to 5.80 | 17.9 to 18.5 | 0.0 to 0.0 | 14 to 16 | 16.7 to 16.8 |

- **Late** is how far behind schedule a typical tick started. At 6,000 the median tick still fits, but ticks that do not put the server behind for good.
- **Shutdown** is CPU after the last tick. Blood's `Uring.close` gets slow with many connections. It does not touch play, but it delays a restart.

## The game alone

2,000 players, 200 ticks, five runs each in turn, no network. World 64 is spread and 23 is crowded. `sim` is the plain code and `fast` the tuned one. `rust-safe` keeps its bounds checks. `rust` is built without them. Blood always checks ordinary indexing. `pgo` builds are guided by a profile.

| World | Code | Build | Tick p50, µs | Tick p99, µs | Output |
| --- | --- | --- | ---: | ---: | --- |
| 64 | sim | blood | 1478 to 1499 | 1977 to 2087 | 1597fa38f51e93b6 |
| 64 | sim | rust-safe | 1234 to 1269 | 1685 to 1758 | 1597fa38f51e93b6 |
| 64 | sim | rust | 1139 to 1159 | 1634 to 1754 | 1597fa38f51e93b6 |
| 64 | fast | blood | 1286 to 1314 | 1645 to 1844 | 1597fa38f51e93b6 |
| 64 | fast | rust | 1091 to 1103 | 1283 to 1526 | 1597fa38f51e93b6 |
| 64 | fast | blood-pgo | 1268 to 1289 | 1572 to 1688 | 1597fa38f51e93b6 |
| 64 | fast | rust-pgo | 1053 to 1070 | 1308 to 1424 | 1597fa38f51e93b6 |
| 23 | sim | blood | 4648 to 4940 | 5316 to 5996 | 6713bd435faa08b4 |
| 23 | sim | rust-safe | 3806 to 3881 | 4499 to 4808 | 6713bd435faa08b4 |
| 23 | sim | rust | 3480 to 3521 | 4256 to 7407 | 6713bd435faa08b4 |
| 23 | fast | blood | 2959 to 3026 | 3372 to 3961 | 6713bd435faa08b4 |
| 23 | fast | rust | 2468 to 2906 | 2876 to 3234 | 6713bd435faa08b4 |
| 23 | fast | blood-pgo | 2951 to 2974 | 3468 to 3745 | 6713bd435faa08b4 |
| 23 | fast | rust-pgo | 2365 to 2824 | 2690 to 3387 | 6713bd435faa08b4 |

## What to take from it

- **Plain code:** Blood takes 29 to 34% longer than Rust without bounds checks, and 19 to 23% longer than ordinary safe Rust (medians).
- **Tuning matters more than the language here.** Tuned Blood beats plain Rust in a crowd. Spread out, it does not.
- **Raw pointers did not help Blood.** A version that read and wrote everything through `std.ffi.MutPtr` was up to 44% slower than the checked one, and was dropped.
- **What this is not:** one game on one laptop, one thread, written by one author who knows both only so well. It says nothing about safety, tooling or how quickly either is written.

Blood Sync itself uses Blood only for the storage worker, where the disk decides the speed. Its gateway is Node and its relay is C++. Being fast against other sync systems is a result of that design, not evidence that Blood is faster than Rust.

## Run it

Linux x86-64 with AVX2 and io_uring, and at least 12 cores for the pinning in `race.py`.

```sh
./build.sh ~/.cache/arena
python3 race.py ~/.cache/arena 3 > ../results/game/race.jsonl
./rules.sh ~/.cache/arena 5 > ../results/game/rules.jsonl
python3 report.py
```
