"""Replay the checked-in fixtures through Uvicorn and the installed SDK. Run from reef/."""

import asyncio
import json
import logging
import re
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import httpx2
import turbopuffer
import uvicorn
from methods import typed
from turbopuffer._models import FinalRequestOptions

from compatibility import record, sdk
from compatibility import runner as r

out = Path(__file__).parent
logging.disable()
mode = sys.argv[1]
original = r.send
url = "http://127.0.0.1:8901"
sdk.ADDRESS = url


def cut(value, depth=0):
    if isinstance(value, dict):
        result = {
            k: cut(v, depth + 1)
            for k, v in list(value.items())[:35]
            if not re.search(
                "token|authorization|key_name|api_key|cursor|request_id|operation_id", k, re.I
            )
            or k.endswith("_tokens")
        }
        if len(value) > 35:
            result["…"] = len(value)
        return result
    if isinstance(value, list):
        return [cut(x, depth + 1) for x in value[:6]] + (
            [{"…total": len(value)}] if len(value) > 6 else []
        )
    if isinstance(value, str):
        value = re.sub(r"/operations/[^ ]+", "/operations/{id}", value)
        value = re.sub(r"[\w.+-]+@[\w.-]+", "[redacted]", value)
        value = re.sub(r"(?i)bearer [^ ]+", "[redacted]", value)
        if len(value) > 220:
            return value[:160] + f"…({len(value)})"
    return value


def async_call(client, step, options, arguments, exchanges):
    async def note(response):
        exchanges.append(sdk.exchange(response))

    async def call():
        async with httpx2.AsyncClient(trust_env=False, event_hooks={"response": [note]}) as http:
            result = sdk.method_of(turbopuffer.AsyncTurbopuffer(http_client=http, **options), step)(
                **arguments
            )
            if step["sdk"] == "client.namespaces":
                return [x async for x in result]
            return await result

    return asyncio.run(call())


sdk.call_in_event_loop = async_call


def send(client, step, saved, received):
    via = step.get("sdk", "http")
    called = typed(client, step, saved, url) if mode == "method" and "method" in step else None
    if called:
        via, result = called
    elif mode in ["sdk", "method"] and "method" in step and not isinstance(step.get("body"), str):
        path = r.filled_in(step["path"], saved)
        headers = step.get("headers", {})
        body = json.loads(r.filled_in(json.dumps(r.expanded(step.get("body"))), saved))
        api = turbopuffer.Turbopuffer(
            base_url=url, api_key=step.get("role", r.ADMIN_KEY), http_client=client, max_retries=0
        )
        try:
            resp = api.request(
                httpx2.Response,
                FinalRequestOptions.construct(
                    method=step["method"].lower(), url=path, json_data=body, headers=headers
                ),
            )
        except turbopuffer.APIStatusError as err:
            resp = err.response
        try:
            answer = resp.json()
        except ValueError:
            answer = resp.text
        result = {"status": resp.status_code, "headers": dict(resp.headers), "body": answer}
        via = "sdk.request"
    else:
        result = original(client, step, saved, received)
    if "model_requests" in step:
        via = "stand-in"
    info = {
        "step": positions[id(step)],
        "via": via,
        "status": result["status"],
        "body": cut(result["body"]),
        "headers": cut(
            {
                k: v
                for k, v in result.get("headers", {}).items()
                if k
                in [
                    "content-type",
                    "retry-after",
                    "content-encoding",
                    "x-reef-plan",
                    "location",
                    "allow",
                ]
            }
        ),
    }
    if result.get("requests"):
        info["wire"] = [(x["method"], cut(x["path"]), x["status"]) for x in result["requests"][:8]]
    if not traces or traces[-1]["step"] != info["step"]:
        traces.append(info)
    else:
        traces[-1] = info
    return result


r.send = send


@contextmanager
def serve(app, **kwargs):
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=8901, log_config=None, access_log=False, ws="none")
    )
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    try:
        while t.is_alive() and not server.started:
            time.sleep(0.005)
        if not server.started:
            raise RuntimeError("startup")
        with httpx2.Client(base_url=url, trust_env=False, timeout=40) as client:
            yield client
    finally:
        server.should_exit = True
        t.join(30)
        if t.is_alive():
            raise RuntimeError("shutdown")


r.TestClient = serve
cases = record.load_manifest()[0]
assert mode in {"http", "sdk", "method"}
seen = set()
for c in sorted(cases, key=lambda c: c["id"][0]):
    if len(sys.argv) > 2 and c["id"] not in sys.argv[2:]:
        continue
    if "TURBOPUFFER_BASE_URL" in c.get("environment", {}):
        c["environment"]["TURBOPUFFER_BASE_URL"] = url
    positions = {id(st): n for n, st in enumerate(c["steps"], 1)}
    traces = []
    try:
        result = r.run_case(c)
        status = result.result
        failures = cut(result.problems)
    except Exception as exc:
        status = "failed"
        failures = [type(exc).__name__, cut(str(exc))]
    dest = out / f"{mode}-{c['id'][0]}.jsonl"
    with dest.open("a" if dest in seen or len(sys.argv) > 2 else "w") as f:
        seen.add(dest)
        print(
            json.dumps(
                dict(id=c["id"], result=status, failures=failures, steps=traces), ensure_ascii=False
            ),
            file=f,
        )
    if status in ("changed", "failed"):
        print(c["id"], status, str(failures)[:150], flush=True)
