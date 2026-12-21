"""Exercise query admission over real HTTP with controlled execution stalls."""

import asyncio
import json
import socket
import tempfile
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from unittest.mock import patch

import httpx
import uvicorn

from reef import api
from reef.deadline import query_deadline
from reef.store import Store

KEY = "admission-probe"
QUERY = {"rank_by": ["id", "asc"], "top_k": 1}
WRITE = {"upsert_rows": [{"id": 0, "title": "test row"}]}
PROBE_TIMEOUT = 10


async def wait_for(predicate):
    end = monotonic() + PROBE_TIMEOUT
    while not predicate():
        if monotonic() >= end:
            raise TimeoutError("Server did not reach expected admission state")
        await asyncio.sleep(0.005)


async def status(request):
    started = monotonic()
    response = await request
    return {"status": response.status_code, "ms": round((monotonic() - started) * 1000, 1)}


async def exercise(server, port, limit, executing, waiting, release, disconnect_entered):
    await wait_for(lambda: server.started)
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}",
        headers={"Authorization": f"Bearer {KEY}"},
        timeout=PROBE_TIMEOUT,
        trust_env=False,
    ) as client:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        body = json.dumps(QUERY | {"top_k": 4}).encode()
        writer.write(
            b"POST /v2/namespaces/probe-0/query HTTP/1.1\r\n"
            + f"Host: 127.0.0.1:{port}\r\nAuthorization: Bearer {KEY}\r\n".encode()
            + b"Content-Type: application/json\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        await wait_for(disconnect_entered.is_set)
        writer.close()
        await writer.wait_closed()
        del reader
        active = [
            asyncio.create_task(
                status(client.post(f"/v2/namespaces/probe-{i}/query", json=QUERY | {"top_k": i + 1}))
            )
            for i in range(1, executing)
        ]
        await wait_for(lambda: limit.stats()["executing"] == executing)
        queued = [
            asyncio.create_task(status(client.post("/v2/namespaces/probe-0/query", json=QUERY)))
            for _ in range(waiting)
        ]
        await wait_for(lambda: limit.stats()["tickets"] == executing + waiting)
        at_capacity = limit.stats()
        write = asyncio.create_task(status(client.post("/v2/namespaces/writer", json=WRITE)))
        overflow = asyncio.create_task(status(client.post("/v2/namespaces/probe-0/query", json=QUERY)))
        try:
            health = await client.get("/healthz")
            done, _ = await asyncio.wait({write, overflow}, timeout=0.4)
            before_release = {
                "health": health.status_code,
                "writable": health.headers.get("x-reef-writable"),
                "write": write.result() if write in done else "blocked",
                "overflow": overflow.result() if overflow in done else "blocked",
            }
            queued_statuses = [item["status"] for item in await asyncio.gather(*queued)]
            assert set(queued_statuses) <= {429}, queued_statuses
            assert limit.stats() == {"tickets": executing, "executing": executing}
        finally:
            release.set()
        outcomes = [item["status"] for item in await asyncio.gather(*active)]
        assert sorted(outcomes) == [200] * (executing - 3) + [400, 503], outcomes
        await wait_for(lambda: limit.stats() == {"tickets": 0, "executing": 0})
        recovery = await status(client.post("/v2/namespaces/probe-0/query", json=QUERY))
        assert recovery["status"] == 200
        assert before_release["health"] == 200 and before_release["writable"] == "true"
        return {
            "configured": {"executing": executing, "waiting": waiting},
            "at_capacity": at_capacity,
            "while_blocked": before_release,
            "queued_responses": dict.fromkeys(set(queued_statuses), len(queued_statuses)),
            "active_responses": {code: outcomes.count(code) for code in sorted(set(outcomes))},
            "write_final": await write,
            "overflow_final": await overflow,
            "recovered": recovery,
            "after_release": limit.stats(),
        }


def run(executing, waiting):
    release, disconnect_entered = Event(), Event()
    original = api.run_search

    def controlled(source, body, schema, metric):
        if not release.is_set():
            if source.name == "probe-0" and body["top_k"] == 4:
                disconnect_entered.set()
            if not release.wait(PROBE_TIMEOUT):
                raise RuntimeError("Probe did not release stalled query")
        if source.name == "probe-1" and body["top_k"] == 2:
            raise ValueError("Injected query error")
        if source.name == "probe-2" and body["top_k"] == 3:
            with query_deadline(0.000001):
                return original(source, body | {"filters": ["id", "Eq", 0]}, schema, metric)
        return original(source, body, schema, metric)

    settings = {
        "REEF_MAX_CONCURRENT_QUERIES": str(executing),
        "REEF_MAX_QUEUED_QUERIES": str(waiting),
        "REEF_QUERY_TIMEOUT_SECONDS": "30",
    }
    with (
        tempfile.TemporaryDirectory(prefix="reef-admission-") as directory,
        patch.dict("os.environ", settings),
        patch.object(api, "run_search", controlled),
        socket.socket() as listener,
    ):
        path = Path(directory) / "probe.db"
        store = Store(path)
        for i in range(executing):
            store.submit(f"probe-{i}", WRITE)
        app = api.create_app(path, KEY)
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", limit_concurrency=64))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            return asyncio.run(
                exercise(
                    server, port, app.state.query_limit, executing, waiting, release, disconnect_entered
                )
            )
        finally:
            release.set()
            server.should_exit = True
            thread.join(PROBE_TIMEOUT)
            if thread.is_alive():
                raise RuntimeError("Probe server did not stop")


if __name__ == "__main__":
    print(json.dumps([run(8, 16), run(40, 0)], indent=2))
