"""Exact answers for small columns, bounded exact scans, index-path deadlines and recall cost."""

import copy
import json
import random
import sqlite3
import tracemalloc
from contextlib import closing

import numpy as np
import pytest
from conftest import write

from reef import ann, deadline, ivf, recall
from reef.deadline import QueryTimeout, query_deadline
from reef.models import search
from reef.query import query as run_query
from reef.source import IndexedSource, ListSource
from reef.store import Store

ROWS = 2000
DIMS = 16


def vector_store(tmp_path, rows=ROWS, dims=DIMS, seed=0):
    """Create a store whose namespace `ns` holds `rows` independent Gaussian vectors in column `v`."""
    rng = np.random.default_rng(seed)
    store = Store(tmp_path / "x.db")
    schema = {"id": "uint", "v": {"type": f"[{dims}]f32", "ann": True}, "cat": "uint"}
    write(
        store, "ns", {"schema": schema, "distance_metric": "cosine_distance", "create_namespace": True}
    )
    data = rng.normal(size=(rows, dims)).astype(np.float32)
    for start in range(0, rows, 1000):
        batch = [
            {"id": i, "v": data[i].tolist(), "cat": i % 7} for i in range(start, min(rows, start + 1000))
        ]
        write(store, "ns", {"upsert_rows": batch})
    return store, rng.normal(size=(8, dims)).tolist()


def run(store, body):
    """Return (response, vectors scored) of one query through IndexedSource."""
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        response = search(source, body, info["schema"], info["metric"])[0]
    return response, source.vectors


def few_probes(monkeypatch):
    """Probe one cluster per generation so that default ANN is clearly approximate."""
    monkeypatch.setattr(ann.settings, "min_probes", 1)
    monkeypatch.setattr(ann.settings, "probe_fraction", 0.0)


def test_small_column_ann_is_exact(tmp_path, monkeypatch, small):
    few_probes(monkeypatch)
    store, queries = vector_store(tmp_path)
    for query in queries:
        exact, _ = run(store, {"rank_by": ["v", "kNN", query], "top_k": 10})
        approximate, scored = run(store, {"rank_by": ["v", "ANN", query], "top_k": 10})
        assert json.dumps(approximate) == json.dumps(exact)
        assert scored == ROWS


@pytest.mark.parametrize(
    "setting",
    [("REEF_ANN_EXACT_BELOW", "0"), ("REEF_ANN_EXACT_BELOW", "1999"), ("REEF_ANN_PROBES", "1")],
)
def test_disabled_or_overridden_exact_answer_probes(tmp_path, monkeypatch, small, setting):
    few_probes(monkeypatch)
    monkeypatch.setenv(*setting)
    store, queries = vector_store(tmp_path)
    differ = 0
    for query in queries:
        exact, _ = run(store, {"rank_by": ["v", "kNN", query], "top_k": 10})
        approximate, scored = run(store, {"rank_by": ["v", "ANN", query], "top_k": 10})
        assert approximate.keys() == exact.keys()
        assert scored < ROWS
        differ += [row["id"] for row in approximate["rows"]] != [row["id"] for row in exact["rows"]]
    assert differ


def test_malformed_exact_below_names_the_setting(monkeypatch):
    monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "lots")
    with pytest.raises(ValueError, match="REEF_ANN_EXACT_BELOW"):
        ann.exact_below()


def test_wide_default_probe_set_scans_exactly(tmp_path, monkeypatch, small):
    monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
    store, queries = vector_store(tmp_path)
    for query in queries[:3]:
        exact, _ = run(store, {"rank_by": ["v", "kNN", query], "top_k": 10})
        approximate, scored = run(store, {"rank_by": ["v", "ANN", query], "top_k": 10})
        assert json.dumps(approximate) == json.dumps(exact) and scored == ROWS


def test_narrow_probe_set_still_probes(tmp_path, monkeypatch, small):
    monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
    monkeypatch.setattr(ann.settings, "probe_fraction", ann.EXACT_PROBE_FRACTION / 2)
    monkeypatch.setattr(ann.settings, "min_probes", 1)
    store, queries = vector_store(tmp_path)
    _, scored = run(store, {"rank_by": ["v", "ANN", queries[0]], "top_k": 10})
    assert 0 < scored < ROWS * ann.EXACT_PROBE_FRACTION


def test_exact_plan_follows_the_column(tmp_path, monkeypatch, small):
    store, _ = vector_store(tmp_path)
    with store.transaction() as db:
        monkeypatch.setenv("REEF_ANN_EXACT_BELOW", str(ROWS))
        assert ann.exact_planned(db, "ns", "v")
        monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
        monkeypatch.setattr(ann.settings, "probe_fraction", 0.0)
        monkeypatch.setattr(ann.settings, "min_probes", 1)
        assert not ann.exact_planned(db, "ns", "v")
        db.execute("DELETE FROM centroids")
        assert ann.exact_planned(db, "ns", "v")
        monkeypatch.setenv("REEF_ANN_PROBES", "all")
        assert not ann.exact_planned(db, "ns", "v")


def outcome(source, body, info):
    """Return the JSON of a search result, or the error type and message, for differential comparison."""
    try:
        return json.dumps(search(source, copy.deepcopy(body), info["schema"], info["metric"])[0])
    except Exception as error:
        return type(error).__name__, str(error)


def tied_store(path, rng, kind, metric):
    """Create a namespace of small integer vectors, many duplicated, some of them zero."""
    store = Store(path)
    schema = {"id": "uint", "v": {"type": f"[3]{kind}", "ann": True}, "cat": "uint"}
    write(store, "ns", {"schema": schema, "distance_metric": metric, "create_namespace": True})
    palette = rng.integers(-2, 3, size=(int(rng.integers(3, 12)), 3))
    rows = []
    for i in range(int(rng.integers(40, 160))):
        vector = palette[rng.integers(0, len(palette))] if rng.random() > 0.1 else np.zeros(3)
        rows.append({"id": i, "cat": int(rng.integers(0, 4)), "v": vector.tolist()})
    write(store, "ns", {"upsert_rows": rows})
    return store, palette


def random_body(rng, palette):
    """Return a kNN or ANN query with a random limit, offset and filter, often at a tied distance."""
    query = palette[rng.integers(0, len(palette))] if rng.random() < 0.7 else rng.normal(size=3)
    body = {
        "rank_by": ["v", "kNN" if rng.random() < 0.5 else "ANN", np.round(query, 3).tolist()],
        "top_k": int(rng.integers(1, 30)),
        "include_attributes": ["v", "cat"],
    }
    if rng.random() < 0.4:
        body["offset"] = int(rng.integers(0, 20))
    roll = rng.random()
    if roll < 0.25:
        body["filters"] = ["cat", "Eq", int(rng.integers(0, 4))]
    elif roll < 0.5:
        body["filters"] = ["cat", "In", [0, 2]]
    elif roll < 0.6:
        body["filters"] = ["cat", "Lt", 9]
    return body


@pytest.mark.parametrize("kind", ["f16", "f32", "i8"])
@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
def test_batched_exact_scan_matches_the_full_scan(tmp_path, monkeypatch, kind, metric):
    monkeypatch.setattr(ann, "SCAN_BATCH_ROWS", 5)
    for seed in range(12):
        rng = np.random.default_rng([seed, len(kind), len(metric)])
        store, palette = tied_store(tmp_path / f"{seed}.db", rng, kind, metric)
        with store.transaction() as db:
            info = store.info(db, "ns")
            rows = [row for row, _ in store.scan(db, "ns")]
            for _ in range(15):
                body = random_body(rng, palette)
                indexed = outcome(IndexedSource(store, db, info), body, info)
                assert indexed == outcome(ListSource(rows), body, info), (seed, body)


def test_nearest_keeps_ties_in_input_order():
    keys = list("abcdef")
    distances = np.array([3.0, 1.0, 2.0, 1.0, 1.0 + 1e-15, 0.5])
    kept_keys, kept = ann.nearest(keys, distances, 2)
    assert kept_keys == ["b", "d", "e", "f"] and kept.tolist() == [1.0, 1.0, 1.0 + 1e-15, 0.5]
    assert ann.nearest(keys, distances, 6)[0] == keys


def test_exact_scan_holds_one_batch_of_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(ann, "SCAN_BATCH_ROWS", 64)
    store, queries = vector_store(tmp_path, rows=1000)
    sizes = []
    real = ann._matrix
    monkeypatch.setattr(
        ann, "_matrix", lambda blobs, dims: sizes.append(len(blobs)) or real(blobs, dims)
    )
    response, scored = run(store, {"rank_by": ["v", "kNN", queries[0]], "top_k": 10})
    assert scored == 1000 and len(response["rows"]) == 10
    assert sizes and max(sizes) <= 64


def test_exact_scan_stops_at_an_expired_deadline(tmp_path, monkeypatch, small):
    monkeypatch.setattr(ann, "SCAN_BATCH_ROWS", 64)
    store, queries = vector_store(tmp_path, rows=1000)
    scored = []
    real = ann._matrix
    monkeypatch.setattr(ann, "_matrix", lambda blobs, dims: scored.append(1) or real(blobs, dims))
    for mode, probes in (("kNN", None), ("ANN", None), ("ANN", "all")):
        if probes:
            monkeypatch.setenv("REEF_ANN_PROBES", probes)
        scored.clear()
        with store.transaction() as db:
            info = store.info(db, "ns")
            body = {"rank_by": ["v", mode, queries[0]], "top_k": 10}
            with pytest.raises(QueryTimeout), query_deadline(1e-9):
                ann.select(IndexedSource(store, db, info), body, info["schema"], info["metric"])
        assert scored == [], (mode, probes)


def test_filtered_walk_stops_between_fetch_batches(tmp_path, monkeypatch):
    monkeypatch.setattr(ann.settings, "attribute_cap", 0)
    monkeypatch.setattr(ann.settings, "disabled", {"vector-membership"})
    store, queries = vector_store(tmp_path, rows=3000)
    fetches = []

    def fetch_then_expire(self, keys):
        fetches.append(len(keys))
        deadline._deadline.set(0.0)
        return {}

    monkeypatch.setattr(IndexedSource, "fetch", fetch_then_expire)
    body = {"rank_by": ["v", "kNN", queries[0]], "top_k": 100, "filters": ["cat", "Eq", 3]}
    with store.transaction() as db:
        info = store.info(db, "ns")
        with pytest.raises(QueryTimeout), query_deadline(60):
            ann.select(IndexedSource(store, db, info), body, info["schema"], info["metric"])
    assert len(fetches) == 1


def populate_sample_sidecar(db, rows):
    db.executescript(ivf.DDL)
    db.executemany(
        "INSERT INTO vectors VALUES ('ns', 'vector', ?, ?)",
        ((str(row), np.array([row], dtype="<f4").tobytes()) for row in rows),
    )
    db.executemany("INSERT INTO ivf VALUES ('ns', 'vector', 0, 0, ?)", ((str(row),) for row in rows))
    db.execute("INSERT INTO ivf_state VALUES ('ns', 'vector', ?)", (len(rows),))


def test_indexed_recall_sampling_preserves_seeded_order_and_duplicates(monkeypatch):
    num, seed = 12, 123
    rng = random.Random(seed)
    monkeypatch.setattr(recall.random, "choices", rng.choices)
    with closing(sqlite3.connect(":memory:")) as db:
        populate_sample_sidecar(db, [2, 20, 1, 10])
        db.execute("UPDATE ivf SET gen=1, cluster=3 WHERE key='10'")
        db.execute("INSERT INTO ivf VALUES ('other', 'vector', 0, 0, '3')")
        db.execute("INSERT INTO ivf VALUES ('ns', 'other', 0, 0, '4')")
        old_order = [
            int(key)
            for (key,) in db.execute(
                "SELECT key FROM ivf INDEXED BY ivf_keys WHERE name='ns' AND col='vector'"
            )
        ]
        expected = [[float(row)] for row in random.Random(seed).choices(old_order, k=num)]
        assert recall._sidecar_sample(db, "empty", num) == []
        assert recall._sidecar_sample(db, "ns", num) == expected


def test_indexed_recall_sampling_memory_does_not_scale_with_rows(monkeypatch):
    monkeypatch.setattr(recall.random, "choices", random.Random(123).choices)
    with closing(sqlite3.connect(":memory:")) as db:
        populate_sample_sidecar(db, range(50_000))
        tracemalloc.start()
        try:
            samples = recall._sidecar_sample(db, "ns", 25)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
    assert len(samples) == 25
    assert peak < 256 * 1024


def test_indexed_recall_sampling_checks_the_deadline_while_streaming(monkeypatch):
    times = iter((0.0, 0.0, 0.0, 2.0))
    monkeypatch.setattr(deadline, "monotonic", lambda: next(times, 2.0))
    monkeypatch.setattr(recall.random, "choices", lambda population, k: [population[-1]] * k)
    with closing(sqlite3.connect(":memory:")) as db:
        populate_sample_sidecar(db, range(1000))
        with pytest.raises(QueryTimeout), query_deadline(1):
            recall._sidecar_sample(db, "ns", 25)


def test_indexed_recall_sampling_rejects_an_inconsistent_count(monkeypatch):
    monkeypatch.setattr(recall.random, "choices", lambda population, k: [population[-1]] * k)
    with closing(sqlite3.connect(":memory:")) as db:
        populate_sample_sidecar(db, [1])
        db.execute("UPDATE ivf_state SET count=2")
        with pytest.raises(ValueError, match="indexed vector count"):
            recall._sidecar_sample(db, "ns", 1)


def scans_during_recall(store, monkeypatch, body):
    """Return (recall result, number of whole-namespace scans) of one recall evaluation."""
    scans = []
    real = Store.scan
    monkeypatch.setattr(Store, "scan", lambda *args, **kw: scans.append(1) or real(*args, **kw))
    with store.transaction() as db:
        result = recall.evaluate(store, db, "ns", body)
    monkeypatch.setattr(Store, "scan", real)
    return result, len(scans)


def exact_rows(store, query_vector, top_k, filters):
    """Return the exhaustive kNN rows over decoded documents."""
    with store.transaction() as db:
        info = store.info(db, "ns")
        rows = [row for row, _ in store.scan(db, "ns")]
    body = {
        "rank_by": ["vector", "kNN", query_vector],
        "top_k": top_k,
        "filters": filters,
        "include_attributes": ["vector"],
    }
    return run_query(rows, body, info["schema"], info["metric"])["rows"]


def recall_store(tmp_path, rows=3000):
    """Create a store whose namespace `ns` holds Gaussian vectors in the default `vector` column."""
    rng = np.random.default_rng(5)
    store = Store(tmp_path / "r.db")
    data = rng.normal(size=(rows, 8)).astype(np.float32)
    for start in range(0, rows, 1000):
        batch = [{"id": i, "vector": data[i].tolist(), "cat": i % 5} for i in range(start, start + 1000)]
        write(store, "ns", {"distance_metric": "cosine_distance", "upsert_rows": batch})
    return store


@pytest.mark.parametrize("filters", [None, ["cat", "Eq", 2], ["cat", "Lt", 3]])
def test_indexed_recall_reads_no_documents_for_ground_truth(tmp_path, monkeypatch, filters):
    monkeypatch.setenv("REEF_ANN_PROBES", "1")
    store = recall_store(tmp_path)
    body = {"num": 4, "top_k": 10, "filters": filters, "include_ground_truth": True}
    result, scans = scans_during_recall(store, monkeypatch, body)
    assert scans == 0
    for sample in result["ground_truth"]:
        expected = exact_rows(store, sample["query_vector"], 10, filters)
        assert sample["nearest_neighbors"] == expected
    assert result["avg_exhaustive_count"] == 10
    assert result["avg_recall"] < 1 or filters[1] == "Eq"


def test_recall_with_rank_by_uses_the_sidecar(tmp_path, monkeypatch):
    store = recall_store(tmp_path)
    query_vector = np.random.default_rng(9).normal(size=8).tolist()
    body = {"rank_by": ["vector", "ANN", query_vector], "top_k": 5, "include_ground_truth": True}
    result, scans = scans_during_recall(store, monkeypatch, body)
    assert scans == 0
    assert result["ground_truth"][0]["nearest_neighbors"] == exact_rows(store, query_vector, 5, None)
    assert result["avg_recall"] == 1


@pytest.mark.parametrize("case", ["unindexed", "over-budget"])
def test_recall_falls_back_to_the_scan(tmp_path, monkeypatch, case):
    store = recall_store(tmp_path)
    if case == "unindexed":
        monkeypatch.setenv("REEF_INDEX", "0")
    else:
        monkeypatch.setattr(ann.settings, "filter_budget", 1)
        monkeypatch.setattr(ann.settings, "attribute_cap", 0)
        monkeypatch.setattr(ann.settings, "disabled", {"vector-membership"})
    query_vector = np.random.default_rng(9).normal(size=8).tolist()
    filters = ["cat", "Eq", 1]
    body = {"rank_by": ["vector", "kNN", query_vector], "top_k": 5, "filters": filters}
    result, scans = scans_during_recall(store, monkeypatch, {**body, "include_ground_truth": True})
    assert scans >= 1
    assert result["ground_truth"][0]["nearest_neighbors"] == exact_rows(store, query_vector, 5, filters)


@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
def test_a_recall_reads_a_column_that_is_not_in_memory_once(tmp_path, monkeypatch, metric):
    few_probes(monkeypatch)
    monkeypatch.setenv("REEF_ANN_PROBES", "1")
    rng = np.random.default_rng(5)
    data = np.concatenate([rng.normal(size=(ROWS, DIMS)).round(1)] * 2)
    rows = [{"id": i, "v": vector.tolist()} for i, vector in enumerate(data)]
    store = Store(tmp_path / "x.db")
    schema = {"id": "uint", "v": {"type": f"[{DIMS}]f32", "ann": True}}
    body = {"schema": schema, "distance_metric": metric, "create_namespace": True, "upsert_rows": rows}
    write(store, "ns", body)
    asked = {"num": 12, "top_k": 7, "include_ground_truth": True}
    reads = []
    select = ann.select

    def counted(source, part, *args, **options):
        reads.append(part["rank_by"][1])
        return select(source, part, *args, **options)

    monkeypatch.setattr(ann, "select", counted)
    with store.transaction() as db:
        random.seed(3)
        together = recall.evaluate(store, db, "ns", asked)
        assert reads.count("kNN") == 0
        monkeypatch.setattr(recall, "_truth_in_one_scan", lambda *args: None)
        random.seed(3)
        assert recall.evaluate(store, db, "ns", asked) == together
        assert reads.count("kNN") == 12
    assert 0 < together["avg_recall"] < 1
