"""Exact answers for small columns, bounded exact scans, index-path deadlines and recall cost."""

import json

import numpy as np
import pytest
from conftest import write

from reef import ann
from reef.models import search
from reef.source import IndexedSource
from reef.store import Store

ROWS = 2000
DIMS = 16


def vector_store(tmp_path, rows=ROWS, dims=DIMS, seed=0):
    """A store whose namespace `ns` holds `rows` independent Gaussian vectors in column `v`."""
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
    """(response, vectors scored) of one query through IndexedSource."""
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        response = search(source, body, info["schema"], info["metric"])[0]
    return response, source.vectors


def few_probes(monkeypatch):
    """Probe one cluster per generation so that default ANN is clearly approximate."""
    monkeypatch.setattr(ann.settings, "min_probes", 1)
    monkeypatch.setattr(ann.settings, "probe_fraction", 0.0)


# Item 1: ANN on a column of at most REEF_ANN_EXACT_BELOW vectors is answered exactly.


def test_small_column_ann_is_exact(tmp_path, monkeypatch, small):
    few_probes(monkeypatch)
    store, queries = vector_store(tmp_path)
    for query in queries:
        exact, _ = run(store, {"rank_by": ["v", "kNN", query], "top_k": 10})
        approximate, scored = run(store, {"rank_by": ["v", "ANN", query], "top_k": 10})
        assert json.dumps(approximate) == json.dumps(exact)
        assert scored == ROWS


@pytest.mark.parametrize(
    "setting", [("REEF_ANN_EXACT_BELOW", "0"), ("REEF_ANN_EXACT_BELOW", "1999"), ("REEF_ANN_PROBES", "1")]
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
