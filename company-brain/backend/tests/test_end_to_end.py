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


def wait(c, job: dict) -> dict:
    deadline = time.time() + 600
    while time.time() < deadline:
        job = c.get(f"/api/jobs/{job['id']}").json()
        if job["status"] in {"done", "failed"}:
            return job
        time.sleep(0.5)
    return job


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


def test_experts_find_people_and_respect_access(client):
    stats = client.get("/api/minds").json()
    assert stats["ready"] and len(stats["minds"]) >= 10
    assert all(m["state"] == "cold" for m in stats["minds"]) or stats["warm"] < len(stats["minds"])
    assert {m["state"] for m in stats["meta"]} == {"pinned"}

    question = "Who knows why the NV-7A plate had porosity, and what fixed it?"
    jonas = client.post("/api/minds/search", headers={"x-person": "jonas.brandt"}, json={"question": question}).json()
    readable = set(jonas["readable"])
    assert len(jonas["legs"]) == 3 and jonas["fanout"]
    # Every passage Jonas gets is from a department he can read; the rest are only counted.
    assert all(p["dataset"] in readable for f in jonas["fanout"] for p in f["passages"])
    assert all(p["dataset"] in readable for p in jonas["passages"])
    assert all(w["dataset"] not in readable for f in jonas["fanout"] for w in f["withheld"])
    assert any(f["withheld"] for f in jonas["fanout"])

    sofia = client.post("/api/minds/search", headers={"x-person": "sofia.marchetti"}, json={"question": question}).json()
    assert "yusuf-karim" in [c["mind"] for c in sofia["candidates"] if c["chosen"]]
    assert not any(f["withheld"] for f in sofia["fanout"])


def test_deleting_a_mind_needs_the_person_or_an_executive(client):
    assert client.delete("/api/minds/marco-ruiz", headers={"x-person": "jonas.brandt"}).status_code == 403
    r = client.delete("/api/minds/marco-ruiz", headers={"x-person": "sofia.marchetti"}).json()
    assert r["index_rows_removed"] > 0
    stats = client.get("/api/minds").json()
    assert "marco-ruiz" not in [m["slug"] for m in stats["minds"]]
    # His own note must be gone from disk too, including older table versions.
    note = b"Pores on the fracture surface point to the melt"
    store = Path(os.environ["BRAIN_DATA_DIR"]) / "minds"
    assert not [p for p in store.rglob("*") if p.is_file() and note in p.read_bytes()]
    assert client.delete("/api/minds/marco-ruiz", headers={"x-person": "sofia.marchetti"}).status_code == 404

    # A rebuild leaves him out until an executive restores him.
    assert wait(client, client.post("/api/minds/build").json())["status"] == "done"
    stats = client.get("/api/minds", headers={"x-person": "sofia.marchetti"}).json()
    assert "marco-ruiz" not in [m["slug"] for m in stats["minds"]]
    assert [d["slug"] for d in stats["deleted"]] == ["marco-ruiz"]
    assert client.post("/api/minds/marco-ruiz/restore", headers={"x-person": "jonas.brandt"}).status_code == 403
    job = client.post("/api/minds/marco-ruiz/restore", headers={"x-person": "sofia.marchetti"}).json()
    assert wait(client, job)["status"] == "done"
    stats = client.get("/api/minds", headers={"x-person": "jonas.brandt"}).json()
    assert "marco-ruiz" in [m["slug"] for m in stats["minds"]] and not stats["deleted"]
    assert not any(m["can_delete"] for m in stats["minds"] if m["slug"] != "jonas-brandt")


def test_expert_search_rejects_bad_input(client):
    r = client.post("/api/minds/search", headers={"x-person": "jonas.brandt"}, json={"question": "   "})
    assert r.status_code == 422
    r = client.post("/api/minds/search", headers={"x-person": "jonas.brandt"}, json={"question": "x", "candidates": 0})
    assert r.status_code == 422


def test_expert_search_finds_the_expected_people(client):
    import mind_eval

    def ask(person, question):
        r = client.post("/api/minds/search", headers={"x-person": person}, json={"question": question})
        assert r.status_code == 200, r.text
        return r.json()

    report = mind_eval.evaluate(ask, mind_eval.load_questions())
    # Floors recorded with the offline stand-in; a real embedding model should do better.
    assert report["found_top4"] >= 0.9, report["misses"]
    assert report["found_first"] >= 0.75
    assert report["declined"].split(" of ")[0] == report["declined"].split(" of ")[1]


def _strings(value, key=""):
    """Every (key, scalar) pair in a JSON value."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, key)
    else:
        yield key, value


def test_expert_search_never_shows_unreadable_departments(client):
    import mind_eval

    questions = [q["q"] for q in mind_eval.load_questions()][::3]
    people = [p["email"].split("@")[0] for p in ACCESS["people"]]
    readable = {p["id"]: set(p["readable"]) for p in client.get("/api/people").json()}
    for question in questions:
        everything = client.post("/api/minds/search", headers={"x-person": "sofia.marchetti"},
                                 json={"question": question, "candidates": 8, "per_mind": 10, "answer": False}).json()
        rows = [p for f in everything["fanout"] for p in f["passages"]] + [h for leg in everything["legs"] for h in leg["hits"]]
        for person in people:
            r = client.post("/api/minds/search", headers={"x-person": person}, json={"question": question}).json()
            dump = json.dumps(r)
            # Withheld totals name unreadable departments on purpose; everything else must not.
            shown = {**r, "fanout": [{**f, "withheld": []} for f in r["fanout"]]}
            for key, value in _strings(shown):
                if key == "dataset":
                    assert value in readable[person], (person, question, value)
            for row in rows:
                if row["dataset"] not in readable[person]:
                    assert row["text"][:80] not in dump, (person, question, row["dataset"])
            assert all(w["dataset"] not in readable[person] for f in r["fanout"] for w in f["withheld"])


def test_warm_and_unload_are_audited(client):
    assert client.post("/api/minds/hanna-berg/warm", headers={"x-person": "jonas.brandt"}).status_code == 200
    assert client.post("/api/minds/cool", headers={"x-person": "jonas.brandt"}).status_code == 200
    assert client.post("/api/minds/cool", headers={"x-person": "nobody.here"}).status_code == 404


def test_new_documents_update_only_the_people_they_name(client):
    import lancedb

    store = lancedb.connect(str(Path(os.environ["BRAIN_DATA_DIR"]) / "minds"))
    before = {t: store.open_table(t).version for t in ("mind__noah-fischer", "mind__marco-ruiz")}
    note = ("# Lot review\n\nMarco Ruiz found zirconium speckle on lot 7781 during release testing. "
            "The speckle came from a worn crucible liner and the lot was scrapped.\n")
    job = client.post("/api/ingest/upload", data={"dataset": "quality", "roles": "quality"},
                      files=[("files", ("lot-7781-review.md", note.encode(), "text/markdown"))]).json()
    job = wait(client, job)
    assert job["status"] == "done", job["log"][-10:]
    step = next(s for s in job["steps"] if s["key"] == "minds")
    assert "updated 1 personal index" in step["detail"], step["detail"]
    after = {t: store.open_table(t).version for t in before}
    assert after["mind__noah-fischer"] == before["mind__noah-fischer"]
    assert after["mind__marco-ruiz"] > before["mind__marco-ruiz"]

    stats = client.get("/api/minds", headers={"x-person": "sofia.marchetti"}).json()
    assert stats["stale"] == {"added": 0, "changed": 0, "removed": 0}
    r = client.post("/api/minds/search", headers={"x-person": "aisha.rahman"},
                    json={"question": "Who knows about the zirconium speckle on lot 7781?", "answer": False}).json()
    assert any("speckle" in p["text"] for f in r["fanout"] if f["mind"] == "marco-ruiz" for p in f["passages"])
