"""Benchmark workloads; each takes a run context and returns a metrics dict."""

import subprocess
import sys
import threading
import time
from collections import Counter

import numpy as np

from .generate import SCHEMA, bm25_truth, ground_truth, rrf
from .harness import dumps, summarize, timed

NAMESPACE = "bench"
WRITE = f"/v2/namespaces/{NAMESPACE}"
QUERY = WRITE + "/query"


def _ids(result):
    return [row["id"] for row in result["rows"]]


def _recall_scores(results, truth):
    return [
        len(set(got) & set(want)) / len(want) if want else float(not got)
        for got, want in zip(results, truth)
    ]


def _recall(results, truth):
    scores = _recall_scores(results, truth)
    return round(float(np.mean(scores)), 4) if scores else None


def _recall_detail(name, results, truth):
    """Mean, minimum and fraction of queries below 0.9 for one recall measurement."""
    scores = _recall_scores(results, truth)
    if not scores:
        return {name: None}
    return {
        name: round(float(np.mean(scores)), 4),
        f"{name}_min": round(float(np.min(scores)), 4),
        f"{name}_below_0_9": round(float(np.mean(np.array(scores) < 0.9)), 4),
    }


def _exact_fraction(results, truth):
    """Fraction of queries whose returned ids equal the expected ids in order."""
    pairs = list(zip(results, truth))
    return round(sum(got == want for got, want in pairs) / len(pairs), 4) if pairs else None


def _finish(ctx, metrics):
    return metrics | ctx.server.memory()


def ingest(ctx):
    latencies, sent, docs = [], 0, 0
    start = time.perf_counter()
    for index, rows in enumerate(ctx.corpus.batches(ctx.batch)):
        body = {"upsert_rows": rows}
        if index == 0:
            body |= {"distance_metric": "cosine_distance", "schema": SCHEMA}
        content = dumps(body)
        t = time.perf_counter()
        ctx.server.post(WRITE, content)
        latencies.append(time.perf_counter() - t)
        sent += len(content)
        docs += len(rows)
    wall = time.perf_counter() - start
    busy = sum(latencies)
    return _finish(
        ctx,
        {
            "docs": docs,
            "batch_size": ctx.batch,
            "request_mb": round(sent / 2**20, 2),
            "docs_per_s": round(docs / busy, 1),
            "mb_per_s": round(sent / 2**20 / busy, 2),
            "wall_docs_per_s": round(docs / wall, 1),
            "batch": summarize(latencies),
            "db_bytes": ctx.server.disk(),
            "db_mb": round(ctx.server.disk() / 2**20, 2),
        },
    )


def _filter_values(ctx, kind, count, stream):
    rng = np.random.default_rng([ctx.seed, 100, stream])
    corpus = ctx.corpus
    if kind == "cat":
        return [["cat", "Eq", int(v)] for v in rng.integers(0, 20, count)]
    if kind == "tenant":
        picks = corpus.tenant[rng.integers(0, corpus.docs, count)]
        return [["tenant", "Eq", corpus.tenant_name(int(t))] for t in picks]
    if kind == "score":
        return [["score", "Lt", 0.5]] * count
    return [None] * count


def _vector(ctx, name, mode, kind=None, stream=0):
    n = ctx.count(name)
    vectors = ctx.corpus.query_vectors(n, stream)
    filters = _filter_values(ctx, kind, n, stream)
    masks = [ctx.corpus.mask(f) for f in filters]

    def bodies(k, count):
        out = []
        for v, f in zip(vectors[:count], filters):
            body = {"rank_by": ["vector", mode, v.tolist()], "top_k": k}
            if f is not None:
                body["filters"] = f
            out.append(dumps(body))
        return out

    latencies, wall, results = timed(ctx.server, QUERY, bodies(10, n))
    truth = ground_truth(ctx.corpus.vectors, vectors, 10, masks)
    metrics = summarize(latencies, wall) | _recall_detail(
        "recall_at_10", [_ids(r) for r in results], truth
    )
    if kind:
        metrics["selectivity"] = round(float(np.mean([m.mean() for m in masks])), 5)
    # recall@100 uses every query of the workload (earlier versions used only a fifth of them).
    latencies, wall, results = timed(ctx.server, QUERY, bodies(100, n))
    truth = ground_truth(ctx.corpus.vectors, vectors, 100, masks)
    metrics |= _recall_detail("recall_at_100", [_ids(r) for r in results], truth)
    metrics["top100"] = summarize(latencies, wall)
    return _finish(ctx, metrics)


def ann(ctx):
    return _vector(ctx, "ann", "ANN")


def knn(ctx):
    return _vector(ctx, "knn", "kNN")


def ann_filter_cat(ctx):
    return _vector(ctx, "ann_filter_cat", "ANN", "cat", 1)


def ann_filter_tenant(ctx):
    return _vector(ctx, "ann_filter_tenant", "ANN", "tenant", 2)


def ann_filter_score(ctx):
    return _vector(ctx, "ann_filter_score", "ANN", "score", 3)


def _text(ctx, name, kind=None, stream=0):
    n = ctx.count(name)
    texts = ctx.corpus.text_queries(n, stream)
    filters = _filter_values(ctx, kind, n, stream)
    bodies = []
    for text, f in zip(texts, filters):
        body = {"rank_by": ["text", "BM25", text], "top_k": 10}
        if f is not None:
            body["filters"] = f
        bodies.append(dumps(body))
    latencies, wall, results = timed(ctx.server, QUERY, bodies)
    hits = [len(r["rows"]) for r in results]
    got = [_ids(r) for r in results]
    masks = [ctx.corpus.mask(f) for f in filters] if kind else None
    truth = bm25_truth(ctx.corpus, texts, 10, ctx.batch, masks)
    return _finish(
        ctx,
        summarize(latencies, wall)
        | {
            "mean_hits": round(float(np.mean(hits)), 2),
            "exact_fraction": _exact_fraction(got, truth),
            "id_recall_at_10": _recall(got, truth),
        },
    )


def bm25(ctx):
    return _text(ctx, "bm25", stream=10)


def bm25_filter(ctx):
    return _text(ctx, "bm25_filter", "cat", 11)


def hybrid(ctx):
    n = ctx.count("hybrid")
    vectors = ctx.corpus.query_vectors(n, 20)
    texts = ctx.corpus.text_queries(n, 20)
    bodies = [
        dumps(
            {
                "queries": [
                    {"rank_by": ["vector", "ANN", v.tolist()], "top_k": 10},
                    {"rank_by": ["text", "BM25", t], "top_k": 10},
                ],
                "rerank_by": ["RRF"],
                "limit": 10,
            }
        )
        for v, t in zip(vectors, texts)
    ]
    latencies, wall, results = timed(ctx.server, QUERY, bodies)
    hits = [len(r["results"][0]["rows"]) for r in results]
    # Expected: RRF of the exact vector top-10 and the exact BM25 top-10. A mismatch can come from
    # approximate ANN in the vector leg as well as from fusion, so read it with the ANN recall.
    expected = [
        rrf(pair, 10)
        for pair in zip(
            ground_truth(ctx.corpus.vectors, vectors, 10), bm25_truth(ctx.corpus, texts, 10, ctx.batch)
        )
    ]
    got = [[row["id"] for row in r["results"][0]["rows"]] for r in results]
    return _finish(
        ctx,
        summarize(latencies, wall)
        | {
            "mean_hits": round(float(np.mean(hits)), 2),
            "exact_vs_exact_legs_fraction": _exact_fraction(got, expected),
            "id_recall_vs_exact_legs": _recall(got, expected),
        },
    )


def order_by(ctx):
    n = ctx.count("order_by")
    filters = _filter_values(ctx, "cat", n, 30)
    bodies = [dumps({"rank_by": ["score", "desc"], "top_k": 10, "filters": f}) for f in filters]
    latencies, wall, results = timed(ctx.server, QUERY, bodies)
    corpus, ids = ctx.corpus, np.arange(ctx.corpus.docs)
    exact = 0
    for f, result in zip(filters, results):
        mask = corpus.mask(f)
        order = np.lexsort((ids[mask], -corpus.score[mask]))[:10]
        exact += _ids(result) == ids[mask][order].tolist()
    return _finish(ctx, summarize(latencies, wall) | {"exact_fraction": round(exact / n, 4)})


def aggregate(ctx):
    n = ctx.count("aggregate")
    body = dumps({"aggregate_by": {"n": ["Count"]}, "group_by": ["cat"]})
    latencies, wall, results = timed(ctx.server, QUERY, [body] * n)
    want = {int(k): v for k, v in Counter(ctx.corpus.cat.tolist()).items()}
    exact = sum({g["cat"]: g["n"] for g in r["aggregation_groups"]} == want for r in results)
    return _finish(ctx, summarize(latencies, wall) | {"exact_fraction": round(exact / n, 4)})


def point_writes(ctx):
    n = ctx.count("point_writes")
    corpus = ctx.corpus
    base = corpus.docs + 1_000_000
    vectors = corpus.fresh_vectors(n, 40)
    texts = corpus.text_queries(n, 40)
    upserts = [
        dumps({"upsert_rows": [{"id": base + i, "vector": v.tolist(), "text": t, "cat": 0}]})
        for i, (v, t) in enumerate(zip(vectors, texts))
    ]
    patches = [dumps({"patch_rows": [{"id": base + i, "score": 0.25}]}) for i in range(n)]
    deletes = [dumps({"deletes": [base + i]}) for i in range(n)]
    tenants = _filter_values(ctx, "tenant", n, 41)
    by_filter = [
        dumps({"patch_by_filter": {"filters": f, "patch": {"touched": i}}})
        for i, f in enumerate(tenants)
    ]
    metrics = {}
    for name, bodies in (
        ("upsert", upserts),
        ("patch_rows", patches),
        ("delete", deletes),
        ("patch_by_filter", by_filter),
    ):
        latencies, wall, _ = timed(ctx.server, WRITE, bodies)
        metrics[name] = summarize(latencies, wall)
    return _finish(ctx, metrics)


def concurrency(ctx):
    n = max(1, ctx.count("concurrency"))
    queries = [
        dumps({"rank_by": ["vector", "ANN", v.tolist()], "top_k": 10})
        for v in ctx.corpus.query_vectors(n, 50)
    ]
    base = ctx.corpus.docs + 2_000_000
    stop = threading.Event()
    readers, writer, written, errors = [], [], [], []

    def read(offset):
        i = offset
        while not stop.is_set():
            t = time.perf_counter()
            try:
                ctx.server.post(QUERY, queries[i % n])
            except Exception as exc:
                errors.append(repr(exc))
                return
            readers.append(time.perf_counter() - t)
            i += 1

    def write():
        i = 0
        while not stop.is_set():
            vectors = ctx.corpus.fresh_vectors(ctx.writer_batch, 51, i)
            ids = list(range(base + i * ctx.writer_batch, base + (i + 1) * ctx.writer_batch))
            body = dumps(
                {"upsert_rows": [{"id": d, "vector": v.tolist()} for d, v in zip(ids, vectors)]}
            )
            t = time.perf_counter()
            try:
                ctx.server.post(WRITE, body)
            except Exception as exc:
                errors.append(repr(exc))
                return
            writer.append(time.perf_counter() - t)
            written.extend(ids)
            i += 1

    threads = [threading.Thread(target=read, args=(k,)) for k in range(ctx.threads)]
    threads.append(threading.Thread(target=write))
    start = time.perf_counter()
    for thread in threads:
        thread.start()
    time.sleep(ctx.duration)
    stop.set()
    for thread in threads:
        thread.join()
    wall = time.perf_counter() - start
    metrics = {
        "threads": ctx.threads,
        "duration_s": round(wall, 2),
        "writer_batch": ctx.writer_batch,
        "reader": summarize(readers, wall),
        "writer": summarize(writer, wall),
        "errors": errors[:5],
    }
    metrics = _finish(ctx, metrics)
    if written:
        ctx.server.post(WRITE, dumps({"deletes": written}))
    return metrics


def backup(ctx):
    target = ctx.server.workdir / "backup.sqlite3"
    start = time.perf_counter()
    with target.open("wb") as out:
        done = subprocess.run(
            [sys.executable, "-m", "reef.backup"], stdout=out, env=ctx.server.env, cwd=ctx.root
        )
    seconds = time.perf_counter() - start
    if done.returncode:
        raise RuntimeError(f"backup exited with {done.returncode}")
    size = target.stat().st_size
    target.unlink()
    return _finish(ctx, {"seconds": round(seconds, 3), "backup_mb": round(size / 2**20, 2)})


def restart(ctx):
    n = ctx.count("restart")
    vectors = ctx.corpus.query_vectors(n, 60)
    bodies = [dumps({"rank_by": ["vector", "ANN", v.tolist()], "top_k": 10}) for v in vectors]
    start = time.perf_counter()
    ctx.server.stop()
    stopped = time.perf_counter() - start
    healthy = ctx.server.start()
    latencies, wall, results = timed(ctx.server, QUERY, bodies)
    truth = ground_truth(ctx.corpus.vectors, vectors, 10)
    return _finish(
        ctx,
        {
            "stop_s": round(stopped, 3),
            "healthz_s": round(healthy, 3),
            "first_query_ms": round(latencies[0] * 1000, 2),
            "recall_at_10": _recall(map(_ids, results), truth),
        }
        | summarize(latencies, wall),
    )


WORKLOADS = {
    f.__name__: f
    for f in (
        ingest,
        ann,
        knn,
        ann_filter_cat,
        ann_filter_tenant,
        ann_filter_score,
        bm25,
        bm25_filter,
        hybrid,
        order_by,
        aggregate,
        point_writes,
        concurrency,
        backup,
        restart,
    )
}
