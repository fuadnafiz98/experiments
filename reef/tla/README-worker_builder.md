# The model of the background worker and the index builder

[WorkerBuilder.tla](WorkerBuilder.tla) models how Reef builds index entries in short steps while clients write: `Worker` in [worker.py](../reef/worker.py), `Startup` in [maintenance.py](../reef/maintenance.py), and in [builder.py](../reef/builder.py) both the build of a whole index from nothing (`run`) and the switch to other full-text options (`change_sets`, `run_sets`). [refine_worker_builder.py](../scripts/refine_worker_builder.py) compares the model with the real code.

[WorkerStep.lean](../proofs/WorkerStep.lean) covers the two-phase steps of the vector index and is not repeated here.

## Commands

Run them from `reef/tla`, with Java and the path of `tla2tools.jar` in `TLA2TOOLS`. Add `-metadir DIR` to keep the files of TLC out of the repository.

```sh
java -cp "$TLA2TOOLS" tlc2.TLC -workers 2 -config WorkerBuilder.cfg WorkerBuilder.tla
```

The comparison runs from `reef/` in the Python environment of the tests:

```sh
python -m scripts.refine_worker_builder
REEF_WORKER_BUILDER_SEED=2 REEF_WORKER_BUILDER_TRACES=1000 python -m scripts.refine_worker_builder
```

It exits with 1 on any difference, and also if one of the events listed in `EXPECTED` never happened in a run of 200 traces or more. `REEF_WORKER_BUILDER_TLC=0` leaves out the part that needs Java.

| Configuration | What it checks | Result |
| --- | --- | --- |
| `WorkerBuilder.cfg` | Safety: 2 documents, 2 options and none, 3 stored names, stops and starts, crashes, foreign writes | 211,666 distinct states, 2 minutes |
| `WorkerBuilderWide.cfg` | Safety: 3 documents, foreign writes, writes without an index, namespaces so small that one write builds them; no stop and start | 92,228 distinct states, 2 minutes |
| `WorkerBuilderLive.cfg` | Safety and liveness: as the first, without stop and start | 73,222 distinct states, 1.5 to 3.5 minutes |
| `WorkerBuilderFilters.cfg` | Safety and liveness for the switch of `filterable`: 2 documents with 2 values, one of them missing, failures and all other events | 66,942 distinct states, 1 minute |
| `WorkerBuilderFails.cfg` | Safety and liveness: as `WorkerBuilderLive.cfg`, with up to 2 failures of the job in a row | 167,398 distinct states, 3.5 minutes |

Each run explored every reachable state, with two TLC workers on a busy machine with four cores.

`WorkerBuilderGivesUp.cfg` is expected to fail; see "Known limits of the code".

`Attempts` is the number of failures in a row after which a job is given up, 3 here and 8 in the code. `Faults` is the most failures in a row that happen: 0 in the first three configurations, 2 in the next two and 3 in `WorkerBuilderGivesUp.cfg`.

## What is modelled

One namespace with one attribute. `db` is what is stored: the documents, the option that clients asked for (`want`, 0 is no search), the state of the index (`meta`), whether something changed the documents without telling the index (`stale`), the cursor of a build from nothing, and for each stored name of the attribute a set (`sets`) and its entries (`rows`). An entry is a number made of the option and the value of the document, so that an entry of old options or of an old document differs from the right one. 99 stands for rows that nobody may read. Set 0 has the name of the attribute, set n the name `$n:` and the attribute.

Each action is one write transaction or one change of the queue of the worker: a write with any new documents and options, a step of `run_sets`, a step of the startup backfill, a failure of the job, which queues it again until it failed too often in a row, a stop and start that leaves the old threads behind with one more transaction to make, a crash, a write by a program that does not maintain the index, and a write by a server with `REEF_INDEX=0`. The look of the startup backfill is one action: the real one reads all namespaces in one transaction and takes the write lock only for those that this read found not complete, which look again under the lock. A step may index any number of documents, because the real one ends by the clock. `Kind = "filters"` is the switch of `filterable`, which has no old entries to serve meanwhile.

## What is checked

| Name | Meaning |
| --- | --- |
| `ReaderSeesACompleteIndex` | In every committed state, the entries that a reader is told to use are exactly those of the committed documents under one set of options: the old index or the new one, never a mixture, and no write is lost at the moment of the switch. |
| `FinishedPartIsExact` | An unfinished build has the right entries for all documents up to its cursor and none beyond it, whatever was written meanwhile. So it can go on after a crash. |
| `OneBuildAtATime` | At most one set is being built and at most one old set serves, and the one being built is for the options that clients asked for last. |
| `NothingLeaks` | Rows that no reader and no set uses do not stay behind. |
| `NoBuildIsForgotten` | While the process is up, unfinished work is always queued, running, about to be queued, or left to the backfill. |
| `OnlyTheWantedIndexIsPublished` | Readers switch only to the options that clients want at that moment. |
| `TheOldIndexServesUntilTheSwitch` | A change of options does not take the index away from readers, unless it switches search off. |
| `CompletedWorkSurvivesACrash` | A crash and a start change nothing that is stored. |
| `EveryBuildIsPublished` | If writes, stops and crashes end, then from some moment on the index is complete, for the wanted options, and nothing is left to delete. |
| `TypeOK` | Every variable has a value of its type. |

`running` is one variable, because the worker has one thread. Beside it there may be threads that a stop has abandoned; the invariants hold with their late transactions too.

The last property assumes fairness: each thread runs again and again, a step that can change something does so in the end, and a lock held by others is free in the end.

## What the comparison does

The default is 200 histories of about 40 events, some 8,000 compared transactions and answers.

1. The actions are written a second time in Python (`Model`). For five small sets of constants, TLC exports every reachable state and every transition, and both sets must be equal to those of the Python version.
2. Real stores run random histories: a `Store`, a `Startup` and a `Worker` with their own threads. The program holds each background thread at the start of a write transaction and decides who goes next, so a seed repeats a history. After each transaction it reads the tables with its own SQL, turns them into a state of the model, and requires that the model allows it. The expected words of each text are a table in the script, not a call of the tokenizer.
3. A crash copies the database file and its log in the middle of a transaction, after a commit but before what follows it, or between two transactions. A new store opens the copy.
4. Some steps of `run_sets` end with an error before the commit. The job must be queued again and the count of its failures must be that of the model. The pause is 0 here.
5. Readers open a transaction, stay in it while others write, build and switch, and then query. The answer must be that of the state in which they began, and must come from the index if the state has one.
6. `index.verify` must find nothing in any state with a valid index. At the end of each history all threads run until nothing is left, and the index must be complete.

## Known limits of the code

- **A build that keeps failing is given up.** After 8 failures in a row with an error that is not about a lock, over about two minutes, `Worker` logs `giving up` and leaves the build to the next write that needs one or the next start. The old options keep serving and the metadata say `updating` meanwhile. `WorkerBuilderGivesUp.cfg` shows it.

## Findings that are fixed

- **Fixed: a set build that failed once was not tried again.** `Worker._run_job` logged an error that was not about a lock and forgot the job. Now it queues the job again after 1 second, and after twice the pause for each further failure. `WorkerBuilderFails.cfg` has such failures, and `NoBuildIsForgotten` and `EveryBuildIsPublished` hold. Tests: [test_failed_builds.py](../tests/test_failed_builds.py).
- **Fixed: a rebuild of an empty namespace could leave no index.** `builder.run(anew=True)`, which `python -m reef.index rebuild` calls, computed the signature of the index before it forgot the sets. If the options were switched before and all documents deleted since, it reported success with an index that nobody trusted. Now it forgets the sets first. The model has no action for that command; the same tests cover it.

## What is not covered

- SQLite is assumed to give readers a snapshot, to commit a transaction as a whole and to recover its log. The crashes of the comparison exercise the recovery after the end of a process, not a power failure.
- The tokenizer, the ranking and the lookup of filters are only exercised by a few queries.
- The build from nothing also writes vectors, which the comparison leaves out, and the upgrade of format 4 is not modelled.
- Several attributes that change together share the steps of a build; the model has one. Copies, branches, deleted namespaces, attributes that leave the schema, pinned namespaces, encryption and the command-line rebuild are left out.
- A store without a worker does the same steps in the thread of the writer. That mode is not modelled.
- More than one abandoned thread of a kind, several server processes and the real timing of the steps are not covered.
- TLC checks all states for the small constants in the configurations. That is evidence and not a proof for larger ones. The indexes of a text switch never start on a name with old rows, so only the filter configuration exercises the clearing before a build.
