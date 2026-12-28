# Model of durable writes and operations

[Durability.tla](Durability.tla) models the write transactions of `reef/store.py`, the durable operations of `reef/operations.py` (copy, recall evaluation and the recovery at the start) and the moment at which `reef/api.py` answers. [refine_durability.py](../scripts/refine_durability.py) kills the real server at random points and checks that everything it stored and answered is a behaviour of the specification.

The one assumption is SQLite's: a commit is atomic and survives a crash, a transaction that did not commit leaves nothing, and there is one writer at a time.

## Commands

Run the model checker in a scratch copy of `tla/`, because it writes files beside the specification:

```sh
java -cp tla2tools.jar tlc2.TLC -workers 2 -config Durability.cfg Durability
```

Run the comparison from `reef/` with the development requirements:

```sh
TLA2TOOLS=tla2tools.jar OPENBLAS_NUM_THREADS=1 python -m scripts.refine_durability
```

`REEF_DURABILITY_REFINE_SEED` (default 1), `REEF_DURABILITY_REFINE_TRACES` (300 histories) and `REEF_DURABILITY_REFINE_KILLS` (5 servers) set the seed and the length. `REEF_DURABILITY_REFINE_TLC=0` leaves out the check against TLC. The exit code is 1 on a difference. It is also 1 if situations in `EXPECTED` never happened: more than two of them with 300 histories, or any with 1,000. The default run took five minutes on a busy machine with four cores: 300 histories with 910 processes and 10,324 compared states. A run with 1,000 histories and 30 killed servers, seed 77, took less than eight minutes: 3,076 processes, 34,002 compared states and 11,684 explained observations, no difference.

## What is modelled

| Variable | Meaning |
| --- | --- |
| `disk` | What is committed: per namespace whether it exists, its lifetime number and its rows; per operation its state, whether it is in the table `pending`, the lifetimes it expects and its result. The value of a row is the number of the request that wrote it. |
| `tx` | The open write transaction with its private copy of `disk` and the rows it still has to store. For writes that share one commit also `group`, the members that are done, and `before`, the copy at the savepoint of the present member. |
| `client` | What the client of each request knows: nothing yet, acknowledged, refused, or lost because the server died. |
| `run`, `recovery` | The threads that run operations: the background task of the request, the recovery of the start, and the thread that retries what storage errors held up in the other two. Any of them may run the same operation at the same time. |
| `up`, `crashes`, `faults` | Whether the server runs, and how many crashes and errors have happened. |
| `history` | For the invariants only: the requests whose effect was committed, in that order. |

The requests are `put` (rows in one batch), `clear` (delete rows by ID), `drop` (delete the namespace and forget its operations; refused like `clear` and `recall` when the namespace does not exist), `bad` (a batch with an invalid row), `copy` and `recall` (both asynchronous). `Crash` is possible in every state. `Fault` is an error of the storage, or any other exception, at any transaction. `StoreRow` stores one row at a time, so a crash or an error can fall between two rows. `Expire` is the clean-up of old results.

`Join` is the next write that goes on in the open transaction, after its own savepoint, as `Store._shared_write` does; at most `Together` of the kinds `put`, `clear` and `bad` do so. A refused member takes back only its own rows. An error takes back one member or ends the transaction for all of them. The rows of a deleted namespace that are still to be removed are not in `rows`: nobody can read them, and [NamespaceDrop.tla](NamespaceDrop.tla) has the crashes between those steps.

A response that is sent but never arrives is not a separate action. It is a behaviour of the model in which the client ignores what it knows, and it only weakens what has to hold.

## What the invariants say

| Name | In plain words |
| --- | --- |
| `TypeOK` | Every variable has a value of its kind. |
| `OnlyWholeWritesAreStored` | The stored rows are always those that whole requests, applied one after another, give. A batch, a copy or a deletion is never there in part. |
| `AcknowledgedIsStored` | An acknowledged write is among those requests, and an acknowledged operation is recorded, before and after any crash. |
| `NothingIsAnsweredBeforeTheCommit` | As long as a shared transaction is open, no member that is in it has an answer. |
| `RefusedLeavesNothing` | A request that was answered with an error has changed nothing. |
| `NoEffectTwice` | No request, also no copy that is run again after crashes or by two threads, takes effect twice. |
| `PendingUntilFinished` | An operation is in `pending` exactly until it is finished. |
| `ResultOnlyWhenComplete` | A result can be seen only of a finished operation. A copy shows success exactly if its rows were published, and shows an error exactly if they were not. |
| `RecallSawOneCommittedState` | A recall that succeeded has seen the rows of one committed state, not a mixture. |
| `SomebodyOwnsEveryPendingOperation` | While the server runs, some thread works on every pending operation or will, whatever errors there were. |

| Property | In plain words |
| --- | --- |
| `HistoryOnlyGrows` | No committed effect is ever undone or reordered. |
| `FinishedIsFinal` | A result never changes. It can only expire or be forgotten with its namespace. |
| `EveryOperationCompletes` | If crashes and errors stop, every pending operation finishes, without another start of the server. |
| `EveryRequestIsAnswered` | Every request is answered, unless the server died. |

## What TLC explored

Two names, two keys, one retry; two workers on a shared machine with four cores.

| Configuration | Requests | Crashes | Errors | Distinct states | Time |
| --- | --- | --- | --- | --- | --- |
| `Durability.cfg` | put, drop, copy, recall | 2 | 1 | 1,021,029 | 1 min 37 s |
| `DurabilityRivals.cfg` | put, two copies to one name, a bad batch | 2 | 1 | 1,931,786 | 1 min 10 s |
| `DurabilityEmptied.cfg` | put, clear, recall, copy over the emptied name, put | 1 | 0 | 1,825,924 | 1 min 28 s |
| `DurabilityLive.cfg` | put, copy, recall; with both liveness properties | 2 | 1 | 229,638 | 1 min 41 s |
| `DurabilityStorageErrors.cfg` | put, copy; with `EveryOperationCompletes` | 0 | 4 | 5,422 | 2 s |
| `DurabilityGroups.cfg` | put, clear, a bad batch, put to the other name, drop; up to 3 writes for each commit | 2 | 1 | 69,140 | 8 s |
| `DurabilityGroupsLive.cfg` | the first four of these; up to 4 for each commit; with `EveryRequestIsAnswered` | 2 | 1 | 14338 | 10 s |

`DurabilityStorageErrors.cfg` has more errors than quick retries and no restart. Before the fix it violated `EveryOperationCompletes` and showed a defect of the product, now fixed: after five storage errors in a row `operations.run` left the operation pending until the next start, and the recovery at the start finished an operation with an error of status 503 after a single one. Now both leave such an operation to a background thread, which tries it again after 8 seconds and then after pauses that double up to a minute. An error of status 503 is no longer the result of a storage error.

## How the code is compared

1. The script has a transcription of the specification in Python. For six small scenarios, two of them with shared commits, TLC exports all states and transitions, and both sets have to be equal to those of the transcription.
2. Random histories run the real application, called through its ASGI interface, in a forked process with the real recovery and index worker. A gate at the start of every transaction and before every answer lets one thread go on at a time. The process is killed with signal 9 at a random SQL statement, just before a commit, just after it, before an answer, or between two steps, and up to three more processes continue on the same database. SQL statements also fail at random. After every step a new connection reads all rows, lifetimes and operations, and they have to be those of the model. So do every status, every poll, the next transaction of every thread, and what another connection reads in the middle of a transaction. A process that ends its work without a kill has to leave nothing pending, however many errors it had. The thread that retries operations runs with one operation at a time here, so that each is one actor.
3. A real server under Uvicorn is killed with signal 9 while four clients write, copy, measure recall and poll. Each has two namespaces of its own and at most two operations it has not seen finished. The transactions are not controlled there, so the script looks for any order that explains all answers and the state after each restart.

## What is not covered

* SQLite, the file system and the disk. A killed process does not lose what the operating system holds in memory; power loss is SQLite's part, and [test_durability.py](../tests/test_durability.py) checks that every write asks for the flush.
* Errors that SQLite reports for a commit that did take effect.
* The two phases of filter writes, patches, conditional writes, branches, schema changes, encryption, and writes that call an embedding provider. [FilterWrites.tla](FilterWrites.tla) covers the first.
* The contents of a recall result beyond the rows that it saw, time limits and the query gate during a recall, and the limit of queued recalls.
* The index and other derived data; see [WorkerBuilder.tla](WorkerBuilder.tla). The time to live is an action that may happen at any time to a finished operation, not a clock.
* In the random histories, two transactions never overlap, except for the reads inside a transaction, so no write shares a commit there. That happens in the third part and in [test_group_commit.py](../tests/test_group_commit.py), which also kills a process between the savepoints and the commit. The pauses between retries are left out.
* An orderly stop. For stored data it is a crash between two steps.
* TLC checks the listed configurations, not every number of requests, names or crashes.

## Faults planted to test the check

Each was put into a scratch copy of the code, and each was found: a copy published in one transaction and recorded as finished in the next; a recovery that skips operations that had already begun; a clean-up that also deletes pending operations; a recall that does not look again at the lifetimes when it stores its result; a write that commits in the middle; an answer before the commit; a request or a recovery that does not leave an operation to the thread that retries. The first two and the answer before the commit were also found with the killed servers alone. Five changes to the specification, among them an answer before the commit and a commit with rows missing, each violated an invariant.
