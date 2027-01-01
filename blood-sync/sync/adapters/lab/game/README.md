# A multiplayer game in Blood and in Rust

Does optimised Rust beat Blood on something harder than passing messages on? **Yes, by a little, once both are tuned.** Measured on 1 January 2027, medians:

| Blood takes longer than | Plain code | Tuned code | Whole server, per tick |
| --- | ---: | ---: | ---: |
| Rust without bounds checks | 33 to 39% | 4 to 6% | 3 to 5% |
| Rust with bounds checks, as in Blood | 20 to 27% | level (1% slower spread out, 2% faster in a crowd) | 0 to 5% |

On one core all of them keep 4,000 players at 30 ticks a second. 6,000 is the edge for all of them, and at 6,600 all fall about 200 ms behind in five seconds.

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
| spread | 2,000 | blood | 9.3 to 9.4 | 10.1 to 13.6 | 0.53 to 0.80 | 6.3 to 6.5 | 0.0 to 0.0 | 155 to 175 | 12.0 to 12.7 |
| spread | 2,000 | rust-safe | 8.9 to 9.1 | 10.1 to 12.2 | 0.73 to 0.93 | 6.2 to 6.3 | 0.0 to 0.0 | 5 to 14 | 12.4 to 12.7 |
| spread | 2,000 | rust | 9.0 to 9.0 | 11.0 to 12.7 | 0.80 to 0.93 | 6.1 to 6.4 | 0.0 to 0.0 | 4 to 10 | 12.6 to 12.7 |
| spread | 4,000 | blood | 18.7 to 18.9 | 20.5 to 27.9 | 1.27 to 1.53 | 13.2 to 14.0 | 0.0 to 0.0 | 721 to 734 | 12.7 to 12.7 |
| spread | 4,000 | rust-safe | 18.2 to 18.4 | 19.1 to 25.8 | 1.60 to 1.80 | 13.3 to 13.7 | 0.0 to 0.0 | 6 to 13 | 12.7 to 12.7 |
| spread | 4,000 | rust | 18.1 to 18.3 | 19.4 to 19.9 | 1.40 to 1.60 | 13.1 to 13.5 | 0.0 to 0.0 | 2 to 17 | 12.7 to 12.7 |
| spread | 6,000 | blood | 28.3 to 30.9 | 29.2 to 41.1 | 2.07 to 2.27 | 20.1 to 26.1 | 0.0 to 620.4 | 1773 to 1808 | 15.9 to 17.6 |
| spread | 6,000 | rust-safe | 27.3 to 28.3 | 28.1 to 40.8 | 2.33 to 2.40 | 20.3 to 24.3 | 0.0 to 6.4 | 10 to 17 | 12.7 to 14.1 |
| spread | 6,000 | rust | 27.1 to 27.4 | 28.3 to 29.4 | 2.20 to 2.33 | 20.1 to 20.3 | 0.0 to 0.0 | 7 to 12 | 12.7 to 14.1 |
| spread | 6,600 | blood | 31.2 to 31.4 | 32.0 to 34.2 | 2.40 to 2.47 | 22.3 to 22.4 | 206.2 to 210.0 | 2210 to 2345 | 14.6 to 17.9 |
| spread | 6,600 | rust-safe | 30.1 to 30.2 | 31.3 to 32.2 | 2.53 to 2.60 | 22.5 to 22.5 | 199.5 to 204.0 | 10 to 18 | 13.5 to 15.1 |
| spread | 6,600 | rust | 30.0 to 30.2 | 31.1 to 31.3 | 2.40 to 2.53 | 22.3 to 22.5 | 174.0 to 211.8 | 8 to 13 | 13.6 to 15.1 |
| crowd | 1,000 | blood | 5.2 to 5.2 | 7.7 to 8.3 | 0.80 to 0.93 | 3.5 to 3.7 | 0.0 to 0.0 | 40 to 47 | 12.7 to 12.7 |
| crowd | 1,000 | rust-safe | 5.1 to 5.2 | 8.1 to 8.4 | 1.00 to 1.13 | 3.6 to 3.6 | 0.0 to 0.0 | 11 to 19 | 12.7 to 12.7 |
| crowd | 1,000 | rust | 4.9 to 5.1 | 6.6 to 7.0 | 0.93 to 1.00 | 3.3 to 3.5 | 0.0 to 0.0 | 7 to 14 | 12.7 to 12.7 |
| crowd | 2,000 | blood | 10.8 to 11.0 | 12.1 to 13.8 | 1.53 to 1.67 | 7.8 to 7.9 | 0.0 to 0.0 | 161 to 168 | 12.7 to 12.7 |
| crowd | 2,000 | rust-safe | 10.8 to 11.3 | 12.1 to 16.2 | 2.33 to 2.93 | 8.1 to 8.7 | 0.0 to 0.0 | 6 to 11 | 12.7 to 12.7 |
| crowd | 2,000 | rust | 10.5 to 10.7 | 13.4 to 16.4 | 2.20 to 2.27 | 7.9 to 8.4 | 0.0 to 0.0 | 5 to 18 | 12.7 to 12.7 |
| crowd | 4,000 | blood | 22.3 to 22.7 | 23.6 to 27.1 | 3.53 to 3.80 | 16.6 to 16.9 | 0.0 to 0.0 | 715 to 735 | 12.7 to 14.1 |
| crowd | 4,000 | rust-safe | 22.0 to 22.5 | 27.1 to 30.9 | 4.87 to 5.53 | 17.1 to 17.5 | 0.0 to 0.0 | 11 to 14 | 12.7 to 13.4 |
| crowd | 4,000 | rust | 21.6 to 21.9 | 22.7 to 32.1 | 4.40 to 4.67 | 16.5 to 16.9 | 0.0 to 0.0 | 3 to 15 | 12.7 to 13.3 |

- **Tick and CPU** are not quite the same thing. Blood's tick includes emptying the ring's queue while it sends, which Rust does between ticks. All CPU per tick is within 2% of unchecked Rust in every scene but the smallest crowd, where it is 8% more.
- **Late** is how far behind schedule a typical tick started.
- **At 6,000** a tick leaves about 5 ms spare. In 11 runs each, counting eight more in [`race-6000.jsonl`](../results/game/race-6000.jsonl), the median tick started more than 100 ms late twice with Blood, once with Rust and never with safe Rust. Those runs spent up to 30% more time in the kernel, and the cause was not found. In the other runs it was at most 4 ms late with Blood and 32 ms with either Rust.
- **Shutdown** is CPU after the last tick. Blood's `Uring.close` gets slow with many connections. It does not touch play, but it delays a restart.

### Why Blood fell behind at 6,000

It used to fall 7 to 60 ms behind at 6,000 in every run while Rust did not. Blood's `std.sys.Uring` has a fixed completion queue of 2,048 entries. A tick finished 6,000 sends before the server looked at that queue, so it overflowed and the kernel had to keep the rest aside, and about 1,240 receives a tick failed for lack of a buffer. Rust given a queue of 2,048 behaved the same, to the same number of failed receives. Blood's timer, which also fires on any other event, made no difference when tried in Rust.

`serve.blood` now empties the queue after every 256 players. That took kernel time at 6,000 from about 19 to 18 ms a tick, as in Rust. The same change did not help Rust, whose queue has 8,192 entries, so `serve.rs` does without it. Anyone using `std.sys.Uring` with thousands of connections should do the same.

## The game alone

2,000 players, 200 ticks, five runs each in turn, no network. World 64 is spread and 23 is crowded. `sim` is the plain code and `fast` the tuned one. `rust-safe` keeps its bounds checks, `rust` is built without them, and Blood always checks ordinary indexing. `pgo` builds are guided by a profile.

| World | Code | Build | Tick p50, µs | Tick p99, µs | Output |
| --- | --- | --- | ---: | ---: | --- |
| 64 | sim | blood | 1514 to 1562 | 1780 to 2150 | 1597fa38f51e93b6 |
| 64 | sim | rust-safe | 1251 to 1299 | 1714 to 1950 | 1597fa38f51e93b6 |
| 64 | sim | rust | 1141 to 1194 | 1636 to 2631 | 1597fa38f51e93b6 |
| 64 | fast | blood | 841 to 863 | 992 to 1149 | 1597fa38f51e93b6 |
| 64 | fast | rust-safe | 826 to 843 | 969 to 1112 | 1597fa38f51e93b6 |
| 64 | fast | rust | 794 to 814 | 924 to 2803 | 1597fa38f51e93b6 |
| 64 | fast | blood-pgo | 827 to 852 | 951 to 2200 | 1597fa38f51e93b6 |
| 64 | fast | rust-pgo | 766 to 801 | 906 to 961 | 1597fa38f51e93b6 |
| 23 | sim | blood | 4741 to 5038 | 5314 to 6016 | 6713bd435faa08b4 |
| 23 | sim | rust-safe | 3766 to 3856 | 4738 to 4936 | 6713bd435faa08b4 |
| 23 | sim | rust | 3455 to 3480 | 4274 to 4714 | 6713bd435faa08b4 |
| 23 | fast | blood | 2066 to 2091 | 2367 to 2708 | 6713bd435faa08b4 |
| 23 | fast | rust-safe | 2098 to 2135 | 2397 to 2614 | 6713bd435faa08b4 |
| 23 | fast | rust | 1965 to 2007 | 2211 to 2420 | 6713bd435faa08b4 |
| 23 | fast | blood-pgo | 2028 to 2374 | 2316 to 2849 | 6713bd435faa08b4 |
| 23 | fast | rust-pgo | 1939 to 1958 | 2172 to 2553 | 6713bd435faa08b4 |

## What to take from it

- **The gap is bounds checks.** With the check branches stripped from Blood's compiler output, as an experiment and not a usable build, the tuned version ran as fast as unchecked Rust. In plain code safe Rust is still well ahead, and how the compiler removes checks is the likely reason.
- **Tuning matters more than the language.** The second round made tuned Blood about 30% faster and tuned Rust 20 to 28%. Plain code in either language is far behind tuned code in the other.
- **Guided profiles** leave Blood 5 to 8% behind.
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
