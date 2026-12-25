"""Persistent vector index: exact agreement with the scan, maintenance, lifecycle and fallbacks."""

import base64
import copy
import json
import random
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import numpy as np
import pytest
from conftest import verified, write

from reef import attributes, builder, index, ivf
from reef.filters import UnknownOperator, compile_filter
from reef.layout import Codec, read_layout
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store, encode

TABLES = [
    "index_meta",
    "vectors",
    "ivf",
    "centroids",
    "ivf_state",
    "attrs",
    "postings",
    "text_lengths",
    "text_totals",
]


def both(store, name, body):
    """Search through IndexedSource and through the full scan; return (indexed, exhaustive).

    An answer is its text. A refused query is the status and message the API would send; any other
    exception is a fault, and equal faults on both paths must not look like agreement.
    """
    outcomes = []
    with store.transaction() as db:
        info = store.info(db, name)
        rows = [row for row, _ in store.scan(db, name)]
        for source in (IndexedSource(store, db, info), ListSource(rows)):
            try:
                outcomes.append(
                    json.dumps(search(source, copy.deepcopy(body), info["schema"], info["metric"])[0])
                )
            except ValueError as error:
                outcomes.append((422 if isinstance(error, UnknownOperator) else 400, str(error)))
    return outcomes


def rows_in(store, name):
    with store.transaction() as db:
        return {
            t: db.execute(f"SELECT count(*) FROM {t} WHERE name=?", (name,)).fetchone()[0]
            for t in TABLES
        }


def _vec(rng, dims, kind, pool):
    if pool and rng.random() < 0.1:
        return list(rng.choice(pool))
    if rng.random() < 0.05:
        return [0] * dims
    if kind == "i8":
        return [rng.randint(-128, 127) for _ in range(dims)]
    return [round(rng.gauss(0, 1), 3) for _ in range(dims)]


def _corpus(rng, count):
    pools = {"a": [], "b": [], "c": []}
    rows = []
    for i in range(count):
        row = {"id": i, "cat": rng.choice("wxyz"), "n": rng.randint(0, 99)}
        for col, kind in (("a", "f32"), ("b", "f16"), ("c", "i8")):
            row[col] = _vec(rng, 6, kind, pools[col])
            pools[col].append(row[col])
        rows.append(row)
    return rows


def _query(rng, rows):
    col = rng.choice("abc")
    vector = (
        [rng.randint(-5, 5) for _ in range(6)] if col == "c" else [rng.gauss(0, 1) for _ in range(6)]
    )
    if rng.random() < 0.1:
        vector = rng.choice([[1, 2], "not base64", [0] * 6, [1.5] * 6, None])
    elif rng.random() < 0.1 and col == "a":
        vector = base64.b64encode(struct.pack("<6f", *vector)).decode()
    body = {
        "rank_by": [col, rng.choice(["ANN", "kNN"]), vector],
        "top_k": rng.choice([1, 5, 10, 50, 1000]),
    }
    if rng.random() < 0.5:
        body["filters"] = rng.choice(
            [
                ["cat", "Eq", rng.choice("wxyz")],
                ["n", "Lt", rng.randint(0, 100)],
                ["n", "Eq", 1000],
                ["And", [["cat", "In", ["w", "x"]], ["n", "Gte", 50]]],
                ["nope", "Eq", 1],
            ]
        )
    if rng.random() < 0.3:
        body["offset"] = rng.choice([0, 3, 20, 2000])
    if rng.random() < 0.3:
        body["include_attributes"] = rng.choice([True, ["cat"], ["a", "n"]])
    if rng.random() < 0.1:
        body["top_k"] = {"total": 3}
    if rng.random() < 0.1:
        second = copy.deepcopy(body)
        second["rank_by"][2] = [rng.gauss(0, 1) for _ in range(6)] if col != "c" else [1] * 6
        body = {"queries": [body, second], "rerank_by": ["RRF"]}
    return body


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
def test_indexed_source_equals_scan(tmp_path, monkeypatch, small, seed, metric):
    monkeypatch.setenv("REEF_ANN_PROBES", "all")
    rng = random.Random(seed)
    store = Store(tmp_path / "x.db")
    schema = {"id": "uint", "a": {"type": "[6]f32", "ann": True}, "b": {"type": "[6]f16", "ann": True}}
    schema["c"] = {"type": "[6]i8", "ann": {"distance_metric": "euclidean_squared"}}
    rows = _corpus(rng, 400)
    write(store, "ns", {"schema": schema, "distance_metric": metric, "upsert_rows": rows[:200]})
    write(store, "ns", {"upsert_rows": rows[200:]})
    assert verified(store, "ns") == []
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM centroids").fetchone()[0] >= 3
    mismatches = []
    answered = 0
    for _ in range(60):
        body = _query(rng, rows)
        indexed, exhaustive = both(store, "ns", body)
        answered += isinstance(exhaustive, str)
        if indexed != exhaustive:
            mismatches.append((body, indexed, exhaustive))
    assert not mismatches, mismatches[:2]
    assert answered >= 40


def test_float32_sidecar_is_lossless(tmp_path):
    store = Store(tmp_path / "x.db")
    schema = {"f": {"type": "[3]f16", "ann": True}, "g": {"type": "[3]f32", "ann": True}}
    write(
        store,
        "ns",
        {
            "schema": schema,
            "distance_metric": "cosine_distance",
            "upsert_rows": [{"id": 1, "f": [0.1, 1e-7, 65504], "g": [0.1, 1e-40, 3.4e38]}],
        },
    )
    with store.transaction() as db:
        row = next(store.documents(db, "ns"))
        for col, vec in db.execute("SELECT col,vec FROM vectors"):
            assert np.frombuffer(vec, "<f4").astype(np.float64).tolist() == row[col]


def test_lifecycle_trains_migrates_and_stays_consistent(tmp_path, monkeypatch, small):
    monkeypatch.setenv("REEF_ANN_PROBES", "all")
    rng = random.Random(7)
    store = Store(tmp_path / "x.db")
    schema = {"id": "uint", "v": {"type": "[4]f32", "ann": True}}
    write(
        store, "ns", {"schema": schema, "distance_metric": "euclidean_squared", "create_namespace": True}
    )
    live, next_id, gens_seen, mid_checked = set(), 0, set(), False
    while next_id < 20 * small.train_min:
        batch = [
            {"id": next_id + i, "v": [rng.gauss(0, 1) for _ in range(4)]}
            for i in range(rng.randint(5, 40))
        ]
        next_id += len(batch)
        live.update(row["id"] for row in batch)
        for body in (
            {"upsert_rows": batch},
            {
                "upsert_rows": [
                    {"id": k, "v": [rng.gauss(0, 1) for _ in range(4)]}
                    for k in rng.sample(sorted(live), 3)
                ]
            },
            {"deletes": (gone := rng.sample(sorted(live), 2))},
            {
                "patch_rows": [
                    {"id": k, "n": rng.random()} for k in rng.sample(sorted(live - set(gone)), 2)
                ]
            },
        ):
            write(store, "ns", body)
            assert verified(store, "ns") == []
        live -= set(gone)
        with store.transaction() as db:
            gens = {row[0] for row in db.execute("SELECT DISTINCT gen FROM ivf")}
            gens_seen.update(row[0] for row in db.execute("SELECT gen FROM centroids"))
        if len(gens) > 1:
            for kind in ("kNN", "ANN"):
                body = {"rank_by": ["v", kind, [0.1, 0.2, 0.3, 0.4]], "top_k": 15}
                indexed, exhaustive = both(store, "ns", body)
                assert indexed == exhaustive
            mid_checked = True
    assert len(gens_seen) >= 2 and mid_checked
    for _ in range(40):
        write(store, "ns", {"upsert_rows": [{"id": 0, "v": [1, 1, 1, 1]}]})
    with store.transaction() as db:
        assert len({row[0] for row in db.execute("SELECT DISTINCT gen FROM ivf")}) == 1
        assert db.execute("SELECT count(*) FROM centroids").fetchone()[0] == 1
    assert verified(store, "ns") == []


def test_recall_and_probe_budget(tmp_path, monkeypatch):
    # Measures IVF probing at the earlier 8% probe fraction; the exact-scan rules are turned off.
    monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
    monkeypatch.setattr(index.settings, "probe_fraction", 0.08)
    rng = np.random.default_rng(3)
    centres = rng.normal(0, 1, (50, 32))
    data = (centres[rng.integers(0, 50, 20_000)] + rng.normal(0, 1, (20_000, 32))).astype(np.float32)
    store = Store(tmp_path / "x.db")
    schema = {"id": "uint", "v": {"type": "[32]f32", "ann": True}}
    write(
        store, "ns", {"schema": schema, "distance_metric": "cosine_distance", "create_namespace": True}
    )
    for start in range(0, 20_000, 5000):
        write(
            store,
            "ns",
            {
                "upsert_rows": [
                    {"id": start + i, "v": vec.tolist()}
                    for i, vec in enumerate(data[start : start + 5000])
                ]
            },
        )
    assert verified(store, "ns") == []
    queries = (centres[rng.integers(0, 50, 100)] + rng.normal(0, 1, (100, 32))).astype(np.float32)
    hits = loaded = 0
    with store.transaction() as db:
        info = store.info(db, "ns")
        for q in queries.tolist():
            source = IndexedSource(store, db, info)
            ann = search(source, {"rank_by": ["v", "ANN", q], "top_k": 10}, schema, info["metric"])[0]
            exact = search(
                IndexedSource(store, db, info),
                {"rank_by": ["v", "kNN", q], "top_k": 10},
                schema,
                info["metric"],
            )[0]
            hits += len({r["id"] for r in ann["rows"]} & {r["id"] for r in exact["rows"]})
            loaded += source.vectors
    recall, examined = hits / 1000, loaded / 100 / 20_000
    print(f"recall@10={recall:.3f} examined={examined:.3f}")
    assert recall >= 0.90 and examined < 0.40


def test_copies_branches_deletes_and_unindexed_columns(tmp_path, monkeypatch, small):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    monkeypatch.setenv("REEF_ANN_PROBES", "all")
    store = Store(tmp_path / "x.db")
    rng = random.Random(1)
    schema = {
        "id": "uint",
        "v": {"type": "[3]f32", "ann": True},
        "w": {"type": "[3]f32", "ann": True},
        "late": {"type": "[][3]f32", "ann": {"late_interaction": True}},
        "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
        "note": "string",
    }
    rows = [
        {"id": i, "v": [rng.gauss(0, 1) for _ in range(3)], "note": "x", "late": [[1, 0, i % 3]]}
        | {"sparse": {"1": 0.5, str(i % 4): 1.0}}
        | {"w": [rng.random(), 1, 0] if i % 3 else [0, 0, 0]}
        for i in range(150)
    ]
    write(store, "p", {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows})
    write(store, "b", {"branch_from_namespace": "p"})
    write(store, "c", {"copy_from_namespace": "p"})
    write(
        store,
        "e",
        {
            "copy_from_namespace": {
                "source_namespace": "p",
                "dest_encryption": {"mode": "customer-managed", "key_name": "k"},
            }
        },
    )
    write(
        store,
        "p",
        {
            "deletes": list(range(40)),
            "upsert_rows": [{"id": 500, "v": [1, 2, 3], "w": [1, 0, 0], "late": [[1, 1, 1]]}],
        },
    )
    write(store, "b", {"upsert_rows": [{"id": 7, "v": [3, 2, 1], "w": [0, 0, 1], "late": [[0, 1, 0]]}]})
    write(store, "c", {"patch_rows": [{"id": 3, "note": "y"}]})
    assert rows_in(store, "e") == dict.fromkeys(TABLES, 0)
    for name in "pbce":
        assert verified(store, name) == []
        for body in (
            {"rank_by": ["v", "ANN", [1, 0, 0]], "top_k": 12},
            {"rank_by": ["w", "kNN", [0, 1, 0]], "top_k": 30, "filters": ["id", "Gt", 60]},
            {"rank_by": ["late", "ANN", [[1, 0, 0]]], "top_k": 5},
            {"rank_by": ["note", "BM25", "x"], "top_k": 5},
        ):
            indexed, exhaustive = both(store, name, body)
            assert indexed == exhaustive, (name, body)
    with store.transaction() as db:
        assert {row[0] for row in db.execute("SELECT DISTINCT col FROM vectors")} == {"v", "w"}
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='c'")
    assert rows_in(store, "c") == dict.fromkeys(TABLES, 0)
    recreated = {
        "schema": {"v": {"type": "[2]f32", "ann": True}},
        "distance_metric": "euclidean_squared",
    }
    write(store, "c", recreated | {"upsert_rows": [{"id": 1, "v": [1, 1]}]})
    assert verified(store, "c") == [] and rows_in(store, "c")["vectors"] == 1


def test_disabled_index_is_dropped_and_backfilled(tmp_path, monkeypatch, small):
    from reef.api import create_app

    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "v": [i, 1.0, -i]} for i in range(100)]
    write(
        store,
        "ns",
        {
            "schema": {"v": {"type": "[3]f32", "ann": True}},
            "distance_metric": "euclidean_squared",
            "upsert_rows": rows,
        },
    )
    monkeypatch.setenv("REEF_INDEX", "0")
    write(store, "ns", {"deletes": [1]})
    write(
        store,
        "old",
        {
            "schema": {"v": {"type": "[3]f32", "ann": True}},
            "distance_metric": "cosine_distance",
            "upsert_rows": rows,
        },
    )
    assert rows_in(store, "ns") == rows_in(store, "old") == dict.fromkeys(TABLES, 0)
    body = {"rank_by": ["v", "ANN", [3, 1, 0]], "top_k": 5}
    indexed, exhaustive = both(store, "ns", body)
    assert indexed == exhaustive
    monkeypatch.setenv("REEF_INDEX", "1")
    write(store, "ns", {"deletes": [2]})
    assert rows_in(store, "ns")["vectors"] == 0
    startup = create_app(tmp_path / "x.db", key="test-key").state.startup
    startup.start()  # The app lifespan starts backfill in the background; run it here.
    try:
        assert startup.wait(30)
    finally:
        startup.stop(30)  # Else its worker thread outlives the test.
    for name in ("ns", "old"):
        assert (
            verified(store, name) == [] and rows_in(store, name)["vectors"] == 98 + (name == "old") * 2
        )
    assert both(store, "ns", body)[0] == both(store, "ns", body)[1]


def test_unfiltered_ann_reads_no_full_scan(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db")
    rng = random.Random(0)
    rows = [{"id": i, "v": [rng.gauss(0, 1) for _ in range(8)]} for i in range(3000)]
    write(
        store,
        "ns",
        {
            "schema": {"v": {"type": "[8]f32", "ann": True}},
            "distance_metric": "cosine_distance",
            "upsert_rows": rows,
        },
    )
    scans = []
    monkeypatch.setattr(Store, "scan", lambda *args, **kwargs: scans.append(args) or iter(()))
    statements = []
    with store.transaction() as db:
        db.set_trace_callback(statements.append)
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        result = search(
            source, {"rank_by": ["v", "ANN", [1] * 8], "top_k": 10}, info["schema"], info["metric"]
        )[0]
    assert len(result["rows"]) == 10 and not scans and source.examined <= 64
    by_key = " AND key=", " AND key IN "
    assert not [s for s in statements if "FROM docs" in s and not any(part in s for part in by_key)]


def test_indexed_recall_uses_the_index(tmp_path, monkeypatch):
    from reef import recall

    store = Store(tmp_path / "x.db")
    write(
        store,
        "ns",
        {
            "distance_metric": "cosine_distance",
            "upsert_rows": [{"id": i, "vector": [1, 1]} for i in range(5)],
        },
    )
    monkeypatch.setattr(IndexedSource, "select", lambda self, *args: ([self.all()[0]],) * 2)
    with store.transaction() as db:
        measurement = recall.evaluate(store, db, "ns", {"num": 2, "top_k": 2})
    assert measurement == {"avg_ann_count": 1, "avg_exhaustive_count": 2, "avg_recall": 0.5}


@pytest.mark.parametrize("point", ["before-commit", "after-commit"])
def test_crash_around_a_training_commit(tmp_path, small, point):
    from tests.test_crash import EXIT_AT_CRASH, WRITER

    path = tmp_path / "reef.sqlite"
    store = Store(path)
    schema = {"id": "uint", "v": {"type": "[2]f32", "ann": True}}
    initial = [{"id": i, "v": [i, 1]} for i in range(30)]
    write(
        store, "main", {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": initial}
    )
    mutation = {"upsert_rows": [{"id": i, "v": [1, -i]} for i in range(30, 40)], "deletes": [0]}
    script = "from reef import index\nindex.settings.train_min = 32\n" + WRITER
    result = subprocess.run(
        [sys.executable, "-c", script, str(path), point, json.dumps(mutation), str(EXIT_AT_CRASH)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == EXIT_AT_CRASH, result.stderr
    recovered = Store(path)
    assert verified(recovered, "main") == []
    with recovered.transaction() as db:
        trained = db.execute("SELECT count(*) FROM centroids").fetchone()[0]
        docs = db.execute("SELECT docs FROM index_meta").fetchone()[0]
    assert (trained, docs) == ((1, 39) if point == "after-commit" else (0, 30))


def test_stalled_training_allows_other_writes_and_publishes_original_sample(
    tmp_path, monkeypatch, small
):
    store = Store(tmp_path / "reef.sqlite")
    started, release = Event(), Event()
    kmeans = ivf._kmeans
    sizes = []

    def stall(data, k, metric):
        sizes.append(len(data))
        if len(sizes) == 1:
            started.set()
            assert release.wait(10)
        return kmeans(data, k, metric)

    monkeypatch.setattr(ivf, "_kmeans", stall)
    with ThreadPoolExecutor(max_workers=2) as pool:
        training = pool.submit(
            write,
            store,
            "main",
            {
                "distance_metric": "cosine_distance",
                "upsert_rows": [{"id": i, "vector": [i, 1]} for i in range(40)],
            },
        )
        try:
            assert started.wait(5)
            assert len(store.snapshot("main")[1]) == 40
            other = pool.submit(write, store, "other", {"upsert_rows": [{"id": 0}]})
            assert other.result(timeout=5)["rows_upserted"] == 1
            same = pool.submit(write, store, "main", {"upsert_rows": [{"id": 40, "vector": [1, 1]}]})
            assert same.result(timeout=5)["rows_upserted"] == 1
        finally:
            release.set()
        assert training.result(timeout=5)["rows_upserted"] == 40

    # The concurrent insert no longer voids the run: the first sample publishes and the new
    # row is drained from generation zero into the published centroids.
    assert sizes == [40]
    with store.transaction() as db:
        assert db.execute("SELECT trained FROM centroids").fetchone()[0] == 40
        assert db.execute("SELECT count(*) FROM ivf WHERE gen=0").fetchone()[0] == 0
    assert verified(store, "main") == []


def test_postcommit_training_failure_can_be_recovered_on_startup(tmp_path, monkeypatch, small):
    path = tmp_path / "reef.sqlite"
    store = Store(path)

    def fail(*args):
        raise RuntimeError("training failed")

    with monkeypatch.context() as patch:
        patch.setattr(ivf, "_kmeans", fail)
        result = write(
            store,
            "main",
            {
                "distance_metric": "cosine_distance",
                "upsert_rows": [{"id": i, "vector": [i, 1]} for i in range(40)],
            },
        )
    assert result["rows_upserted"] == 40
    assert rows_in(store, "main")["centroids"] == 0
    recovered = Store(path)
    index.backfill(recovered)
    assert rows_in(recovered, "main")["centroids"] == 1
    assert verified(recovered, "main") == []


def test_upgrade_invalidates_sidecar_from_before_change_tracking(tmp_path):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    write(
        store,
        "main",
        {"distance_metric": "cosine_distance", "upsert_rows": [{"id": 0, "vector": [1, 1]}]},
    )
    with store.transaction(write=True) as db:
        db.execute("DROP TRIGGER index_insert")
        db.execute("DROP TRIGGER index_delete")
        db.execute("ALTER TABLE index_meta DROP COLUMN changes")
        db.execute("ALTER TABLE index_meta DROP COLUMN identity")
        db.execute("DELETE FROM vectors WHERE name='main'")
    recovered = Store(path)
    with recovered.transaction() as db:
        assert not index.valid(db, recovered.info(db, "main"))
    index.backfill(recovered)
    with recovered.transaction() as db:
        assert index.valid(db, recovered.info(db, "main"))
    assert verified(recovered, "main") == []


def test_recall_measures_the_index_without_filters(tmp_path, monkeypatch):
    from reef import recall

    monkeypatch.setenv("REEF_ANN_PROBES", "1")
    rng = np.random.default_rng(3)
    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "vector": rng.normal(size=8).tolist()} for i in range(4000)]
    for start in range(0, 4000, 1000):
        write(
            store,
            "ns",
            {"distance_metric": "cosine_distance", "upsert_rows": rows[start : start + 1000]},
        )
    scans = []
    monkeypatch.setattr(IndexedSource, "all", lambda self: scans.append(1) or [])
    with store.transaction() as db:
        measurement = recall.evaluate(store, db, "ns", {"num": 10, "top_k": 10})
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        body = {"rank_by": ["vector", "ANN", rows[0]["vector"]], "top_k": 5, "filters": None}
        assert len(search(source, body, info["schema"], info["metric"])[0]["rows"]) == 5
    assert not scans
    assert measurement["avg_recall"] < 1


def test_bulk_load_leaves_no_unclustered_generation(tmp_path):
    rng = np.random.default_rng(4)
    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "vector": rng.normal(size=8).tolist()} for i in range(6000)]
    write(store, "ns", {"distance_metric": "cosine_distance", "upsert_rows": rows})
    with store.transaction() as db:
        assert index.verify(store, db, "ns") == []
        assert db.execute("SELECT count(*) FROM ivf WHERE name='ns' AND gen=0").fetchone()[0] == 0


def test_document_changes_outside_the_index_are_never_trusted(tmp_path):
    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "vector": [float(i), 1.0]} for i in range(1, 6)]
    write(store, "ns", {"distance_metric": "euclidean_squared", "upsert_rows": rows})
    body = {"rank_by": ["vector", "kNN", [99.0, 1.0]], "top_k": 2, "filters": ["id", "Gt", 0]}

    def ids():
        with store.transaction() as db:
            info = store.info(db, "ns")
            source = IndexedSource(store, db, info)
            found = search(source, body, info["schema"], info["metric"])[0]["rows"]
            return [row["id"] for row in found], index.indexed(db, info)

    assert ids() == ([5, 4], True)
    # What a build without index maintenance does: change documents and nothing else.
    with store.transaction(write=True) as db:
        codec = Codec(read_layout(db, "ns"), store.keys)
        db.execute("DELETE FROM docs WHERE name='ns' AND key='5'")
        store.insert(db, "ns", codec, 99, encode({"id": 99, "vector": [99.0, 1.0]}))
    assert ids() == ([99, 4], False)
    # The next maintained write notices the unaccounted changes and rebuilds.
    write(store, "ns", {"upsert_rows": [{"id": 7, "vector": [7.0, 1.0]}]})
    assert ids() == ([99, 7], True)
    with store.transaction() as db:
        assert index.verify(store, db, "ns") == []


def test_mixed_fetch_and_scan_counts_each_document_once(tmp_path):
    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "vector": [float(i), 1.0], "n": i} for i in range(50)]
    write(store, "ns", {"distance_metric": "euclidean_squared", "upsert_rows": rows})
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        search(source, {"rank_by": ["vector", "kNN", [1.0, 1.0]], "top_k": 5}, info["schema"], None)
        assert 0 < source.examined < 50
        search(source, {"rank_by": ["n", "desc"], "top_k": 5}, info["schema"], None)
        assert source.examined == 50
        search(source, {"rank_by": ["vector", "kNN", [9.0, 1.0]], "top_k": 5}, info["schema"], None)
        assert source.examined == 50


def test_attribute_candidates_contain_all_matches_and_run_exact_queries(tmp_path, small):
    store = Store(tmp_path / "attrs.db")
    uid = "deadbeef-0000-4000-8000-0123456789ab"
    big_uint = 2**64 - 1
    small_int = -(2**63)
    rows = [{"id": i, "v": [i, 1], "label": "common", "n": i, "tags": ["common"]} for i in range(100)]
    rows[2].update(
        label="Rare 🪸\0", tags=["reef", "reef", "wet"], count=big_uint, floor=small_int, uid=uid
    )
    rows[3].update(tags=["wet"], counts=[big_uint], ready=True, uids=[uid])
    rows[4].update(label=None, tags=[])
    rows[5].update(ready=False, counts=[1], floor=-1)
    schema = {"count": "uint", "counts": "[]uint", "uid": "uuid", "uids": "[]uuid", "v": "[2]f32"}
    write(store, "docs", {"distance_metric": "euclidean_squared", "schema": schema, "upsert_rows": rows})
    filters = [
        ["label", "Eq", "Rare 🪸\0"],
        ["id", "In", [2, 9]],
        ["count", "In", [big_uint]],
        ["floor", "Eq", small_int],
        ["uid", "Eq", "{" + uid.upper() + "}"],
        ["uids", "Contains", uid.upper()],
        ["counts", "ContainsAny", [0, big_uint]],
        ["ready", "In", [True, False]],
        ["tags", "Contains", "reef"],
        ["tags", "In", ["wet"]],
        ["tags", "Eq", ["reef", "wet"]],
        ["tags", "ContainsAny", ["wet", "absent"]],
        ["And", [["label", "Eq", "common"], ["id", "Eq", 10], ["n", "Gt", 0]]],
        ["Or", [["tags", "Contains", "reef"], ["count", "Eq", big_uint], ["id", "Eq", 10]]],
        ["Or", []],
    ]
    with store.transaction() as db:
        info = store.info(db, "docs")
        for expr in filters:
            for operation in (
                {"rank_by": ["v", "ANN", [2, 1]], "top_k": 10},
                {"rank_by": ["n", "desc"], "top_k": 10},
                {"aggregate_by": {"count": ["Count"], "total": ["Sum", "n"]}},
                {"aggregate_by": {"count": ["Count"]}, "group_by": ["label"]},
            ):
                body = operation | {"filters": expr}
                schema, metric = info["schema"], info["metric"]
                source = IndexedSource(store, db, info)
                keys = attributes.candidates(source, body, schema, cap=20)
                predicate = compile_filter(expr, schema)
                matched = {str(row["id"]) for row in rows if predicate(row)}
                assert keys is not None and matched <= keys, expr
                assert (
                    search(source, body, schema, metric)[0]
                    == search(ListSource(rows), body, schema, metric)[0]
                ), body
                assert source.examined == len(keys)
                assert source.vectors == 0


def test_attribute_planner_falls_back_for_corpus_unsafe_and_broad_filters(tmp_path):
    store = Store(tmp_path / "attrs.db")
    rows = [
        {"id": i, "label": "common", "content": "coral reef", "tags": ["part", "other"]}
        for i in range(40)
    ]
    rows[2].update(label="rare", content="coral")
    write(
        store,
        "docs",
        {"schema": {"content": {"type": "string", "full_text_search": True}}, "upsert_rows": rows},
    )
    selective = ["label", "Eq", "rare"]
    cases = [
        (["Sum", [["content", "BM25", "coral"]]], selective),
        (["id", "asc"], ["Or", [selective, ["id", "Gt", 20]]]),
        (["id", "asc"], ["label", "Eq", "common"]),
        (["id", "asc"], ["label", "Eq", None]),
        (["id", "asc"], ["And", [["tags", "Gt", ["part", None]], selective]]),
    ]
    with store.transaction() as db:
        info = store.info(db, "docs")
        for rank, expr in cases:
            body = {"rank_by": rank, "filters": expr, "top_k": 10}
            source = IndexedSource(store, db, info)
            assert attributes.candidates(source, body, info["schema"], cap=10) is None
            indexed, exhaustive = both(store, "docs", body)
            assert indexed == exhaustive
        computed = {"filters": selective, "compute_attributes": {"s": ["content", "BM25", "coral"]}}
        assert attributes.candidates(source, computed, info["schema"], cap=10) is None


def test_attribute_schema_changes_and_rollback_preserve_postings(tmp_path, monkeypatch):
    store = Store(tmp_path / "attrs.db")
    rows = [{"id": i, "v": [i, 1], "label": "reef"} for i in range(10)]
    write(
        store,
        "docs",
        {
            "schema": {"label": {"type": "string", "filterable": False}, "v": "[2]f32"},
            "distance_metric": "euclidean_squared",
            "upsert_rows": rows,
        },
    )
    with store.transaction() as db:
        identity = db.execute("SELECT identity FROM index_meta WHERE name='docs'").fetchone()[0]
    with monkeypatch.context() as patch:

        def unexpected_scan(*args):
            pytest.fail("adding a new non-vector field should not scan existing documents")

        patch.setattr(store, "documents", unexpected_scan)
        write(store, "docs", {"patch_rows": [{"id": 2, "tag": "coral"}]})
    write(store, "docs", {"schema": {"label": {"filterable": True}}, "deletes": [1]})
    with pytest.raises(RuntimeError, match="abort"):
        with store.transaction(write=True) as db:
            store.write(db, "docs", {"patch_rows": [{"id": 2, "tag": "changed"}]})
            raise RuntimeError("abort")
    with store.transaction() as db:
        assert db.execute("SELECT identity FROM index_meta WHERE name='docs'").fetchone()[0] == identity
        assert db.execute("SELECT count(*) FROM attrs WHERE field='label'").fetchone()[0] == 9
        assert db.execute("SELECT value FROM attrs WHERE field='tag'").fetchone()[0] == '"coral"'
    assert verified(store, "docs") == []
    write(store, "docs", {"schema": {"label": {"filterable": False}, "tag": {"drop": True}}})
    with store.transaction() as db:
        assert [row[0] for row in db.execute("SELECT DISTINCT field FROM attrs")] == ["id"]
    assert verified(store, "docs") == []


def test_attribute_postings_from_other_format_are_untrusted(tmp_path):
    store = Store(tmp_path / "attrs.db")
    write(store, "docs", {"upsert_rows": [{"id": i, "label": "old"} for i in range(12)]})
    with store.transaction(write=True) as db:
        codec = Codec(read_layout(db, "docs"), store.keys)
        db.execute("DELETE FROM docs WHERE name='docs' AND key='0'")
        store.insert(db, "docs", codec, 0, encode({"id": 0, "label": "new"}))
        db.execute("UPDATE index_meta SET version=1, signature='{}', changes=0 WHERE name='docs'")
    body = {"rank_by": ["id", "asc"], "top_k": 5, "filters": ["label", "Eq", "new"]}
    with store.transaction() as db:
        info = store.info(db, "docs")
        source = IndexedSource(store, db, info)
        assert search(source, body, info["schema"], info["metric"])[0]["rows"] == [{"id": 0}]
        assert source.examined == 12
    index.backfill(store)
    with store.transaction() as db:
        info = store.info(db, "docs")
        source = IndexedSource(store, db, info)
        assert search(source, body, info["schema"], info["metric"])[0]["rows"] == [{"id": 0}]
        assert source.examined == 1
    assert verified(store, "docs") == []


def test_bm25_postings_match_exhaustive_scores_and_page_by_typed_id(tmp_path, monkeypatch):
    store = Store(tmp_path / "text.db")
    rows = [{"id": i} for i in range(40)]
    rows[0].update(text="coral coral coral", keywords=["Reef"], segment="excluded")
    rows[2].update(text="coral reef", keywords=["Reef", "Reef"], segment="keep")
    rows[10].update(text="coral reef", keywords=["Reef", "Reef"], segment="keep")
    rows[11].update(text="coral reef", keywords=["Reef", "Reef"], segment="keep")
    rows[12].update(text="", keywords=[])
    rows[13].update(text="fish kelp plankton", keywords=["reef"], segment="keep")
    rows[14].update(text=None, keywords=None)
    for row in rows[15:20]:
        row["text"] = "coral fish kelp fish kelp fish kelp fish kelp fish kelp"
    fields = {
        "text": {"type": "string", "full_text_search": {"k1": 2.0, "k3": 3.0, "b": 0.3}},
        "keywords": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    }
    write(store, "docs", {"schema": fields, "upsert_rows": rows})
    phrase = ["text", "BM25", "coral coral"]
    keyword = ["keywords", "BM25", ["Reef"]]
    tests = [
        ({"rank_by": phrase, "top_k": 2, "offset": 1}, [2, 10], 3),
        ({"rank_by": keyword, "limit": 1}, [2], 1),
        ({"rank_by": ["text", "BM25", "absent"], "top_k": 5}, [], 0),
        (
            {"rank_by": ["Sum", [phrase, ["Max", [keyword, ["Product", phrase, 0.25]]]]], "top_k": 4},
            None,
            4,
        ),
        (
            {
                "rank_by": phrase,
                "top_k": 1,
                "filters": ["And", [["segment", "Eq", "keep"], ["id", "Gt", 2]]],
            },
            [10],
            3,
        ),
    ]
    with store.transaction() as db:
        info = store.info(db, "docs")
        for body, ids, examined in tests:
            source = IndexedSource(store, db, info)
            with monkeypatch.context() as patch:
                if "filters" in body:
                    patch.setattr(index.settings, "posting_budget", 4)
                hits = search(source, body, info["schema"], info["metric"])[0]["rows"]
            expected = search(ListSource(rows), body, info["schema"], info["metric"])[0]["rows"]
            assert hits == expected, body
            if ids is not None:
                assert [hit["id"] for hit in hits] == ids
            assert source.examined == examined
    assert verified(store, "docs") == []


def test_bm25_fallback_preserves_query_semantics(tmp_path, monkeypatch):
    store = Store(tmp_path / "text.db")
    rows = [{"id": i, "text": "coral reef", "tags": ["sea", "life"]} for i in range(20)]
    fields = {"text": {"type": "string", "full_text_search": True}}
    write(store, "docs", {"schema": fields, "upsert_rows": rows})
    exact = ["text", "BM25", "coral"]
    broad_tree = {"rank_by": ["Sum", [exact]]}
    queries = [
        broad_tree,
        {"rank_by": ["text", "BM25", "cor", {"last_as_prefix": True}]},
        {"rank_by": exact, "compute_attributes": {"score": ["text", "BM25", "reef"]}},
        {"rank_by": ["Sum", [exact, ["id", "Gt", 0]]]},
        {"rank_by": exact, "filters": ["id", "Gt", 0]},
        {"rank_by": exact, "filters": ["And", [["tags", "Gt", ["sea", None]], ["id", "Eq", 17]]]},
        {"rank_by": ["Product", "BM25", "coral"]},
    ]
    # The postings give the page of these; the others need every document. All are billed as scans.
    paged = [queries[0], queries[1], queries[4]]
    with store.transaction() as db:
        info = store.info(db, "docs")
        for spec in queries:
            body = spec | {"top_k": 2}
            actual, expected = both(store, "docs", body)
            assert actual == expected, body
            with monkeypatch.context() as patch:
                if spec == broad_tree:
                    patch.setattr(index.settings, "posting_budget", 3)
                source = IndexedSource(store, db, info)
                selected, _ = source.select(body, info["schema"], info["metric"])
            assert source.examined == 20
            assert len(selected) == (2 if spec in paged else 20), body


@pytest.mark.parametrize("id_kind", ["uint", "string"])
@pytest.mark.parametrize("budget", [5, 5000], ids=["stream", "heap"])
def test_common_bm25_terms_exact_pages(tmp_path, monkeypatch, id_kind, budget):
    store = Store(tmp_path / "text.db")
    make_id = int if id_kind == "uint" else str
    rows = [{"id": make_id(key), "text": "coral reef"} for key in range(1250)]
    rows[0]["text"] = None
    rows[1]["text"] = ""
    rows[999]["text"] = "coral coral coral reef"
    rows[997]["text"] = "coral coral coral coral fish"
    rows[998]["text"] = "reef reef reef"
    rows[996].pop("text")
    schema = {"id": id_kind, "text": {"type": "string", "full_text_search": True}}
    write(store, "docs", {"schema": schema, "upsert_rows": list(reversed(rows))})
    monkeypatch.setattr(index.settings, "posting_budget", budget)

    def unexpected_scan(source):
        pytest.fail("common BM25 queries should avoid scanning all payloads")

    monkeypatch.setattr(IndexedSource, "all", unexpected_scan)
    queries = [
        {"rank_by": ["text", "BM25", "coral coral reef"], "top_k": 8, "offset": 1},
        {"rank_by": ["text", "BM25", "reef coral coral"], "limit": {"total": 9}, "offset": 40},
        {"rank_by": ["text", "BM25", "reef"], "top_k": 7},
    ]
    with store.transaction() as db:
        info = store.info(db, "docs")
        for body in queries:
            source = IndexedSource(store, db, info)
            actual = search(source, body, info["schema"], info["metric"])[0]
            expected = search(ListSource(rows), body, info["schema"], info["metric"])[0]
            assert actual == expected
            assert source.examined == len(expected["rows"]) + body.get("offset", 0)


def test_bm25_common_scalar_filter_streams_exact_pages(tmp_path, monkeypatch):
    store = Store(tmp_path / "text.db")
    category = "deadbeef-0000-4000-8000-0123456789ab"
    other = "deadbeef-0000-4000-8000-0123456789ac"
    rows = [{"id": key, "text": "coral reef", "category": category} for key in range(1250)]
    rows[0].update(text="coral coral coral coral coral reef", category=other)
    rows[1].update(text="coral fish kelp fish kelp fish kelp", category=other)
    rows[2].update(category=None)
    rows[3].pop("category")
    rows[4]["text"] = None
    rows[7]["text"] = "fish kelp"
    rows[997]["text"] = "coral coral coral reef"
    rows[998]["text"] = "coral coral coral reef"
    schema = {"text": {"type": "string", "full_text_search": True}, "category": "uuid"}
    write(store, "docs", {"schema": schema, "upsert_rows": rows})
    monkeypatch.setattr(index.settings, "attribute_cap", 5)
    monkeypatch.setattr(index.settings, "posting_budget", 5)

    def unexpected_scan(source):
        pytest.fail("the broad equality filter should stream indexed keys")

    monkeypatch.setattr(IndexedSource, "all", unexpected_scan)
    query = {
        "rank_by": ["text", "BM25", "coral coral reef"],
        "filters": ["category", "Eq", "{" + category.upper() + "}"],
        "limit": 4,
        "offset": 1,
    }
    with store.transaction() as db:
        info = store.info(db, "docs")
        for body in (query, query | {"offset": 100}, query | {"offset": 1239}):
            source = IndexedSource(store, db, info)
            actual = search(source, body, info["schema"], info["metric"])[0]
            expected = search(ListSource(rows), body, info["schema"], info["metric"])[0]
            assert actual == expected
            assert source.examined == len(expected["rows"]) + body["offset"]
        source = IndexedSource(store, db, info)
        first = search(source, query, info["schema"], info["metric"])[0]
        assert [row["id"] for row in first["rows"]] == [998, 5, 6, 8]


def test_bm25_filter_stream_rejects_non_scalar_or_non_exact_filters(tmp_path, monkeypatch):
    store = Store(tmp_path / "text.db")
    rows = [
        {"id": key, "text": "reef", "category": True, "tags": ["a", "b"], "weight": 1.0}
        for key in range(30)
    ]
    schema = {"text": {"type": "string", "full_text_search": True}}
    write(store, "docs", {"schema": schema, "upsert_rows": rows})
    monkeypatch.setattr(index.settings, "attribute_cap", 3)
    with store.transaction() as db:
        info = store.info(db, "docs")
        rank_by = ["text", "BM25", "reef"]
        cases = [
            (rank_by, ["tags", "Eq", ["a", "b"]]),
            (rank_by, ["category", "Eq", None]),
            (rank_by, ["category", "In", [True, None]]),
            (rank_by, ["weight", "Eq", 1.0]),
            (rank_by, ["And", [["category", "Eq", True], ["id", "Gt", 14]]]),
            (["Sum", [rank_by]], ["category", "Eq", True]),
        ]
        for expr, filters in cases:
            query = {"rank_by": expr, "filters": filters, "top_k": 5}
            source = IndexedSource(store, db, info)
            actual = search(source, query, info["schema"], info["metric"])[0]
            expected = search(ListSource(rows), query, info["schema"], info["metric"])[0]
            assert actual == expected
            assert source.examined == len(rows)


def test_rare_bm25_terms_filter_before_pagination_with_whole_corpus_scores(tmp_path, monkeypatch):
    store = Store(tmp_path / "text.db")
    rows = [
        {
            "id": key,
            "title": "ordinary title",
            "text": "reef landing",
            "region": key % 2,
            "tier": key % 3,
        }
        for key in range(120)
    ]
    text_keys = {0, 3, 6, 12, 18, 30, 42}
    title_keys = {0, 3, 6, 15, 21, 33}
    for key in text_keys:
        rows[key]["text"] += " quartz quartz" if key < 6 else " quartz"
    for key in title_keys:
        rows[key]["title"] = "quartz title"
    schema = {field: {"type": "string", "full_text_search": True} for field in ("text", "title")}
    write(store, "docs", {"schema": schema, "upsert_rows": rows})
    monkeypatch.setattr(index.settings, "attribute_cap", 3)

    def unexpected_scan(source):
        pytest.fail("A rare BM25 term should only fetch its candidate payloads")

    monkeypatch.setattr(IndexedSource, "all", unexpected_scan)
    text = ["text", "BM25", "quartz"]
    title = ["title", "BM25", "quartz"]
    filters = [
        ["tier", "Eq", 0],
        ["id", "Gt", 3],
        ["region", "In", [0, 1]],
        ["And", [["region", "Eq", 0], ["tier", "Eq", 0], ["id", "Gt", 3]]],
        ["text", "ContainsTokenSequence", "reef landing quartz"],
    ]
    with store.transaction() as db:
        info = store.info(db, "docs")
        for ranking, keys in (
            (text, text_keys),
            (["Sum", [text, ["Product", 2, title]]], text_keys | title_keys),
        ):
            for expr in filters:
                body = {"rank_by": ranking, "filters": expr, "top_k": 2, "offset": 1}
                source = IndexedSource(store, db, info)
                actual = search(source, body, info["schema"], info["metric"])[0]
                expected = search(ListSource(rows), body, info["schema"], info["metric"])[0]
                assert actual == expected and len(actual["rows"]) == 2, body
                examined = 3 if ranking == text and expr == filters[0] else len(keys)
                assert source.examined == examined, body


def test_rare_bm25_terms_do_not_hide_an_error_in_a_nonmatching_document(tmp_path):
    store = Store(tmp_path / "text.db")
    rows = [{"id": key, "text": "reef", "labels": ["b", "c"]} for key in range(20)]
    rows[0]["text"] = "quartz"
    rows[19]["labels"] = ["a", "c"]
    schema = {"text": {"type": "string", "full_text_search": True}}
    write(store, "docs", {"schema": schema, "upsert_rows": rows})
    body = {"rank_by": ["text", "BM25", "quartz"], "filters": ["labels", "Gt", ["a", None]], "top_k": 1}
    with store.transaction() as db:
        info = store.info(db, "docs")
        for source in (IndexedSource(store, db, info), ListSource(rows)):
            with pytest.raises(ValueError, match="Incompatible values"):
                search(source, body, info["schema"], info["metric"])


def test_bm25_postings_lifecycle_is_transactional_and_excludes_encrypted_data(tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    store = Store(tmp_path / "text.db")
    schema = {"text": {"type": "string", "full_text_search": True}, "other": "string"}
    write(
        store,
        "docs",
        {
            "schema": schema,
            "upsert_rows": [
                {"id": 0, "text": "Coral coral", "other": "anemone"},
                {"id": 1, "text": "coral", "other": "reef"},
                {"id": 2, "text": "CoRaL", "other": "reef"},
            ],
        },
    )
    write(store, "branch", {"branch_from_namespace": "docs"})
    write(store, "copy", {"copy_from_namespace": "docs"})
    write(
        store,
        "encrypted",
        {
            "copy_from_namespace": {
                "source_namespace": "docs",
                "dest_encryption": {"mode": "customer-managed", "key_name": "k"},
            }
        },
    )
    assert rows_in(store, "encrypted") == dict.fromkeys(TABLES, 0)
    for name in ("docs", "branch", "copy", "encrypted"):
        assert verified(store, name) == []
        indexed, exhaustive = both(store, name, {"rank_by": ["text", "BM25", "coral"], "top_k": 3})
        assert indexed == exhaustive
    write(
        store,
        "docs",
        {
            "schema": {
                "text": {"full_text_search": {"case_sensitive": True}},
                "other": {"full_text_search": True},
            },
            "patch_rows": [{"id": 1, "text": "kelp"}],
            "deletes": [2],
        },
    )
    with pytest.raises(RuntimeError, match="abort"):
        with store.transaction(write=True) as db:
            store.write(db, "docs", {"patch_rows": [{"id": 0, "text": "aborted"}]})
            raise RuntimeError("abort")
    assert verified(store, "docs") == []

    with store.transaction() as db:
        assert [
            tuple(row)
            for row in db.execute("SELECT field,len FROM text_totals WHERE name='docs' ORDER BY field")
        ] == [("other", 2), ("text", 3)]
        assert (
            db.execute("SELECT tf FROM postings WHERE name='docs' AND term='Coral'").fetchone()[0] == 1
        )
    with store.transaction(write=True) as db:
        db.execute("UPDATE index_meta SET version=? WHERE name='docs'", (index.FORMAT - 1,))
        db.execute("DELETE FROM postings WHERE name='docs'")
    query = {"rank_by": ["text", "BM25", "Coral"], "top_k": 2}
    with store.transaction() as db:
        info = store.info(db, "docs")
        old_source = IndexedSource(store, db, info)
        expected = search(old_source, query, info["schema"], info["metric"])[0]
        assert not old_source.indexed and [row["id"] for row in expected["rows"]] == [0]
    index.backfill(store)
    assert verified(store, "docs") == []
    with store.transaction() as db:
        info = store.info(db, "docs")
        source = IndexedSource(store, db, info)
        assert search(source, query, info["schema"], info["metric"])[0] == expected
        assert source.indexed and source.examined == 1
    write(store, "docs", {"schema": {"text": {"full_text_search": False}, "other": {"drop": True}}})
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='branch'")
    assert rows_in(store, "branch") == dict.fromkeys(TABLES, 0)
    assert all(
        rows_in(store, "docs")[table] == 0 for table in ("postings", "text_lengths", "text_totals")
    )
    assert verified(store, "docs") == []


def test_bm25_document_deletes_avoid_scanning_unrelated_postings(tmp_path):
    store = Store(tmp_path / "text.db")
    schema = {"text": {"type": "string", "full_text_search": True}}

    def patch_steps(count):
        name = f"docs-{count}"
        rows = [{"id": 0, "text": "coral kelp"}]
        rows.extend({"id": key, "text": f"term{key}"} for key in range(1, count + 1))
        write(store, name, {"schema": schema, "upsert_rows": rows})
        samples = 0

        def progress():
            nonlocal samples
            samples += 1
            return 0

        with store.transaction(write=True) as db:
            db.set_progress_handler(progress, 100)
            store.write(db, name, {"patch_rows": [{"id": 0, "text": "reef"}]})
            db.set_progress_handler(None, 0)
        return samples

    assert patch_steps(3000) <= patch_steps(100) + 10


def test_the_only_row_of_a_wide_cosine_query_has_the_distance_of_the_scan(tmp_path, monkeypatch):
    """NumPy rounds the products of one wide row differently when no other row is beside it."""
    store = Store(tmp_path / "wide.db")
    rng = np.random.default_rng(12)
    dims = 10_752
    rows = [
        {"id": key, "label": str(key % 2), "v": rng.normal(size=dims).astype("<f4").tolist()}
        for key in range(4)
    ]
    schema = {"v": {"type": f"[{dims}]f32", "ann": True}}
    write(store, "docs", {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows})
    changed = 0
    for number in range(60):
        body = {"rank_by": ["v", "kNN", rng.normal(size=dims).tolist()], "top_k": 1}
        if number % 2:
            body["filters"] = ["label", "NotEq", "x"]
        indexed, exhaustive = both(store, "docs", body)
        assert indexed == exhaustive
        with monkeypatch.context() as patch:
            patch.setattr(index.settings, "disabled", {"wide-vector"})
            changed += both(store, "docs", body)[0] != exhaustive
    assert changed


# Every way an attribute can be indexed, and vectors.
BUILT_SCHEMA = {
    "id": "uint",
    "text": {"type": "string", "full_text_search": True},
    "tag": "string",
    "tags": "[]string",
    "n": "int",
    "f": "float",
    "at": "datetime",
    "v": {"type": "[2]f32", "ann": True},
}


def built_row(rng, row_id):
    row = {
        "id": row_id,
        "text": " ".join(rng.choices(["reef", "coral", "kelp", "tide", ""], k=4)),
        "tag": rng.choice("abc"),
        "tags": rng.choices("xyz", k=rng.randrange(3)),
        "n": rng.randrange(-4, 9),
        "f": rng.choice([0.5, -0.0, 0.30000000000000004]),
        "at": f"2024-01-0{rng.randrange(1, 9)}T00:00:00Z",
        "v": [rng.randrange(5), 1.0],
    }
    for name in rng.sample(sorted(row.keys() - {"id", "v"}), 2):
        row[name] = None
    return row


def random_write(rng, step):
    """A write to any documents, or one that changes how stored documents are indexed."""
    ids = rng.sample(range(150), rng.randrange(1, 9))
    kind = rng.choice(["upsert", "patch", "delete", "filter", "mixed", "new", "schema"])
    if kind == "upsert":
        return {"upsert_rows": [built_row(rng, row_id) for row_id in ids]}
    if kind == "patch":
        return {"patch_rows": [{"id": row_id, "tag": "p", "text": "tide"} for row_id in ids]}
    if kind == "delete":
        return {"deletes": ids}
    if kind == "filter":
        return {"delete_by_filter": ["And", [["n", "Eq", 3], ["id", "Lt", 60]]]}
    if kind == "mixed":
        gone = set(ids[:3])
        rows = [built_row(rng, row_id) for row_id in set(ids) - gone]
        return {"upsert_rows": rows or [built_row(rng, 200)], "deletes": list(gone)}
    if kind == "new":
        return {"upsert_rows": [{**built_row(rng, ids[0]), f"extra{step}": step}]}
    if rng.random() < 0.7:
        return {"deletes": ids}
    return {
        "schema": rng.choice(
            [
                {"text": {"type": "string", "full_text_search": {"stemming": rng.random() < 0.5}}},
                {"f": {"type": "float", "filterable": rng.random() < 0.5}},
                {"tag": {"type": "string", "filterable": True, "full_text_search": rng.random() < 0.5}},
            ]
        )
    }


def between_steps(monkeypatch, action):
    """Let every step of a build do as little as it can, and run `action(step)` after each."""
    for name, value in (("FIRST_WORK_MS", 0), ("GROUP_ROWS", 3), ("CLEAR_ROWS", 40)):
        monkeypatch.setattr(builder, name, value)
    steps = []

    def next_size(*args, **options):
        steps.append(args)
        action(len(steps))
        return 0

    monkeypatch.setattr(builder, "next_size", next_size)
    return steps


def built_store(tmp_path, version, count=120):
    """A store with a namespace whose index has the given format version."""
    store, rng = Store(tmp_path / "x.db"), random.Random(count)
    body = {"schema": BUILT_SCHEMA, "distance_metric": "euclidean_squared"}
    write(store, "ns", body | {"upsert_rows": [built_row(rng, i) for i in range(count)]})
    with store.transaction(write=True) as db:
        db.execute("UPDATE index_meta SET version=?", (version,))
        if version == index.UPGRADABLE_FORMAT:
            # The release that wrote this format had neither.
            db.execute("DELETE FROM ordered")
            db.execute("DELETE FROM namespace_sizes")
    return store


def index_rows(store, name):
    """Every row of the derived index but what differs between two builds of it."""
    with store.transaction() as db:
        found = {
            table: sorted(
                map(repr, map(tuple, db.execute(f"SELECT {columns} FROM {table} WHERE name=?", (name,))))
            )
            for table, columns in index.TABLES.items()
            if table != "index_meta"
        }
        for table, columns in (
            ("index_meta", "version,docs,signature,changes"),
            ("namespace_sizes", "docs,bytes"),
        ):
            found[table] = tuple(
                db.execute(f"SELECT {columns} FROM {table} WHERE name=?", (name,)).fetchone()
            )
        return found


def test_a_build_from_nothing_empties_every_index_table(tmp_path):
    with Store(tmp_path / "x.db").transaction() as db:
        found = {
            table: ",".join(
                row["name"]
                for row in sorted(db.execute(f"PRAGMA table_info({table})"), key=lambda row: row["pk"])
                if row["pk"] and row["name"] != "name"
            )
            for table in (*index.TABLES, *ivf.LOG_TABLES)
            if table != "index_meta"
        }
    assert found == builder.PRIMARY_KEYS


@pytest.mark.parametrize("version", [1, index.UPGRADABLE_FORMAT])
@pytest.mark.parametrize("seed", range(6))
def test_a_build_in_steps_equals_a_rebuild_whatever_is_written_meanwhile(
    tmp_path, monkeypatch, seed, version
):
    rng = random.Random(seed)
    store = built_store(tmp_path, version)
    upgrading = version == index.UPGRADABLE_FORMAT
    served = []

    def act(step):
        # Seldom enough that the build gets to its end.
        if rng.random() < 0.6 and step < 150:
            write(store, "ns", random_write(rng, step))
        with store.transaction() as db:
            info = store.info(db, "ns")
            served.append(index.indexed(db, info))
            assert not index.current(db, info)
        body = {"rank_by": ["n", "asc"], "limit": 20, "filters": ["tag", "Eq", "a"]}
        indexed, exhaustive = both(store, "ns", body)
        assert json.loads(indexed)["rows"] == json.loads(exhaustive)["rows"]

    steps = between_steps(monkeypatch, act)
    index.backfill(store)
    assert len(steps) > 30
    # An index of the format before keeps answering; one built from nothing is not trusted.
    assert set(served) == {upgrading}
    assert verified(store, "ns") == []
    before = index_rows(store, "ns")
    with store.transaction(write=True) as db:
        assert index.current(db, store.info(db, "ns"))
        assert builder.read(db, "ns") is None
        index.rebuild(store, db, "ns")
    assert index_rows(store, "ns") == before


@pytest.mark.parametrize("version", [1, index.UPGRADABLE_FORMAT])
def test_a_build_starts_again_after_a_write_that_skipped_the_index(tmp_path, monkeypatch, version):
    """An older release does not know the build. The one before format 6 even clears its counter."""
    store = built_store(tmp_path, version)
    seen = []

    def act(step):
        with store.transaction(write=True) as db:
            build = builder.read(db, "ns")
            seen.append(build and build.docs)
            if (build and build.docs) == 60 and seen.count(60) == 1:
                db.execute("DELETE FROM docs WHERE name='ns' AND key='0'")
                codec = Codec(read_layout(db, "ns"), store.keys)
                store.insert(db, "ns", codec, 0, encode({"id": 0, "n": 77}))
                if version == index.UPGRADABLE_FORMAT:
                    db.execute("DELETE FROM attrs WHERE name='ns' AND key='0'")
                    db.execute("INSERT INTO attrs VALUES('ns','n','77','0'),('ns','id','0','0')")
                    for table in ("postings", "text_lengths", "vectors", "ivf"):
                        db.execute(f"DELETE FROM {table} WHERE name='ns' AND key='0'")
                    db.execute(
                        "UPDATE text_totals SET len=(SELECT sum(len) FROM text_lengths) WHERE name='ns'"
                    )
                    db.execute("UPDATE ivf_state SET count=(SELECT count(*) FROM vectors)")
                    db.execute("UPDATE index_meta SET changes=0")

    between_steps(monkeypatch, act)
    index.backfill(store)
    assert seen.count(60) == 2
    assert verified(store, "ns") == []


@pytest.mark.parametrize("version", [1, index.UPGRADABLE_FORMAT])
@pytest.mark.parametrize(
    "change", ["delete", "recreate", "encrypt", "drop", "disable", "copy", "branch"]
)
def test_a_namespace_replaced_or_copied_during_a_build(tmp_path, monkeypatch, version, change):
    if change == "encrypt":
        keys = tmp_path / "keys.json"
        keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
        monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    store = built_store(tmp_path, version)

    def act(step):
        if step != 30:
            return
        if change in ("copy", "branch"):
            write(store, "twin", {f"{change}_from_namespace": "ns"})
        elif change == "drop":
            with store.transaction(write=True) as db:
                index.drop(db, "ns")
        elif change == "disable":
            with monkeypatch.context() as patch:
                patch.setenv("REEF_INDEX", "0")
                write(store, "ns", {"deletes": [3]})
        else:
            with store.transaction(write=True) as db:
                db.execute("DELETE FROM namespaces WHERE name='ns'")
            if change != "delete":
                layout = {"encryption": {"mode": "customer-managed", "key_name": "k"}}
                body = {"upsert_rows": [{"id": 1, "n": 1}]}
                write(store, "ns", body | (layout if change == "encrypt" else {}))

    steps = between_steps(monkeypatch, act)
    index.backfill(store)
    names = {"copy": ["ns", "twin"], "branch": ["ns", "twin"], "delete": []}.get(change, ["ns"])
    # What was dropped on purpose stays dropped until the next start.
    trusted = change not in ("encrypt", "drop", "disable")
    assert len(steps) > 30 if len(names) == 2 else len(steps) == 30
    with store.transaction() as db:
        assert [row[0] for row in db.execute("SELECT name FROM namespaces ORDER BY name")] == names
        assert db.execute("SELECT count(*) FROM index_builds").fetchone()[0] == 0
        for name in names:
            assert index.valid(db, store.info(db, name)) == trusted
            assert index.verify(store, db, name) == []
