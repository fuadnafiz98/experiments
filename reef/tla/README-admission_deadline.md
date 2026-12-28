# Query slots, time limits and disconnects

Two specifications cover `reef/admission.py`, `reef/deadline.py` and the `run_query` function of `reef/api.py`, which joins them. [Admission.lean](../proofs/Admission.lean) proves the arithmetic of the slots, and [ArrivalOrder.lean](../proofs/ArrivalOrder.lean) the queue as a sequence of whole events. Both leave out what happens between two uses of a lock, the wait for an executing slot, disconnects and the time limit. These specifications add that.

## What is modelled

[QueryAdmission.tla](QueryAdmission.tla) follows each query through its ticket, the slots of its namespace, the executing slot, its work, and the return of all three. Each step is one use of a lock or the code between two uses. `asleep` holds the threads that wait on a condition and have not been notified, so a missing wake-up is visible. A client can leave and the time limit can pass before every step. `Patience` is the timeout of the gate: `none` for 0, `limited` for any other, and `unlimited` to show that nothing depends on giving up.

`Owner` says who a query counts for in the fair share: its namespace, its API key, or one for all (`REEF_QUERY_SHARE`). `line` has the queries of each owner that wait for an executing slot, `owners` the owners with a ticket in the order in which they last started a query, `takenBy` who took the ticket of a query, and `lately` the owners that had a query within the last second, whose end is the step `Forget`.

A query whose wait for an executing slot is over takes a slot that is free even beside the query whose turn it is (`StartLate`), and is refused only if there is none (`GiveUpAtLimit`). It may then pass earlier queries of its owner, whose own time is not over. A query that waits behind the share also wakes by the clock when the other owners count as gone. In the specification it looks again at any time once it is its turn (`LookAtLimit`).

| Phase | The query |
| --- | --- |
| `new` | has no ticket yet |
| `warning`, `ticketed` | has one, taken from another query that it still has to wake at the gate; has one and goes to the gate |
| `queued`, `gated` | waits at the gate; holds slots of its namespace |
| `lined`, `admitted` | waits for an executing slot; holds one and has not started |
| `working` | runs |
| `exec`, `gate`, `ticket` | has ended, and must still return the executing slot, the slots of the namespace, the ticket |

[QueryWatchdog.tla](QueryWatchdog.tla) follows the thread that interrupts long SQLite statements: when it sleeps, for how long, and who wakes it. A client that leaves sets its event and wakes the thread in two steps. Time passes in ticks.

## What is checked

| Invariant or property | Meaning |
| --- | --- |
| `WeightsWithinLimit` | The queries that hold slots of a namespace never hold more than the limit together. |
| `ExecutingWithinLimit`, `TicketsWithinLimit` | The same for executing queries and for queries in the server. |
| `EverySlotAccountedFor` | The three counters always equal what the queries hold. A slot returned twice or never, on any path, breaks this. |
| `NothingLeftBehind` | When no query is on its way, all counters are 0, and nobody is queued or asleep. |
| `QueueIsWhoWaits` | The queue of a namespace has each waiting query once and nobody else. |
| `LinesAreWhoWaits` | The line of an owner has each of its queries that wait for an executing slot once and nobody else. |
| `NoLostWakeUp` | Nobody sleeps while it could go on. One whose owner runs its share may sleep until one of those queries ends or no other owner counts as present. |
| `OutcomeIffEnded` | A query has an outcome exactly when its work or its wait has ended. |
| `NoOvertaking` | A query gets slots only when no earlier query of its namespace waits, even if it would fit. |
| `NobodyJumpsAhead` | Nobody enters the queue in front of a waiting query. |
| `StoppedNeverStarts` | A query whose client has left or whose time is over never starts its work. |
| `StoppedNeverAnswers` | Such a query never ends its work with an answer. |
| `RefusedOnlyWhenFull` | A query is refused only while it is blocked by what others hold or by its place in the queue; at the executing slots only if none is spare. |
| `NotRefusedBesideAHog` | A query gets a ticket if another owner with a waiting query holds more than half of them. |
| `TakenFromTheLoudest` | A query loses its ticket only while it does not run, and only to an owner that holds at least two fewer. |
| `ShareBesideOthers` | While another owner has a query, or had one lately, nobody starts one in turn beyond the share, a quarter of the executing slots. |
| `LateOnlyInASparePlace` | A query that starts out of turn has waited its time, and leaves a free slot for the query whose turn it is. |
| `FewestGetsTheNextPlace` | A free executing slot goes to the owner that runs the fewest queries, late starts apart. |
| `StartsInOrder` | The queries of one owner start in the order in which they came to wait for an executing slot, late starts apart. |
| `EveryQueryEnds` | Every query that has started ends, if threads run and the work of each query ends. |
| `EveryWaiterIsAdmitted` | Without timeouts, every waiting query gets its slots and an executing slot. |
| `NeverSleepsPastAStop` | The watchdog never sleeps past the time limit of a watched query. It looks at a query that must stop again after one interval, or its wake-up is on the way. |
| `OnlyDueQueriesAreInterrupted` | Only a watched query that must stop is interrupted. |
| `SomeoneWatches` | The thread exists while a query is watched. |
| `DueQueriesEnd` | A query that must stop ends, even in a statement that would never end. This assumes that a query which keeps leaving its statements reaches a check in the end. |

| Configuration | Queries | Distinct states | Time |
| --- | --- | --- | --- |
| `QueryAdmission.cfg` | 4 of two owners, 1 executing, 3 tickets, disconnects and time limits | 2,966,244 | 171 s |
| `QueryAdmissionMixed.cfg` | 5 in two namespaces, one pinned, one with too many slots, 2 executing | 1,140,748 | 75 s |
| `QueryAdmissionLive.cfg` | 4, with `EveryQueryEnds` | 591,984 | 347 s |
| `QueryAdmissionPatient.cfg` | 4 that never give up, with `EveryWaiterIsAdmitted` | 143,984 | 114 s |
| `QueryWatchdog.cfg` | 3 | 807,686 | 33 s |
| `QueryWatchdogLive.cfg` | 2, with `DueQueriesEnd` | 12,636 | 11 s |

The times are from a busy machine with four cores, with two TLC workers for `QueryAdmission` and one for `QueryWatchdog`.

## The comparison with the server

`scripts/refine_admission_deadline.py` has three parts.

1. It has a Python transcription of the steps. For 13 small configurations it compares every state and every step with the graph that TLC writes.
2. It runs random queries through the `run_query` of the HTTP application, in one thread each. A scheduler stops the threads at every use of a lock, chooses who goes on, and owns the clock. After every step, the tickets, slots, queues, sleeping threads, running work and outcomes must be those of a step of the specification. It also checks what the specification leaves out: a query is refused no earlier than its timeout, one that may start because the others count as gone does not sleep past that moment, and the wait at the gate extends the wait for an executing slot. The setup of each trace chooses a share by namespace or for all.
3. It sends requests to the whole ASGI application in free-running threads, some with endless statements and a client that leaves. It checks that each ends within 10 seconds after its client has left, and that nothing is held at the end.

`scripts/refine_query_watchdog.py` does the first two parts for the watchdog. It uses the real `query_deadline`, `until_client_leaves`, `interruptible` and `watch`, over connections that only record their interrupts.

## Run it

From `reef/`, with `TLA2TOOLS` set to the path of `tla2tools.jar`:

```sh
for name in QueryAdmission QueryAdmissionMixed QueryAdmissionLive QueryAdmissionPatient; do
  java -XX:+UseParallelGC -cp "$TLA2TOOLS" tlc2.TLC -noGenerateSpecTE -metadir "$(mktemp -d)" \
    -config tla/$name.cfg tla/QueryAdmission.tla
done
for name in QueryWatchdog QueryWatchdogLive; do
  java -XX:+UseParallelGC -cp "$TLA2TOOLS" tlc2.TLC -noGenerateSpecTE -metadir "$(mktemp -d)" \
    -config tla/$name.cfg tla/QueryWatchdog.tla
done
python -m scripts.refine_admission_deadline
python -m scripts.refine_query_watchdog
```

`REEF_ADMISSION_SEED`, `REEF_ADMISSION_TRACES`, `REEF_ADMISSION_REQUESTS`, `REEF_WATCHDOG_SEED` and `REEF_WATCHDOG_TRACES` set the seeds and the sizes. Each script compares 4,000 traces by default and takes about three minutes on a busy machine.

## What is not covered

- TLC checks the configurations above, not every number of queries. The traces add up to 8 queries with the real limit of 16 slots.
- A client that leaves while its query waits is not noticed until the query gets its slots or gives up. Until then the query keeps its ticket and its place, and holds back later queries of the namespace. The specification describes this, and no property forbids it.
- How long an owner counts as present after its last query (one second) is a duration, so here it may end at any time. The benefit of the share is measured, not proven: `benchmarks/use_cases/notion.py`, phase `noisy`.
- TLC runs with one or two executing slots, where the share is one. The traces use larger ones.
- The specification has no durations: a waiting query may give up, or start late, at any time. Only the traces check when it does.
- The watchdog specification leaves out how `watch` and `interruptible` turn an error of SQLite into an answer to the client. The traces cover this for `SQLITE_INTERRUPT` only.
- The route closes its own time limit after `run_query` has returned, so an answer can still become a time-out after its slots are free. The traces ignore that last check.
- The traces replace the worker threads of AnyIO and the lock of `Condition`. Python's own locks, the operating system, SQLite's reaction to an interrupt, and the cancellation of an asyncio task are not modelled. The third part runs the first three without comparing them step by step.
- Queries that call a model provider pass a second limit first, which is the same class with one owner. The traces do not include them. `Store.admit_query`, which background operations use, takes the same slots without the check for a client that has left.
