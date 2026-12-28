"""Measure documented namespace encryption settings with ephemeral in-memory test credentials."""

import base64
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

from direct import Path, base, docs, env, httpx, key, out, turbopuffer

from compatibility.sdk import json_value

names = re.findall(r'"key_name": "((?:projects/|arn:aws:)[^"]+)"', (docs / "write.md").read_text())[:2]
assert len(names) == 2


def fixture():
    return {n: base64.b64encode(secrets.token_bytes(32)).decode() for n in names}


def emit(label, **event):
    print(json.dumps(dict(test=label, **event)), file=f, flush=True)


def load(handle, settings):
    os.ftruncate(handle, 0)
    os.lseek(handle, 0, 0)
    os.write(handle, json.dumps(settings).encode())
    os.lseek(handle, 0, 0)


@contextmanager
def run(settings):
    h = os.memfd_create("local-ephemeral")
    load(h, settings)
    env["REEF_KEYS_FILE"] = str(Path(os.sep, "proc", "self", "fd", str(h)))
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "reef.api:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            "8900",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        pass_fds=(h,),
    )
    try:
        for i in range(300):
            if proc.poll() is not None:
                raise RuntimeError("startup")
            try:
                if c.get("/healthz").is_success:
                    break
            except httpx.TransportError:
                pass
            time.sleep(0.05)
        else:
            raise RuntimeError("startup timeout")
        yield h
    finally:
        proc.terminate()
        proc.wait(timeout=45)
        os.close(h)


def compare(name, label, count=1):
    q = dict(rank_by=["id", "asc"], limit=3, include_attributes=["v"], filters=["v", "Eq", 2501])
    for step in range(count):
        start = time.monotonic()
        r = c.post("/v2/namespaces/" + name + "/query", json=q)
        elapsed = round(1000 * (time.monotonic() - start), 2)
        try:
            s = json_value(api.namespace(name).query(**q))
            typed = s["rows"]
        except turbopuffer.APIStatusError as ex:
            typed = [ex.status_code, ex.body]
        emit(
            label,
            name=name,
            code=r.status_code,
            ms=elapsed,
            plan=r.headers.get("x-reef-plan"),
            rows=r.json().get("rows"),
            error=r.json().get("error"),
            retry=r.headers.get("retry-after"),
            typed=typed,
        )


with (
    tempfile.TemporaryDirectory() as d,
    (out / "storage.jsonl").open("w") as f,
    httpx.Client(
        base_url=base, headers={"authorization": "Bearer " + key}, trust_env=False, timeout=60
    ) as c,
    turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0) as api,
):
    env["REEF_DB"] = str(Path(d) / "data.db")
    original = fixture()
    with run(original) as h:
        for i, name in enumerate(["cloud0", "cloud1", "plain"]):
            cfg = {"mode": "customer-managed", "key_name": names[i]} if i < 2 else {"mode": "default"}
            ns = api.namespace(name)
            r = c.post(
                "/v2/namespaces/" + name,
                json=dict(upsert_rows=[{"id": i, "v": i} for i in range(5000)], encryption=cfg),
            )
            again = ns.write(upsert_rows=[{"id": 5000, "v": 5000}], encryption=cfg)
            emit(
                "create",
                name=name,
                rows=r.json()["rows_upserted"],
                again=again.rows_upserted,
                metadata_matches=json_value(ns.metadata())["encryption"] == cfg,
            )
            compare(name, "timing", 5)
        for i in [0, 1]:
            cfg = {"mode": "customer-managed", "key_name": names[i]}
            b = c.post(
                "/v2/namespaces/copy" + str(i), json={"copy_from_namespace": "plain", "encryption": cfg}
            )
            emit("copy", code=b.status_code, count=b.json().get("rows_affected"))
            compare("copy" + str(i), "copied")
            r = c.post("/v2/namespaces/plain", json={"encryption": cfg, "upsert_rows": [{"id": 5001}]})
            try:
                reply = api.namespace("plain").write(encryption=cfg, upsert_rows=[{"id": 5001}])
                sdk = reply.status
            except turbopuffer.APIStatusError as ex:
                sdk = [ex.status_code, ex.body]
            emit("change existing", code=r.status_code, body=r.json(), typed=sdk)
        load(h, {names[1]: original[names[1]]})
        compare("cloud0", "removed while running")
        load(h, fixture())
        emit(
            "write after local replacement",
            rows=api.namespace("cloud0").write(upsert_rows=[{"id": 2501, "v": 2501}]).rows_upserted,
        )
    with run({names[1]: original[names[1]]}):
        compare("cloud0", "restart without first alias")
        compare("cloud1", "unaffected")
    with run(original):
        compare("cloud0", "restore original")
