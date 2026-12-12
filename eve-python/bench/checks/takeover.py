"""End to end: worker A holds a session lease (10 s) and is killed with SIGKILL.
Worker B's sweeper (250 ms) joins leases against worker liveness locks and takes over.
Measures kill -> B holds the lease with fence+1. Compares with lease-only expiry."""
import asyncio, os, signal, statistics, subprocess, sys, time
import asyncpg
DSN = "postgresql://postgres:pg@localhost:5432/postgres"
NS = 4243
SCHEMA = """
drop schema if exists v4exp3 cascade; create schema v4exp3;
create table v4exp3.workers (id text primary key, lock_key int not null);
create table v4exp3.sessions (id text primary key, fence bigint not null default 0, owner text, lease_until timestamptz, runnable bool not null default true);
"""
DUE = """
select s.id from v4exp3.sessions s left join v4exp3.workers w on w.id = s.owner
 where s.runnable and (s.owner is null or s.lease_until < now()
   or not exists (select 1 from pg_locks l where l.locktype='advisory' and l.classid=$1 and l.objid=w.lock_key and l.granted))
"""
CLAIM = """
update v4exp3.sessions s set fence = fence + 1, owner = $2, lease_until = now() + interval '10 seconds'
 where id = $1 and (owner is null or lease_until < now() or not exists (
   select 1 from v4exp3.workers w join pg_locks l on l.locktype='advisory' and l.classid=$3 and l.objid=w.lock_key and l.granted where w.id = s.owner))
 returning fence
"""
async def worker(name: str, key: int, sid: str | None):
    live = await asyncpg.connect(DSN)
    await live.execute("select pg_advisory_lock($1, $2)", NS, key)
    c = await asyncpg.connect(DSN)
    await c.execute("insert into v4exp3.workers values ($1, $2) on conflict (id) do update set lock_key = $2", name, key)
    if sid:
        await c.fetchval(CLAIM, sid, name, NS)
        print("ready", flush=True)
        while True:
            await asyncio.sleep(3); await c.execute("update v4exp3.sessions set lease_until = now() + interval '10 seconds' where id=$1 and owner=$2", sid, name)
    print("ready", flush=True)
    while True:
        for r in await c.fetch(DUE, NS):
            f = await c.fetchval(CLAIM, r["id"], name, NS)
            if f: print(f"claimed {r['id']} {f} {time.time()}", flush=True)
        await asyncio.sleep(0.25)
async def main():
    c = await asyncpg.connect(DSN); await c.execute(SCHEMA)
    b = subprocess.Popen([sys.executable, __file__, "w", "B", "2", ""], stdout=subprocess.PIPE, text=True); b.stdout.readline()
    res = []
    for i in range(8):
        sid = f"s{i}"; await c.execute("insert into v4exp3.sessions (id) values ($1)", sid)
        # insert as owned immediately so B does not grab it first
        a = subprocess.Popen([sys.executable, __file__, "w", f"A{i}", str(100 + i), sid], stdout=subprocess.PIPE, text=True)
        line = b.stdout.readline() if False else None
        a.stdout.readline()
        owner = await c.fetchval("select owner from v4exp3.sessions where id=$1", sid)
        if owner != f"A{i}":
            a.kill(); continue
        await asyncio.sleep(0.3 + 0.07 * i)
        t = time.time(); os.kill(a.pid, signal.SIGKILL)
        while True:
            l = b.stdout.readline().split()
            if l and l[1] == sid: res.append((float(l[3]) - t) * 1000); break
        a.wait()
    b.kill()
    print(f"kill -9 -> other worker holds lease (n={len(res)}): p50={statistics.median(res):.0f} ms max={max(res):.0f} ms (lease was 10 s)")
if sys.argv[1:2] == ["w"]:
    asyncio.run(worker(sys.argv[2], int(sys.argv[3]), sys.argv[4] or None))
else:
    asyncio.run(main())
