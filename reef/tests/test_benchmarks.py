import json

from benchmarks import report, run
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
