# Streaming and the HTTP API

Part of [plan v4](../plan.md). Paths such as `protocol/routes.ts` are
relative to `upstream-eve/packages/eve/src/`.

Marks: **[V]** read in source or measured here. **[J]** my judgment.
**[C]** a claim to prove with a test before we rely on it.

## 1. Two paths, two contracts

> **Amended after the phase-1 review (docs/review/phase1-review.md):** progress
> records are now stored lines. eve's client counts every NDJSON record as a
> stream position (`client/open-stream.ts`), so a record that is not stored
> shifts its cursor and a reconnect skips committed lines. The owner buffers
> deltas, merges adjacent ones and stores them with `Store.append_progress`
> (fenced by fence and owner, not version; state is untouched) every 30 ms or
> before the next commit. A run's `model.requested` and `model.started` are
> committed at its first output, so stored deltas always refer to an open
> run; a run a crash left open is settled `abandoned` on recovery. See
> [plan amendment 1](../plan.md#amendment-1-progress-records-are-stored-lines).

| | Durable log | Live token bus |
|---|---|---|
| Carries | event lines `{at, facts}`: every state change | progress records `{progress}`: text and reasoning deltas, streamed tool input, preliminary tool output |
| Contract | every line, once, in order, forever (until retention) | any record may be missing (`protocol/session-events/envelope.ts:19`) [V] |
| Stored | `eve_lines`, written in the commit | never |
| Cost per token | none | one in-memory append; one network message per flush across nodes |
| A reader that connects late | reads from its cursor | sees only what is live now |
| After a crash | intact | the lost attempt's deltas are gone; its run ends `abandoned` |

eve's fenced host works the same way: "progress events go to in-memory live
listeners, and only committed lines are stored"
(`hosts/fenced/session-lines.ts:333-340`, `emitProgress`; `fenced-actor.ts:734-749`) [V]. Its workflow
host stores progress records in the durable stream; we do not, because a
database write per token is the cost plan v1 was rejected for.

Every piece of text a delta carried arrives again, complete, in a
`content.completed` fact. A client that missed every delta still shows the
full reply.

## 2. The token bus

A small port:

```python
class DeltaBus(Protocol):
    def publish(self, session_id: str, after: int, records: list[bytes]) -> None: ...
    def subscribe(self, session_id: str) -> AsyncIterator[tuple[int, list[bytes]]]: ...
    async def close(self) -> None: ...
```

`after` is the number of lines committed when the record was produced. A
reader emits a progress record only once it has emitted that many lines,
which keeps deltas in the right place between lines. This is eve's
`StagedLineProgress.after` (`hosts/fenced/session-lines.ts:15-18`,
`hosts/runtime/fenced-strategy.ts:154-156`) [V].

| Backend | Use | Extra service |
|---|---|---|
| `memory` | one process: development, tests, a single-node install. Also the first hop on every node: a reader on the driving node never touches the network. | none |
| `postgres` (**default for several nodes**) | `NOTIFY eve_delta` on a dedicated connection, coalesced | none |
| `redis` | Redis pub/sub, one channel per session, coalesced | Redis |

**Why Postgres is the default** [J]. It adds no service to run, and the
measurements below show it is fast enough once publishes are coalesced. The
task was to choose or make it pluggable; it is pluggable, and the default
keeps the minimum install at "Python and Postgres".

**Coalescing.** The publisher uses the group-commit rule: send at once when
idle; while a publish is in flight, collect; send the collection when the
flight returns, or after 20 ms, or at 64 records or 6 KB, whichever is
first. eve coalesces the same way, up to 64 events or 64 KB
(`execution/model-port/stream/emission.ts:53-54`) [V]. Our byte limit is
lower because a `NOTIFY` payload is limited to 8,000 bytes.

Measured here, 200 sessions each emitting 50 tokens per second (10,000
records per second) from one Python process, publish to subscriber callback
[V: `bench/checks/delta_bus.py`]:

| Backend | Records delivered | p50 | p99 |
|---|---|---|---|
| Postgres `NOTIFY`, one per token | 40,000 of 40,000 | 12.5 ms | 93 ms |
| Postgres `NOTIFY`, coalesced 20 ms | 40,000 of 40,000 | 11.0 ms | 25 ms |
| Redis pub/sub, one per token | 40,000 of 40,000 | 0.8 ms | 94 ms |
| For scale: 20 sessions, Postgres, one per token | 4,000 of 4,000 | 0.7 ms | 4.7 ms |

At this rate the tail comes from the single Python publisher, not from the
backend: uncoalesced Redis and uncoalesced Postgres have the same p99. So
coalescing matters more than the choice of backend. Redis is worth adding
when one node streams far more than this, or when many nodes each hold many
readers.

**Known limits of `NOTIFY`** [V: Postgres documentation; C: our load test]:

- 8,000 bytes per payload. A record larger than that (a big preliminary
  tool output) is dropped from the bus; the log has the final value.
- A transaction that notifies takes a database-wide lock briefly at commit.
  The fenced commit also notifies. At 3,900 commits per second this did not
  show [V: `bench/checks/fenced_commit.py`]; the phase 2 load test watches
  for it. If it shows, the line wake-up moves to the bus.
- Every listener receives every notification and filters by session in the
  process. With many nodes and heavy streaming, that is wasted traffic;
  Redis channels per session avoid it.

**Client pool.** Bus clients use a blocking pool or one multiplexed
connection. The default redis-py pool raises when it is exhausted; that was
the prototype's "Redis pool needed raising" and it reproduced here [V].

## 3. Writing the log

Covered in [actor-runtime.md](actor-runtime.md), section 4.2. In short:
facts are buffered per session and written by one committer with no fixed
delay; a line appears in `eve_lines` in the same transaction as the state
change that produced it; readers are woken by `NOTIFY eve_lines` from that
commit.

One state change is one line. All facts of a change are in one `facts`
array, so "readers never see half of a line"
(`docs/concepts/sessions-runs-and-streaming.md`) [V]. Lines are built by the
port of `linesOf` (`protocol/session-lines.ts`).

## 4. Reading: reconnect and resume

A reader is a cursor over `eve_lines` plus a subscription to the bus. It is
the port of `streamStoredLines` (`hosts/runtime/fenced-strategy.ts:116-195`)
[V].

```text
open(session_id, start_index, follow):
  position = start_index            # negative: count back from the tail
  loop:
    rows = select line from eve_lines where session_id = $1 and seq >= position order by seq limit 256
    emit each row; position = last seq + 1
    emit queued progress records whose after <= position
    if lines_closed and nothing left: emit {"$eve":"stream.ended"}; stop
    if not follow and position > tail seen at open: stop
    wait for: NOTIFY eve_lines for this session | a bus message | 1 s poll | heartbeat timer | lease timer
```

- **Resume.** A client reconnects with `startIndex = last line read + 1`.
  Lines never change or move, so there are no duplicates and no gaps. Any
  node can serve the read.
- **Progress while catching up.** Records for lines the reader has not
  reached wait in a bounded queue (256 records); the oldest are dropped
  first. That is allowed by the contract.
- **Heartbeat.** `{"$eve":"heartbeat"}` after 10 s of silence
  (`SESSION_STREAM_HEARTBEAT_MS`, `hosts/runtime/fetch-handler.ts:38`) [V].
- **Read lease.** A response ends after 60 s with
  `{"$eve":"stream.lease-ended"}` and the client reconnects from its cursor
  (`SESSION_STREAM_LEASE_MS`, `fetch-handler.ts:39`) [V]. The same record
  ends a read when the node drains for shutdown.
- **End.** `{"$eve":"stream.ended"}` once `lines_closed` is true and the
  reader has sent the last line.
- **Tail index.** With `includeTailIndex=1`, `follow=false` or a negative
  `startIndex`, the response carries `x-eve-stream-tail-index`. eve counts
  lines by reading them (`fetch-handler.ts:299-312`); we read `next_line`
  from the session row.
- **Slow clients.** Each response has a bounded send buffer. A client that
  cannot keep up loses progress records first; if it still falls behind,
  the response ends with `stream.lease-ended` and the client resumes.

## 5. The HTTP API

An ASGI application (Starlette on uvicorn) [J]. It is a port of
`hosts/runtime/fetch-handler.ts`, eve's handler for its engine-free runtime,
with the route table of `protocol/routes.ts` and the headers of
`protocol/session-http.ts` [V].

| Method and path | Does | Answer |
|---|---|---|
| `GET /eve/v1/health` | liveness and readiness | `200` |
| `GET /eve/v1/info` | agent-info version 5 (`client/agent-info-schema.ts`); operator credentials only | `200`, or `403 info_forbidden` |
| `POST /eve/v1/session` | create a session; with `message`, start its first turn; without, prewarm. JSON or multipart with attachments. | `202` with `sessionId` and `deliveryId`; `200` for a prewarm |
| `POST /eve/v1/session/:id` | follow-up: exactly one of `message` or `answers`; optional `turnPolicy`, `deliveryId`, `outputSchema`, `clientContext` | `202`; `409 session_not_active` |
| `DELETE /eve/v1/session/:id` | end the session | `202` |
| `POST /eve/v1/session/:id/cancel` | cancel the running turn; optional `turnId` guard | `202` with the cancel's `deliveryId` |
| `POST /eve/v1/session/:id/compact`, `/clear`, `/end`, `/reset` | controls | `202` |
| `GET /eve/v1/session/:id/stream` | NDJSON stream; `startIndex`, `follow`, `includeTailIndex` | `200` |
| `GET /eve/v1/session/:id/descendants/stream` | streams of the session and its subagents | `200` |
| `GET /eve/v1/session/:parent/subagents/:callId/:child/stream` | one subagent's stream | `200` |
| `POST /eve/v1/session/:id/stubs` | tool stubs for evals | `200` |
| `GET /eve/v1/session/:id/blobs/...` | uploaded attachments | `200` |
| `GET` or `POST /eve/v1/callback/:token` | callbacks for durable tools and webhooks | `202` |
| `GET /eve/v1/connections/:name/callback/:attemptId/:token` | OAuth redirect target | `200` page |
| `POST /eve/v1/dev/schedules/:id` and the other `/eve/v1/dev/*` routes | development only | |
| `POST /eve/v1/wake` | wake one session or all due sessions; shared secret (eve's queue route, `node-strategies.ts:114-175`) | `200` |

Every session response carries `x-eve-session-id`. Stream responses carry
`content-type: application/x-ndjson; charset=utf-8`,
`x-eve-stream-format: ndjson`, `x-eve-stream-version: 27`,
`cache-control: no-store` and `x-accel-buffering: no`
(`fetch-handler.ts:289-297`) [V].

Each route is thin: authenticate, build the delivery, call the session
handle (`send`, `respond`, `cancel`, `clear`, `compact`, `end`, `stream`,
`snapshot`; `hosts/runtime/types.ts:69-80`), map the result. The handle is
the `SessionRuntime` seam kept from plan v3.

### 5.1 What "eve's client works unchanged" requires

| Client behaviour | Where in eve | What we must match |
|---|---|---|
| Checks the stream version header | `client/stream-version.ts` | send `27`; refuse nothing the client sends |
| Follows a stream and reconnects on `stream.lease-ended`, on a dropped connection, and after a send | `client/agent-stream-follower.ts`, `client/open-stream.ts` | cursor semantics of section 4 |
| Retries a send with the same delivery ID | `client/send-retry.test.ts` | the inbox key |
| Folds events into a view and reads positions | `protocol/session-projection/*` (client side) | the 32 event types, their payloads, and line grouping, exactly |
| Drops text of abandoned and interrupted runs | client conversation state | `model.settled` outcomes as eve writes them |
| Answers interactions by ID | `client/session-controls.ts` | interaction IDs and response statuses |
| The TUI (`eve remote connect --url`) and `useEveAgent` | built on the same client | nothing more |

Two gates in CI prove it, both kept from plan v3:

- **Client gate.** eve's TypeScript client, from the pinned upstream, drives
  our server through streaming, tools, approvals, questions, steering,
  cancel, reconnect and a worker kill.
- **Differential gate.** One scripted scenario runs on eve's own engine-free
  runtime (`sqlite()` strategy, `hosts/runtime/node-strategies.ts:272`) and
  on eve-python. The normalised NDJSON streams must be equal. Since both
  sides now implement the same fenced-actor design, differences point at
  real porting errors, not at engine differences.

The stream contract checker (`protocol/session-events/checker.ts`, 449
lines) is ported and run on every stream any test produces.
