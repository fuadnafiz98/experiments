import hashlib
import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from benchmarks import harness, report, run, workloads
from benchmarks.generate import Corpus, ground_truth


def test_harness_smoke(tmp_path):
    out = tmp_path / "result.json"
    argv = ["--docs", "300", "--dims", "16", "--queries", "3", "--seed", "1", "--duration", "0.5"]
    run.main([*argv, "--threads", "2", "--workdir", str(tmp_path / "work"), "--out", str(out)])
    result = json.loads(out.read_text())
    assert {"host", "config", "results"} <= result.keys()
    assert result["host"]["cores"] and result["config"]["docs"] == 300
    results = result["results"]
    assert set(results) == {"startup", *run.WORKLOADS}
    assert results["ingest"]["docs"] == 300 and results["ingest"]["db_bytes"] > 0
    assert results["knn"]["recall_at_10"] == 1.0
    for name in ("ann", "knn", "ann_filter_cat", "ann_filter_tenant", "ann_filter_score"):
        assert results[name]["queries"] == 3
        assert {"p50_ms", "p95_ms", "p99_ms", "mean_ms", "qps", "cold_ms", "recall_at_100"} <= results[
            name
        ].keys()
        assert results[name]["server_peak_rss_mb"] > 0
    assert results["order_by"]["exact_fraction"] == results["aggregate"]["exact_fraction"] == 1.0
    assert results["concurrency"]["reader"]["queries"] > 0 and not results["concurrency"]["errors"]
    assert results["restart"]["healthz_s"] > 0 and results["backup"]["backup_mb"] > 0
    assert not list((tmp_path / "work").iterdir())
    markdown = report.render([out, out])
    assert "## knn" in markdown and "recall_at_10" in markdown
    a, b = Corpus(200, 8, seed=3), Corpus(200, 8, seed=3)
    assert (a.vectors == b.vectors).all() and a.rows(0, 50) == b.rows(0, 50)
    assert a.text_queries(4) == b.text_queries(4)
    queries = a.query_vectors(4)
    assert ground_truth(a.vectors, queries, 5, [a.mask(["cat", "Eq", 1])] * 4)[0][0] in set(
        a.mask(["cat", "Eq", 1]).nonzero()[0].tolist()
    )


def test_blowfish_adapter_uses_private_local_storage_and_stable_restart(tmp_path, monkeypatch):
    binary = tmp_path / "blowfish"
    binary.write_bytes(b"native executable placeholder")
    binary.chmod(0o700)
    monkeypatch.setenv("BLOWFISH_ADMIN_KEY", "existing-admin")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "existing-s3")
    monkeypatch.setenv("BF_INDEX_ROWS", "20")
    args = run.parse(["--blowfish", str(binary)])
    assert args.only == [
        "ingest",
        "ann",
        "ann_filter_cat",
        "ann_filter_tenant",
        "ann_filter_score",
        "bm25",
        "bm25_filter",
        "hybrid",
        "concurrency",
        "restart",
    ]
    assert run.parse(["--blowfish", str(binary), "--only", "knn,order_by"]).only == [
        "ingest",
        "knn",
        "order_by",
    ]
    with pytest.raises(SystemExit):
        run.parse(["--blowfish", str(binary), "--only", "backup"])
    with pytest.raises(SystemExit):
        run.parse(["--blowfish", "blowfish"])

    commands = []
    requests = []

    def popen(command, *, env, cwd):
        commands.append((command, env.copy(), cwd))
        process = Mock()
        process.poll.return_value = None
        return process

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"status": "🐡"})

    ports = iter((18000, 18001))
    client = httpx.Client
    monkeypatch.setattr(harness.subprocess, "Popen", popen)
    monkeypatch.setattr(harness, "free_port", lambda: next(ports))
    monkeypatch.setattr(
        harness.httpx,
        "Client",
        lambda **kwargs: client(**kwargs, transport=httpx.MockTransport(respond)),
    )
    server = harness.BlowfishServer(tmp_path / "run folder", args.blowfish)
    assert server.binary_sha256() == hashlib.sha256(binary.read_bytes()).hexdigest()
    with server:
        (server.storage / "wal").write_bytes(b"data")
        (server.workdir / "ignored").write_bytes(b"log")
        assert server.disk() == 4
    with server:
        assert (server.storage / "wal").read_bytes() == b"data"
    assert [request.url.port for request in requests] == [18000, 18001]
    for request, (command, env, cwd) in zip(requests, commands, strict=True):
        assert request.method == "GET" and request.url.path == "/"
        assert request.headers["authorization"] == f"Bearer {server.key}"
        assert command == [
            str(binary),
            "serve",
            "--listen",
            f"127.0.0.1:{request.url.port}",
            "--require-auth",
            "--storage-url",
            server.storage.as_uri(),
        ]
        assert server.key != "existing-admin"
        assert set(env) == {"BLOWFISH_ADMIN_KEY", "TMPDIR", "RUST_LOG"}
        assert cwd == server.workdir and "%20" in command[-1]


def test_hybrid_uses_explicit_outer_limit(monkeypatch):
    server = SimpleNamespace(memory=lambda: {})

    def timed(actual, path, bodies):
        assert actual is server and path == workloads.QUERY
        [body] = map(json.loads, bodies)
        assert body["limit"] == 10 and "top_k" not in body
        assert [leg["top_k"] for leg in body["queries"]] == [10, 10]
        return [0.1], 0.1, [{"results": [{"rows": [{"id": 1}]}]}]

    monkeypatch.setattr(workloads, "timed", timed)
    ctx = SimpleNamespace(server=server, corpus=Corpus(5, 2), count=lambda _: 1)
    assert workloads.hybrid(ctx)["mean_hits"] == 1
