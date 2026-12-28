"""The float32 first pass over a cached vector column, against the exact distances of every row."""

import numpy as np
import pytest
from conftest import write

from reef import ann, vector_cache
from reef.models import search
from reef.ranking import dense_distances
from reef.source import IndexedSource
from reef.store import Store
from reef.warm import Warmer

METRICS = ["cosine_distance", "euclidean_squared", "dot_product"]


@pytest.fixture
def first_pass(monkeypatch):
    """Use the first pass on columns of any size."""
    monkeypatch.setattr(vector_cache, "LEAST_ESTIMATED", 0)


def column(rng, rows, dims, shape):
    """Return float32 vectors that are hard to order: near-ties, equal, zero, or of very unequal length."""
    data = rng.normal(size=(rows, dims))
    if shape == "near ties":
        data = data[:1] + 1e-7 * data
    elif shape == "equal":
        data = data[rng.integers(0, 4, rows)]
    elif shape == "unequal lengths":
        data *= 10.0 ** rng.integers(-12, 13, size=(rows, 1))
    elif shape == "small numbers":
        data = rng.integers(-2, 3, size=(rows, dims)).astype(float)
    elif shape == "beyond the usual":
        data *= 10.0 ** rng.integers(-40, 38, size=(rows, 1))
    data[rng.random(rows) < 0.05] = 0
    return data.astype(np.float32)


SHAPES = [
    "plain",
    "near ties",
    "equal",
    "unequal lengths",
    "small numbers",
    "beyond the usual",
]


def view_of(rng, data, changes):
    """Return a View whose rows are `data`, of which about `changes` were changed after it was cached."""
    keys = [f"{number:05}" for number in range(len(data))]
    old, changed = data.copy(), {}
    for place in rng.integers(0, len(data), changes).tolist():
        changed[keys[place]] = data[place]
        old[place] = rng.normal(size=data.shape[1])
    return vector_cache.View(vector_cache.Column(b"", 1, keys, old), changed)


@pytest.mark.parametrize("metric", METRICS)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("dims", [2, 33, 300])
def test_the_first_pass_selects_what_the_exact_distances_do(first_pass, metric, shape, dims):
    rng = np.random.default_rng([dims, SHAPES.index(shape), METRICS.index(metric)])
    for changes in (0, 0, 20):
        data = column(rng, 900, dims, shape)
        view = view_of(rng, data, changes)
        for query in (rng.normal(size=dims), data[3].astype(float), 1e20 * rng.normal(size=dims)):
            distances = dense_distances(data.astype(np.float64), query, metric)
            bounds = view.bounds(query, metric)
            if bounds is not None:
                assert (bounds[0] <= distances).all() and (distances <= bounds[1]).all()
            for count in (1, 10, 100, 500, 900):
                places, found = vector_cache.Ranking(view, query, metric).nearest(count, ann._margin)
                assert found.tobytes() == distances[places].tobytes()
                keys = [view.keys[place] for place in places]
                kept, _ = ann.nearest(keys, found, count)
                assert kept == ann.nearest(view.keys, distances, count)[0]
            ranking, order = vector_cache.Ranking(view, query, metric), ann._Sorted(view.keys, distances)
            for start, stop in ((0, 7), (7, 50), (50, 51), (51, 400), (400, 2000)):
                (keys, some), (wanted, exact) = ranking.part(start, stop), order.part(start, stop)
                assert keys == wanted and some.tobytes() == exact.tobytes()


@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
def test_only_the_nearest_vectors_are_computed_exactly(tmp_path, monkeypatch, metric):
    """Check that a search over a cached column does the slow exact arithmetic for few of its rows."""
    rng, dims = np.random.default_rng(1), 64
    store = Store(tmp_path / "x.db")
    schema = {"id": "uint", "cat": "uint", "v": {"type": f"[{dims}]f32", "ann": True}}
    data = rng.normal(size=(5000, dims)).astype(np.float32)
    rows = [{"id": key, "cat": key % 2, "v": vector.tolist()} for key, vector in enumerate(data)]
    write(store, "ns", {"schema": schema, "distance_metric": metric, "upsert_rows": rows})
    scored = []

    def counted(matrix, query, metric):
        scored.append(len(matrix))
        return dense_distances(matrix, query, metric)

    with store.transaction() as db:
        info = store.info(db, "ns")

        def ask(body):
            source = IndexedSource(store, db, info)
            return search(source, dict(body), info["schema"], info["metric"])[0]["rows"]

        plain = {"rank_by": ["v", "ANN", rng.normal(size=dims).tolist()], "limit": 10}
        for body in (plain, plain | {"filters": ["cat", "Eq", 1]}):
            ask(body)
            with monkeypatch.context() as patch:
                patch.setattr(vector_cache, "dense_distances", counted)
                scored.clear()
                found = ask(body)
                assert 0 < sum(scored) < 1500
            monkeypatch.setattr(vector_cache.View, "bounds", lambda *args: None)
            assert ask(body) == found
            monkeypatch.undo()


@pytest.mark.parametrize("setting, warned", [(None, True), ("1", False)])
def test_a_start_without_the_thread_setting_is_warned_about(
    tmp_path, monkeypatch, caplog, setting, warned
):
    monkeypatch.setattr(vector_cache.os, "cpu_count", lambda: 4)
    for name in vector_cache.THREADS_VARIABLES:
        monkeypatch.delenv(name, raising=False)
    if setting:
        monkeypatch.setenv(vector_cache.THREADS_VARIABLES[0], setting)
    warmer = Warmer(Store(tmp_path / "x.db"))
    warmer.start()
    warmer.stop(10)
    assert ("OPENBLAS_NUM_THREADS is not set" in caplog.text) == warned
