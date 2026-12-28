# Reader processes: measurement and decision (P45)

Decision: **the threshold is not met, so a pool of reader processes is proposed as a round of its own.** It is not built. It needs the owner's approval, because it ends the "one process" model.

- The plan closes the question if four clients get at least 1.5 times the answers per second of one client on all five shapes. Three of the five (`newest_in34`, `bm25_word`, `bm25_sentence_in34`) stayed between 0.60 and 1.14 times in all three sweeps, at every query limit, also while a processor core was free. `group_person_in34` and `ann_10` can pass 1.5.
- The collapse of the old release is gone. Four overlapping clients used to get 0.7 answers per second for `newest_in34` at the default limit; they now get about 130. What is left is a ceiling of about one core, not a loss.
- A prototype with four readers gave 1.7 to 2.3 times the answers of the threads on those three shapes, with other programs using about two of the four cores.
- **The plan's target for the pool, four clients at 2.5 times one client on every shape, was not reached.** With about three cores free, four readers came to 2.45 to 2.58 times on four of the five shapes, with single rounds between 1.9 and 3.1, and to 1.83 times on `newest_in34`. There a core stayed idle, so more cores should not help much. The owner has to say whether the pool is still wanted if `newest_in34` misses the target.
- `REEF_MAX_CONCURRENT_QUERIES` stays at 8. No other value is better on all shapes.

## Conditions, and how far to trust the numbers

Four cores, Python 3.12.3, SQLite 3.45.1, numpy 2.3.5, `OPENBLAS_NUM_THREADS=1`, corpus `chat` at full size, clients on the same machine. The plan asks for an idle host. There was none: other programs used 1.1 to 1.9 cores (medians of the three sweeps), and the load average was 1.9 to 5.6.

**The runs do not agree.** Of the 80 cells of the sweep, 31 lie within 15 percent over three runs and 49 do not. A repetition on the later tree was stopped after one and a half sweeps because the load average had passed 13. (Under that load ratios scatter more: one of its pairs has `newest_in34` at 1.75, others have the text shapes at 0.6.) So the absolute rates below are rough. The decision rests on two things that depend little on the load: the ratios of cells in which a core stayed free, and CPU time per answer.

The three sweeps and the paired runs used the tree after P44. The stopped repetition, the runs with three free cores and the checks of the prototype used commit `6eb7559`, which has P41 and P42 as well.

Scripts, prototype and raw results are in [`reader-processes/`](reader-processes/). To repeat a run, apply `prototype.patch` to a copy of that commit and seed `full.db` and `small.db` as [the baseline](../baseline/run.sh) does. Then run in the copy, with `PYTHONPATH=.:<this directory>`:

| Command | Writes | Tables below |
| --- | --- | --- |
| `cells.py full.db sweep-1.json` (needs no patch) | `sweep-1` to `-3`, and `sweep-later-1` and `-2` of the stopped repetition | The sweep, Was it the other load? |
| `paired.py full.db paired.json 3 4` | `paired.json`, `memory.json` | The default, The prototype, Memory |
| `cpu.py full.db cpu-3.json 7` | `cpu-1` to `-4` | Four clients with about three free cores, CPU time per answer |
| `checks.py small.db <scratch directory>` | `checks.txt` | Checks of the prototype |

`table.py` prints the figures from `raw/`. `sweep-*.json` and `paired.json` come from the scripts before they were tidied, `cpu-1` and `-2` from a `cpu.py` without the two readers; what they measure did not change. `checks.txt` is the last run; the ranges below also cover earlier runs, whose output was not kept.

## The sweep

`benchmarks/read_perf/sweep.py`, 5 s per cell. Medians of three runs in answers per second; the range follows where the runs differ by more than 15 percent; 429 answers of all three runs are in square brackets.

| Shape | Limit | 1 client | 2 clients | 4 clients | 8 clients |
| --- | --- | --- | --- | --- | --- |
| `newest_in34` | 1 | 180 (149 to 192) | 177 (141 to 189) | 178 (145 to 189) | 175 (143 to 175) |
| `newest_in34` | 2 | 169 | 202 (154 to 210) | 175 (130 to 183) | 134 (117 to 164) |
| `newest_in34` | 4 | 158 (155 to 184) | 170 (155 to 201) | 156 (152 to 183) | 146 (107 to 160) |
| `newest_in34` | 8 | 170 (166 to 203) | 208 | 131 | 79.8 |
| `bm25_word` | 1 | 45.0 (34.1 to 52.9) | 39.3 (39.1 to 45.4) | 40.2 (36.9 to 45.9) | 41.7 [2] |
| `bm25_word` | 2 | 38.7 | 34.8 | 37.3 | 36.6 [2] |
| `bm25_word` | 4 | 44.0 | 38.4 | 37.2 (32.0 to 39.3) | 36.7 (31.8 to 40.7) |
| `bm25_word` | 8 | 48.3 (43.3 to 53.3) | 39.1 (37.4 to 45.1) | 35.7 | 36.6 |
| `bm25_sentence_in34` | 1 | 16.9 | 16.7 | 17.0 (16.1 to 18.8) | 16.6 [39] |
| `bm25_sentence_in34` | 2 | 17.6 | 15.9 (15.7 to 19.7) | 16.1 | 15.7 (14.3 to 17.5) [20] |
| `bm25_sentence_in34` | 4 | 18.1 (15.6 to 20.9) | 16.2 (15.2 to 19.6) | 16.8 | 15.7 [8] |
| `bm25_sentence_in34` | 8 | 17.5 (17.3 to 21.0) | 16.5 | 15.2 | 14.3 (11.9 to 15.3) |
| `group_person_in34` | 1 | 12.6 | 13.5 (11.2 to 13.6) | 13.4 (11.5 to 14.2) [2] | 12.8 [39] |
| `group_person_in34` | 2 | 12.7 | 20.1 (17.2 to 24.8) | 16.6 (13.9 to 23.6) | 18.6 (14.5 to 23.6) [13] |
| `group_person_in34` | 4 | 14.3 (12.1 to 15.5) | 24.8 (18.5 to 25.1) | 40.6 (15.7 to 44.9) | 41.3 (13.7 to 42.4) [1] |
| `group_person_in34` | 8 | 13.4 (12.4 to 15.7) | 23.1 (19.2 to 24.0) | 23.1 (17.6 to 41.7) | 32.2 (18.6 to 41.7) |
| `ann_10` | 1 | 9.2 | 9.6 (8.7 to 10.5) | 8.8 [7] | 8.8 [57] |
| `ann_10` | 2 | 8.7 | 11.4 (9.3 to 13.1) | 11.4 (10.5 to 13.7) [1] | 11.5 (10.0 to 14.1) [30] |
| `ann_10` | 4 | 11.0 (8.8 to 11.3) | 14.0 (9.7 to 15.4) | 13.2 (10.9 to 17.6) | 12.5 (11.5 to 17.2) [11] |
| `ann_10` | 8 | 9.0 | 13.1 (11.5 to 14.1) | 12.1 | 10.0 (8.7 to 10.7) |

### Was it the other load?

No, for the three text and newest-first shapes. The table takes the pairs of cells (four clients against one, same sweep, same limit) in which at least 0.7 of a core was unused on average while the four clients ran, from the three sweeps and the stopped repetition. A server that could use more than one core had one to take.

| Shape | Pairs with a free core | Four clients against one | Cores the server used, limits 2 to 8 |
| --- | --- | --- | --- |
| `newest_in34` | 11 | 0.60 to 1.08 | 1.2 to 1.5 |
| `bm25_word` | 11 | 0.67 to 1.08 | 0.95 to 1.4 |
| `bm25_sentence_in34` | 11 | 0.72 to 1.14 | 1.1 to 1.8 |
| `group_person_in34` | 4 | 0.87 to 1.13 at limit 1; 1.85 at limit 2 | 1.7 |
| `ann_10` | 7 | 0.87 to 1.05 at limit 1; 1.31 to 1.56 above | 1.4 to 2.4 |

`group_person_in34` reached 2.8 and 2.9 times at limit 4 in two sweeps, using up to 3.4 cores: its work is one long SQLite statement, which runs without the interpreter lock. The other shapes cross between SQLite and Python many times. They use more processor time under overlap, not more cores to any use: at limit 8, `newest_in34` costs 5.7 ms of CPU per answer for one client and 10.3 ms for four; `bm25_word` 22 and 35 ms; `bm25_sentence_in34` 56 and 88 ms.

### The default of `REEF_MAX_CONCURRENT_QUERIES`

Threads at limit 4 against limit 8, with eight clients, taken in turn (medians of three rounds):

| Shape | Limit 4 against 8 | 429 answers at 4 | at 8 |
| --- | --- | --- | --- |
| `newest_in34` | 1.20 | 0 | 0 |
| `bm25_word` | 1.07 | 0 | 0 |
| `bm25_sentence_in34` | 1.10 | 4 | 0 |
| `group_person_in34` | 0.59 | 1 | 0 |
| `ann_10` | 1.30 | 7 | 0 |

Limit 4 gains a little on four shapes, loses on one, and refuses requests that limit 8 answers. The plan changes the default only if the threshold is met. It stays at 8. An operator with many short newest-first requests can set 4.

## The prototype

A measuring copy, not in the repository: `REEF_READ_PROCESSES` spawned processes, one pipe each. The parent keeps HTTP, authentication, parsing and admission and hands the parsed body to a free reader. The reader opens the database read-only, runs the search in its own snapshot and returns the encoded answer. It has no cancellation, restart or metrics.

Answers per second, medians of three rounds of 4 s; servers of all variants ran next to each other and were measured in turn, so that other load hit all of them. The last column is the median of the ratios within a round, with their range. All variants had limit 8.

| Shape | Clients | Threads | 2 readers | 4 readers | 4 readers against threads |
| --- | --- | --- | --- | --- | --- |
| `newest_in34` | 1 | 149 | 132 | 133 | 0.99 (0.83 to 1.07) |
| `newest_in34` | 4 | 140 | 248 | 236 | 1.68 (1.49 to 2.12) |
| `newest_in34` | 8 | 88 | 260 | 236 | 1.79 (1.47 to 3.71) |
| `bm25_word` | 1 | 39.0 | 38.3 | 41.9 | 1.11 (0.87 to 1.21) |
| `bm25_word` | 4 | 32.6 | 80.2 | 64.6 | 1.98 (1.94 to 2.81) |
| `bm25_word` | 8 | 32.9 | 77.7 | 109 | 3.20 (1.64 to 3.32) |
| `bm25_sentence_in34` | 1 | 16.7 | 16.1 | 16.0 | 1.11 (0.89 to 1.19) |
| `bm25_sentence_in34` | 4 | 13.8 | 29.2 | 31.3 | 2.27 (1.61 to 2.59) |
| `bm25_sentence_in34` | 8 | 13.9 | 28.1 | 24.3 | 1.90 (1.72 to 3.24) |
| `group_person_in34` | 4 | 22.1 | 24.1 | 25.9 | 1.21 (1.17 to 1.31) |
| `group_person_in34` | 8 | 31.8 | 20.0 | 29.1 | 1.04 (0.66 to 1.32) |
| `ann_10`, readers without a vector cache | 1 | 8.9 | 3.0 | 2.7 | 0.30 (0.29 to 0.35) |
| `ann_10`, readers without a vector cache | 4 | 12.0 | 4.9 | 5.0 | 0.44 (0.42 to 0.45) |
| `ann_10`, readers without a vector cache | 8 | 10.3 | 5.4 | 6.0 | 0.58 (0.47 to 0.74) |
| `ann_10`, vector searches left in the parent | 1 | 8.9 | | 9.0 | 1.01 (0.88 to 1.14) |
| `ann_10`, vector searches left in the parent | 4 | 12.0 | | 12.6 | 1.05 (0.95 to 1.57) |
| `ann_10`, vector searches left in the parent | 8 | 10.3 | | 8.7 | 0.84 (0.63 to 0.98) |
| `ann_10`, each reader with its own vector cache | 1 | 8.9 | | 8.9 | 1.00 (0.99 to 1.09) |
| `ann_10`, each reader with its own vector cache | 4 | 12.0 | | 17.1 | 1.54 (1.43 to 1.99) |
| `ann_10`, each reader with its own vector cache | 8 | 10.3 | | 17.0 | 1.88 (1.66 to 2.97) |

**These runs do not tell four readers from two.** Two readers and the other programs already used the four cores, so most cells of the two variants overlap, and for `newest_in34` and `bm25_word` with four clients the median of two readers is the higher one. The next two tables separate them.

One client of `newest_in34` beside three of `bm25_sentence_in34`, answers per second of the first and its median latency, and answers of the other three:

| Variant | `newest_in34` | p50 | `bm25_sentence_in34` |
| --- | --- | --- | --- |
| Threads | 22.0 | 44 ms | 11.8 |
| 2 readers | 14.2 | 68 ms | 28.0 |
| 4 readers | 67.8 | 14 ms | 23.8 |

### Four clients with about three free cores

A later run on a quieter host: other programs used about one core. Eleven rounds of 4 s; every variant was measured in every round, and each reader had its own vector cache. The ratio is four clients of the pool against one client of the threads in the same round, which is what the plan's target compares. The rounds do not agree within 15 percent either; the ranges are in brackets.

| Shape | Threads, 1 client | 2 readers, 4 clients | 4 readers, 4 clients | Ratio, 2 readers | Ratio, 4 readers |
| --- | --- | --- | --- | --- | --- |
| `newest_in34` | 155 | 323 | 285 | 2.05 (1.81 to 2.24) | 1.83 (1.63 to 2.23) |
| `bm25_word` | 40.3 | 86.5 | 99.0 | 2.02 (1.89 to 2.42) | 2.45 (2.15 to 2.63) |
| `bm25_sentence_in34` | 17.6 | 34.4 | 46.4 | 2.04 (1.71 to 2.34) | 2.58 (2.08 to 2.88) |
| `group_person_in34` | 13.3 | 25.9 | 33.9 | 1.96 (1.80 to 2.09) | 2.54 (2.11 to 3.01) |
| `ann_10` | 8.5 | 16.1 | 21.2 | 1.85 (1.46 to 2.16) | 2.50 (1.89 to 3.06) |

- Four readers beat two on four shapes, where they used all the free cores. A fourth free core may add to them; that was not measured.
- On `newest_in34` four readers are no better than two, although about one core was idle. Processor time is not its limit. What is was not looked into.
- In an earlier run three pairs met a host on which other programs used less than half a core: `bm25_word` 2.67, `bm25_word_all_matches` 2.72 and `newest_in34` 2.09 times. One pair each proves little, but it fits the table.

### What follows

1. **Two readers are too few** for a mixed load: long queries hold both, and a short query then waits longer than it does today. For throughput two more readers add 14 to 35 percent on the other four shapes and nothing to `newest_in34`. Three readers were not tried.
2. **The vector cache cannot simply stay in the parent**, as the plan has it. Readers that lack it need about three times as long as today for one client. Leaving vector searches in the parent gains nothing with four clients and loses about 16 percent with eight, in all three rounds. (A reader has no cache by itself: `vector_cache._state` refuses read-only stores.)
3. **For one client the hop costs nothing that can be seen** in the noise.

### CPU time per answer

From the same eleven rounds, medians in milliseconds. The load average was 1.6 to 4.5. The clients took another 0.3 to 1.5 ms per answer.

| Shape | Threads, 1 client | Pool, 1 client: parent + readers | Pool, 4 clients: parent + readers | Ceiling on four free cores | Ceiling against 1 client |
| --- | --- | --- | --- | --- | --- |
| `newest_in34` | 6.0 | 2.0 + 4.2 | 1.8 + 4.9 | about 550 (the parent) | 3.5 |
| `bm25_word` | 23.8 | 2.9 + 20.3 | 2.3 + 24.6 | about 147 | 3.6 |
| `bm25_sentence_in34` | 55.6 | 2.9 + 50.7 | 2.7 + 59.9 | about 63 | 3.6 |
| `group_person_in34` | 72.7 | 3.0 + 69.8 | 2.8 + 78.1 | about 49 | 3.6 |
| `ann_10` | 115.7 | 3.4 + 108.6 | 3.9 + 131.0 | about 29 | 3.4 |
| `bm25_word_all_matches` | 125.9 | 3.6 + 115.0 | 3.5 + 138.8 | about 28 | 3.5 |

The ceiling is 4,000 ms divided by the time of parent, readers and clients together, or 1,000 ms divided by the parent's share if that is less.

- **It is an upper bound, not a forecast.** It takes every core as busy without a pause. `newest_in34` measured little more than half of its ceiling.
- **It must be compared with one client of the same runs.** An answer costs more CPU on a busy host: at load average 5 to 12 (`cpu-1.json`) `bm25_word` took 30 ms instead of 24 in the threads and 35 instead of 27 in the pool. A ceiling from such a run (about 113) against the 48.3 answers of one client in the sweep would give 2.3 times, below the target, and says nothing about the pool.
- **A reader costs no more CPU than a thread while it works alone:** parent and reader together are within 7 percent of the thread. With four at work an answer costs 8 to 21 percent more than for one client of the pool, probably because the cores share caches and memory. Threads pay more for overlap: 35 against 22 ms for `bm25_word` in the sweep.
- The parent is the next limit, at about 260 to 550 answers per second.

### Memory

After the paired runs. `Private_Dirty` is what a process adds to the host; the resident size (`Rss`), which the plan names, also counts pages that the processes share.

| Variant | Parent, private | Each reader, private | All, private |
| --- | --- | --- | --- |
| Threads (the vector column is cached) | | | 283 MB |
| 4 readers, no vector cache | 46 MB | 40 to 42 MB | 214 MB with the helper process of `multiprocessing` (6 MB) |
| 4 readers, a vector cache each | 46 MB | 172 to 176 MB | 745 MB |

A reader without a vector cache has a resident size of 65 to 66 MB, inside the plan's estimate of 60 to 120 MB, and adds about 40 MB to the host. With a vector cache of its own it is 197 to 201 MB, and 172 to 176 MB of it private. The vector cache decides: with the default `REEF_VECTOR_CACHE_BYTES` of 512 MB in every reader, four readers can reach 2.3 GB of the 4 GB in `compose.yaml`, before the 75 MB per exact scan.

### Checks of the prototype

- All 39 chat shapes give the answer (without `billing` and `performance`) and the plan of the threads, on the small corpus (both trees) and on the full one (tree after P44).
- 300 acknowledged writes, each followed at once by four searches in all four readers: 4,800 of 4,800 answers had the write. The searches took `vector-exact` with the reader's vector cache on, `bm25-stream`, `ordered-walk` and `count-index`. The namespace had 500 to 800 rows, and nothing else ran in it.
- Start of a reader to its first answer: 0.24 to 0.53 s at load average 9 to 12.
- Four readers killed with SIGKILL during a query: the parent sees the closed pipes after 10 to 21 ms, the next write is accepted, and `PRAGMA quick_check` finds nothing.
- A checkpoint empties a write-ahead log of 4.2 MB while four idle readers wait for work. Not tried with readers in the middle of a query.
- One message to a process and back: 0.02 ms for 10 kB, 1.5 to 3 ms for 1 MB.

## Proposed design

One new setting, `REEF_READ_PROCESSES`, read at startup. Default 0: no process is started and every request takes exactly the path of today. Recommended value: 4 on four cores. Two let long queries block short ones; other numbers and larger hosts were not measured.

**What a reader answers.** The indexed branch of `search_admitted` for namespaces that are neither pinned nor encrypted. The reader decides in its own snapshot. If the namespace is not its business (pinned, encrypted, not indexed yet, a reader may not hold keys), it answers "declined" before it has searched, and the parent continues with today's code. Recall, `explain_query`, export, samples and all writes stay in the parent. A multi-query goes to one reader as a whole, because its parts share a snapshot.

**The parent keeps** HTTP, authentication, parsing, the ticket, `QueryGate` and `QueryLimit`, unchanged and in that order, so the Lean model of admission still describes the running code. Provider calls stay there too: the vectors of `Resolved` go to the reader with the body, a `Reranking` comes back and is finished in the parent, and "the schema changed, embed again" comes back as today's `None`.

**Consistency.** A reader begins its read transaction after the request was admitted. SQLite's write-ahead log gives that transaction every commit that ended before, whichever process made it. Nothing else changes: no snapshot is reused, and the reader opens a connection per request as threads do.

**Messages.** To the reader: namespace, body, resolved vectors, the monotonic time of the deadline (the same clock in all processes of a Linux host), the names in `disabled`, and whether the request is sampled. Back: the encoded rows; size, count, examined, plan paths, model fields, write time, unknown attributes and the reader's search time; samples for `reef/sampler.py`, which the parent puts into its queue; or an error as class name, text, headers and reason, from a fixed list of classes. The parent writes `billing`, `performance`, headers and metrics as today, so no counter lives in a reader.

**Settings.** Readers are spawned, so they read the same environment as the parent and need nothing more in production. What is changed inside the process does not reach them: `index_settings` is a plain object in `reef/config.py` that tests change in place, and `reef/sampler.py` replaces its set `disabled`. So the parent hands its `index_settings` to each reader at the start, and the names in `disabled` with every message, as a plain set. A test that changes another setting starts the pool after the change. Without this the differential tests would compare a reader with itself.

**Samples.** Both comparisons of `reef/sampler.py` stay in the parent's background worker, which has the tuning and the counters. A reader has no worker, so `ann.py` and `Sampler.answered` find no sampler there: the parent decides which request is sampled and says so in the message, and the reader returns what `_Search` and `_Query` hold (the index stamp, the keys found, the digest of the result). For `REEF_SHADOW_PATHS` the worker answers again in the parent, without the path, at the same stamp. The comparison then covers the hop as well: a reader that answers differently from the parent shows as a mismatch.

**Stopping a query.** The reader applies the deadline itself with `query_deadline` and `watch`. While the parent waits for a reply it looks at the client's event every 50 ms, as `readers.py` does, and sends "cancel"; a small thread in the reader sets the event that `check()` and the watchdog already obey. A reader that does not answer within a second after the deadline is killed.

**A reader that dies.** Its request gets the 503 of a storage error with retry headers; it is not repeated on another reader, because a query that exhausts memory would take that one down as well. The parent starts a new reader. After several deaths in a minute it stops doing so, says so in the log and in `/metrics`, and answers with threads. Readers end when their pipe closes, so that a killed parent leaves none behind; both sides must close their copies of the other's end. An orphan would do no harm to data but would keep the write-ahead log from shrinking.

**Start and stop.** `spawn`, never `fork`: the server has threads and SQLite connections. Readers start after the start-up index work has installed the schema, and stop before the final checkpoint. They open with `mode=ro` and do not take the single-server lock.

**Waiting.** With the pool on, `REEF_MAX_CONCURRENT_QUERIES` defaults to the number of readers, so that a request waits at one place only, with today's 0.8 s and today's 429.

**Vectors.** One copy for all readers. The reader that scans a column writes the float32 matrix and the packed keys into an anonymous memory file (`os.memfd_create`) and passes its descriptor to the parent, which owns the directory and the budget and hands descriptors to readers that ask. `/dev/shm` is not usable: a container gives it 64 MB by default. `View` needs a sequence of keys that decodes on access, because a Python list of keys would cost each reader about 100 bytes per row again. The read-only refusal in `vector_cache._state` has to become "opened by a server whose log is complete". This part is **not measured**; the run with a cache per reader shows the speed to expect (1.5 to 2 times today).

**Deployment.** `compose.yaml` allows 2 processors, where more than two processes have no use; the pool needs `cpus: 4.0` and its row in the README's settings and sizing tables.

### Costs

- Work: size L, 8 to 12 working days with tests. About 4 for pool, messages, cancellation and restart, 3 for the shared vectors, 3 to 5 for tests and faults.
- Memory: about 40 MB per reader, the vector cache once, 75 MB per exact scan as today.
- Operation: several processes to watch, a new kind of failure, and slower debugging. The sentences on "one process" in README, `COMPATIBILITY.md` and the plan change.
- Clients see no change of status, body, header or billing. Only timing changes. With fewer than four readers short queries can get slower.
- Files: new `reef/reader_pool.py` and `tests/test_reader_pool.py`; `reef/api.py`, `reef/vector_cache.py`, `reef/ann.py` (samples), `reef/sampler.py`, `reef/admission.py` (default), `reef/metrics.py`, `compose.yaml`, README.

### Order, gates and when to stop

1. An idle four-core host, or a rented one. Repeat `cpu.py` there, with three readers added. **Stop if four clients of the pool get less than 2.5 times one client of the threads on any of the five shapes.** This is the target of the plan and the final gate of step 3, so nothing is built that cannot pass it. By the present numbers `newest_in34` misses it and the other four are close to it. If the owner wants the pool for the longer queries and for short queries beside long ones, the target of `newest_in34` has to be lowered before the build, not after it. This step costs a day.
2. The pool without vectors (vector searches stay in the parent), then the shared vectors. If the shared copy is not at least 1.4 times today's `ann_10`, the pool is not switched on for namespaces with vector searches: left in the parent, they were 0.84 times as fast as today with eight clients.
3. Gates: every differential family with the pool against `REEF_INDEX=0`; the 207 locked responses with the pool on; an acknowledged write in every later answer, 10,000 times, on every path that keeps something between queries (the shared vectors with changed and with replaced rows, and after a rebuild of the index), with writers and maintenance running; the same through a changed `disabled` and with `REEF_SHADOW_PATHS` set; readers killed under load, then the parent killed, with no process left and a log that shrinks; an abandoned request stops within 100 ms; a timeout gives today's 503. Speed on the idle host: four clients at least 2.5 times one client (or what the owner set in step 1), one client at most 5 percent slower, `newest_in34` beside three sentences no slower than today.

### Alternatives

- **Several uvicorn workers.** Each would have its own admission gate, write queue and background worker, and the database lock forbids it. Rejected.
- **A Python without the interpreter lock.** It would keep one process and one vector cache. Not measured; the image, numpy and `sqlite3` would all have to move to a free-threaded build. Worth a day beside step 1.
- **Moving more work into SQLite,** as Rounds 2 to 4 did. It helps one client and many alike, and `group_person_in34` shows where it leads. It is the better investment for any single shape that hurts; the pool is the answer for all shapes at once.
- **Doing nothing.** Reasonable while load is low: overlap no longer costs throughput except for `newest_in34` at eight clients (about half) and about 10 to 30 percent on the text shapes. The pool is worth its cost when a deployment needs more than about 40 one-word text searches or 170 newest-first pages per second, or must keep short queries fast beside long ones.
