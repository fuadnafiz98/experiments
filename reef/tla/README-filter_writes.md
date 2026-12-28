# Filter writes: `FilterWrites.tla`

The specification describes how writes with `patch_by_filter` and `delete_by_filter` run beside each other and beside plain writes: `Store.submit`, `_evaluate_filters`, `write` and `_plan` in `reef/store.py`, and `apply` in `reef/writes.py`. It covers both values of `REEF_FILTER_WRITES`.

## What is modelled

A document has two attributes: `n`, which filters and conditions test, and `m`, which they do not. A request has the parts of a real one: a filter to delete by, a filter to patch by, upserts, patches and deletes by id, a condition for each of these three, and the permission to stop at the limit (`..._allow_partial`). `Outcome` applies them in the order of `apply`.

A writer goes through these steps:

1. `StartWith`: the client sends the request.
2. `ReadWith` or `RefuseSnapshot` (only `Mode = "snapshot"`, only with a filter): the filters run on the committed state. Which documents are read does not matter: the index may name any set that contains the matches (`Candidates`), and the filter is tested on each of them. The writer remembers the revision, the documents found and the whole plan. It also remembers which of the documents to delete match the filter of the patch (`both`). Above the limit the request is refused, or keeps any `Limit` of the documents if it is partial.
3. `Enqueue`, then `Acquire`: writers get the lock in order of arrival. `GiveUp` is a writer that waited too long.
4. `CommitPlan` stores the plan of step 2 if the revision is still the same. `CommitAgain` applies the request again, to the documents found in step 2 that still match; a document of `both` that no longer matches the filter to delete by is patched. If that makes more documents to patch than the limit, a partial request answers that rows remain, and `RefuseAgain` refuses any other. `CommitLocked` and `RefuseLocked` evaluate a request that has no first phase. `Abort` is a write that fails under the lock.
5. `Acknowledge`: the client gets the answer.

`log` keeps every commit with the state before it. Only the properties read it.

## What the properties mean

| Name | In plain words |
| --- | --- |
| `FilterHeldAtCommit` | Every document that a filter changed satisfied the filter in the committed state just before this commit, and a request changes no document that it neither names nor finds. |
| `FilterHeldAtSnapshot` | It also satisfied the filter in the state that the first phase read. A document that begins to match later is left alone. |
| `SteadyMatchIsChanged` | A document that matched in every state from the first phase to the commit is changed, unless the answer says that rows remain. |
| `OverlapIsPatched` | A document that matched the filter of `patch_by_filter` in all these states is patched or deleted, unless the answer says that rows remain. |
| `ConditionHeldAtCommit` | A conditional upsert, patch or delete is carried out if and only if its condition holds at the commit. The document tested is the one that the filters of the same request left. |
| `NoLostWrite` | Each attribute of each document has the value that the last committed request setting it gave it, or its first value. No plan made from an older state overwrites another write. |
| `AnswerIsTrue` | An acknowledged write is committed exactly once. A refused or failed one is not in the database. |
| `PlanOnlyIfUnchanged` | A plan is stored without a second look only if the documents are those that it was made from. |
| `CandidatesSuffice` | The filter finds the same documents whether the first phase reads all of them or only candidates from the index, as long as these include every match in the state that it reads. |
| `OneHolder` | One writer at a time has the lock, and nobody waits twice. |
| `Serialisable` (locked) | Some order of the finished requests, run one after another, gives the same answers, the same refusals at the limit and the same documents. |
| `SerialInCommitOrder` (locked) | The order of the commits is such an order. |
| `EveryWriteFinishes` | Every started write is acknowledged or rejected. This assumes that each step a writer can take is taken in the end, and in particular that the holder of the lock finishes. Giving up and failing are possible but not assumed. |

One property is **false** in the default mode. Its configuration exists to show the counterexample, and TLC must end with status 12: `Serialisable` in `FilterWritesNotSerialisable.cfg`. This is Read Committed: two filter writes may each miss what the other makes match.

## Finding

**Fixed.** `OverlapIsPatched` did not hold. In a request with both filters, the first phase gave a document that matched both to `delete_by_filter` only. If another write then made it miss the delete filter, it was neither deleted nor patched, although it matched the patch filter throughout, and the answer did not say so. The first phase now keeps such documents for the patch as well. The property is an invariant of both modes and of the replayed traces; `tests/test_filter_write_overlap.py` has the example.

## Commands

Run them from `reef/tla`, with `TLA2TOOLS` set to the absolute path of `tla2tools.jar`.

```sh
java -cp "$TLA2TOOLS" tlc2.TLC -noGenerateSpecTE -workers 2 -config FilterWrites.cfg FilterWrites.tla
```

| Configuration | Bounds | Distinct states | Time on a busy machine |
| --- | --- | --- | --- |
| `FilterWrites.cfg` | snapshot mode, 3 writers, 3 documents, limit 2, 9 kinds of request, 2 first states | 271,780 | 45 s to 82 s |
| `FilterWritesLocked.cfg` | the same in locked mode | 101,578 | 40 s |
| `FilterWritesLive.cfg` | `EveryWriteFinishes`, 3 writers, 4 kinds of request, 1 first state, no symmetry | 193,834 | 152 s |
| `FilterWritesNotSerialisable.cfg` | 2 writers; must report a violation | stops early | 5 s |

The first two configurations count states that differ only in the names of the writers once.

## Comparison with the store

```sh
cd .. && TLA2TOOLS=/path/to/tla2tools.jar python -m scripts.refine_filter_writes
```

The script sends random requests from four threads to one real store through `Store.submit`: eight requests over six documents for each trace. In about 60% of the traces a seeded generator chooses which thread runs next, and stops it before the request, before the first phase and between the phases. In the others the operating system chooses. Some transactions are made to fail after the write, and in some rounds the wait for the lock is so short that writers give up.

Hooks around the real methods record what each phase selected, whether the plan was reused, the documents after each write and the answers. Each write transaction also adds a row to a table of its own, so each read sees in its own snapshot how many commits came before it. TLC then replays each trace with `FilterWritesTrace.tla`, which uses the actions of the specification themselves. An event that no action allows is reported as a deadlock with its trace. All properties above except `Serialisable` and `EveryWriteFinishes` are checked on the replayed states; `SerialInCommitOrder` is checked for the locked mode. The number of states must be that of all events, so no trace is cut short.

`REEF_FILTER_WRITES_SEED` (default 1) and `REEF_FILTER_WRITES_TRACES` (default 2000, which are 16,000 requests) set the seed and the length. The seed fixes the requests, not the interleaving of the free-running traces. The default took 5 minutes on a machine with a load of 14, 2 of them processor time.

## What is assumed and not covered

* SQLite: a read transaction sees one committed state, a write transaction is applied completely or not at all, and only one runs at a time. The replay would notice a failure of these in the recorded runs; the specification takes them for granted. Durability after a crash is a separate subject.
* The queue: the replay puts each writer into the queue just before it gets the lock. The order of arrival in the real queue is not recorded. Writers of another process, which SQLite does not serve in order, are not modelled.
* The revision: the specification raises it with every commit that stores or deletes a document. A change of the schema, the index identity and the lifetime of a deleted and recreated namespace also belong to the real stamp and are not modelled.
* The evaluation of filters: a filter is the set of numbers that satisfy it. The script writes it with `In`, `NotIn`, `Not`, `Or`, `Eq`, `Lt` and `Gte`; other operators, null values and arrays are left to the filter tests. That the index names every match is `proofs/ReadPaths.lean`; `tests/test_filter_write_index.py` compares filter writes with and without the index.
* Embedding and its retries, write backpressure, copies and branches, dropped attributes, encrypted namespaces, sharding, billing, vectors, the index entries of the documents, and the HTTP layer.
* TLC checks the bounded configurations above, not every number of writers and documents.
