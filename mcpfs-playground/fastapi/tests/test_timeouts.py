"""Slow FastAPI handlers and concurrent calls."""

import concurrent.futures
import time

import httpx


def stats(fapi):
    return fapi.json("tools/get_stats")


def test_calls_under_five_seconds_finish(fapi, sdk, record):
    for name, mounted, done in (("fastapi-mcp", fapi, lambda r: r["slept"] == 2), ("sdk", sdk, lambda r: r["slept"] == 2)):
        started = time.monotonic()
        assert done(mounted.json("tools/slow_operation", "--seconds", "2"))
        record("timeouts", f"{name} 2 s call seconds", round(time.monotonic() - started, 2))


def test_calls_over_five_seconds_are_cut_off(fapi, sdk, fapi_server, record, finding):
    finished = {}
    for name, mounted, completed in (
        ("fastapi-mcp", fapi, lambda: httpx.get(f"{fapi_server.base}/stats").json()["slow_completed"]),
        ("sdk", sdk, lambda: sdk.json("tools/get_stats")["slow_completed"]),
    ):
        before = completed()
        started = time.monotonic()
        result = mounted.run("tools/slow_operation", "--seconds", "8", timeout=60)
        elapsed = time.monotonic() - started
        record("timeouts", f"{name} 8 s call", {"exit": result.returncode, "seconds": round(elapsed, 2), "output": result.stdout.strip()[:120]})
        assert result.returncode != 0 and 4.5 < elapsed < 7
        time.sleep(max(0, 9 - elapsed))
        finished[name] = completed() > before
        record("timeouts", f"{name} handler finished after the timeout", finished[name])
    finding("timeouts", "mcpfs gives up on a tool call after 5 seconds; the script prints 'request timeout after PT5S' and exits 1. This limit is fixed in the source (REQUEST_TIMEOUT), so FastAPI endpoints that take longer need a start-and-poll design.")
    if not any(finished.values()):
        finding("timeouts", "When mcpfs gave up, both servers cancelled the async FastAPI handler, so its side effect never happened. Do not assume a timed-out write either happened or did not on other servers: a sync handler running in a thread pool cannot be cancelled this way.")
    if finished["fastapi-mcp"] != finished["sdk"]:
        stopped = [name for name, done in finished.items() if not done]
        ran = [name for name, done in finished.items() if done]
        finding("timeouts", f"After the timeout, the handler kept running and finished on {', '.join(ran)} but was stopped on {', '.join(stopped)}. Whether a timed-out write happened depends on the integration, so check before retrying.")


def test_mount_stays_usable_during_a_slow_call(fapi, record):
    with concurrent.futures.ThreadPoolExecutor() as pool:
        slow = pool.submit(fapi.run, "tools/slow_operation", "--seconds", "3")
        time.sleep(0.3)
        started = time.monotonic()
        customer = fapi.json("tools/get_customer", "--customer_id", "cus_00042")
        record("timeouts", "call during slow call seconds", round(time.monotonic() - started, 3))
        assert customer["id"] == "cus_00042" and time.monotonic() - started < 1
        assert slow.result().returncode == 0


def test_parallel_calls(fapi, sdk, record):
    for name, mounted in (("fastapi-mcp", fapi), ("sdk", sdk)):
        for count in (1, 8, 32, 64):
            started = time.monotonic()
            with concurrent.futures.ThreadPoolExecutor(count) as pool:
                results = list(pool.map(lambda _: mounted.run("tools/slow_operation", "--seconds", "1"), range(count)))
            elapsed = time.monotonic() - started
            record("timeouts", f"{name} {count} parallel 1 s calls seconds", round(elapsed, 2))
            assert all(r.returncode == 0 for r in results)
