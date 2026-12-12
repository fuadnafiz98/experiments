"""Owner liveness through a session-level advisory lock on a dedicated connection.
A worker holds pg_advisory_lock(NS, key). When the process dies, Postgres drops the
connection and the lock. A sweeper sees it in pg_locks. Measures kill -9 -> detected."""
import asyncio, os, signal, statistics, subprocess, sys, time
import asyncpg
DSN = "postgresql://postgres:pg@localhost:5432/postgres"
NS = 4242
async def child(key: int):
    c = await asyncpg.connect(DSN)
    await c.execute("select pg_advisory_lock($1, $2)", NS, key)
    print("ready", flush=True)
    await asyncio.Event().wait()
async def main():
    c = await asyncpg.connect(DSN)
    q = "select exists(select 1 from pg_locks where locktype='advisory' and classid=$1 and objid=$2 and granted)"
    res = []; poll = []
    for i in range(10):
        key = 1000 + i
        p = subprocess.Popen([sys.executable, __file__, "child", str(key)], stdout=subprocess.PIPE)
        p.stdout.readline()
        assert await c.fetchval(q, NS, key)
        t = time.perf_counter(); os.kill(p.pid, signal.SIGKILL)
        while await c.fetchval(q, NS, key):
            await asyncio.sleep(0.002)
        res.append((time.perf_counter() - t) * 1000); p.wait()
    for _ in range(200):
        t = time.perf_counter(); await c.fetchval(q, NS, 1); poll.append((time.perf_counter() - t) * 1000)
    print(f"kill -9 -> lock gone: p50={statistics.median(res):.1f} ms max={max(res):.1f} ms; liveness query p50={statistics.median(poll):.2f} ms")
if sys.argv[1:2] == ["child"]:
    asyncio.run(child(int(sys.argv[2])))
else:
    asyncio.run(main())
