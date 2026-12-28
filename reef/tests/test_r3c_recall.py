"""Recall of vector searches that probe clusters, at a small scale with the exact scan switched off."""

import numpy as np
import pytest
from conftest import write

from benchmarks.vector_recall import NAMESPACE, SCHEMA, Embeddings
from reef import ann, index
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store

DOCS, DIMS, QUERIES = 8000, 32, 60


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    """(Store, Embeddings) of vectors in topics, trained once on all rows."""
    store = Store(tmp_path_factory.mktemp("recall") / "x.db")
    data = Embeddings(DOCS, DIMS, seed=5)
    schema = SCHEMA | {"vector": {"type": f"[{DIMS}]f32", "ann": True}}
    rows = {"upsert_rows": data.rows(0, DOCS), "distance_metric": "cosine_distance"}
    write(store, NAMESPACE, rows | {"schema": schema})
    return store, data


def answers(store, data, case, limit, operator="ANN"):
    """[(IDs in order, vectors compared)] of the first QUERIES queries of a case."""
    found = []
    with store.transaction() as db:
        info = store.info(db, NAMESPACE)
        for query in range(QUERIES):
            source = IndexedSource(store, db, info)
            body = {"rank_by": ["vector", operator, data.queries[query].tolist()], "limit": limit}
            if (expr := data.case(case, query)[0]) is not None:
                body["filters"] = expr
            rows = search(source, body, info["schema"], info["metric"])[0]["rows"]
            found.append(([row["id"] for row in rows], source.vectors))
    return found


def recall(found, truth):
    """Mean share of the true neighbours that were found."""
    return np.mean([len(set(a) & set(b)) / max(1, len(b)) for (a, _), (b, _) in zip(found, truth)])


@pytest.fixture
def probing(monkeypatch):
    """Probe at any size, with the default number of clusters."""
    monkeypatch.setenv(ann.EXACT_BELOW_VARIABLE, "0")
    monkeypatch.delenv("REEF_ANN_PROBES", raising=False)


@pytest.mark.parametrize(
    "case, limit",
    [
        ("unfiltered", 10),
        ("unfiltered", 300),
        ("bucket_30_percent", 10),
        ("bucket_30_percent", 100),
        ("bucket_30_percent", 500),
        ("bucket_10_percent", 10),
        ("bucket_1_percent", 10),
        ("far_10_percent", 10),
        ("far_30_percent", 10),
        ("far_30_percent", 100),
    ],
)
def test_recall_stays_above_the_floor(corpus, probing, monkeypatch, case, limit):
    monkeypatch.setattr(index.settings, "attribute_cap", 16)
    found, truth = answers(*corpus, case, limit), answers(*corpus, case, limit, "kNN")
    assert recall(found, truth) >= 0.95


def test_an_unfiltered_search_still_reads_a_small_share(corpus, probing):
    compared = [loaded for _, loaded in answers(*corpus, "unfiltered", 10)]
    assert np.mean(compared) < 0.3 * DOCS


@pytest.mark.parametrize("case", ["bucket_10_percent", "bucket_1_percent"])
def test_a_selective_filter_is_answered_exactly_from_its_matches(corpus, probing, monkeypatch, case):
    monkeypatch.setattr(index.settings, "attribute_cap", 16)
    found, truth = answers(*corpus, case, 25), answers(*corpus, case, 25, "kNN")
    assert [ids for ids, _ in found] == [ids for ids, _ in truth]
    _, data = corpus
    assert {loaded for _, loaded in found} == {int(data.case(case, 0)[1].sum())}


def test_a_fixed_number_of_probes_is_kept(corpus, monkeypatch):
    """REEF_ANN_PROBES says how much is read, so a filter or a long page does not change it."""
    monkeypatch.setattr(index.settings, "attribute_cap", 16)
    monkeypatch.setenv("REEF_ANN_PROBES", "8")
    plain = [loaded for _, loaded in answers(*corpus, "unfiltered", 1)]
    assert [loaded for _, loaded in answers(*corpus, "bucket_30_percent", 1)] == plain
    assert max(plain) < 0.3 * DOCS


@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
def test_matches_of_a_selective_filter_rank_as_in_the_scan(tmp_path, probing, monkeypatch, metric):
    """Equal distances, small element types, pages and later writes change nothing."""
    monkeypatch.setattr(index.settings, "attribute_cap", 4)
    monkeypatch.setattr(index.settings, "min_probes", 16)
    rng = np.random.default_rng(2)
    store = Store(tmp_path / "x.db")
    kinds = {"a": "f32", "b": "f16", "c": "i8"}
    schema = {name: {"type": f"[4]{kind}", "ann": True} for name, kind in kinds.items()}

    def row(number):
        vectors = {name: rng.integers(-2, 3, 4).tolist() for name in kinds}
        return {"id": number, "n": number % 40, "tag": "xyz"[number % 3], **vectors}

    rows = {"upsert_rows": [row(i) for i in range(3000)], "distance_metric": metric}
    write(store, "ns", rows | {"schema": schema})
    write(store, "ns", {"upsert_rows": [row(i) for i in range(0, 3000, 11)], "deletes": [40, 80]})
    filters = [["n", "Eq", 0], ["n", "In", [1, 39]], ["And", [["n", "Lt", 5], ["tag", "Eq", "x"]]]]
    used = []
    exact = ann._nearest_members
    monkeypatch.setattr(ann, "_nearest_members", lambda *args: used.append(1) or exact(*args))
    with store.transaction() as db:
        info = store.info(db, "ns")
        documents = [row for row, _ in store.scan(db, "ns")]
        for column in kinds:
            for expr in filters:
                for page in ({"limit": 1}, {"limit": 10, "offset": 15}, {"limit": 1000}):
                    query = rng.integers(-2, 3, 4).tolist()
                    body = {"rank_by": [column, "ANN", query], "filters": expr, **page}
                    body["include_attributes"] = True
                    found, scanned = (
                        search(source, dict(body), info["schema"], info["metric"])[0]["rows"]
                        for source in (IndexedSource(store, db, info), ListSource(documents))
                    )
                    assert found == scanned, body
    assert len(used) == 27


@pytest.fixture
def topics(tmp_path, monkeypatch):
    """A namespace that is too large for the memory and probed, with vectors in tight topics."""
    monkeypatch.delenv("REEF_ANN_PROBES", raising=False)
    monkeypatch.delenv(ann.EXACT_BELOW_VARIABLE, raising=False)
    monkeypatch.setattr(ann, "DEFAULT_EXACT_BELOW", 1000)
    monkeypatch.setattr(index.settings, "attribute_cap", 16)
    monkeypatch.setenv("REEF_VECTOR_CACHE_BYTES", "1000")
    rng = np.random.default_rng(11)
    topic = rng.integers(0, 40, DOCS)
    data = rng.normal(size=(40, DIMS))[topic] + 0.35 * rng.normal(size=(DOCS, DIMS))
    rows = [
        {"id": key, "half": key % 4, "part": key // 4 % 4, "vector": vector}
        for key, vector in enumerate(data.tolist())
    ]
    schema = {"id": "uint", "half": "uint", "part": "uint"}
    schema["vector"] = {"type": f"[{DIMS}]f32", "ann": True}
    store = Store(tmp_path / "topics.db")
    body = {"upsert_rows": rows, "schema": schema, "distance_metric": "cosine_distance"}
    write(store, NAMESPACE, body)
    return store, topic, data


def compared_with_the_scan(store, query, expr):
    """(recall, path, vectors compared) of a filtered search for ten neighbours."""
    with store.transaction() as db:
        info, found = store.info(db, NAMESPACE), {}
        for operator in ("kNN", "ANN"):
            source = IndexedSource(store, db, info)
            body = {"rank_by": ["vector", operator, query.tolist()], "limit": 10, "filters": expr}
            rows = search(source, body, info["schema"], info["metric"])[0]["rows"]
            found[operator] = {row["id"] for row in rows}
    shared = len(found["ANN"] & found["kNN"]) / len(found["kNN"])
    return shared, source.plans[-1].path, source.vectors


def test_two_conditions_that_keep_few_documents_together_are_ranked_exactly(topics):
    """Each condition alone keeps a quarter of the documents, both together 6 %."""
    store, _, data = topics
    expr = ["And", [["half", "Eq", 1], ["part", "Eq", 2]]]
    for query in data[:20]:
        assert compared_with_the_scan(store, query, expr) == (1.0, "vector-exact", DOCS // 16)


def test_a_list_of_ids_far_from_the_query_is_ranked_exactly(topics):
    store, topic, data = topics
    for number in range(10):
        far = np.flatnonzero(topic % 20 == (topic[number] + 7) % 20)[:900].tolist()
        shared, path, compared = compared_with_the_scan(store, data[number], ["id", "In", far])
        assert (shared, path, compared) == (1.0, "vector-exact", len(far))


def test_a_filter_that_keeps_many_documents_is_probed(topics):
    store, _, data = topics
    found = [compared_with_the_scan(store, query, ["half", "Lt", 2]) for query in data[:40]]
    assert {path for _, path, _ in found} == {"vector-probe"}
    assert np.mean([shared for shared, _, _ in found]) >= 0.95
