"""Token bus: Postgres NOTIFY (per token, and coalesced 20 ms) vs Redis pub/sub.
N sessions each emit 50 tokens/s for 4 s. Latency = publish call -> subscriber callback."""
import asyncio, json, statistics, sys, time
import asyncpg, redis.asyncio as aredis
DSN = "postgresql://postgres:pg@localhost:5432/postgres"
def stats(name, lat, sent):
    lat.sort()
    if not lat: print(name, "no data"); return
    print(f"{name}: delivered {len(lat)}/{sent}  p50={statistics.median(lat):.1f} ms  p99={lat[int(len(lat)*.99)]:.1f} ms  max={lat[-1]:.0f} ms")
async def pg(n, coalesce_ms):
    pool = await asyncpg.create_pool(DSN, min_size=4, max_size=8)
    lc = await asyncpg.connect(DSN); lat = []
    def on(_c, _p, _ch, payload):
        now = time.perf_counter()
        for t in json.loads(payload)["t"]: lat.append((now - t) * 1000)
    await lc.add_listener("v4bus", on)
    sent = 0
    if coalesce_ms == 0:
        async def emit(i):
            nonlocal sent
            for _ in range(200):
                await pool.execute("select pg_notify('v4bus', $1)", json.dumps({"s": i, "t": [time.perf_counter()], "d": "tok "})); sent += 1
                await asyncio.sleep(0.02)
        await asyncio.gather(*[emit(i) for i in range(n)])
    else:
        buf: list[float] = []
        stop = False
        async def flusher():
            while not stop or buf:
                await asyncio.sleep(coalesce_ms / 1000)
                if buf:
                    chunk, buf[:] = buf[:300], buf[300:]
                    await pool.execute("select pg_notify('v4bus', $1)", json.dumps({"t": chunk}))
        f = asyncio.create_task(flusher())
        async def emit(i):
            nonlocal sent
            for _ in range(200):
                buf.append(time.perf_counter()); sent += 1; await asyncio.sleep(0.02)
        await asyncio.gather(*[emit(i) for i in range(n)]); stop = True; await f
    await asyncio.sleep(0.5)
    stats(f"postgres NOTIFY n={n} coalesce={coalesce_ms}ms", lat, sent); await pool.close(); await lc.close()
async def rd(n):
    r = aredis.Redis(connection_pool=aredis.BlockingConnectionPool(max_connections=8, timeout=5)); ps = r.pubsub(); await ps.subscribe("v4bus"); lat = []
    async def reader():
        async for m in ps.listen():
            if m["type"] == "message": lat.append((time.perf_counter() - json.loads(m["data"])["t"]) * 1000)
    rt = asyncio.create_task(reader()); sent = 0
    async def emit(i):
        nonlocal sent
        for _ in range(200):
            await r.publish("v4bus", json.dumps({"s": i, "t": time.perf_counter(), "d": "tok "})); sent += 1; await asyncio.sleep(0.02)
    await asyncio.gather(*[emit(i) for i in range(n)]); await asyncio.sleep(0.5); rt.cancel()
    stats(f"redis pub/sub n={n}", lat, sent); await r.aclose()
async def main():
    for n in (20, 200):
        await pg(n, 0); await pg(n, 20); await rd(n)
asyncio.run(main())
