# Storage model

Part of [plan v4](../plan.md). Paths such as `hosts/fenced/session-record.ts`
are relative to `upstream-eve/packages/eve/src/`.

Marks: **[V]** read in source or measured here. **[J]** my judgment.
**[C]** a claim to prove with a test before we rely on it.

## 1. What eve stores, and what we change

eve's fenced host needs only a key-value store with compare-and-swap:
`get`, `cas(key, expectedVersion, value)`, `delete`, `list(prefix)`
(`hosts/fenced/storage.ts:6-17`) [V]. Its Postgres backend is one table,
`eve_kv(key, value, version)` (`hosts/storage/postgres-storage.ts:44-66`)
[V]. That contract has to work on Redis, IndexedDB and Durable Objects, so
eve builds four mechanisms on top of it to get what a transaction gives for
free:

| eve mechanism on the KV store | Why eve needs it | Source |
|---|---|---|
| `pendingLines` staged inside the session record, then drained to `lines:<id>/c/<seq>` keys | a record write and a line write cannot be atomic | `hosts/fenced/fenced-actor.ts:571-597`, `session-lines.ts:120-140` |
| Alarm index keys `alarm:<session>:<fence>`, with an intent written before the claim and a backfill pass | the store cannot be queried by `wakeAt` | `hosts/fenced/session-record.ts:85-286` (`alarmWakeAtOf`, `syncAlarmIndex`, `scanAlarmIndex`) |
| History chunks of 16 messages, content-addressed, staged, then retired | a value has a size limit, and old chunks must be deleted safely | `session-record.ts:587-641` (`saveHistoryChunks`) |
| A CAS retry loop of up to 16 attempts, because senders and the driver write the same record | the mailbox lives in the record | `session-record.ts:676-715` (`casSessionRecord`) |

eve-python targets SQL only (Postgres, and SQLite for one process). **We
port the semantics and drop the four mechanisms** [J]:

| eve | eve-python |
|---|---|
| staged lines, drain | lines are inserted in the commit transaction |
| alarm index keys | a partial index on `wake_at` and on `runnable` |
| history chunks | one row per message, appended in the commit transaction |
| mailbox in the record | `eve_inbox` table; senders insert, the driver consumes |

The record fields themselves are kept one to one, so eve's tests still
describe the behaviour: `fence`, `ownerId`, `leaseExpiresAt`, `wakeAt`,
`hasRunnableWork`, `cancelRequested`, `pendingInputs`, `deliveredIds`,
`nextLineSeq`, `linesClosed`, `turnSteps`, `state`, `auth`, `reactions`,
`harnessState`, `userState` (`session-record.ts:474-499`) [V].

## 2. Postgres schema

Postgres 14 or later. All tables live in one schema (default `eve`). The DDL
below was run against Postgres 16 while writing this plan [V]. Column lists
are complete for phases 1 and 2; later phases add tables, listed in 2.9.

### 2.1 `eve_sessions`: one row per session

```sql
create table eve_sessions (
  id               text primary key,
  root_id          text not null,
  parent_id        text references eve_sessions (id),
  parent_call_id   text,
  kind             text not null default 'session',   -- session | subagent | task
  agent            text not null,
  -- the fence
  fence            bigint not null default 0,
  version          bigint not null default 0,
  owner_id         text,
  lease_until      timestamptz,
  commit_id        uuid,
  -- what the sweeper reads
  runnable         boolean not null default false,
  wake_at          timestamptz,
  cancel_requested boolean not null default false,
  inbox_seq        bigint not null default 0,
  ended            boolean not null default false,
  -- the checkpoint
  schema_version   integer not null,
  build            text,
  state            jsonb not null,
  context          jsonb not null default '{}',
  history_epoch    integer not null default 0,
  history_len      integer not null default 0,
  next_line        bigint not null default 0,
  lines_closed     boolean not null default false,
  turn_steps       jsonb,
  usage            jsonb not null default '{}',
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  expires_at       timestamptz
) with (fillfactor = 70);

create index eve_sessions_due_run  on eve_sessions (updated_at) where runnable and owner_id is null and not ended;
create index eve_sessions_due_wake on eve_sessions (wake_at)    where wake_at is not null and owner_id is null and not ended;
create index eve_sessions_leased   on eve_sessions (owner_id)   where owner_id is not null;
create index eve_sessions_children on eve_sessions (parent_id)  where parent_id is not null;
create index eve_sessions_expiry   on eve_sessions (expires_at) where expires_at is not null;
```

| Column | Meaning | eve field |
|---|---|---|
| `fence` | Fencing token. Goes up by one on every claim. Every write by a driver names the fence it holds. | `fence` |
| `version` | Goes up by one on every commit by the driver. Only the driver changes it. | KV `version` |
| `owner_id`, `lease_until` | Which worker drives the session, and until when. `lease_until` is always computed from the database clock. | `ownerId`, `leaseExpiresAt` |
| `commit_id` | Random ID of the last commit. Lets a worker whose connection dropped mid-commit learn whether its commit landed. | none (eve resends "in-band" writes) |
| `runnable` | There is work to do without waiting: a runnable step, an admissible inbox row, a cancel, a pending end. | `hasRunnableWork`, `hasAdmittablePendingInput`, `cancelRequested` (`alarmWakeAtOf`) |
| `wake_at` | The earliest timer. | `wakeAt` |
| `inbox_seq` | Bumped by every accepted delivery. The driver's heartbeat reads it to notice new input when a notification is lost. | none |
| `schema_version`, `build` | Checkpoint format, and the build that last wrote it. | `schemaVersion` |
| `state` | The session-machine checkpoint: projection view, turn state, batches and work phases. Closed records are dropped before each save. | `state` (`harness/session-machine/commit.ts`, `dropClosedRecords`) |
| `context` | `auth`, `reactions`, `harnessState`, `userState`. | the same four fields (`splitSessionContext`) |
| `history_epoch`, `history_len` | Which rows of `eve_history` are the current model history. | `historyChunkIds` |
| `next_line`, `lines_closed` | The next line number, and whether the stream has ended. | `nextLineSeq`, `linesClosed` |

**Why `fence` and `version` both.** The fence is the authority: a commit
succeeds only if the row still has the committer's `fence` and `owner_id`.
`version` adds a compare-and-swap inside one owner, so two tasks in one
process can never both commit the same step, and so a resent commit is
detected. Senders never write `version`, `state` or `context`, so the driver
never has to merge and retry as eve's `casSessionRecord` does.

**Why `fillfactor = 70` and no index on `lease_until`.** A heartbeat updates
`lease_until` only. With free space in the page and no index on that column,
Postgres does a heap-only update and creates no index entries. The sweeper
finds expired leases through `eve_sessions_leased`, which holds only the
sessions being driven right now.

### 2.2 `eve_inbox`: the mailbox

```sql
create table eve_inbox (
  session_id   text not null references eve_sessions (id) on delete cascade,
  seq          bigint generated always as identity,
  delivery_id  text not null,
  kind         text not null,     -- message | answers | cancel | clear | compact | end | callback | child_result | wake
  turn_policy  text,              -- steer | queue
  payload      jsonb not null,
  auth         jsonb,
  status       text not null default 'pending',   -- pending | taken | done | ignored
  taken_fence  bigint,
  received_at  timestamptz not null default now(),
  primary key (session_id, delivery_id)
);
create index eve_inbox_pending on eve_inbox (session_id, seq) where status = 'pending';
```

- The primary key is the idempotency rule: a second delivery with the same
  `delivery_id` inserts nothing. This replaces `pendingInputs` plus
  `deliveredIds`.
- eve remembers the last 1,024 delivery keys per session
  (`channel/delivery-idempotency.ts:1`, `DELIVERY_IDEMPOTENCY_WINDOW`) [V].
  We keep `done` and `ignored` rows and prune each session to its newest
  1,024 in the retention job.
- `payload` is eve's `PendingDelivery` (`session-record.ts:295-299`):
  message, answers, context, history, output schema, authorization
  callbacks, runtime action results, delegated usage.
- Controls are rows too. `cancel` also sets `cancel_requested` on the session
  row so the driver sees it on its next heartbeat without reading the inbox.

### 2.3 `eve_lines`: the durable event log

```sql
create table eve_lines (
  session_id  text not null references eve_sessions (id) on delete cascade,
  seq         bigint not null,
  fence       bigint not null,
  at          timestamptz not null,
  line        text not null,     -- the NDJSON event line, verbatim: {"at": ..., "facts": [...]}
  primary key (session_id, seq)
);
```

- `seq` is eve's line number. `(session_id, seq, index in facts)` is the
  event position clients key on (`docs/concepts/sessions-runs-and-streaming.md`,
  "Positions") [V].
- `seq` is assigned from `eve_sessions.next_line` inside the commit, so the
  log has no gaps and no duplicates, and a line is visible only together
  with the state that produced it.
- `line` is stored as text. We serve it byte for byte and never parse it on
  the read path.
- The actor never reads this table to decide anything. State is the truth;
  the log is output. That is why log length does not affect step latency.

### 2.4 `eve_history`: model messages

```sql
create table eve_history (
  session_id  text not null references eve_sessions (id) on delete cascade,
  epoch       integer not null,
  idx         integer not null,
  message     jsonb not null,
  tokens      integer,
  primary key (session_id, epoch, idx)
);
```

- A commit appends the messages with `idx >= history_len` and sets the new
  `history_len`. Nothing is rewritten.
- Compaction and clear write a new epoch (summary plus kept tail, or empty)
  and set `history_epoch` in the same commit. Old epochs stay for the
  retention window so a failed compaction keeps "its previous history", as
  eve requires (`docs/concepts/_parts/sessions-runs-and-streaming/controls-and-rewind.md`) [V].
- The driver loads history once per claim and keeps it in memory while it
  holds the lease, as eve does (`hydrateHarnessSession`,
  `fenced-actor.ts:707`).
- Parts larger than 64 KB (images, files, long tool output) are stored as
  blob references. 64 KB is eve's spill threshold
  (`hosts/storage/blob-spill-storage.ts:6`) [V].

### 2.5 `eve_blobs` and `eve_blob_refs`

```sql
create table eve_blobs (
  sha256      text primary key,
  size        bigint not null,
  media_type  text,
  data        bytea,             -- null when stored outside Postgres
  location    text,              -- file:// or s3:// when data is null
  created_at  timestamptz not null default now()
);
create table eve_blob_refs (
  sha256      text not null references eve_blobs (sha256),
  session_id  text not null references eve_sessions (id) on delete cascade,
  primary key (sha256, session_id)
);
```

Content-addressed, so a retried write is a no-op. A `BlobStore` port has
three backends: Postgres `bytea` (default, up to 8 MB per blob), local
directory, and S3-compatible (MinIO, SeaweedFS). A blob is written before
the commit that refers to it. The retention job deletes blobs with no
reference that are older than one hour.

### 2.6 `eve_outbox`: channel sends

```sql
create table eve_outbox (
  id               bigint generated always as identity primary key,
  session_id       text not null references eve_sessions (id) on delete cascade,
  channel          text not null,
  address          text not null,
  dedupe_key       text not null unique,       -- "<session>:<line>:<index>:<op>"
  op               text not null,              -- post | edit | react | prompt | hook
  payload          jsonb not null,
  status           text not null default 'pending',  -- pending | sending | sent | dead
  attempts         integer not null default 0,
  next_attempt_at  timestamptz not null default now(),
  locked_by        text,
  locked_until     timestamptz,
  provider_id      text,
  last_error       text,
  created_at       timestamptz not null default now(),
  sent_at          timestamptz
);
create index eve_outbox_due on eve_outbox (next_attempt_at) where status in ('pending', 'sending');
create index eve_outbox_address on eve_outbox (channel, address, id) where status <> 'sent';
```

Rows are inserted in the commit that wrote the fact they deliver. The
delivery rules are in [crash-matrix.md](crash-matrix.md), section 4.

### 2.7 `eve_dedupe`, `eve_addresses`

```sql
create table eve_dedupe (
  scope       text not null,     -- "slack:T123", "telegram:<bot>", "http"
  key         text not null,     -- platform event ID or Idempotency-Key
  session_id  text,
  response    jsonb,
  expires_at  timestamptz not null,
  primary key (scope, key)
);
create table eve_addresses (
  channel     text not null,
  address     text not null,
  session_id  text not null references eve_sessions (id) on delete cascade,
  claimed_at  timestamptz not null default now(),
  primary key (channel, address)
);
```

- `eve_dedupe` catches a repeated webhook before the session is known (a
  Slack `event_id`, a Telegram `update_id`). Rows expire after 24 hours.
- `eve_addresses` gives "only one active session can hold a channel
  address" (`docs/concepts/execution-model-and-durability.mdx`, "Message
  delivery and steering") [V]. The primary key decides a race between first
  messages. Aliases are more rows for the same session. Rows are deleted in
  the commit that ends the session.

### 2.8 `eve_workers`, `eve_schedules`, `eve_jobs`, `eve_migrations`

```sql
create table eve_workers (
  id text primary key, lock_key integer not null, build text not null,
  schema_max integer not null, capacity integer not null,
  active integer not null default 0, draining boolean not null default false,
  started_at timestamptz not null default now(), seen_at timestamptz not null default now()
);
create table eve_schedules (
  id text primary key, agent text not null, cron text not null,
  timezone text not null default 'UTC', target jsonb not null,
  dynamic boolean not null default false, enabled boolean not null default true,
  next_fire_at timestamptz, last_fire_at timestamptz
);
create table eve_jobs (
  id bigint generated always as identity primary key, kind text not null,
  key text not null unique, payload jsonb not null default '{}',
  run_at timestamptz not null default now(), attempts integer not null default 0,
  locked_by text, locked_until timestamptz, status text not null default 'pending'
);
create table eve_migrations (version integer primary key, name text not null,
  applied_at timestamptz not null default now());
```

- `eve_workers.lock_key` names the advisory lock that proves the worker is
  alive ([actor-runtime.md](actor-runtime.md), section 3).
- `eve_jobs` is for work that is not a session: retention, blob cleanup,
  sandbox cleanup. Sessions never go through it.

### 2.9 Tables added in later phases

| Table | Phase | Holds |
|---|---|---|
| `eve_sandboxes` | 3 | session, provider, container ID, volume, template, last use; lets a cleanup job stop and remove orphans |
| `eve_oauth_tokens`, `eve_oauth_attempts` | 3 | encrypted tokens per connection and principal; pending sign-in attempts |
| `eve_memory` | 3 | memory slots by scope |
| `eve_remembered_approvals` | 1 | none needed: remembered approvals live in session state, as in eve |

### 2.10 Where timers and the backstop job are

There is no timer table and no queue of session jobs. Both are the session
row.

- **Timers.** eve's kernel keeps one `wakeAt` per session, the earliest of
  its continuation waits and the idle timeout (`kernel/wait.ts`,
  `earliestWakeAt`; `fenced-actor.ts:772-776`) [V]. On wake the kernel works
  out which waits are due (`dueContinuations`). So one `wake_at` column and
  its partial index are the timer index.
- **Backstop.** eve's world host enqueues "a delayed backstop wake" when it
  drives a turn in the request (`hosts/world/world-actor.ts:1272-1279`) [V].
  Its fenced host has no queue; the alarm index plays that role
  (`alarmWakeAtOf` returns the lease expiry for a leased session) [V]. Here
  the accept transaction sets `runnable = true` and the claim in the same
  statement. If the process dies, the row is `runnable` with a dead owner,
  and the sweeper's query finds it. The durable intent and the claim cannot
  be separated, and there is no second write.

## 3. The four statements on the hot path

Each is one round trip. Shapes, not final SQL; the first two were run as
written in `bench/checks/fenced_commit.py` and in the schema check [V].

**Accept and claim** (a delivery arrives):

```sql
-- 1. insert into eve_inbox ... on conflict (session_id, delivery_id) do nothing
-- 2. update eve_sessions set inbox_seq = inbox_seq + 1, runnable = true,
--      fence/owner_id/lease_until = <claim> when no live owner holds the lease
--    where id = $1 and not ended and <the insert happened>
-- 3. select pg_notify('eve_wake', $1)
-- returns: duplicate?, acquired?, fence, version, next_line
```

**Commit** (the driver saves a step or a checkpoint inside it):

```sql
with s as (
  update eve_sessions set state = $state, context = $context, version = version + 1,
         commit_id = $commit_id, next_line = next_line + $n_lines, history_len = $history_len,
         runnable = $runnable, wake_at = $wake_at, cancel_requested = $cancel_requested,
         owner_id    = case when $keep_lease then owner_id end,
         lease_until = case when $keep_lease then now() + $lease end,
         updated_at = now()
   where id = $id and fence = $fence and owner_id = $me and version = $version
  returning next_line - $n_lines as base, version
)
, l as (insert into eve_lines   select $id, s.base + ord - 1, $fence, now(), line from s, unnest($lines)   with ordinality)
, h as (insert into eve_history select $id, $epoch, $history_base + ord - 1, msg  from s, unnest($messages) with ordinality)
, o as (insert into eve_outbox  select ... from s, unnest($sends) on conflict (dedupe_key) do nothing)
, i as (update eve_inbox set status = 'done' where session_id = $id and delivery_id = any($consumed) and exists (select 1 from s))
select s.version, s.base, pg_notify('eve_lines', $id) from s;
```

Zero rows back means the fence or the version did not match: the lease is
lost and nothing was written. Measured: p50 0.67 ms, p95 1.6 ms for a commit
with four lines; a commit with a stale fence wrote no line and no outbox row
[V: `bench/checks/fenced_commit.py`].

**Heartbeat** (one statement per worker, not per session):

```sql
update eve_sessions set lease_until = now() + $lease
 where owner_id = $me and id = any($driving)
returning id, fence, inbox_seq, cancel_requested;
```

A session missing from the result is lost. `inbox_seq` and
`cancel_requested` are eve's `observeMailbox` on the heartbeat
(`fenced-actor.ts:372-411`, `actor-shared.ts:276-294`) [V].

**Sweep** (find due sessions):

```sql
select id from eve_sessions where runnable and owner_id is null and not ended order by updated_at limit $free
union all
select id from eve_sessions where wake_at <= now() and owner_id is null and not ended limit $free
union all
select s.id from eve_sessions s left join eve_workers w on w.id = s.owner_id
 where s.owner_id is not null and (s.lease_until < now() or <worker w holds no advisory lock>)
 limit $free;
```

## 4. SQLite mode

For `eve-python dev`, tests and single-node installs with one process.

| Postgres | SQLite |
|---|---|
| `asyncpg` pool | one writer connection in a thread, WAL mode, `synchronous = FULL` |
| commit as one CTE statement | the same statements inside `BEGIN IMMEDIATE ... COMMIT` |
| `jsonb`, `timestamptz` | `TEXT` holding JSON, integer milliseconds |
| `LISTEN/NOTIFY` | an in-process hub of `asyncio.Event`s |
| advisory lock for liveness | an exclusive `flock` on `<db>.lock`, held for the process's life |
| many workers | exactly one process; a second process fails to start |

The lease, the fence and the sweeper still run, so a `kill -9` and restart
in development takes the same recovery path as production. Because the file
lock proves no other process exists, every lease held by another `owner_id`
is dead and is taken over at startup with no wait. eve uses the same idea
for browser tabs: `isOwnerAlive` backed by Web Locks
(`createWebLocksOwnerLiveness`, `hosts/runtime/fenced-strategy.ts:562-609`) [V].

Both backends implement one `Store` port (about 14 operations: `accept`,
`claim`, `commit`, `heartbeat`, `release`, `sweep`, `read_lines`,
`load_history`, `put_blob`, `get_blob`, `claim_outbox`, `settle_outbox`,
`claim_address`, `snapshot`). One conformance test suite runs on both. It is
a port of eve's `hosts/fenced/storage.integration.test.ts`,
`hosts/runtime/strategy-conformance.integration.test.ts` and
`hosts/fenced/sqlite-failpoints.integration.test.ts`.

SQLite is not a production multi-node backend and we do not test it as one
[J].

## 5. Migrations

- Numbered SQL files in `eve_python/store/migrations/{postgres,sqlite}/`,
  forward only. A small runner (about 100 lines) applies them inside a
  transaction while holding an advisory lock, and records them in
  `eve_migrations`. No ORM and no Alembic [J].
- `eve-python migrate` runs them. `eve-python dev` runs them at startup.
  `eve-python start` refuses to start when the database is older than the
  code needs, and prints the command.
- Schema changes follow expand then contract: a release only adds columns,
  tables and indexes that the previous release can ignore; removal waits one
  release. So old and new workers can share the database during a rolling
  deploy.
- Indexes on large tables are created `concurrently` in their own migration.

The checkpoint inside `state` has its own version; see
[actor-runtime.md](actor-runtime.md), section 9.

## 6. Keeping a long session bounded

| What grows | Bound | How |
|---|---|---|
| Model history | the model's context window | Compaction starts at 0.9 of the window and keeps up to 20,000 recent tokens word for word, as eve's default harness does (`docs/concepts/default-harness.md`) [V]. It writes a new epoch; `history_len` restarts. |
| `state` JSON | target p95 under 32 KB [C] | `dropClosedRecords` before every save (`harness/session-machine/commit.ts`); values over 64 KB go to blobs; `turn_steps` and remembered approvals are small. A test fails when a 200-step session's state grows step over step. |
| Work to resume a session | one row read plus one history read | The row is a snapshot of the session at the tail of its log. There is no log replay, so there is nothing like eve's compaction handoff to a fresh workflow run, and nothing like Temporal's continue-as-new. |
| `eve_lines` | retention | Append only. Never read by the actor. Deleted with the session at `expires_at`. |
| Reading a long log | a cursor | `startIndex` reads from any line; a negative value counts from the tail. `snapshot()` serves the view from the row without folding lines. |
| `eve_inbox` | 1,024 settled rows per session | retention job |
| `eve_outbox` | 7 days of `sent` rows | retention job |
| Dead rows from updates | autovacuum | `fillfactor = 70`; heap-only updates on heartbeat; per-table autovacuum settings shipped in the migration [C: measure bloat in the soak test] |

**Retention.** eve defaults private sessions to zero retention outside
development (`docs/concepts/sessions-runs-and-streaming.md`) [V]. We keep
the same per-session policy: when a session ends, `expires_at` is set from
the policy, and the retention job deletes the session row. Lines, history,
inbox, outbox and blob references go with it by `on delete cascade`.

**Encryption at rest.** eve wraps storage and blobs with AES-GCM when a key
is configured (`hosts/storage/encryption.ts`) [V]. We encrypt `state`,
`context`, `eve_history.message`, `eve_lines.line`, blob data and OAuth
tokens with a key from the environment or a key service, in phase 3. Columns
the sweeper reads stay in clear text.

## 7. Size and scale notes

- One session row update per commit is the write that matters. At 3,900
  commits per second on one local Postgres with a pool of 20 [V], Postgres
  is not the limit for a worker that the prototype measured at 905 steps
  per second.
- Past one Postgres primary, the `Store` port takes a shard router keyed by
  `root_id`. A session and its subagents share a shard, so the cross-session
  inserts in section 3 stay in one transaction. Not built until needed [J].
- `eve_lines` can be hash-partitioned by `session_id` without changing any
  query. Not done in phase 1.
