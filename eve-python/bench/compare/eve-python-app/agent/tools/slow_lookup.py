import asyncio
import json
import os
import time


def _log(phase: str) -> None:
    path = os.environ.get("BENCH_TOOL_LOG")
    if path:
        with open(path, "a") as f:
            f.write(json.dumps({"phase": phase, "at": int(time.time() * 1000)}) + "\n")


async def slow_lookup(city: str) -> dict:
    """A slow lookup that takes two seconds. Each run of its body appends a
    line to BENCH_TOOL_LOG, so a test can count how often a call ran."""
    _log("start")
    await asyncio.sleep(2)
    _log("end")
    return {"city": city, "found": True}
