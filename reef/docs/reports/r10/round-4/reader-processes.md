# Reader processes: measurement and decision (P45)

Decision: **the threshold is not met, so a pool of reader processes is proposed as a round of its own.** It is not built. It needs the owner's approval, because it ends the "one process" model.

- The plan closes the question if four clients get at least 1.5 times the answers per second of one client on all five shapes. Three of the five (`newest_in34`, `bm25_word`, `bm25_sentence_in34`) stayed between 0.60 and 1.14 times in all three sweeps, at every query limit, also while a processor core was free. `group_person_in34` and `ann_10` can pass 1.5.
- The collapse of the old release is gone. Four overlapping clients used to get 0.7 answers per second for `newest_in34` at the default limit; they now get about 130. What is left is a ceiling of about one core, not a loss.
- A prototype with four readers gave 1.7 to 2.3 times the answers of the threads on those three shapes, with other programs using about two of the four cores. The plan's target for the pool, 2.5 times one client, was **not reached** in these runs. CPU times per answer say that four free cores allow it; that is a calculation, not a measurement.
- `REEF_MAX_CONCURRENT_QUERIES` stays at 8. No other value is better on all shapes.

## Conditions, and how far to trust the numbers

Four cores, Python 3.12.3, SQLite 3.45.1, numpy 2.3.5, `OPENBLAS_NUM_THREADS=1`, corpus `chat` at full size, clients on the same machine. The plan asks for an idle host. There was none: other programs used 1.1 to 1.9 cores (medians of the three sweeps), and the load average was 1.9 to 5.6.

**The runs do not agree.** Of the 80 cells of the sweep, 31 lie within 15 percent over three runs and 49 do not. A repetition on the later tree was stopped after one and a half sweeps because the load average had passed 13. (Under that load ratios scatter more: one of its pairs has `newest_in34` at 1.75, others have the text shapes at 0.6.) So the absolute rates below are rough. The decision rests on two things that depend little on the load: the ratios of cells in which a core stayed free, and CPU time per answer.

The three sweeps and the paired runs used the tree after P44. The stopped repetition, the CPU times per answer and the checks of the prototype used the tree with P41 and P42 as well, except where a check says otherwise.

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
| `ann_10`, readers without a vector cache | 4 | 12.0 | 4.9 | 5.0 | 0.44 (0.42 to 0.45) |
| `ann_10`, vector searches left in the parent | 4 | 12.0 | | 12.6 | 1.05 (0.95 to 1.57) |
| `ann_10`, each reader with its own vector cache | 4 | 12.0 | | 17.1 | 1.54 (1.43 to 1.99) |

One client of `newest_in34` beside three of `bm25_sentence_in34`, answers per second of the first and its median latency, and answers of the other three:

| Variant | `newest_in34` | p50 | `bm25_sentence_in34` |
| --- | --- | --- | --- |
| Threads | 22.0 | 44 ms | 11.8 |
| 2 readers | 14.2 | 68 ms | 28.0 |
| 4 readers | 67.8 | 14 ms | 23.8 |

Three things follow.

1. **Two readers are too few.** Long queries hold both, and a short query then waits longer than it does today.
2. **The vector cache cannot simply stay in the parent**, as the plan has it. Readers that lack it are more than twice as slow as today, and leaving vector searches in the parent gains nothing. (A reader has no cache by itself: `vector_cache._state` refuses read-only stores.)
3. **For one client the hop costs nothing that can be seen** in the noise.

### CPU time per answer

Medians of three runs of each at load average 9 to 12. They agree within 15 percent for `newest_in34`, `bm25_sentence_in34` and `group_person_in34`; they do not for `bm25_word` (up to 21 percent), for `ann_10` with readers (62 percent) and for `bm25_word_all_matches`, a page of 10,000 ids (44 percent). Readers had their own vector cache; four clients.

| Shape | Threads, one client | Pool: parent | Pool: readers | Most answers per second on four free cores |
| --- | --- | --- | --- | --- |
| `newest_in34` | 6.2 ms | 2.0 ms | 5.4 ms | about 490 (the parent) |
| `bm25_word` | 23 ms | 2.8 ms | 31 ms | about 115 |
| `bm25_sentence_in34` | 66 ms | 2.9 ms | 73 ms | about 53 |
| `group_person_in34` | 85 ms | 2.7 ms | 92 ms | about 42 |
| `ann_10` | 103 ms | 3.7 ms | 134 ms | about 29 |
| `bm25_word_all_matches` | 120 ms | 3.3 ms | 146 ms | about 27 |

The last column is 4,000 ms divided by the sum of both, or 1,000 ms divided by the parent's share if that is less; the clients' own processor time comes off it. Against one client of the sweep it is 2.4 to 3.3 times. So 2.5 times is within reach on four free cores, with little to spare for `bm25_word`, and the parent, not the readers, is the next limit, at about 350 to 490 answers per second.

### Memory

Private memory (`Private_Dirty`) after the paired runs:

| Variant | Parent | Each reader | All |
| --- | --- | --- | --- |
| Threads (the vector column is cached) | | | 283 MB |
| 4 readers, no vector cache | 46 MB | 40 to 42 MB | 214 MB with the helper process of `multiprocessing` (6 MB) |
| 4 readers, a vector cache each | 46 MB | 172 to 176 MB | 745 MB |

A reader costs about 40 MB, less than the plan's estimate of 60 to 120 MB. The vector cache decides: with the default `REEF_VECTOR_CACHE_BYTES` of 512 MB in every reader, four readers can reach 2.3 GB of the 4 GB in `compose.yaml`, before the 75 MB per exact scan.

### Checks of the prototype

- All 39 chat shapes give the answer (without `billing` and `performance`) and the plan of the threads, on the small corpus (both trees) and on the full one (tree after P44).
- 300 acknowledged writes, each read back at once through all four readers: 1,200 of 1,200 answers had the write.
- Start of a reader to its first answer: 0.41 to 0.53 s at load average 12.
- A reader killed with SIGKILL during a query: the parent sees the closed pipe after 14 to 21 ms, the next write is accepted, and `PRAGMA quick_check` finds nothing.
- One message to a process and back: 0.02 ms for 10 kB, 3 ms for 1 MB.

## Proposed design

One new setting, `REEF_READ_PROCESSES`, read at startup. Default 0: no process is started and every request takes exactly the path of today. Recommended value: the number of cores, and not below 4.

**What a reader answers.** The indexed branch of `search_admitted` for namespaces that are neither pinned nor encrypted. The reader decides in its own snapshot. If the namespace is not its business (pinned, encrypted, not indexed yet, a reader may not hold keys), it answers "declined" before it has searched, and the parent continues with today's code. Recall, `explain_query`, export, samples and all writes stay in the parent. A multi-query goes to one reader as a whole, because its parts share a snapshot.

**The parent keeps** HTTP, authentication, parsing, the ticket, `QueryGate` and `QueryLimit`, unchanged and in that order, so the Lean model of admission still describes the running code. Provider calls stay there too: the vectors of `Resolved` go to the reader with the body, a `Reranking` comes back and is finished in the parent, and "the schema changed, embed again" comes back as today's `None`.

**Consistency.** A reader begins its read transaction after the request was admitted. SQLite's write-ahead log gives that transaction every commit that ended before, whichever process made it. Nothing else changes: no snapshot is reused, and the reader opens a connection per request as threads do.

**Messages.** To the reader: namespace, body, resolved vectors, the monotonic time of the deadline (the same clock in all processes of a Linux host). Back: the encoded rows; size, count, examined, plan paths, model fields, write time, unknown attributes and the reader's search time; samples for `reef/sampler.py`, which the parent puts into its queue; or an error as class name, text, headers and reason, from a fixed list of classes. The parent writes `billing`, `performance`, headers and metrics as today, so no counter lives in a reader.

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

1. An idle four-core host, or a rented one. Repeat the paired run there. **Stop if four readers give less than 2 times one client on three of the five shapes.** This costs a day and comes first, because the present numbers leave the target open.
2. The pool without vectors (vector searches stay in the parent), then the shared vectors. If the shared copy is not at least 1.4 times today's `ann_10`, vector searches stay in the parent.
3. Gates: every differential family with the pool against `REEF_INDEX=0`; the 207 locked responses with the pool on; an acknowledged write in every later answer, 10,000 times; readers killed under load, then the parent killed, with no process left and a log that shrinks; an abandoned request stops within 100 ms; a timeout gives today's 503. Speed on the idle host: four clients at least 2.5 times one client, one client at most 5 percent slower, `newest_in34` beside three sentences no slower than today.

### Alternatives

- **Several uvicorn workers.** Each would have its own admission gate, write queue and background worker, and the database lock forbids it. Rejected.
- **A Python without the interpreter lock.** It would keep one process and one vector cache. Not measured; the image, numpy and `sqlite3` would all have to move to a free-threaded build. Worth a day beside step 1.
- **Moving more work into SQLite,** as Rounds 2 to 4 did. It helps one client and many alike, and `group_person_in34` shows where it leads. It is the better investment for any single shape that hurts; the pool is the answer for all shapes at once.
- **Doing nothing.** Reasonable while load is low: overlap no longer costs throughput except for `newest_in34` at eight clients (about half) and about 10 to 30 percent on the text shapes. The pool is worth its cost when a deployment needs more than about 40 one-word text searches or 170 newest-first pages per second, or must keep short queries fast beside long ones.
