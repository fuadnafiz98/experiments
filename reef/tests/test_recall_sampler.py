"""Sampled recall of approximate vector searches: the measurement, its metrics and the warning."""

import logging
import random
import sqlite3

import numpy as np
import pytest
from conftest import write

from reef import ann, metrics, recall, sampler, vector_cache
from reef.config import index_settings as settings
from reef.models import search
from reef.source import IndexedSource, PlannedSource
from reef.store import Store
from reef.worker import SAMPLE, Worker

WAIT = 60
ROWS, DIMS = 1200, 12


class Served:
    """A store with a namespace `ns` of random vectors `v`, and a running worker."""

    def __init__(self, path, seed=0):
        rng = np.random.default_rng(seed)
        self.store = Store(path / "x.db")
        self.data = rng.normal(size=(ROWS, DIMS)).astype(np.float32)
        self.queries = rng.normal(size=(600, DIMS)).tolist()
        write(
            self.store,
            "ns",
            {
                "schema": {"id": "uint", "v": {"type": f"[{DIMS}]f32", "ann": True}, "cat": "uint"},
                "distance_metric": "euclidean_squared",
                "upsert_rows": [
                    {"id": i, "v": vector.tolist(), "cat": i % 5} for i, vector in enumerate(self.data)
                ],
            },
        )
        self.worker = None

    def start(self):
        self.worker = Worker(self.store, {})
        self.worker.start()
        return self.worker.sampler

    def ask(self, body, source=IndexedSource):
        """Return the result of a query."""
        with self.store.transaction() as db:
            info = self.store.info(db, "ns")
            result, _ = search(source(self.store, db, info), body, info["schema"], info["metric"])
        return result

    def nearest(self, number, **options):
        """Return the IDs that an approximate search for one of the queries finds."""
        body = {"rank_by": ["v", "ANN", self.queries[number]], "limit": 10, **options}
        return [row["id"] for row in self.ask(body)["rows"]]

    def right(self, number, among=None):
        """Return the IDs of the ten nearest vectors, by arithmetic."""
        distances = ((self.data - np.array(self.queries[number])) ** 2).sum(axis=1)
        order = np.argsort(distances).tolist()
        return [i for i in order if among is None or i % 5 in among][:10]

    def settle(self):
        assert self.worker.wait_idle(WAIT)


@pytest.fixture
def served(tmp_path, monkeypatch, small):
    """Create a Served whose approximate searches probe 1 cluster and are all sampled."""
    monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
    monkeypatch.setenv("REEF_RECALL_SAMPLE", "1")
    monkeypatch.setenv("REEF_METRICS_NAMESPACES", "1")
    monkeypatch.setattr(ann, "OVERSAMPLE", 1)
    monkeypatch.setattr(settings, "min_probes", 1)
    monkeypatch.setattr(settings, "probe_fraction", 0.0)
    one = Served(tmp_path)
    yield one
    if one.worker is not None:
        one.worker.stop(WAIT)


class Counted:
    """Reports how much counters have grown since it was made."""

    def __init__(self):
        self.before = {}
        self.before = {key: self.since(*key) for key in self._keys()}

    @staticmethod
    def _keys():
        results = ("measured", "stale", "dropped", "overrun", "empty")
        return [
            *(("reef_ann_recall_samples_total", "result", one) for one in results),
            ("reef_ann_recall_low_total", None, None),
        ]

    def since(self, name, label, value):
        labels = {label: value} if label else {}
        now = metrics.REGISTRY.counter(name, **labels)
        return now - self.before.get((name, label, value), 0)

    def samples(self):
        """Return {result: samples} of those that have grown."""
        name = "reef_ann_recall_samples_total"
        found = {key[2]: self.since(*key) for key in self._keys() if key[0] == name}
        return {result: count for result, count in found.items() if count}


def gauge(taker, name):
    """Return {(namespace, column): value} of a gauge."""
    return {
        (labels[0][1], labels[1][1]): value for one, _, value, *labels in taker.gauges() if one == name
    }


def test_the_measured_recall_is_the_share_of_right_answers(served, monkeypatch):
    monkeypatch.setattr(settings, "attribute_cap", 10)
    taker, counted, shares = served.start(), Counted(), []
    for number in range(30):
        among = {number % 5, (number + 1) % 5} if number % 2 else None
        options = {} if among is None else {"filters": ["cat", "In", sorted(among)]}
        found = served.nearest(number, **options)
        shares.append(len(set(found) & set(served.right(number, among))) / 10)
    served.settle()
    assert 0.05 < np.mean(shares) < 0.9
    assert counted.samples() == {"measured": 30}
    assert gauge(taker, "reef_ann_recall_rolling") == {("ns", "v"): pytest.approx(np.mean(shares))}
    assert gauge(taker, "reef_ann_recall_lowest") == {("ns", "v"): min(shares)}
    assert counted.since("reef_ann_recall_low_total", None, None) == sum(one < 0.9 for one in shares)
    text = metrics.REGISTRY.render(served.worker.gauges())
    assert 'reef_ann_recall_rolling{namespace="ns",column="v"} 0.' in text
    assert (
        'reef_ann_recall_bucket{le="0.95"}' in text and 'reef_ann_recall_bucket{le="30.0"}' not in text
    )


def test_a_measurement_leaves_no_column_in_memory(served):
    served.start()
    counted = Counted()
    served.nearest(0)
    served.settle()
    assert counted.samples() == {"measured": 1}
    assert vector_cache.used(served.store) == 0


def test_only_answers_of_approximate_searches_are_sampled(served):
    served.start()
    counted, near = Counted(), served.queries[0]
    served.ask({"rank_by": ["v", "kNN", near], "limit": 5})
    served.ask({"rank_by": ["id", "asc"], "limit": 5})
    served.ask({"rank_by": ["v", "ANN", near], "limit": 5}, PlannedSource)
    with served.store.transaction() as db:
        recall.evaluate(served.store, db, "ns", {"rank_by": ["v", "ANN", near], "top_k": 5})
    served.settle()
    assert counted.samples() == {}
    served.nearest(0)
    served.settle()
    assert counted.samples() == {"measured": 1}


def test_the_members_of_a_selective_filter_are_exact_and_not_sampled(served, monkeypatch):
    monkeypatch.setattr(settings, "attribute_cap", 10)
    served.start()
    counted = Counted()
    for number in range(5):
        found = served.nearest(number, filters=["cat", "Eq", number])
        assert found == served.right(number, {number})
    served.settle()
    assert counted.samples() == {}


@pytest.mark.parametrize("filters", [None, ["cat", "Lt", 3]])
def test_the_rate_decides_how_many_are_sampled(served, monkeypatch, filters):
    monkeypatch.setenv("REEF_RECALL_SAMPLE", "0.25")
    taker, counted = served.start(), Counted()
    taker._random = random.Random(3)
    for number in range(200):
        served.nearest(number, **({"filters": filters} if filters else {}))
    served.settle()
    assert 30 <= counted.samples()["measured"] <= 70
    taker.rate = 0.0
    counted = Counted()
    for number in range(50):
        served.nearest(number)
    assert counted.samples() == {}


def test_one_in_a_thousand_is_sampled_by_default(served, monkeypatch):
    monkeypatch.delenv("REEF_RECALL_SAMPLE")
    taker = served.start()
    assert (taker.rate, taker.floor) == (0.001, 0.9)


@pytest.mark.parametrize("variable", ["REEF_RECALL_SAMPLE", "REEF_RECALL_FLOOR"])
@pytest.mark.parametrize("value", ["2", "-0.1", "nan", "often"])
def test_a_malformed_share_stops_the_start(served, monkeypatch, variable, value):
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValueError, match=variable):
        served.start()
    served.worker = None


def held(served, monkeypatch):
    """Keep the worker from taking samples until the returned dict says that no query waits."""
    stats = {"tickets": 1, "executing": 0}
    monkeypatch.setattr(served.store.query_limit, "stats", lambda: stats)
    return stats


def release(served, stats):
    stats["executing"] = 1
    served.settle()


def test_samples_make_way_for_waiting_queries(served, monkeypatch):
    served.start()
    counted, stats = Counted(), held(served, monkeypatch)
    served.nearest(0)
    assert not served.worker.wait_idle(0.3) and counted.samples() == {}
    release(served, stats)
    assert counted.samples() == {"measured": 1}


def test_a_full_queue_drops_samples(served, monkeypatch):
    monkeypatch.setattr(sampler, "MAX_WAITING", 3)
    taker = served.start()
    counted, stats = Counted(), held(served, monkeypatch)
    for number in range(5):
        served.nearest(number)
    assert counted.samples() == {"dropped": 2}
    release(served, stats)
    assert counted.samples() == {"dropped": 2, "measured": 3}
    assert taker._waiting_bytes == 0
    monkeypatch.setattr(sampler, "MAX_WAITING_BYTES", 10)
    served.nearest(0)
    assert counted.samples()["dropped"] == 3


@pytest.mark.parametrize("change", ["write", "delete", "recreate"])
def test_samples_of_changed_documents_are_stale(served, monkeypatch, change):
    served.start()
    counted, stats = Counted(), held(served, monkeypatch)
    served.nearest(0)
    if change == "write":
        write(served.store, "ns", {"patch_rows": [{"id": 1, "cat": 3}]})
    else:
        with served.store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces WHERE name='ns'")
    if change == "recreate":
        rows = [{"id": 1, "v": served.queries[0]}]
        write(served.store, "ns", {"distance_metric": "euclidean_squared", "upsert_rows": rows})
    release(served, stats)
    assert counted.samples() == {"stale": 1}


def test_a_sample_that_takes_too_long_is_given_up(served, monkeypatch):
    monkeypatch.setattr(sampler, "SAMPLE_SECONDS", 1e-6)
    served.start()
    counted = Counted()
    served.nearest(0)
    served.settle()
    assert counted.samples() == {"overrun": 1}


def test_a_search_without_an_answer_says_nothing(served):
    taker, counted = served.start(), Counted()
    assert served.nearest(0, filters=["cat", "Eq", 99]) == []
    served.settle()
    assert counted.samples().keys() <= {"empty"}
    assert gauge(taker, "reef_ann_recall_rolling") == {}


def test_a_failed_check_does_not_hold_up_the_next(served, monkeypatch):
    served.start()
    counted, stats = Counted(), held(served, monkeypatch)
    monkeypatch.setattr(sampler, "exact_ids", lambda *args: 1 / 0)
    served.nearest(0)
    served.nearest(1)
    release(served, stats)
    monkeypatch.setattr(sampler, "exact_ids", recall.exact_ids)
    served.nearest(2)
    served.settle()
    assert counted.samples() == {"measured": 1}


def test_a_failed_check_is_counted(served, monkeypatch):
    served.start()
    name = "reef_ann_recall_samples_total"
    before = metrics.REGISTRY.counter(name, result="failed")
    monkeypatch.setattr(sampler, "exact_ids", lambda *args: 1 / 0)
    served.nearest(0)
    served.settle()
    assert metrics.REGISTRY.counter(name, result="failed") - before == 1


def test_columns_beyond_the_named_ones_are_reported_together(served, monkeypatch):
    monkeypatch.setattr(sampler, "NAMED_COLUMNS", 1)
    taker = served.start()
    with served.store.transaction() as db:
        identity = db.execute("SELECT identity FROM index_meta").fetchone()[0]
    for column, recalls in {"a": [1.0] * 3, "b": [0.5, 0.7], "c": [0.0]}.items():
        one = taker._columns["ns", column] = sampler._Column((identity, 4))
        one.recalls.extend(recalls)
        one.samples = len(recalls)
    taker._columns["old", "v"] = one = sampler._Column((b"", 4))
    one.recalls.append(0.1)
    assert gauge(taker, "reef_ann_recall_rolling") == {
        ("ns", "a"): 1.0,
        (sampler.OTHER, sampler.OTHER): pytest.approx(0.4),
    }


def test_metrics_do_without_a_database_that_cannot_be_read(served, monkeypatch):
    taker = served.start()
    served.nearest(0)
    served.settle()
    assert gauge(taker, "reef_ann_recall_rolling").keys() == {("ns", "v")}

    def unreadable(*args, **options):
        raise sqlite3.DatabaseError("database disk image is malformed")

    monkeypatch.setattr(served.store, "transaction", unreadable)
    assert "reef_worker_jobs_waiting 0" in metrics.REGISTRY.render(served.worker.gauges())
    assert taker.gauges() == []


def test_no_namespace_is_named_unless_asked_for(served, monkeypatch):
    monkeypatch.delenv("REEF_METRICS_NAMESPACES")
    taker = served.start()
    for number in range(5):
        served.nearest(number)
    served.settle()
    recalls = [recall for one in taker._columns.values() for recall in one.recalls]
    assert {name: (value, labels) for name, _, value, *labels in taker.gauges()} == {
        "reef_ann_recall_rolling": (pytest.approx(np.mean(recalls)), []),
        "reef_ann_recall_lowest": (min(recalls), []),
    }
    text = metrics.REGISTRY.render(served.worker.gauges())
    assert "namespace=" not in text and "column=" not in text


def test_low_recall_warns_once_in_ten_minutes(served, monkeypatch, caplog):
    monkeypatch.setenv("REEF_ANN_PROBES", "1")
    taker, counted = served.start(), Counted()
    with caplog.at_level(logging.WARNING, logger="reef.sampler"):
        for number in range(sampler.MIN_SAMPLES - 1):
            served.nearest(number)
        served.settle()
        assert caplog.records == []
        for number in range(40):
            served.nearest(number)
        served.settle()
        assert len(caplog.records) == 1
        assert "column 'v' of namespace ns found 0." in caplog.text
        taker._columns["ns", "v"].warned -= sampler.WARNING_SECONDS
        served.nearest(0)
        served.settle()
        assert len(caplog.records) == 2
    assert counted.since("reef_ann_recall_low_total", None, None) > 20


def test_low_recall_changes_no_search(served):
    taker, counted = served.start(), Counted()
    before = [served.nearest(number) for number in range(20)]
    for number in range(sampler.WINDOW):
        served.nearest(number)
    served.settle()
    assert taker._columns["ns", "v"].mean < taker.floor
    assert [served.nearest(number) for number in range(20)] == before
    served.settle()
    assert counted.samples() == {"measured": 40 + sampler.WINDOW}
    with served.store.transaction() as db:
        k = ann.newest_clusters(db, "ns", "v")
        assert ann.probes(k) == 1 and not ann.exact_planned(db, "ns", "v")


def test_the_probe_count_follows_the_number_of_clusters(monkeypatch):
    monkeypatch.setattr(settings, "min_probes", 4)
    monkeypatch.setattr(settings, "probe_fraction", 0.08)
    assert [ann.probes(k) for k in (2, 10, 100, 1000)] == [2, 4, 8, 80]
    monkeypatch.setenv("REEF_ANN_PROBES", "7")
    assert ann.probes(100) == 7


def test_the_worker_has_a_job_for_samples(served):
    assert served.start() is served.worker.sampler
    assert SAMPLE in served.worker._jobs
