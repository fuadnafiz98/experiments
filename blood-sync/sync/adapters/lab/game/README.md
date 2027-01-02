# A multiplayer game in Blood and in Rust

Does optimised Rust beat Blood on something harder than passing messages on? Optimised means safe here: the Rust program forbids `unsafe`. **In plain code yes, clearly. Once both are tuned it is level in the game itself, and Rust is 1 to 3% ahead as a whole server.** Measured on 1 and 2 January 2027, medians of five runs:

| | Blood takes longer than safe Rust by |
| --- | ---: |
| Plain code | 23 to 27% |
| Tuned code | 0 to 1% |
| Tuned code, compiled with a profile | level (1% slower spread out, 2% faster in a crowd) |
| Whole server, per tick | 1 to 3% |
| Whole server, CPU | 1 to 4% |
| Whole server, memory | 0.6 to 0.7 MiB more, 10.1 against 9.4 with 6,000 players |

On one core both keep 6,000 players at 30 ticks a second, and get back on schedule after being stopped for 100 ms. 6,600 is the edge for both.

## The game

An arena shooter with one authoritative server. Each tick it reads everyone's input, moves players, pushes apart those who overlap, flies bullets, and scores hits and respawns. Then it finds for every player the nearest 64 others in sight and sends only what changed about them, packed in as few bytes as possible. Everything is integers, so both servers must produce the same bytes. They do, in every build.

`world.blood` and `world.rs` are the plain rules. The costly part, what each player sees, also has a hand-tuned version in `fast.blood` and `fast.rs`. It packs what every player looks like into one word a tick, measures distances eight at a time, and compares who is seen now with who was seen before in two bitmaps. Both are written so that the compiler can prove most bounds checks away: loops over slices cut to size, and fixed arrays whose index cannot pass the end.

`serve.blood` and `serve.rs` are the same server: one thread and plain non-blocking sockets. `load.cpp` plays every player over TCP, decodes every frame and rejects any that makes no sense.

**About `unsafe`:** `main.rs` has `#![forbid(unsafe_code)]`, so none can be added. Rust's standard library and the two crates it uses, `wide` for vectors and `socket2` for one socket option, contain some of their own. Blood needs its `Ffi` capability for the same socket option.

## Over the network

30 ticks a second, 150 ticks, five runs each in alternating order. The server has a fast core to itself and the players share eight others over loopback. A tick has 33.3 ms. "Spread" has about 25 others in sight, "crowd" the full 64. In "frozen" the server is stopped for 100 ms after a second. Own CPU is the server's code, all CPU includes its time in the kernel but not the kernel's interrupt work. No frame was wrong, missing or skipped.

| World | Players | Server | Tick p50, ms | Tick p99, ms | Own CPU per tick, ms | All CPU per tick, ms | Late p50, ms | Late p99, ms | Shutdown, ms | Memory, MiB |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| spread | 2,000 | blood | 9.2 to 9.6 | 11.9 to 14.5 | 0.87 to 1.07 | 6.4 to 6.9 | 0.1 to 0.1 | 0.1 to 0.3 | 7 to 20 | 5.2 to 5.2 |
| spread | 2,000 | rust | 8.9 to 9.4 | 10.8 to 14.8 | 0.67 to 0.93 | 6.3 to 6.5 | 0.1 to 0.1 | 0.1 to 0.6 | 9 to 19 | 4.5 to 4.6 |
| spread | 4,000 | blood | 19.1 to 19.5 | 25.7 to 28.0 | 1.93 to 2.13 | 13.3 to 13.7 | 0.1 to 0.1 | 0.1 to 1.5 | 13 to 29 | 7.6 to 7.6 |
| spread | 4,000 | rust | 18.7 to 19.1 | 23.3 to 32.8 | 1.73 to 1.93 | 12.9 to 13.9 | 0.1 to 0.1 | 0.1 to 1.0 | 13 to 27 | 7.0 to 7.1 |
| spread | 6,000 | blood | 29.2 to 29.8 | 35.2 to 40.6 | 2.87 to 3.13 | 20.2 to 20.7 | 0.1 to 0.1 | 1.9 to 10.9 | 23 to 35 | 10.0 to 10.1 |
| spread | 6,000 | rust | 28.3 to 29.5 | 35.1 to 43.5 | 2.47 to 2.87 | 19.4 to 20.7 | 0.1 to 0.1 | 1.9 to 42.5 | 20 to 30 | 9.4 to 9.5 |
| spread | 6,600 | blood | 31.8 to 33.8 | 39.1 to 45.7 | 3.20 to 3.47 | 22.1 to 24.3 | 0.1 to 103.1 | 7.5 to 283.3 | 21 to 30 | 10.8 to 10.8 |
| spread | 6,600 | rust | 31.1 to 32.3 | 35.4 to 41.3 | 2.73 to 3.00 | 21.1 to 22.4 | 0.1 to 23.2 | 6.5 to 52.2 | 24 to 37 | 10.1 to 10.2 |
| frozen | 6,000 | blood | 29.0 to 30.1 | 36.1 to 50.4 | 2.87 to 3.20 | 20.0 to 21.3 | 0.1 to 0.8 | 94.2 to 97.0 | 19 to 32 | 10.0 to 10.1 |
| frozen | 6,000 | rust | 28.4 to 29.6 | 35.4 to 45.5 | 2.40 to 2.73 | 19.5 to 20.6 | 0.1 to 0.1 | 94.1 to 103.8 | 26 to 27 | 9.4 to 9.5 |
| crowd | 1,000 | blood | 5.5 to 5.6 | 6.5 to 7.9 | 0.93 to 1.07 | 3.9 to 4.1 | 0.1 to 0.2 | 0.3 to 0.7 | 14 to 20 | 3.9 to 3.9 |
| crowd | 1,000 | rust | 5.2 to 5.5 | 6.8 to 9.0 | 0.87 to 1.00 | 3.9 to 4.1 | 0.1 to 0.3 | 0.4 to 1.0 | 6 to 15 | 3.3 to 3.4 |
| crowd | 2,000 | blood | 11.4 to 11.6 | 12.6 to 19.6 | 2.20 to 2.40 | 8.3 to 8.7 | 0.1 to 0.1 | 0.1 to 0.7 | 9 to 22 | 5.1 to 5.1 |
| crowd | 2,000 | rust | 11.1 to 11.4 | 14.1 to 19.7 | 2.00 to 2.27 | 8.2 to 8.6 | 0.1 to 0.1 | 0.3 to 0.7 | 8 to 18 | 4.5 to 4.5 |
| crowd | 4,000 | blood | 23.3 to 23.8 | 26.8 to 31.9 | 4.67 to 5.07 | 17.1 to 17.9 | 0.1 to 0.1 | 0.1 to 0.2 | 23 to 27 | 7.5 to 7.5 |
| crowd | 4,000 | rust | 22.6 to 23.3 | 28.4 to 29.4 | 4.27 to 4.47 | 16.7 to 17.3 | 0.1 to 0.1 | 0.1 to 0.2 | 18 to 28 | 6.9 to 6.9 |

- **Late** is how far behind schedule a tick started.
- **Shutdown** is CPU after the last tick.
- **Memory** is the peak the kernel counted for the server. Earlier tables used `ru_maxrss`, which starts at the size of the Python script that launches the server, about 12 MiB, and so hid how small the servers were.
- These numbers do not compare with the ones here before. The players used to be woken for every frame, about 5,000 times a tick, and the server paid for it, which it would not over a network. They now look once a millisecond.

### Where the memory went

With 6,000 players Blood used 19.8 MiB and Rust 11.3. In single runs, step by step:

| Change | Blood, MiB | Rust, MiB |
| --- | ---: | ---: |
| Before | 19.8 | 11.3 |
| One receive buffer for everyone instead of 1 KB each. Rust had this already | 13.6 to 15.5 | |
| What each player knows is allocated once at its full size, not grown by doubling. Rust had this already | 12.4 | |
| One send buffer for everyone. A player keeps only what did not fit | 10.1 | 9.4 |

The 0.6 MiB that is left does not grow with the players. Half of it is the larger program file.

### Why both fell behind at 6,000

A tick normally took about 28 ms. Now and then one disturbance pushed it past 40, and then every tick took about 42 and the server never caught up. Linux sends "I got your input" along with the next frame, for free, as long as that frame leaves within 40 ms. After that it acknowledges nearly every player's input on its own, about 13 ms of extra work a tick, which keeps the tick above 40.

Both servers now set `TCP_QUICKACK` to 0 on every connection after a tick that came more than 36 ms after the last, which makes Linux go back to the free way. Stopping a server for 100 ms shows it: without this both were about 450 ms late for a typical tick in three runs of three, with it 0.1 ms in three of three.

An earlier version used io_uring in both. Blood's `std.sys.Uring` has a fixed completion queue of 2,048 entries, which overflowed at 6,000 players and made Blood trip over this more often. Its `close` was slow with thousands of connections too. Plain sockets cost the same CPU and have neither problem.

## The game alone

2,000 players, 200 ticks, five runs each in turn, no network. World 64 is spread and 23 is crowded. `sim` is the plain code and `fast` the tuned one. `pgo` builds are guided by a profile.

| World | Code | Build | Tick p50, µs | Tick p99, µs | Output |
| --- | --- | --- | ---: | ---: | --- |
| 64 | sim | blood | 1516 to 1542 | 1872 to 2091 | 1597fa38f51e93b6 |
| 64 | sim | rust | 1231 to 1246 | 1717 to 1788 | 1597fa38f51e93b6 |
| 64 | fast | blood | 834 to 850 | 907 to 1087 | 1597fa38f51e93b6 |
| 64 | fast | rust | 829 to 846 | 946 to 1284 | 1597fa38f51e93b6 |
| 64 | fast | blood-pgo | 822 to 833 | 975 to 1061 | 1597fa38f51e93b6 |
| 64 | fast | rust-pgo | 811 to 836 | 940 to 1202 | 1597fa38f51e93b6 |
| 23 | sim | blood | 4742 to 4773 | 5309 to 6392 | 6713bd435faa08b4 |
| 23 | sim | rust | 3737 to 3790 | 4474 to 5009 | 6713bd435faa08b4 |
| 23 | fast | blood | 2066 to 2076 | 2307 to 2469 | 6713bd435faa08b4 |
| 23 | fast | rust | 2060 to 2075 | 2331 to 2707 | 6713bd435faa08b4 |
| 23 | fast | blood-pgo | 2031 to 2087 | 2248 to 2490 | 6713bd435faa08b4 |
| 23 | fast | rust-pgo | 2046 to 2538 | 2282 to 2905 | 6713bd435faa08b4 |

## What to take from it

- **Tuning matters more than the language.** Plain code in either is far behind tuned code in the other.
- **Rust gets there with less work.** Its plain code is well ahead. How the compiler removes bounds checks is the likely reason.
- **What this is not:** one game on one laptop, one thread, written by one author who knows both only so well. It says nothing about tooling or how quickly either is written.

Blood Sync itself uses Blood only for the storage worker, where the disk decides the speed. Its gateway is Node and its relay is C++. Being fast against other sync systems is a result of that design, not evidence that Blood is faster than Rust.

## Run it

Linux x86-64 with AVX2, and at least 12 cores for the pinning in `race.py`.

```sh
./build.sh ~/.cache/arena
python3 race.py ~/.cache/arena 5 > ../results/game/race.jsonl
./rules.sh ~/.cache/arena 5 > ../results/game/rules.jsonl
python3 report.py
```
