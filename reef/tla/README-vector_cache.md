# Vector columns in memory

[VectorCache.tla](VectorCache.tla) specifies `reef/vector_cache.py`, the vector columns that a Store keeps in memory between queries, and the part of `reef/ivf.py` that logs changes for it. The warmer of `reef/warm.py` uses the cache like any other reader. [refine_vector_cache.py](../scripts/refine_vector_cache.py) records what threads do to a real Store and its cache, and TLC replays each trace as a behaviour of the specification.

## What is modelled

A place is one vector column of one namespace. The variable `db` has its committed state: the index identity, the revision, the vectors, the log of changed documents and the floor, the revision to which the log goes back. `cache` is the sequence of cached columns, the least recently used first; `used` tells whether a column is in use, that is, was used not long ago. `reader` has the snapshot of each reader and how far it is. `tx` is a write transaction that has written and is still open, or `None`.

| Steps | In the code |
| --- | --- |
| `Write`, `Rebuild` | A commit that changes vectors and logs them; one that gives the index a new identity and starts the revision and the log again. |
| `RaiseFloor`, `CutLog`, `Reopen` | The two steps of `_cut_log`, and `restart_logs` when another Store opens the database. |
| `OpenTransaction`, `CommitTransaction`, `RollBack`, `BeginInside` | A write transaction in which somebody searches before it ends. |
| `Hit`, `Miss`, `PassBy` | `view`: a usable column with the changes since, no usable column or too many changes, and a snapshot for which the cache is not used. |
| `ReserveMerge`, `PutMerged` | `view` stores a column with its changes. |
| `ReserveLoad`, `PassOver`, `StartLoad`, `ReadBatch`, `PutLoaded`, `FailLoad` | `loading`: the reservation of memory, the look for a later column, the batches, and the end of a query that was stopped. |
| `Release` | The end of `_Cache.alone`. |
| `Rest` | So much time passes that the columns used longest ago no longer count as in use (`IN_USE_SECONDS`), or another column is searched so often meanwhile that it may take their place (`OFTEN`). |
| `Forget` | `_Cache.forget` and `_Cache.sweep`: the columns of a namespace leave. |
| `ProbeInstead` | A query that may not load the column and probes clusters instead (`ann.way`). |

Each step is one use of the lock of the cache, or what a thread does between two of them. A reader may search again in the same snapshot, and may hold a snapshot for any time.

## What is checked

| Invariant or property | Meaning |
| --- | --- |
| `AnswerIsSnapshot` | A search sees exactly the vectors that were committed at its snapshot: no mixture of versions, no deleted or overwritten vector, none missing. |
| `CachedColumnIsWhole` | Every cached column has all vectors of its revision and no other, whatever was evicted and whichever loads were stopped. |
| `CacheLeadsToEverySnapshot` | If the code takes a cached column for usable, then the column with the logged changes equals the snapshot. This holds for the present state and every snapshot still open, before anybody searches. |
| `RevisionNamesOneState` | Two committed states with the same identity and revision have the same vectors. |
| `CachedRevisionIsCommitted` | A cached column belongs to a revision that was committed. Nothing from a transaction that was rolled back gets into the cache. |
| `MemoryIsBounded` | The cached columns fit the budget, and so do the reservations. Together they take at most twice the budget. |
| `LargerColumnsAreProbed` | A column larger than the budget is neither cached nor being loaded. |
| `InUseStays` | A column in use leaves only for a later one of its place or when its namespace is forgotten, never for another column. |
| `OneColumnPerPlace`, `OneProducerPerPlace` | A place has at most one cached column, and at most one reader produces it at a time. |
| `NeverReplacedByOlder` | A cached column is not replaced by an older one of the same index. |
| `StoreStepsAreAllowed` | Every change of the database in the specification satisfies `StoreStep`, the relation that the traces of the real store must satisfy, too. |
| `Converges` | Once the writes end, the cache comes to hold a column that is usable for the last committed state and keeps it, unless the column is empty or larger than the budget. So a load that raced a write does no lasting harm. |
| `ReservationsEnd` | Every reservation of memory ends. |

The last two are liveness properties. They assume that running queries go on, that queries for the column keep coming, that their loads are not all stopped by clients that leave, and that there is one place, so that columns do not evict each other.

| Configuration | Bounds | Distinct states | Time |
| --- | --- | --- | --- |
| `VectorCache.cfg` | one place, two readers, two documents that exist or not, three revisions | 2,166,606 | 138 s |
| `VectorCacheRebuild.cfg` | one place, two readers, one document with two values, two revisions, two identities | 680,608 | 44 s |
| `VectorCacheBudget.cfg` | two places that do not fit the budget together, two readers, one document with two values, two revisions | 3,360,255 | 311 s |
| `VectorCacheRollback.cfg` | one place, one reader, two documents that do not fit the budget together, three revisions, open write transactions | 96,035 | 8 s |
| `VectorCacheLive.cfg` | the liveness properties: one place, two readers, one document that exists or not, two revisions, two identities | 442,412 | 226 s |

The times are from two TLC workers on a busy machine with four cores.

In every configuration the first state has any vectors, and a write sets any vectors. More documents, values, revisions, readers or places than in the table are not covered by these runs. The traces have more of each, but do not cover every order.

`Fault` puts a known mistake into the specification, to show that the invariants notice it. `VectorCacheFault.cfg` has the first one. TLC reports a violation of each within seconds in simulation mode:

| `Fault` | The mistake | Violated |
| --- | --- | --- |
| `floor ignored` | A column older than the log is used. | `CacheLeadsToEverySnapshot` |
| `own writes trusted` | A transaction that has written uses the cache and is then rolled back. | `CachedRevisionIsCommitted` |
| `partial load kept` | A stopped load is stored. | `CachedColumnIsWhole` |
| `identity kept` | A rebuild keeps the identity. | `StoreStepsAreAllowed`; without it `RevisionNamesOneState` |
| `log late` | A change is logged under the revision before it. | `StoreStepsAreAllowed`; without it `CacheLeadsToEverySnapshot` |
| `older kept` | A column replaces a later one. | `NeverReplacedByOlder` |
| `no eviction` | Nothing is evicted. | `MemoryIsBounded` |
| `in use pushed out` | A column in use is evicted for another. | `InUseStays` |

`Converges` fails, as it must, if queries may always decline to load (`MayDecline = TRUE`).

## The comparison with the code

Three readers and a writer run in threads on one Store with four places and six documents in each. Readers send searches through `reef.models.search` or run the warmer. The writer upserts, patches, deletes, removes single vectors, rebuilds, recreates and branches a namespace, opens the database with another Store, and searches inside write transactions, of which it rolls back some. The maintenance that cuts the log runs after the commits as it does without a worker. The thresholds for merging, reloading and cutting are random and small, and one group in body format 2 stores vectors as references into the documents.

A seeded scheduler lets one thread run at a time and may change the thread before every use of the cache, every batch and after every commit. After each step the trace has the whole cache in its order, or the reservations. TLC accepts a trace only if every event is the step of the specification that it claims to be, with the same cache, reservations, snapshots, batches and answers, and it checks the invariants above in every state. The vectors of an answer come from the distances of the real response. The script also fails if the traces never reach one of the cases in its list `EXPECTED`, and if TLC has not visited every event.

The run of 1,000 traces with seed 1 has 67,334 events, 7,978 answers (1,545 of them from a snapshot older than the last commit), 1,178 loads and 480 merges that were stored, 378 evictions, 121 columns that were not stored because of those in use and 133 loads that were stopped. TLC visited all 68,334 states.

The script failed, as it must, on each of nine faults planted in a copy of the code:

- `State.follows` without the floor
- a load that stores what it has when it is stopped
- a cache that serves transactions with writes of their own
- a view that takes every change for a deletion
- a view that uses the first changes when there are too many
- a log without deletions
- `_Cache.put` that replaces a later column
- `_Cache.put` that evicts only above four times the budget
- `_Cache.alone` that lets two readers produce one column

The replacement of a later column needs two readers that merge at the same time and was found in the 934th trace. The others were found in the first group of 600. These runs were made before columns in use were kept.

## Not covered

- SQLite. Snapshots, transactions and rollback are taken from it as documented. The traces compare each snapshot with the last commit, but only in the orders they contain.
- Python, NumPy and the lock. Uses of the cache are single steps in the specification and in the traces, so a missing lock would not be noticed here. `tests/test_vector_cache.py` has a test with free-running threads.
- Floating point. Vectors are symbols in the specification. The traces use small integers, for which the distances are exact.
- Index identities are random in the code. The specification takes them for unique.
- The thresholds `CHANGED_SHARE` and `RELOAD_SHARE`: the specification allows every choice between using, merging and reloading.
- The budget is constant while a process runs, and the size of a column is counted in documents.
- The queue of hints, the repetition limit and the stop of the `Warmer`. Only the loads that it makes are covered.
- When a column is overtaken by one that is searched more often. The specification lets the columns used longest ago leave the use at any time (`Rest`), which includes this case; the clock of the traces moves only at `rest`, so they do not count searches. `tests/test_repeated_vector_searches.py` covers the rule.
- Queries that probe clusters. They do not use the cache. The choice between the two ways (`ann.way`) is covered by `tests/test_vector_path.py`.
- A database restored or written by an older version while it is open, and read-only stores, which do not use the cache.
- A column that never had a vector: opening a database empties its log without a floor. Nothing is ever cached for it. The traces give every column a vector when it is created.

## Commands

Run from `reef/` with the development requirements, Java, and `TLA2TOOLS` set to the path of `tla2tools.jar` (1.8.0).

```sh
cd tla
java -cp "$TLA2TOOLS" tlc2.TLC -workers 2 -config VectorCache.cfg VectorCache.tla
cd ..
python -m scripts.refine_vector_cache
```

The first command takes one configuration; the others work the same way. For the mistakes, use `-config VectorCacheFault.cfg -simulate -depth 80` and change `Fault` in the file. `REEF_VECTOR_CACHE_SEED` (default 1) and `REEF_VECTOR_CACHE_TRACES` (default 3000) set the seed and the number of traces, `JAVA` another Java.
