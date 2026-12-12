# Durable engine benchmark for eve-python

This benchmark compares candidate durable backends for eve-python's session runtime, before any real implementation starts. It measures what the engine itself costs one agent turn. The model and tools are fake, so each number is pure engine overhead.

`vercel-stack.md` is the companion report on what Vercel runs under eve and how to get the same latency and reliability with open-source parts.

## Engines tested

| Engine | Version | How it ran | Shape of the test turn |
|---|---|---|---|
| Temporal | server `temporalio/temporal:latest` dev (SQLite), and auto-setup on Postgres 16; SDK `temporalio` 1.38.0 | Docker | One workflow per turn; model and tool calls as activities; approval and steering as signals |
| Restate | 1.8.1, SDK `restate-sdk` 1.6.0 | Single binary | Virtual object per session; steps as `ctx.run`; approval as an awakeable |
| DBOS | `dbos` 3.7.0 on Postgres 16 | Library in the worker | Workflow per turn on a queue; steps; approval via `recv`; native stream |
| Hatchet | 0.124.6 lite, built from source; SDK `hatchet-sdk` 2.0.3 | Single binary on Postgres 16 | Durable task per turn; model and tool as child tasks; approval as a durable event |
| pgactor | ~300 lines in `engines/pgactor_e.py` | Library on Postgres 16 | eve-style fenced actor: one row per session, lease, CAS commit per step, `LISTEN/NOTIFY` wake-ups, sweeper |

pgactor is a minimal Python version of eve's own engine-free host (`hosts/fenced`), not a product. It is in the benchmark to show what the floor is when the engine is just a Postgres table.

## What is measured

| Test | What it does |
|---|---|
| b1 step overhead | 10-step turns; time per model+tool step, from engine-side marks; time from start request to first model call |
| b2 approval | Turn parks for approval; time from the approval call to the tool starting |
| b3 crash | `kill -9` the worker during step 2 of 6, restart it; time to finish and how many times each step ran |
| b4 steering | A new message arrives 1 s into a 5 s streaming model call; time until the call stops, and whether the partial answer reaches the turn |
| b5 throughput | 200 concurrent 5-step sessions; steps per second |
| b6 parked sessions | 1000 sessions parked on approval for 8 s; worker memory and threads; time to resume them all |
| b7 token stream | 200 tokens at 10 ms; latency through a Redis bus, and through the engine's own stream where it has one |

Run with `uv run python run.py <engine> [b1 .. b7]`. Results go to `results/<engine>.json`.

## Results

One machine, everything on localhost, Postgres 16 in Docker. Medians unless noted.

| | Temporal (dev) | Temporal (Postgres) | Temporal, local activities | Restate | DBOS | Hatchet | pgactor |
|---|---|---|---|---|---|---|---|
| **b1** step overhead | 100 ms (35–100, see note) | 104 ms (p95 200) | 6.2 ms | **4.5 ms** | 12.6 ms | 68 ms | **2.2 ms** |
| **b1** start → first model call | 46 ms | 32 ms | 20 ms | 6 ms | 54 ms | 30 ms | 2 ms |
| **b2** approval → tool | 21 ms | 33 ms | 18 ms | **4.3 ms** | 15 ms | 33 ms | **4.6 ms** |
| **b3** crash: kill → done | 18 s | 18 s | 14 s | **4.7 s** | 5.7 s | 32 s | 6.8 s |
| **b3** only the interrupted step re-ran | yes | yes | **no: 4 finished steps re-ran** | yes | yes | yes | yes |
| **b4** steer → model call stops | 600 ms | 605 ms | n/a | **10 ms** | 20–950 ms | 1.0 s | **1 ms** |
| **b4** partial answer kept | **yes** | **yes** | n/a | no (cancel is terminal) | no (whole workflow cancelled) | no | **yes** |
| **b5** steps/s, 200 sessions | 36 | 53 | 161 | **703** | 84 | 48 | **905** |
| **b6** 1000 parked: worker RSS / threads | 180 MB / 21 | 182 MB / 17 | — | 103 MB / 9 | 97 MB / 49 | 231 MB / 30 | 52 MB / 9 |
| **b6** resume all 1000 | 29 s | 16 s | — | 8.9 s | 19 s | 19 s | 0.9 s |
| **b7** Redis token bus | 0.5 ms | — | — | 0.6 ms | 0.1 ms | 0.5 ms | 0.5 ms |
| **b7** engine's own stream | none | none | none | none | 7.9 ms | entitlement-gated | none |

### Notes on the numbers

- **Temporal step time varies between 35 and 100 ms per step.** In a fresh client the first turn runs at ~35 ms per step, and later turns settle near 100 ms. Turning off heartbeats, raising or lowering worker slots, eager activity execution and a single task-queue partition all made no difference. The cause is not found. A tuned production cluster may do better, but every step is at least two server round trips (schedule the activity, record its result), so Temporal will not reach single-digit milliseconds per step without local activities.
- **Temporal local activities are fast but give up crash safety per step.** After `kill -9`, steps that had already finished ran again, because a local activity's result is only saved with the next workflow task. For an agent that means a repeated model call and a repeated tool call with side effects.
- **Temporal's 18 s crash recovery** is mostly timeouts: the heartbeat timeout of the lost activity and the sticky workflow-task timeout. Both can be shortened.
- **Temporal steering is the only engine-native cancel that keeps the partial answer.** The activity sees the cancel on its next heartbeat (here every token, with the SDK's heartbeat throttling), returns what it has, and the workflow gets it. The 600 ms is mostly heartbeat throttling.
- **Restate steering** cancels the whole invocation. The model call stops in ~10 ms, but the turn ends with a terminal error and the partial text survives only in the token bus. To keep it, eve-python would deliver steering as a message to the session object and cancel the model call inside the handler, which is what pgactor does.
- **DBOS steering** can only cancel the whole workflow. The 950 ms cases are the cancel being noticed on the next check rather than by notification.
- **DBOS start latency** (54 ms) is the queue's 50 ms polling interval. Starting the workflow directly instead of through a queue removes it.
- **Hatchet** spends ~27 s before re-running after a crash, waiting for the lost worker to be declared dead. Its durable streams need a `durable_streams` entitlement that comes from Hatchet Cloud, so the self-hosted build refused them.
- **pgactor's 6.8 s crash recovery** is the 3 s lease plus the sweeper; a shorter lease brings it down.
- **Redis pool:** the first pgactor and Restate runs hit the Redis client's connection limit under b5 and b6. The limit was raised and both were re-run; the table shows the re-runs.

### Caveats

- The model and tools are fake and instant, so these are engine costs only. A real model call takes 0.5–30 s, which hides a 5 ms engine cost entirely but not a 100 ms one repeated over 20 steps, and not 18 s of crash recovery.
- Everything ran on one machine. No engine was tuned beyond what is noted. Restate's and Temporal dev's fsync and durability settings were left at their defaults and not verified.
- Hatchet was built from source because its image registry was blocked here.

## What this means for the plan

1. **Engine cost per step:** pgactor and Restate are 20–40× cheaper than Temporal with normal activities. DBOS is in between. On a 20-step agent turn, Temporal adds ~2 s of pure overhead; Restate adds ~0.1 s.
2. **Steering with a kept partial answer** works natively only on Temporal, and slowly. Every other engine needs eve-python to deliver steering as a message and cancel the model call itself. This is how eve does it anyway, and it is the fastest option (1 ms in pgactor).
3. **No engine streams tokens well.** Every plan should keep a separate token bus (Redis or Postgres `NOTIFY`) and write only finished events to the durable log, as eve does.
4. **eve's own design (a fenced actor on a CAS store) is the fastest and smallest** in Python too. It also needs the most of our own code: leases, the sweeper, timers, schedules and queues.
5. **Candidates for Fable to weigh:**
   - **Temporal-first (plan v3):** most features for free (schedules, child workflows, UI, versioning), slowest per step, partial answers on steering work natively.
   - **Restate-first:** fast, per-session virtual objects map directly to eve sessions, single binary. BSL licence with a self-hosting grant; steering must be rebuilt as messages.
   - **Own fenced actor on Postgres (eve's model) with DBOS or Temporal behind it** for schedules, queues and long-running child work. Fastest turn path, more code of our own.

## Checks for plan v4

The user chose the third candidate. `checks/` holds four small scripts that test claims in [plan v4](../docs/plan.md) on local Postgres 16 (`fsync` and `synchronous_commit` on) and Redis. Run each with `.venv/bin/python checks/<name>.py`.

| Script | Checks | Result |
|---|---|---|
| `fenced_commit.py` | one statement commits state, 4 lines, an outbox row and a `NOTIFY` under a fence | p50 0.67 ms, p95 1.6 ms; a stale fence writes nothing; 3,900 commits/s across 200 sessions with a pool of 20 |
| `liveness_lock.py` | Postgres drops a worker's advisory lock when the process is killed | gone 3.4 ms after `kill -9` (max 6 ms) |
| `takeover.py` | `kill -9` of the owner until another worker holds the lease with a higher fence, 250 ms sweep | p50 154 ms, max 244 ms |
| `delta_bus.py` | token bus latency at 10,000 deltas/s across 200 sessions | `NOTIFY` per token p99 93 ms; `NOTIFY` coalesced 20 ms p99 25 ms; Redis per token p99 94 ms |

## Files

- `run.py`: the benchmark driver.
- `common.py`: fake model and tool, Redis marks and the token bus.
- `engines/*_e.py`: one adapter per engine.
- `results/*.json`: raw results. Worker logs are written to `results/*-worker.log` and not committed.
- `checks/*.py`: the checks for plan v4, above.
- `vercel-stack.md`: what Vercel uses under eve, and open-source equivalents.
