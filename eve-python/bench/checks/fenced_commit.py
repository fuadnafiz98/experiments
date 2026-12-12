"""Fenced commit as one statement: CAS + event lines + outbox + notify.
Checks (a) latency, (b) a stale fence writes nothing, (c) group commit of lines."""
import asyncio, json, statistics, time, uuid
import asyncpg

DSN = "postgresql://postgres:pg@localhost:5432/postgres"
SCHEMA = """
drop schema if exists v4exp cascade; create schema v4exp;
create table v4exp.sessions (id text primary key, fence bigint not null default 0, version bigint not null default 0,
  owner text, lease_until timestamptz, state jsonb not null default '{}', next_seq bigint not null default 0);
create table v4exp.events (session_id text not null, seq bigint not null, fence bigint not null, line jsonb not null, primary key (session_id, seq));
create table v4exp.outbox (id bigserial primary key, session_id text not null, dedupe_key text not null unique, payload jsonb not null, status text not null default 'pending');
create table v4exp.effects (session_id text not null, call_id text not null, fence bigint not null, status text not null, result jsonb, primary key (session_id, call_id));
"""
COMMIT = """
with s as (
  update v4exp.sessions set state = $4, version = version + 1, next_seq = next_seq + coalesce(array_length($5::jsonb[], 1), 0),
         lease_until = now() + interval '10 seconds'
   where id = $1 and fence = $2 and version = $3 and owner = $7
  returning next_seq - coalesce(array_length($5::jsonb[], 1), 0) as base, version
), ev as (
  insert into v4exp.events (session_id, seq, fence, line)
  select $1, s.base + t.ord - 1, $2, t.line from s, unnest($5::jsonb[]) with ordinality as t(line, ord)
  returning 1
), ob as (
  insert into v4exp.outbox (session_id, dedupe_key, payload)
  select $1, o->>'k', o from s, unnest($6::jsonb[]) as o
  on conflict (dedupe_key) do nothing returning 1
)
select s.version, s.base, (select count(*) from ev) as lines, (select count(*) from ob) as sends,
       pg_notify('v4exp_lines', $1) from s
"""

async def main():
    pool = await asyncpg.create_pool(DSN, min_size=4, max_size=20)
    await pool.execute(SCHEMA)
    sid = "s1"
    await pool.execute("insert into v4exp.sessions (id, fence, owner) values ($1, 1, 'w1')", sid)
    version = 0
    lat = []
    for i in range(500):
        lines = [json.dumps({"at": i, "facts": [{"type": "x", "n": k}]}) for k in range(4)]
        outs = [json.dumps({"k": f"{sid}:{i}", "text": "hi"})] if i % 10 == 0 else []
        t = time.perf_counter()
        row = await pool.fetchrow(COMMIT, sid, 1, version, json.dumps({"i": i}), lines, outs, "w1")
        lat.append((time.perf_counter() - t) * 1000)
        assert row is not None and row["lines"] == 4, row
        version = row["version"]
    lat.sort()
    print(f"commit(4 lines + CAS + notify) p50={statistics.median(lat):.2f} ms p95={lat[int(len(lat)*.95)]:.2f} ms p99={lat[int(len(lat)*.99)]:.2f} ms")
    # stale fence: another worker claims (fence 2); the old owner's commit must write nothing
    await pool.execute("update v4exp.sessions set fence = 2, owner = 'w2', version = version + 1 where id = $1", sid)
    before = await pool.fetchval("select count(*) from v4exp.events")
    row = await pool.fetchrow(COMMIT, sid, 1, version, '{}', [json.dumps({"zombie": True})], [json.dumps({"k": "zombie"})], "w1")
    after = await pool.fetchval("select count(*) from v4exp.events")
    ob = await pool.fetchval("select count(*) from v4exp.outbox where dedupe_key = 'zombie'")
    print("stale-fence commit returned:", row, "| events added:", after - before, "| outbox rows:", ob)
    # fenced tool-intent write (effects ledger): insert only if the caller still holds the fence
    INTENT = """insert into v4exp.effects (session_id, call_id, fence, status)
                select $1, $2, $3, 'started' from v4exp.sessions where id = $1 and fence = $3 and owner = $4
                on conflict do nothing returning 1"""
    print("zombie intent:", await pool.fetchval(INTENT, sid, "c1", 1, "w1"), "| owner intent:", await pool.fetchval(INTENT, sid, "c1", 2, "w2"),
          "| duplicate intent:", await pool.fetchval(INTENT, sid, "c1", 2, "w2"))
    lat = []
    for i in range(300):
        t = time.perf_counter(); await pool.fetchval(INTENT, sid, f"k{i}", 2, "w2"); lat.append((time.perf_counter() - t) * 1000)
    print(f"intent write p50={statistics.median(lat):.2f} ms p95={sorted(lat)[285]:.2f} ms")
    # throughput: 200 sessions committing concurrently
    ids = [f"t{i}" for i in range(200)]
    await pool.executemany("insert into v4exp.sessions (id, fence, owner) values ($1, 1, 'w1')", [(i,) for i in ids])
    async def run(s):
        v = 0
        for i in range(25):
            r = await pool.fetchrow(COMMIT, s, 1, v, '{}', [json.dumps({"i": i})] * 3, [], "w1"); v = r["version"]
    t = time.perf_counter(); await asyncio.gather(*[run(s) for s in ids]); dt = time.perf_counter() - t
    print(f"200 sessions x 25 commits: {200*25/dt:.0f} commits/s with pool=20")
    await pool.close()
asyncio.run(main())
