# Phase 1 review: first implementation against plan v4

Reviewed at commit `733d527`. Baseline when reviewed:
`uv run pytest -q tests` gives 266 passed, 2 skipped; `lint-imports` keeps its 3 contracts.

Scratch scripts are in `/tmp/claude-0/s/685571608077/scratchpad/review/`. Run the pytest ones
from `eve-python/` with:

```text
uv run python -m pytest -q <script> -c pyproject.toml --rootdir . -s
```

A scratch test that **fails** is a reproduced bug: each asserts the correct behaviour.

Marks: **CONFIRMED** means reproduced with the named script. **PLAUSIBLE** means read in the
code, with a concrete scenario, but not reproduced.

## 1. Verdict

The storage core is a sound base. The fenced commit, accept-and-claim, gapless line numbers,
the inbox states and `release(seen_inbox_seq)` do what plan v4 says, on both stores, and I
found no way for a stale owner to write state, lines or history. The new stored-progress
design is the right call for eve's client and recovers correctly after a crash.

The layers above the store are not yet sound. The engine slice writes model history that a
real provider rejects in two common cases (two tool steps in one turn; a message sent while a
tool runs). Cancel is wrong in four ways. The SQLite store can be wedged for the life of the
process by one cancelled write. On Postgres, losing the liveness connections makes two healthy
workers steal sessions from each other without end. None of these is caught by the current
tests, because the scripted model accepts any history and the crash tests cover 4 of about 25
one-node rows.

So: keep the store and the actor shape, fix the items in section 4 "before continuing", and
do not build more on `engine/core.py`. It is a slice to be replaced by the kernel port (1.1
to 1.3, 1.9), and most engine findings below disappear with that port if eve's tests come
with it.

## 2. Findings

Most severe first.

### F1. One cancelled write wedges the SQLite store. CONFIRMED

`store/sqlite.py:149`, `:300`, `:497`. `await db.execute("begin immediate")` is outside the
`try` that rolls back. aiosqlite runs the statement in its thread even when the awaiting task
is cancelled. A task cancelled while it waits on `BEGIN` leaves the one connection inside an
open transaction with nobody to end it.

After that, every `accept`, `commit` and `append_progress` fails with `cannot start a
transaction within a transaction`. The autocommit statements (`claim`, `heartbeat`,
`release`, `register_worker`) silently join the dangling transaction and are rolled back when
the process exits.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/sqlite_wedge.py`. Output: three
  writes fail, a `release` reports success, and after a restart the session is still owned.
- Triggers today: `Actor.stop()` cancels drive tasks that may be in a commit (`actor.py:231-233`);
  the lease keeper cancels a drive it believes lost (`actor.py:378-381`, see F13).
- A second form: a task cancelled while it waits on `COMMIT` gets `OperationalError` from the
  `rollback` in the handler instead of `CancelledError`, although the commit landed. In
  `_drive` that takes the `except Exception` branch and schedules a 5 s retry instead of
  handing over.

Fix: run each write transaction as one unit that cancellation cannot split. Put the whole
`begin ... commit` body in one function executed in the SQLite thread (one `await`), or wrap
the body in `asyncio.shield` and await it to the end before re-raising. Move `BEGIN` inside
the `try`. Add a conformance test that cancels a commit at every await.

### F2. Lost liveness connections make live workers steal from each other. CONFIRMED

`store/postgres.py:43-48`, `:215-231`, `:283-299`, `:495-509`. A worker is "live" only while
its dedicated connection holds the advisory lock. Nothing watches that connection. When it
drops (Postgres restart, failover, idle timeout, a network blip) the worker keeps
heartbeating through the pool and keeps driving, but `claim` and `sweep` treat its leases as
free.

One worker without its lock loses every session to the next sweep of any other worker. When
all workers lose their locks at once, which is what a Postgres restart does (row P2), each
one steals the other's sessions every 250 ms. A step can only finish if its model call is
shorter than the time until the other side steals back.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_pg.py`,
  `test_liveness_loss_makes_workers_steal_from_each_other`. Two actors, both liveness
  backends terminated, a model that answers in 3 s. Result after 20 s: turn not settled,
  fence 22, 16 model requests.
- Stolen sessions with a started tool are settled outcome-unknown, so this also produces
  false unknowns and repeated tool calls.

Fix: the store must own the liveness connection's health. On loss, re-take the lock on a new
connection (same key), and until it is held again treat the worker as draining: stop
claiming. Add `set tcp keepalives` as the design says. Independently, make the dead-owner
rule conservative: treat an owner as dead only if it has no lock **and** its
`eve_workers.seen_at` is older than a couple of heartbeats; write `seen_at` in the heartbeat
statement. Test: terminate the liveness backend of two live workers and require the turn to
finish with at most one extra model call.

### F3. A turn with two tool steps repeats earlier tool results in history. CONFIRMED

`engine/core.py:325-328` and `_tool_message`, `:904-922`. `turn["calls"]` keeps every call of
the turn. The tool message built after each step lists all of them, not only the calls of
the step that just finished.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_engine_bugs.py`,
  `test_two_tool_steps_duplicate_tool_results`. The second tool message carries two results:
  the first step's call again, then the second step's.
- Providers reject a tool result whose call is not in the preceding assistant message. Any
  real agent that calls tools in two consecutive steps fails its third model request. The
  scripted model accepts anything, so no test sees it. The same loop is used by
  `_cancel_turn` (`:858-859`).

Fix: record on each call the step (or run) that requested it and build the tool message from
that step's calls only. Add a history validator to `ScriptedModel` (every tool result follows
its call; no call without a result; no duplicates) so every test checks this.

### F4. A message sent while a tool runs lands between the tool call and its result. CONFIRMED

`engine/core.py:260-272` runs before `:325-328`. At the step boundary after the tools, the
steering block appends the user message to `history_append` first, and the tool message
second.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_steer_order.py`. Roles in the
  next request: `system, user, assistant, user, tool`.
- Providers require the tool results directly after the assistant message that made the
  calls. Sending a message during a tool call is the ordinary steering case.

Fix: flush the settled results into history before consuming steering input. The validator
from F3 catches a regression.

### F5. A cancel stays armed and cancels the next turn. CONFIRMED

`actor/actor.py:345-347` clears `d.cancel` only when the inputs read at the top of the loop
contained a cancel. A cancel that arrives during a model step is not in that list. The model
step settles the turn `cancelled` from the flag alone (`engine/core.py:443-447`, `:469-490`)
and returns. If a queued message is waiting, the next step starts the next turn with
`host.cancel` still set, and the first interrupt of any kind cancels it.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_engine_bugs.py`, `test_cancel_flag_leaks_into_next_turn`. Turn 0 is cancelled
  as asked; turn 1 is cancelled when a third, ordinary message arrives.

Fix: a cancel must be applied by consuming its inbox row, not by a flag that outlives it.
On an interrupt, read the pending inbox; if it holds a cancel that targets the running turn,
abort the model call and settle the turn in the commit that consumes that row. Then the flag
is only a hint to look, and can be cleared whenever the inbox was read.

### F6. A cancel that arrives after a mid-stream crash leaves the model run open. CONFIRMED

`engine/core.py:222-225` returns before the open-run recovery at `:282-294`, and
`_cancel_turn` (`:835-861`) knows nothing about `turn["open_run"]`.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_progress_crash.py`,
  `test_crash_mid_stream_then_cancel`. The ported checker reports
  `closure: run "run_0" is still open when turn "turn_0" ends`.
- A client that followed the dead run keeps its partial text as live output of a settled
  turn.

Fix: do recovery (open run, started calls) first in `step`, before any input is applied, as
`settleInterruptedCalls` does in eve. Add crash tests for the open run (section "Test gaps").

### F7. An approval answer without `optionId` approves. CONFIRMED

`engine/core.py:761`: `ans.get("optionId", "approve") == "approve"`. The HTTP schema allows
`{"interactionId", "text"}` with no `optionId` (`docs/design/http-contract.md`, section 1).

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_engine_bugs.py`, `test_text_answer_without_option_approves`. The answer
  `{"text": "no, do not"}` runs `delete_file`.

Fix: approve only on an explicit `optionId == "approve"`. Text that matches no option must
not authorize anything (plan 7.4, items 5 and 6). An approval gate must fail closed.

### F8. A step that raises is retried forever and writes nothing. CONFIRMED

`actor/actor.py:300-310` releases with a 5 s wake and no count. Anything that raises outside
the model stream loops for ever: a model factory that fails (`engine/core.py:360`), a history
row that no longer validates (`:362`), a bug.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_engine_bugs.py`, `test_model_factory_error_retries_forever`. 13 attempts in
  1.5 s (with `retry_s = 0.1`), no line in the stream, not even `session.started`. The caller
  sees an accepted message and silence.
- Related: there is no count of interrupted steps. eve fails the turn with
  `STEP_INTERRUPTED` after 3 (`MAX_TURN_INTERRUPTIONS`; crash-matrix section 2). A step that
  kills its worker is rerun without bound here.

Fix: keep an attempt count in the checkpoint, written by the recovery commit. After the
limit, settle the turn `failed` with a code and keep the session open. Use exponential
backoff for the retry wake.

### F9. Cancelling a drive does not stop its model call. CONFIRMED

`engine/core.py:434-437`. `consume()` runs in its own task and the drive waits on it with
`asyncio.wait`, which does not cancel what it waits for. When the drive task is cancelled
(lease lost, shutdown), the model stream runs on to its end.

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_misc.py`,
  `test_model_stream_outlives_cancelled_drive`. 3 model events at `stop()`, 51 half a second
  later.
- Cost: tokens paid for a reply nobody will store; a progress write attempt every 30 ms that
  matches no row; after `store.close()`, errors from the orphan (`Task exception was never
  retrieved ... Cannot operate on a closed database`, seen in the F6 run).
- Same family: `asyncio.gather` in `_run_calls` (`:699`) does not cancel sibling tools when
  one result commit raises `LeaseLost`. `_StepHost.close()` (`actor.py:129-133`) cannot
  cancel a flusher that already set `self._flusher = None` (`:125`).

Fix: run the model call and the tool batch under an `asyncio.TaskGroup`, or cancel and await
the children in a `finally`. Make `close()` await the flusher.

### F10. The LISTEN connection is never re-opened. CONFIRMED

`store/postgres.py:159-168`. No termination listener, no reconnect, no wake-all after a gap
(actor-runtime.md section 5 requires all three).

- Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_pg.py`, `test_listener_connection_loss_is_permanent`. After the listener
  backend is terminated, no notification arrives again.
- Effect, permanent until restart: every stream reader falls back to its 1 s poll, so token
  streaming arrives in one-second chunks; cross-node steering and cancel wait for a
  heartbeat; unowned sessions wait for the sweeper. Nothing logs it.

Fix: a supervised listener task with reconnect and backoff, a log line, and one synthetic
wake to every subscriber after each reconnect.

### F11. Cancel does not match eve's contract. CONFIRMED (first two), PLAUSIBLE (rest)

- **The cancel's own delivery is settled `ignored / no-active-turn`** although it cancelled
  the turn, and `turn.settled` carries no cause (`engine/core.py:169-199`, `:487-488`). Plan
  7.5: the turn settles "with a cause naming the cancel's delivery". Script:
  `/tmp/claude-0/s/685571608077/scratchpad/review/test_engine_bugs.py`, `test_cancel_delivery_is_reported_ignored`. eve's client watches the
  facts of its `deliveryId`.
- **The `turnId` guard is ignored.** `http/app.py:149` passes it in the payload and the
  engine never reads it. A late cancel for an earlier turn cancels the running one. Script:
  `test_cancel_with_stale_turn_guard_cancels_current_turn`.
- **A cancel waits for running tools.** `_run_calls` watches neither `interrupt` nor
  `cancel`. Plan 7.5 has the slice abort at once and report the call as possibly partly run.
- **Every commit writes `cancel_requested = false`** (`actor.py:149-165` never sets the
  field). A cancel accepted on another node sets the flag and sends a wake. If the wake is
  handled after output started and the opening commit lands before the next heartbeat, the
  flag is gone: the run streams to its end, the turn settles `completed`, and the cancel is
  then settled `ignored`. With the listener down (F10) the heartbeat is the only path, so
  the window is the whole time before the opening commit. Fix with F5: the commit should
  leave the flag alone unless it consumed the cancel row
  (`cancel_requested = cancel_requested and not <consumed a cancel>`).

### F12. HTTP contract gaps against `docs/design/http-contract.md`. CONFIRMED

Script: `/tmp/claude-0/s/685571608077/scratchpad/review/test_misc.py`, `test_http_gaps` (prints a table, then fails on purpose).

| Contract | Implementation (`http/app.py`) |
|---|---|
| `/health` needs no auth (section 2) | `401` without a token (`:67-70`) |
| Message-free create returns a usable session (section 3) | Returns a `sessionId` that is never stored (`:87-93`); a send to it gets `404` |
| `operationId` makes create idempotent | Parsed, then ignored: two sessions. A retried create after a lost `202` (row R2) starts a second turn |
| Empty body on `POST /session/:id` is a prewarm (section 4) | `400 Expected a non-empty 'message' ...` |
| `/compact`, `/clear`, `/end`, `/reset` (section 5) | `404`; the engine settles such controls `refused / unsupported` |
| Stream opens with a heartbeat record (section 6) | First record is the first line |
| Read lease ends 60 s after opening | `runtime/stream.py:80-83` checks the lease only when the reader is idle |
| `500` bodies are `{"error", "errorId", "ok": false}` | Starlette's plain-text 500 |
| `clientContext`, `outputSchema`, `inbox`, file parts | Accepted by the parser and dropped; a file part becomes `unavailable` |
| Session access denied gives `409 session_not_active` on sends and controls | Unknown session gives `404` |

The client gate (`tests/client/gate.mjs`) covers health, info, one tool turn, a second turn,
snapshot, an idle cancel and a replay. It does not cover approvals, questions, steering, a
cancel during a turn, reconnect after `stream.lease-ended`, or a worker kill, which the
phase 1 definition of done lists. There is no differential gate yet.

### F13. Lease keeper races and missing self-fencing. PLAUSIBLE

- **Heartbeat against re-claim.** `_drive` releases and claims again when input arrived
  (`actor.py:283-290`). A heartbeat that runs between the two statements returns no row for
  the session, or the old fence, and the keeper cancels a healthy drive (`:377-382`). If the
  cancel lands while `claim` is awaited, `d.fence` is still the old one, the release in the
  handler matches nothing, and the row stays leased to this worker with no driver until the
  lease runs out. Fix: give each claim its own `_Driving` generation and have the keeper
  compare against the fence it sent, or skip sessions that are between release and claim.
- **No local deadline.** When heartbeats fail (`:370-372`) the drive carries on. Design
  3.2 and 3.4 rule 2 stop it at `lease - 1 s`. Row P1 depends on it.
- **The keeper shares the event loop.** A tool that blocks the loop longer than the lease
  loses the session to another worker while its side effect completes. The module docstring
  lists the thread as "not yet"; it should be done before a second node exists.
- **The flusher sees a lost lease and only sets `d.lost`** (`actor.py:117-119`, `:126`). The
  model stream runs to its end before the final commit fails. Cancel the drive there.

### F14. Stream reader cost and small contract misses. PLAUSIBLE

`runtime/stream.py`.

- `:48`, `:95-99`: every reader subscribes to one global `lines` channel and filters by
  session. Each notification is put on every reader's queue. With stored progress that is
  about 33 notifications per second per streaming session, times the number of open
  readers. Key the hub by session id.
- `:59`, `:70`: each wake costs two queries (`read_lines`, then `info`). With progress
  flushes that is about 66 queries per second per reader of a streaming session. Return
  `next_line`, `lines_closed`, `owner_id` and `runnable` with the lines in one statement.
- `bus` is accepted and never used. The memory bus is now publish-only.
- No tail-latency bound for a slow client (design section 4, "Slow clients").

### F15. Smaller store and actor points

- `store/sqlite.py:452-464`: `sweep` fetches `limit * 4` runnable rows oldest first, then
  filters out live owners in Python. Every driven session is `runnable = 1` (`actor.py:161`),
  and neither heartbeat nor `append_progress` touches `updated_at`. With little free capacity
  and a few long steps, an unowned session is not returned until those steps commit. Filter
  in SQL. PLAUSIBLE.
- `store/postgres.py:240-281`: creating the session and accepting the delivery are two
  statements, not one transaction as the port says. A crash between them leaves a session
  with no input. Harmless today; wrong for `operationId`. PLAUSIBLE.
- `store/postgres.py:57-71`: the `upd` CTE has no `not ended`. An accept that races the
  commit which ends a session can insert an inbox row and claim an ended session. Not
  reachable yet because nothing ends a session. PLAUSIBLE.
- `actor/actor.py:155`: every commit writes `context = {}`. Any context given at creation is
  erased by the first commit.
- `commit_id` is written and never read. The C1 row (connection drops during a commit) is
  handled by "raise, release, reload after 5 s" instead. That is safe, because the next
  owner reads the truth, but a landed tool-start commit becomes a false outcome-unknown.
  Acceptable for now; say so in the design.
- `actor/actor.py:401-411`: the wake listener sets `interrupt` for any wake of a driven
  session, including the notification of the accept that started the drive. If it arrives
  after the loop cleared the flag, the first model call is aborted before output and made
  again. Not reproduced on one node (0 of 20 in `/tmp/claude-0/s/685571608077/scratchpad/review/test_pg.py`,
  `test_own_notify_aborts_first_model_call`); more likely when the listener queue is behind.
  Also a `queue` message aborts a model call before output, which eve does not do
  (`isSteeringDelivery`). Decide from the inbox, not from the wake. PLAUSIBLE.
- A tool written as an async generator is stored as `"<async_generator object ...>"`
  (`engine/core.py:672-675`, `_jsonable`).

### Areas checked and found sound

- **Fence and CAS.** Commit matches `(fence, owner, version)` in one statement on Postgres
  and in one transaction on SQLite; lines, history, outbox and inbox changes are in it. A
  stale fence or version writes nothing. Concurrent commits: one wins.
- **Release and runnable.** `release(seen_inbox_seq)` compares under the row lock, and accept
  increments under the same lock, so input that arrives while a drive finishes either makes
  the release report runnable or claims the free row. I found no stranded-input ordering.
  Commits never release, so there is no commit-and-release race.
- **Mid-turn crash is always found.** Every commit writes `runnable = true`, so a dead owner's
  session is in the sweep.
- **Inbox taken and consumed.** A row is marked in the commit that puts it in the checkpoint;
  `pending_inbox` returns `pending` and `taken`, and `_admitted` skips what the state holds.
  A crash on either side of that commit neither loses nor repeats a delivery.
- **Outcome-unknown repair.** A started call without a result is settled, not re-run;
  idempotent tools re-run; a finished sibling's result is kept. Differences from eve: the
  outcome is `failed` with code `outcome-unknown` where eve uses its interrupted/abandoned
  outcomes and a fixed text ("... execution outcome is unknown; verify external state before
  repeating side effects"), and nothing counts interruptions (F8).
- **Sweep cost.** 10,000 driven sessions: sweep p50 3.4 ms
  (`/tmp/claude-0/s/685571608077/scratchpad/review/sweep_cost.py`).

### The stored-progress decision

**Is it right?** Yes. eve's own docs define a progress record as a stored line with a
position, its client counts it as one, and its workflow host stores them. eve's fenced host
does not, and has the cursor bug you hit (`hosts/runtime/fenced-strategy.ts:169` yields
progress at `position - 1`). The `position` transport record cannot repair a cursor that
went too far. The only other choice was to not send progress on this route, which gives up
token streaming for eve's client. Storing coalesced progress is the correct trade.

**Crash behaviour.** Checked with `/tmp/claude-0/s/685571608077/scratchpad/review/test_progress_crash.py`:

- A crash mid-stream leaves `model.requested`, `model.started` and some deltas. Recovery
  writes `model.settled failed`, a new run and a new part. The checker accepts the stream.
  The ported fold drops a run's previews on any `model.settled`
  (`protocol/projection/fold.py:398-401`), so the dead part's text disappears for clients.
- Use outcome `abandoned`, not `failed (worker-lost)`. The plan (7.6, crash-matrix M1, M2)
  and the protocol ("the attempt's output is void; readers drop its text") define it for
  exactly this. A `failed` run inside a turn that then continues will not match eve in the
  differential gate.
- The recovery fact is only written with the next run's first output
  (`engine/core.py:282-294` adds it to `line`; the commit is `open_run`). Until the new
  model produces a token, readers still see the dead run open with its partial text. Commit
  recovery facts at once after the claim. This also gives F8 its place to count.
- The cancel path skips recovery (F6).
- `append_progress` against a commit: serialized by the host lock; positions are assigned
  under the row lock; no gap or reorder found.
- `append_progress` against lease loss: fenced by fence and owner, so a zombie's deltas
  cannot land after a takeover. It does not stop the stream (F13).
- The opening commit clearing the caller's lists: correct as written. `step` does not reuse
  them, and every later path starts from `head = []`. It is fragile: the decrement of
  `n.run` and `n.part` in the steer path (`:452-453`) is safe only because `started_output`
  is set before the opening commit is awaited. Returning a small result object from the
  model step would be clearer than mutating four argument lists.
- There is no test of any of this in the suite: no conformance test for `append_progress`,
  no crash test with an open run.

**Cost.** Measured with `/tmp/claude-0/s/685571608077/scratchpad/review/stream_cost.py`: N
sessions each stream 100 tokens at 50 tokens per second, one process, local Postgres or a
SQLite file. "Baseline" flushes progress only before a commit.

| Store, sessions | Flush | Store writes per s | Commit p50 / p95 | Wall (ideal 2.0 s) |
|---|---|---|---|---|
| Postgres, 200 | baseline | 210 | 1.7 / 6.5 ms | 2.9 s |
| Postgres, 200 | 30 ms | 2,017 | 4.3 / 34 ms | 5.0 s |
| Postgres, 500 | baseline | 248 | 3.3 / 23 ms | 6.1 s |
| Postgres, 500 | 30 ms | 2,748 | 5.2 / 29 ms | 9.2 s |
| Postgres, 500 | 250 ms | 872 | 3.5 / 14 ms | 6.3 s |
| SQLite, 200 | baseline | 190 | 7.8 / 44 ms | 3.2 s |
| SQLite, 200 | 30 ms | 1,055 | 39 / 69 ms | 8.3 s |

Reading it:

- One streaming session writes about 25 rows and 25 fsynced transactions per second. That is
  fine for one session and for development.
- The writes go through the same pool (Postgres) or the same single writer (SQLite) as
  accepts and commits. At 200 streaming sessions, commit p95 rises about five times and the
  time to accept a new message rises with it. SQLite saturates near 1,000 writes per second.
- The extra commit per model step with output (`open_run`) is small next to the flushes. It
  does add one commit round trip to time-to-first-token, because the stream consumer waits
  for it before it buffers the first delta (`engine/core.py:416-418`).
- `eve_lines` grows by tens of rows per reply. Every replay from position 0 sends all old
  deltas. eve's workflow host has the same property.

Changes worth making, in order:

1. **One progress statement per worker per tick**, as the heartbeat already does: collect all
   sessions' buffered deltas and write them in one round trip (`unnest` of session id, fence,
   lines). Cost then stops scaling with the number of streaming sessions.
2. **Group-commit timing** instead of a fixed 30 ms: write at once when idle, and while a
   write is in flight collect the next batch. This is the rule the design already states for
   the committer.
3. **Keep progress off the commit path's resources**: its own connection, so a burst of
   deltas cannot queue an accept or a commit.
4. Do not switch the progress write to asynchronous commit without more thought. A lost
   progress write after clients counted its positions lets later lines reuse those
   positions, and a client's cursor then skips them.

**Docs now out of date:** streaming-and-api.md sections 1, 2 and 4 (progress "never"
stored, the `DeltaBus` with `after`), actor-runtime.md 4.2 ("Progress records never enter
the committer"), crash-matrix.md M1 and M2 ("The partial text was never stored", outcome
`abandoned`) and the guarantees row "A token delta: none". The open issue box in
http-contract.md section 6 is now decided.

### Test gaps

Crash matrix rows with a real kill today: R3, M3, T2 (twice), T6. One-node rows without a
test:

| Row | Why it matters here |
|---|---|
| M1, M2 | The open-run path of the new design. Add failpoints after the opening commit and after a progress flush. Include "cancel arrives before recovery" (F6) and "steer arrives before recovery". |
| M4 | Kill inside the commit statement on both stores. |
| M5 | Steer before output, then kill before the next commit. |
| T1, T3 | `tool.before` and `tool.after` failpoints exist and are not used. |
| T4, T5 | Two tools, one result committed; all results committed. |
| T7 | A zombie's start commit: the body must not run. |
| W2, W3, W5 | Answer or cancel accepted, kill before it is applied. |
| C1 | Fail the connection during a commit, on both sides of the write. |
| R2 | Retried create and retried send over HTTP (create has no key today, F12). |
| C2 | Listed in roadmap item 0.5; there is no dispatcher, so it cannot be tested yet. |

Other gaps:

- `append_progress` has no conformance test: stale fence, wrong owner, positions when it
  interleaves with commits, behaviour after release.
- No test cancels a task inside a store write (F1), on either store.
- No history validation in `ScriptedModel` (F3, F4). This is the cheapest high-value test
  change in the list.
- No test for two actors on one Postgres with a lost liveness or listener connection (F2,
  F10), or for a heartbeat that fails.
- The stream test resumes at every line of a finished session. It does not resume during a
  stream, across `stream.lease-ended`, or across a worker kill.
- The checker runs on eight scenarios, not on every stream a test writes. The design asks
  for an autouse fixture (item 0.4).
- Benchmarks have no streaming case (b7), so the cost above was invisible.

## 3. Deviations from plan v4

| Plan v4 | Implementation | Acceptable? |
|---|---|---|
| Progress is live only, on a delta bus | Stored as coalesced lines; the bus is unused by readers | Yes. Required by eve's client. Update the design docs and fix the cost (section 2). |
| A crashed run ends `abandoned` | `failed` with `worker-lost` | No. Use `abandoned`. |
| More than 3 interrupted steps fail the turn | No count; unbounded retry | No (F8). |
| Kernel and session machine ported with eve's tests (1.1 to 1.3, 1.9) | A 970-line slice with its own rules | Yes as a spike that proved the store and actor. No as a base: F3 to F8 and F11 come from it. Do not extend it. |
| Commit A (admit) before the model call | Admission is committed at first output or step end | Acceptable. A crash before first output re-admits from the inbox. The first lines of a turn appear only at first token, which the client sees as a slower start. |
| Commit D (step end) | None; each result commits, the tool message joins the next step's commit | Acceptable. |
| Commit releases the lease in the same statement | Commit always keeps the lease; a separate `release` follows | Acceptable, and simpler to reason about. One extra round trip per park. |
| `commit_id` resolves an unknown commit outcome | Written, never read; reload after a 5 s backoff | Acceptable for phase 1; document it. |
| Lease keeper in its own thread with its own connection; watchdog; local deadline | One task on the event loop, pooled connection, no deadline | Acceptable on one node only. The local deadline is cheap and should come now. |
| Listener reconnects and wakes all after a gap | No reconnect | No (F10). |
| Liveness on a supervised dedicated connection with keepalives | Connection opened once, never checked | No once a second worker exists (F2). |
| Sweep has a third branch for leased sessions with a dead or expired owner | Folded into the `runnable` branch, since driven sessions are always runnable | Acceptable. The partial index now holds every driven session; measured cost is small. |
| Reader: bounded progress queue, slow-client handling, lease from open | Not needed for progress now; lease only when idle; no slow-client bound | Acceptable for now; fix the lease rule. |
| Steering before output ends the run `interrupted` with usage | The aborted call leaves no trace; counters are rewound | Will differ in the differential gate. Fix with the kernel port. |
| A message to a turn that waits on an approval steers and withdraws the approval | The message waits in the queue until the approval is answered | Deviation from 7.4 item 6. Fix with the kernel port. |
| Cancel: cause on the turn, `turnId` guard, abort of running tools | None of the three (F11) | No. |
| HTTP: the eve channel's routes | Six routes; gaps in F12 | Health auth, message-free create and `operationId` are bugs. The rest is unfinished scope. |
| Group commit of facts with one committer | A lock; one commit per call | Acceptable. |
| Graceful handover on SIGTERM | `stop()` cancels drives; sessions are released runnable | Phase 2 item. Needs F1 and F9 fixed first, or shutdown itself corrupts the SQLite session. |
| Outbox dispatcher, timers, blobs, context, epochs in use | Tables and store calls exist; nothing drives them | Expected at this point. |

## 4. What to fix, and what next

### Before continuing phase 1

1. **F1** SQLite transactions safe against cancellation. Small, and it removes a way to lose
   a development database's state.
2. **F3, F4** history order, plus a history validator in `ScriptedModel`. Without these the
   server fails against a real model on ordinary turns.
3. **F7** approvals fail closed.
4. **F5, F6, F11** cancel: apply it by consuming the inbox row, honour the `turnId` guard,
   name the cause, run recovery before input, stop clearing `cancel_requested` blindly.
5. **F9** structured cancellation of the model call, the tool batch and the flusher.
6. **F8** bounded retry and the interruption count; recovery facts committed at claim;
   outcome `abandoned`.
7. **F12** the three HTTP bugs: health without auth, message-free create that stores the
   session, `operationId`.
8. **Tests**: crash rows M1, M2, M4, T1, T3, T4, W2, W5; `append_progress` conformance;
   the checker as an autouse fixture.
9. Update the design docs for stored progress.

Items 2 to 6 are all in `engine/core.py`. If the kernel port (1.1 to 1.3) starts now, fix
only F3, F4 and F7 in the slice, and let eve's kernel, session machine and `core-step` tests
carry the rest. Patching all of cancel and recovery in a file that is about to be replaced
is wasted work.

### Can wait for phase 2, but before a second node

- **F2** liveness supervision and a conservative dead-owner rule.
- **F10** listener reconnect.
- **F13** the claim-generation race, the local deadline, the lease keeper thread.
- Progress batching per worker (section 2, "Cost"), a per-session hub, one-query reads (F14).
- F15 items.

### Next roadmap items

In this order:

1. **1.1 to 1.3, then 1.9**: port the kernel, the session machine and `run_core_step` with
   eve's test files. This is the plan's own next step and it replaces the source of most
   findings. Keep the `Session`, `Host`, `Outcome` boundary; extend `Host` with the open-run
   commit and progress as they are now.
2. **1.13** crash failpoints for every one-node row, run on both stores. Do it alongside
   1.9, not after: the open-run recovery belongs in `run_core_step`.
3. **0.6 and 1.19** the differential harness and the full client gate (approvals, steering,
   cancel during a turn, reconnect, worker kill). Stored progress, the `abandoned` outcome
   and the cancel facts are exactly what this gate judges, so it should exist before more
   stream behaviour is written.
4. **1.17** the rest of the HTTP contract: prewarm, controls, error bodies, first heartbeat.
5. **1.20** benchmarks with a streaming case (b7), so the progress cost is tracked.
6. **1.11, 1.12, 1.14** come out of the kernel port; then **1.21** checkpoint fixtures before
   the checkpoint shape changes again.

## 5. Status after the fixes

Applied the same day, with a regression test for each finding in
`tests/actor/test_review_*.py`, `tests/store/test_conformance.py` and
`tests/http/test_server.py`:

| Finding | Status |
|---|---|
| F1 SQLite wedge | Fixed: write transactions run to their end even when the caller is cancelled; `BEGIN` is inside the `try`. |
| F3, F4 history | Fixed: each tool result enters history once, and before any steering input. `ScriptedModel` now rejects history a provider would reject. |
| F5, F6, F11 (first two) cancel | Fixed in the slice: a cancel is applied by the step that consumes its inbox row; its delivery is settled `applied` and the turn's `cause` names it; a `turnId` guard for another turn is ignored with `turn-mismatch`; recovery runs before input. |
| F7 approvals | Fixed: only `optionId: "approve"` authorizes; a text answer declines and its text reaches the model. |
| F8 retries | Partly fixed: a model or history that cannot be built fails the turn; other failures back off exponentially (up to 300 s). The interruption count across crashes is left to the kernel port. |
| F9 orphaned work | Fixed: the model call and sibling tools are cancelled with their step; the progress flusher is awaited on close. |
| F12 HTTP | The three bugs are fixed (public health, stored message-free create, idempotent `operationId`). Prewarm, the control routes, the first heartbeat and 500 bodies are roadmap 1.17. |
| Open run outcome | `abandoned`, recorded at the next step of the recovered session. |
| Docs | Plan amendment 1 and notes in streaming-and-api, actor-runtime and crash-matrix. |

Still open: F2, F10, F11 (tools not aborted by cancel; `cancel_requested`
cleared by commits), F13, F14, F15, the crash rows listed under "Test gaps",
and progress batching. These are scheduled as the review recommends: the
kernel port (1.1 to 1.3, 1.9) next, and F2, F10, F13 and batching before a
second node.

## 6. Status after the kernel port

`engine/core.py`, which most findings point at, is replaced by eve's ported
core (plan amendment 2). Each finding against it is now decided by eve's own
logic:

| Finding | Now |
|---|---|
| F3, F4 history | eve's session machine owns history; the regression tests pass. |
| F5, F6, F11 cancel | eve's semantics: a cancel aborts the running slice and settles the turn `cancelled`; it is not a delivery. The `turnId` guard is kept and checked against the turn the slice is running. |
| F7 approvals | eve's: only an `optionId` settles an approval; free text leaves it held. |
| F8 interruptions | eve's `STEP_INTERRUPTED` limit counts interruptions across crashes. |
| F9 model stream | Fixed in the ai-python adapter: a cancelled drive stops its model stream. |

New coverage: eve's TypeScript client drives approvals (approve and deny),
steering into a running turn, cancel mid-reply, resuming the stream at its
own cursor, and a `kill -9` mid-reply with a restart; the recovered stream
passes eve's stream checker (`tests/client/test_client_gate.py`).

Still open: F2, F10, F13, F14, F15, progress batching, and re-running
`idempotent` tools on recovery (`tests/crash/test_crash_matrix.py` marks it
`xfail`).
