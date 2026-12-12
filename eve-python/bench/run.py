"""Run the eve turn benchmarks against one engine.

    uv run python run.py temporal            # all benchmarks
    uv run python run.py restate b1 b2       # some

Benchmarks:
  b1  step overhead: 10 steps (model + tool) with a zero-cost model; and
      start latency (send -> first model call starts)
  b2  resume latency: a parked turn gets its approval -> tool starts
  b3  crash: kill -9 the worker during step 2 of 6, restart it; time to
      finish and which calls ran twice
  b4  steering: cancel a model call that is streaming -> time until it stops,
      and whether its partial output reaches the workflow
  b5  throughput: 200 sessions x 5 steps at once
  b6  idle: 1,000 sessions parked on approval; worker and engine memory;
      then time to drain them all
  b7  token latency: model emits 200 tokens 10 ms apart; time from emit to
      a client on the Redis delta bus (and the engine's own stream, if any)
"""

import asyncio
import importlib
import json
import os
import signal
import subprocess
import sys
import time
import uuid

import psutil

import common
from common import TurnArgs, summary_ms, wait_event

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
CONTAINER = {"temporal": "temporal", "restate": "restate", "dbos": "pg", "hatchet": None, "pgactor": "pg"}


class Workers:
    def __init__(self, engine: str) -> None:
        self.engine = engine
        self.procs: list[subprocess.Popen] = []

    async def start(self, n: int = 1) -> None:
        for _ in range(n):
            p = subprocess.Popen(
                [sys.executable, "-m", f"engines.{self.engine}_e", "worker"],
                cwd=HERE,
                env={**os.environ, "PYTHONPATH": HERE},
                stdout=open(os.path.join(RESULTS, f"{self.engine}-worker.log"), "a"),
                stderr=subprocess.STDOUT,
            )
            self.procs.append(p)
            deadline = time.time() + 60
            while not await common.r().exists(f"ready:{self.engine}:{p.pid}"):
                if p.poll() is not None or time.time() > deadline:
                    raise RuntimeError(f"worker {p.pid} did not start; see results/{self.engine}-worker.log")
                await asyncio.sleep(0.05)

    def kill9(self) -> None:
        for p in self.procs:
            os.kill(p.pid, signal.SIGKILL)
            p.wait()
        self.procs.clear()

    def stop(self) -> None:
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
        self.procs.clear()

    def rss_threads(self) -> tuple[float, int]:
        rss, th = 0.0, 0
        for p in self.procs:
            pp = psutil.Process(p.pid)
            for q in [pp, *pp.children(recursive=True)]:
                rss += q.memory_info().rss
                th += q.num_threads()
        return rss / 2**20, th


def container_mem(name: str | None) -> str | None:
    if not name:
        return None
    out = subprocess.run(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", name], capture_output=True, text=True)
    return out.stdout.strip() or None


def sid(tag: str) -> str:
    return f"{tag}-{uuid.uuid4().hex[:10]}"


async def b1(e, w) -> dict:
    step, turn, start = [], [], []
    for _ in range(3):  # warm up
        s = sid("warm")
        await e.start(TurnArgs(s, steps=2))
        await e.result(s)
    for _ in range(20):
        s = sid("b1")
        t0 = time.time()
        await e.start(TurnArgs(s, steps=10))
        await e.result(s)
        turn.append(time.time() - t0)
        first = await wait_event(s, "model_start:0")
        last = await wait_event(s, "tool:9")
        # 19 hand-offs between model_start:0 and tool:9, two per step
        step.append((last - first) / 19 * 2)
        start.append(first - t0)
    return {
        "per_step_inside_engine": summary_ms(step),
        "start_to_first_model_call": summary_ms(start),
        "turn_10_steps_end_to_end_incl_result_fetch": summary_ms(turn),
    }


async def b2(e, w) -> dict:
    lat = []
    for _ in range(20):
        s = sid("b2")
        await e.start(TurnArgs(s, steps=1, approval=True))
        await wait_event(s, "model_end:0")
        await asyncio.sleep(0.3)
        t0 = time.time()
        await e.approve(s)
        lat.append(await wait_event(s, "tool:0") - t0)
        await e.result(s)
    return {"approval_to_tool_start": summary_ms(lat)}


async def b3(e, w) -> dict:
    out = []
    for _ in range(3):
        s = sid("b3")
        await e.start(TurnArgs(s, steps=6, tokens=20, delay=0.05))
        await wait_event(s, "model_start:2")
        await asyncio.sleep(0.3)
        t_kill = time.time()
        w.kill9()
        await w.start()
        t_up = time.time()
        res = await asyncio.wait_for(e.result(s), 180)
        t_done = time.time()
        evs = await common.events(s)
        resumed = [t for ev, t in evs if ev == "model_start:2" and t > t_kill]
        out.append({
            "restart_s": round(t_up - t_kill, 2),
            "restarted_worker_to_step2_rerun_s": round(resumed[0] - t_up, 2) if resumed else None,
            "kill_to_done_s": round(t_done - t_kill, 2),
            "run_counts": await common.counts(s),
            "ok": bool(res),
        })
    return {"trials": out}


async def b4(e, w) -> dict:
    out = []
    for _ in range(5):
        s = sid("b4")
        await e.start(TurnArgs(s, steps=1, tokens=100, delay=0.05, steerable=True))
        await wait_event(s, "model_start:0")
        await asyncio.sleep(1.0)
        t0 = time.time()
        await e.steer(s)
        stopped = None
        for ev in ("model_cancelled:0", "model_end:0"):
            try:
                stopped = (ev, await wait_event(s, ev, timeout=10))
                break
            except TimeoutError:
                continue
        res = await asyncio.wait_for(e.result(s), 60)
        lm = (res or {}).get("last_model") if isinstance(res, dict) else None
        out.append({
            "stopped_by": stopped[0] if stopped else None,
            "steer_to_stop_ms": round((stopped[1] - t0) * 1000) if stopped else None,
            "partial_tokens_seen_by_workflow": (len(lm["text"].split()) if isinstance(lm, dict) and "text" in lm else lm),
        })
    return {"trials": out}


async def b5(e, w, n: int = 200) -> dict:
    sids = [sid("b5") for _ in range(n)]
    t0 = time.time()
    starts = {}

    async def one(s):
        starts[s] = time.time()
        await e.start(TurnArgs(s, steps=5))
        await e.result(s)
        return time.time() - starts[s]

    lat = await asyncio.gather(*(one(s) for s in sids))
    wall = time.time() - t0
    first, last, inside = [], [], []
    for s in sids:
        evs = dict(await common.events(s))
        first.append(evs["model_start:0"])
        last.append(evs["tool:4"])
        inside.append(evs["tool:4"] - evs["model_start:0"])
    span = max(last) - min(first)
    return {
        "sessions": n,
        "steps_per_s_inside_engine": round(n * 5 / span, 1),
        "turn_latency_inside_engine": summary_ms(inside),
        "wall_incl_result_fetch_s": round(wall, 2),
    }


async def b6(e, w, n: int = 1000) -> dict:
    rss0, th0 = w.rss_threads()
    sids = [sid("b6") for _ in range(n)]
    sem = asyncio.Semaphore(100)

    async def park(s):
        async with sem:
            await e.start(TurnArgs(s, steps=1, approval=True))

    t0 = time.time()
    await asyncio.gather(*(park(s) for s in sids))
    for s in sids:
        await wait_event(s, "model_end:0", timeout=300)
    parked_s = time.time() - t0
    await asyncio.sleep(8)  # past Restate's 3 s inactivity timeout
    rss1, th1 = w.rss_threads()
    mem = container_mem(CONTAINER.get(e.name))
    t1 = time.time()

    async def go(s):
        async with sem:
            await e.approve(s)
            await e.result(s)

    await asyncio.gather(*(go(s) for s in sids))
    return {
        "sessions": n,
        "park_all_s": round(parked_s, 1),
        "worker_rss_mb": [round(rss0), round(rss1)],
        "worker_threads": [th0, th1],
        "engine_container_mem": mem,
        "approve_and_finish_all_s": round(time.time() - t1, 1),
    }


async def b7(e, w) -> dict:
    s = sid("b7")
    lat = []
    pubsub = common.r().pubsub()
    await pubsub.subscribe(f"delta:{s}")
    done = asyncio.Event()

    async def reader():
        async for msg in pubsub.listen():
            if msg["type"] != "message":
                continue
            d = json.loads(msg["data"])
            lat.append(time.time() - d["t"])
            if d["k"] == 199:
                done.set()
                return

    task = asyncio.create_task(reader())
    has_native = hasattr(e, "native_stream") and not os.environ.get("BENCH_NO_NATIVE")
    await e.start(TurnArgs(s, steps=1, tokens=200, delay=0.01, native_stream=has_native))
    native = await e.native_stream(s, 200) if has_native else None
    await asyncio.wait_for(done.wait(), 30)
    task.cancel()
    await e.result(s)
    return {"redis_bus": summary_ms(lat), "engine_stream": native}


BENCHES = {"b1": b1, "b2": b2, "b3": b3, "b4": b4, "b5": b5, "b6": b6, "b7": b7}


async def main(engine: str, which: list[str]) -> None:
    os.makedirs(RESULTS, exist_ok=True)
    mod = importlib.import_module(f"engines.{engine}_e")
    e = mod.Engine()
    w = Workers(engine)
    await common.r().flushdb()
    await w.start()
    await e.connect()
    path = os.path.join(RESULTS, f"{engine}{os.environ.get('BENCH_TAG', '')}.json")
    results = json.load(open(path)) if os.path.exists(path) else {}
    try:
        for b in which:
            print(f"[{engine}] {b} ...", flush=True)
            t = time.time()
            try:
                results[b] = await BENCHES[b](e, w)
            except Exception as ex:  # record and go on
                results[b] = {"error": f"{type(ex).__name__}: {ex}"}
            results[b]["bench_s"] = round(time.time() - t, 1)
            print(json.dumps(results[b]), flush=True)
            json.dump(results, open(path, "w"), indent=2)
    finally:
        await e.close()
        w.stop()


if __name__ == "__main__":
    eng = sys.argv[1]
    asyncio.run(main(eng, sys.argv[2:] or list(BENCHES)))
