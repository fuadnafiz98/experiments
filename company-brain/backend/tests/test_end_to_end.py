"""End-to-end check of the brain with the offline model server.

Runs the whole pipeline (cognee add, cognify with the ontology, LanceDB, Ladybug and
cognee permissions) against devtools/offline_model_server.py, so it needs no Ollama and
no network. The stand-in gives fixed, rough answers: this test checks permissions and
plumbing, not answer quality. Graphiti is skipped here to keep it fast.

    uv run pytest -q
"""

import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
import uvicorn
import yaml

BACKEND = Path(__file__).resolve().parents[1]
ACCESS = yaml.safe_load((BACKEND.parent / "corpus" / "access.yaml").read_text())


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def client():
    sys.path.insert(0, str(BACKEND / "devtools"))
    import offline_model_server
    import offline_tokenizer

    tmp = Path(tempfile.mkdtemp(prefix="brain-test-"))
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(offline_model_server.app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)

    offline_tokenizer.seed(tmp / "hf")
    os.environ.update({
        "OLLAMA_URL": f"http://127.0.0.1:{port}",
        "BRAIN_DATA_DIR": str(tmp / "brain"),
        "EMBEDDING_TOKENIZER": "local/offline-words",
        "HF_HOME": str(tmp / "hf"),
        "HF_HUB_OFFLINE": "1",
    })
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        job = c.post("/api/setup", json={"include_timeline": False}).json()
        deadline = time.time() + 900
        while time.time() < deadline:
            job = c.get(f"/api/jobs/{job['id']}").json()
            if job["status"] in {"done", "failed"}:
                break
            time.sleep(1)
        assert job["status"] == "done", job.get("error") or job["log"][-20:]
        yield c
    server.should_exit = True


def expected_readable(person: dict) -> set[str]:
    return {d for role in person["roles"] for d in ACCESS["roles"][role]}


def test_people_read_what_their_roles_allow(client):
    people = {p["id"]: p for p in client.get("/api/people").json()}
    for person in ACCESS["people"]:
        pid = person["email"].split("@")[0]
        assert set(people[pid]["readable"]) - {"memory_" + pid.replace(".", "_")} == expected_readable(person), pid


def test_documents_outside_access_are_refused(client):
    assert client.get("/api/datasets/finance/documents", headers={"x-person": "jonas.brandt"}).status_code == 403
    assert client.get("/api/datasets/sales/documents", headers={"x-person": "jonas.brandt"}).status_code == 200


def test_search_skips_datasets_without_access(client):
    r = client.post("/api/search", headers={"x-person": "jonas.brandt"},
                    json={"query": "NV-7A cost of quality", "search_type": "CHUNKS", "datasets": ["finance", "sales"]}).json()
    assert r["searched"] == ["sales"]
    assert r["denied"] == ["finance"]
    assert r["error"] == ""


def test_agent_only_searches_readable_datasets(client):
    with client.stream("POST", "/api/ask", headers={"x-person": "jonas.brandt"},
                       json={"question": "Why did the NV-7A brackets for Kestrel fail?"}) as response:
        events = [json.loads(line[6:]) for line in response.iter_lines() if line.startswith("data: ")]
    access = next(e for e in events if e["type"] == "access")
    answer = next(e for e in events if e["type"] == "answer")
    assert set(access["readable"]) <= {"company_wide", "sales"}
    assert "quality" in access["not_readable"]
    assert answer["text"]
    assert {s["dataset"] for s in answer["sources"]} <= {"company_wide", "sales"}


def test_direct_grant_and_revoke(client):
    def readable():
        return next(p for p in client.get("/api/people").json() if p["id"] == "jonas.brandt")["readable"]

    assert "finance" not in readable()
    client.post("/api/access/grant", json={"kind": "person", "key": "jonas.brandt", "dataset": "finance", "grant": True})
    assert "finance" in readable()
    client.post("/api/access/grant", json={"kind": "person", "key": "jonas.brandt", "dataset": "finance", "grant": False})
    assert "finance" not in readable()


def test_graph_connects_departments(client):
    g = client.get("/api/graph", headers={"x-person": "sofia.marchetti"}).json()
    assert not g["errors"]
    assert g["shared_entities"] > 0
    assert len(g["datasets"]) == len(ACCESS["datasets"])
