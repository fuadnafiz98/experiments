# A multiplayer game in Blood and in Rust

Does optimised Rust beat Blood on something harder than passing messages on? **Yes, by a little, once both are tuned.** Measured on 1 January 2027, medians:

| Blood takes longer than | Plain code | Tuned code | Whole server, per tick |
| --- | ---: | ---: | ---: |
| Rust without bounds checks | 33 to 39% | 5 to 6% | 2 to 3% |
| Rust with bounds checks, as in Blood | 21 to 25% | level (2% slower spread out, 1% faster in a crowd) | 0 to 3% |

On one core all of them keep 4,000 players at 30 ticks a second. At 6,000 both Rust servers stay on schedule and Blood falls 40 to 60 ms behind.

## The game

An arena shooter with one authoritative server. Each tick it reads everyone's input, moves players, pushes apart those who overlap, flies bullets, and scores hits and respawns. Then it finds for every player the nearest 64 others in sight and sends only what changed about them, packed in as few bytes as possible. Everything is integers, so both servers must produce the same bytes. They do, in every build.

`blood/world.blood` and `rust/src/world.rs` are the same plain code, step by step. The costly part, what each player sees, also has a hand-tuned version, found in two rounds. It packs what every player looks like into one word a tick, measures distances with AVX2, and compares who is seen now with who was seen before in two bitmaps:

- `blood/fast.blood` is written so that the compiler can prove most bounds checks away: loops over slices cut to size, and fixed arrays whose index cannot pass the end.
- `rust/src/safe.rs` is the same in Rust with every index checked. Only the vector instructions are `unsafe`.
- `rust/src/fast.rs` is the same through raw pointers, without checks.

`serve.blood` and `serve.rs` are the same io_uring server with one thread. `load.cpp` plays every player over TCP, decodes every frame and rejects any that makes no sense.

## Over the network

30 ticks a second, 150 ticks, three runs each in alternating order. The server has a fast core to itself and the players share eight others over loopback. A tick has 33.3 ms. "Spread" has about 25 others in sight, "crowd" the full 64. Own CPU is the server's code, all CPU includes the kernel. No frame was wrong or missing.

| World | Players | Server | Tick p50, ms | Tick p99, ms | Own CPU per tick, ms | All CPU per tick, ms | Late p50, ms | Shutdown, ms | Memory, MiB |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| spread | 2,000 | blood | 9.2 to 9.3 | 10.1 to 13.3 | 0.73 to 0.73 | 6.3 to 6.6 | 0.0 to 0.0 | 153 to 160 | 12.0 to 12.6 |
| spread | 2,000 | rust-safe | 9.0 to 9.1 | 10.1 to 13.2 | 0.93 to 0.93 | 6.3 to 6.5 | 0.0 to 0.0 | 6 to 15 | 12.4 to 12.6 |
| spread | 2,000 | rust | 8.9 to 9.0 | 10.1 to 11.5 | 0.67 to 0.87 | 6.1 to 6.2 | 0.0 to 0.0 | 7 to 15 | 12.6 to 12.6 |
| spread | 4,000 | blood | 18.7 to 18.9 | 19.6 to 27.5 | 1.67 to 1.87 | 14.1 to 14.7 | 0.0 to 0.0 | 649 to 657 | 12.6 to 12.6 |
| spread | 4,000 | rust-safe | 18.2 to 18.4 | 19.1 to 26.5 | 1.47 to 1.60 | 13.5 to 13.8 | 0.0 to 0.0 | 7 to 18 | 12.6 to 12.6 |
| spread | 4,000 | rust | 18.2 to 18.3 | 21.1 to 27.1 | 1.53 to 1.60 | 13.3 to 14.4 | 0.0 to 0.0 | 9 to 20 | 12.6 to 12.6 |
| spread | 6,000 | blood | 28.2 to 28.5 | 29.8 to 30.2 | 2.27 to 2.40 | 21.5 to 21.8 | 40.5 to 61.6 | 1504 to 1562 | 13.8 to 17.1 |
| spread | 6,000 | rust-safe | 27.5 to 27.6 | 28.1 to 29.0 | 2.27 to 2.40 | 20.4 to 20.6 | 0.0 to 0.0 | 8 to 11 | 12.6 to 14.0 |
| spread | 6,000 | rust | 27.3 to 27.5 | 28.2 to 28.9 | 2.27 to 2.40 | 20.2 to 20.5 | 0.0 to 0.0 | 5 to 11 | 12.6 to 12.7 |
| crowd | 1,000 | blood | 5.1 to 5.2 | 6.6 to 8.1 | 0.93 to 1.00 | 3.5 to 3.7 | 0.0 to 0.0 | 40 to 46 | 12.6 to 12.6 |
| crowd | 1,000 | rust-safe | 5.1 to 5.2 | 7.7 to 8.2 | 1.00 to 1.27 | 3.6 to 3.7 | 0.0 to 0.0 | 11 to 17 | 12.6 to 12.6 |
| crowd | 1,000 | rust | 5.0 to 5.1 | 5.9 to 8.2 | 1.00 to 1.07 | 3.5 to 3.6 | 0.0 to 0.0 | 9 to 16 | 12.6 to 12.6 |
| crowd | 2,000 | blood | 10.9 to 11.0 | 12.0 to 16.6 | 2.00 to 2.20 | 8.1 to 8.5 | 0.0 to 0.0 | 155 to 167 | 12.6 to 12.6 |
| crowd | 2,000 | rust-safe | 10.9 to 10.9 | 12.0 to 12.9 | 2.27 to 2.27 | 8.1 to 8.2 | 0.0 to 0.0 | 7 to 13 | 12.6 to 12.6 |
| crowd | 2,000 | rust | 10.5 to 10.7 | 12.1 to 16.8 | 2.13 to 2.33 | 7.9 to 8.1 | 0.0 to 0.0 | 6 to 14 | 12.6 to 12.6 |
| crowd | 4,000 | blood | 22.4 to 22.6 | 23.8 to 27.2 | 4.13 to 4.27 | 17.6 to 17.7 | 0.0 to 0.0 | 655 to 675 | 12.6 to 14.1 |
| crowd | 4,000 | rust-safe | 22.1 to 22.4 | 24.3 to 34.5 | 4.73 to 5.07 | 17.3 to 17.8 | 0.0 to 0.0 | 7 to 14 | 12.6 to 13.4 |
| crowd | 4,000 | rust | 21.7 to 22.1 | 23.5 to 32.7 | 4.33 to 4.67 | 16.8 to 17.6 | 0.0 to 0.0 | 7 to 11 | 12.6 to 13.4 |

- **Late** is how far behind schedule a typical tick started. At 6,000 Blood's tick usually fits, but work between ticks and the odd slow one put it behind. The extra time is mostly in the kernel, and why was not found.
- **Shutdown** is CPU after the last tick. Blood's `Uring.close` gets slow with many connections. It does not touch play, but it delays a restart.

## The game alone

2,000 players, 200 ticks, five runs each in turn, no network. World 64 is spread and 23 is crowded. `sim` is the plain code and `fast` the tuned one. `rust-safe` keeps its bounds checks, `rust` is built without them, and Blood always checks ordinary indexing. `pgo` builds are guided by a profile.

| World | Code | Build | Tick p50, µs | Tick p99, µs | Output |
| --- | --- | --- | ---: | ---: | --- |
| 64 | sim | blood | 1512 to 1529 | 1800 to 2487 | 1597fa38f51e93b6 |
| 64 | sim | rust-safe | 1241 to 1252 | 1707 to 1834 | 1597fa38f51e93b6 |
| 64 | sim | rust | 1135 to 1147 | 1650 to 1878 | 1597fa38f51e93b6 |
| 64 | fast | blood | 840 to 850 | 916 to 1037 | 1597fa38f51e93b6 |
| 64 | fast | rust-safe | 829 to 844 | 952 to 1036 | 1597fa38f51e93b6 |
| 64 | fast | rust | 788 to 825 | 842 to 1110 | 1597fa38f51e93b6 |
| 64 | fast | blood-pgo | 820 to 876 | 945 to 1425 | 1597fa38f51e93b6 |
| 64 | fast | rust-pgo | 758 to 792 | 888 to 939 | 1597fa38f51e93b6 |
| 23 | sim | blood | 4751 to 4833 | 5432 to 5586 | 6713bd435faa08b4 |
| 23 | sim | rust-safe | 3799 to 3916 | 4729 to 4919 | 6713bd435faa08b4 |
| 23 | sim | rust | 3434 to 3477 | 4178 to 4359 | 6713bd435faa08b4 |
| 23 | fast | blood | 2072 to 2158 | 2354 to 3158 | 6713bd435faa08b4 |
| 23 | fast | rust-safe | 2094 to 2206 | 2255 to 3037 | 6713bd435faa08b4 |
| 23 | fast | rust | 1977 to 2080 | 2226 to 2329 | 6713bd435faa08b4 |
| 23 | fast | blood-pgo | 2044 to 2058 | 2275 to 2632 | 6713bd435faa08b4 |
| 23 | fast | rust-pgo | 1945 to 2038 | 2157 to 2365 | 6713bd435faa08b4 |

## What to take from it

- **The gap is bounds checks.** With the check branches stripped from Blood's compiler output, as an experiment and not a usable build, the tuned version ran as fast as unchecked Rust. In plain code safe Rust is still well ahead, and how the compiler removes checks is the likely reason.
- **Tuning matters more than the language.** The second round made tuned Blood about 30% faster and tuned Rust 20 to 28%. Plain code in either language is far behind tuned code in the other.
- **Guided profiles** leave Blood 4 to 7% behind.
- **Several cores** did not change the answer. In a prototype that is not in this folder, Blood's parallel loop lost to a hand-written Rust thread pool on 2 and 8 threads and tied on 10.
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
