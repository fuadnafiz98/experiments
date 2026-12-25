# Query slots, time limits and disconnects

Two specifications cover `reef/admission.py`, `reef/deadline.py` and the `run_query` function of `reef/api.py`, which joins them. [Admission.lean](../proofs/Admission.lean) proves the arithmetic of the slots, and [ArrivalOrder.lean](../proofs/ArrivalOrder.lean) the queue as a sequence of whole events. Both leave out what happens between two uses of a lock, the wait for an executing slot, disconnects and the time limit. These specifications add that.

## What is modelled

[QueryAdmission.tla](QueryAdmission.tla) follows each query through its ticket, the slots of its namespace, the executing slot, its work, and the return of all three. Each step is one use of a lock or the code between two uses. `asleep` holds the threads that wait on a condition and have not been notified, so a missing wake-up is visible. A client can leave and the time limit can pass before every step. `Patience` is the timeout of the gate: `none` for 0, `limited` for any other, and `unlimited` to show that nothing depends on giving up.

| Phase | The query |
| --- | --- |
| `new`, `ticketed` | has no ticket yet; has one and goes to the gate |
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
| `NoLostWakeUp` | Nobody sleeps while it could go on. |
| `OutcomeIffEnded` | A query has an outcome exactly when its work or its wait has ended. |
| `NoOvertaking` | A query gets slots only when no earlier query of its namespace waits, even if it would fit. |
| `NobodyJumpsAhead` | Nobody enters the queue in front of a waiting query. |
| `StoppedNeverStarts` | A query whose client has left or whose time is over never starts its work. |
| `StoppedNeverAnswers` | Such a query never ends its work with an answer. |
| `RefusedOnlyWhenFull` | A query is refused only while it is blocked by what others hold or by its place in the queue. |
| `EveryQueryEnds` | Every query that has started ends, if threads run and the work of each query ends. |
| `EveryWaiterIsAdmitted` | Without timeouts, every waiting query gets its slots and an executing slot. |
| `NeverSleepsPastAStop` | The watchdog never sleeps past the time limit of a watched query. It looks at a query that must stop again after one interval, or its wake-up is on the way. |
| `OnlyDueQueriesAreInterrupted` | Only a watched query that must stop is interrupted. |
| `SomeoneWatches` | The thread exists while a query is watched. |
| `DueQueriesEnd` | A query that must stop ends, even in a statement that would never end. This assumes that a query which keeps leaving its statements reaches a check in the end. |

| Configuration | Queries | Distinct states | Time |
| --- | --- | --- | --- |
| `QueryAdmission.cfg` | 4 in one namespace, 1 executing, 3 tickets, disconnects and time limits | 434,900 | 49 s |
| `QueryAdmissionMixed.cfg` | 5 in two namespaces, one pinned, one with too many slots, 2 executing | 333,808 | 46 s |
| `QueryAdmissionLive.cfg` | 4, with `EveryQueryEnds` | 88,163 | 80 s |
| `QueryAdmissionPatient.cfg` | 4 that never give up, with `EveryWaiterIsAdmitted` | 57,056 | 126 s |
| `QueryWatchdog.cfg` | 3 | 807,686 | 33 s |
| `QueryWatchdogLive.cfg` | 2, with `DueQueriesEnd` | 12,636 | 11 s |

The times are from one TLC worker on a busy machine with four cores.

## The comparison with the server

`scripts/refine_admission_deadline.py` has three parts.

1. It has a Python transcription of the steps. For eight small configurations it compares every state and every step with the graph that TLC writes.
2. It runs random queries through the `run_query` of the HTTP application, in one thread each. A scheduler stops the threads at every use of a lock, chooses who goes on, and owns the clock. After every step, the tickets, slots, queues, sleeping threads, running work and outcomes must be those of a step of the specification. It also checks what the specification leaves out: a query is refused no earlier than its timeout, and the wait at the gate extends the wait for an executing slot.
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
- The wait for an executing slot has no order, in the code and here.
- The specification has no durations: a waiting query may give up at any time. Only the traces check when it does.
- The watchdog specification leaves out how `watch` and `interruptible` turn an error of SQLite into an answer to the client. The traces cover this for `SQLITE_INTERRUPT` only.
- The route closes its own time limit after `run_query` has returned, so an answer can still become a time-out after its slots are free. The traces ignore that last check.
- The traces replace the worker threads of AnyIO and the lock of `Condition`. Python's own locks, the operating system, SQLite's reaction to an interrupt, and the cancellation of an asyncio task are not modelled. The third part runs the first three without comparing them step by step.
- Queries that call a model provider pass a second limit first, which is the same class. The traces do not include them. `Store.admit_query`, which background operations use, takes the same slots without the check for a client that has left.
