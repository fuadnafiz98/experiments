"""Sampled recall of approximate vector searches, the loop on the probe count, and shadow comparison."""

import logging
import random
import sqlite3
import threading

import numpy as np
import pytest
from conftest import API_KEY, settle, write
from fastapi.testclient import TestClient

from reef import ann, index, ivf, metrics, plan, recall, sampler, vector_cache
from reef.api import create_app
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
        """The result of a query, offered for the shadow comparison as the server does."""
        with self.store.transaction() as db:
            info = self.store.info(db, "ns")
            asked = source(self.store, db, info)
            result, _ = search(asked, body, info["schema"], info["metric"])
            if source is IndexedSource and self.store.worker is not None:
                self.store.worker.sampler.answered(asked, body, None, result)
        return result

    def nearest(self, number, **options):
        """The IDs that an approximate search for one of the queries finds."""
        body = {"rank_by": ["v", "ANN", self.queries[number]], "limit": 10, **options}
        return [row["id"] for row in self.ask(body)["rows"]]

    def right(self, number, cat=None):
        """The IDs of the ten nearest vectors, by arithmetic."""
        distances = ((self.data - np.array(self.queries[number])) ** 2).sum(axis=1)
        order = np.argsort(distances).tolist()
        return [i for i in order if cat is None or i % 5 == cat][:10]

    def settle(self):
        assert self.worker.wait_idle(WAIT)

    def tunings(self):
        with self.store.transaction() as db:
            return ann.tuned_columns(db)


@pytest.fixture
def served(tmp_path, monkeypatch, small):
    """A Served whose approximate searches probe 1 cluster and are all sampled, without any rest."""
    monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
    monkeypatch.setenv("REEF_RECALL_SAMPLE", "1")
    monkeypatch.setenv("REEF_METRICS_NAMESPACES", "1")
    monkeypatch.setattr(settings, "min_probes", 1)
    monkeypatch.setattr(settings, "probe_fraction", 0.0)
    # A set of its own: the shadow comparison may replace it.
    monkeypatch.setattr(settings, "disabled", set())
    one = Served(tmp_path)
    yield one
    if one.worker is not None:
        one.worker.stop(WAIT)


class Counted:
    """How much counters have grown since."""

    def __init__(self):
        self.before = {}
        self.before = {key: self.since(*key) for key in self._keys()}

    @staticmethod
    def _keys():
        results = ("measured", "stale", "dropped", "overrun", "empty")
        shadow = ("compared", "unaffected", "stale", "dropped", "overrun")
        return [
            *(("reef_ann_recall_samples_total", "result", one) for one in results),
            *(("reef_shadow_samples_total", "result", one) for one in shadow),
            *((f"reef_shadow_{one}_total", "path", "planted") for one in ("compared", "mismatch")),
            ("reef_ann_recall_low_total", None, None),
        ]

    def since(self, name, label, value):
        labels = {label: value} if label else {}
        now = metrics.REGISTRY.counter(name, **labels)
        return now - self.before.get((name, label, value), 0)

    def samples(self, kind="ann_recall"):
        """{result: samples} of those that have grown."""
        name = f"reef_{kind}_samples_total"
        found = {key[2]: self.since(*key) for key in self._keys() if key[0] == name}
        return {result: count for result, count in found.items() if count}


def gauge(taker, name):
    """{(namespace, column): value} of a gauge."""
    return {
        (labels[0][1], labels[1][1]): value for one, _, value, *labels in taker.gauges() if one == name
    }


# Sampling and measuring.


def test_the_measured_recall_is_the_share_of_right_answers(served, monkeypatch):
    monkeypatch.setattr(settings, "disabled", {"recall-loop"})
    # So that a filter is tested during the search, not answered from its few matches.
    monkeypatch.setattr(settings, "attribute_cap", 10)
    taker, counted, shares = served.start(), Counted(), []
    for number in range(30):
        cat = number % 5 if number % 2 else None
        options = {} if cat is None else {"filters": ["cat", "Eq", cat]}
        found = served.nearest(number, **options)
        shares.append(len(set(found) & set(served.right(number, cat))) / 10)
    served.settle()
    assert 0.05 < np.mean(shares) < 0.9
    assert counted.samples() == {"measured": 30}
    assert gauge(taker, "reef_ann_recall_rolling") == {("ns", "v"): pytest.approx(np.mean(shares))}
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
    # The recall endpoint leaves later searches of its thread as they were.
    served.nearest(0)
    served.settle()
    assert counted.samples() == {"measured": 1}


def test_the_rate_decides_how_many_are_sampled(served, monkeypatch):
    monkeypatch.setenv("REEF_RECALL_SAMPLE", "0.25")
    taker, counted = served.start(), Counted()
    taker._random = random.Random(3)
    for number in range(200):
        served.nearest(number)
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


@pytest.mark.parametrize("kind", ["ann_recall", "shadow"])
def test_a_failed_check_is_counted(shadowed, monkeypatch, kind):
    shadowed.start()
    name = f"reef_{kind}_samples_total"
    before = metrics.REGISTRY.counter(name, result="failed")
    monkeypatch.setattr(sampler, "exact_ids" if kind == "ann_recall" else "search", lambda *args: 1 / 0)
    if kind == "ann_recall":
        shadowed.nearest(0)
    else:
        shadowed.ask(count_request([1]))
    shadowed.settle()
    assert metrics.REGISTRY.counter(name, result="failed") - before == 1


def test_columns_beyond_the_named_ones_are_reported_together(served, monkeypatch):
    monkeypatch.setattr(sampler, "NAMED_COLUMNS", 1)
    taker = served.start()
    with served.store.transaction() as db:
        identity = db.execute("SELECT identity FROM index_meta").fetchone()[0]
    for column, recalls in {"a": [1.0] * 3, "b": [0.5, 0.7], "c": [0.0]}.items():
        one = taker._columns["ns", column] = sampler._Column((identity, None, 4))
        one.recalls.extend(recalls)
        one.samples = len(recalls)
    # An index that is gone.
    taker._columns["old", "v"] = one = sampler._Column((b"", None, 4))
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
    share = np.mean([recall for one in taker._columns.values() for recall in one.recalls])
    assert {name: (value, labels) for name, _, value, *labels in taker.gauges()} == {
        "reef_ann_recall_rolling": (pytest.approx(share), []),
        "reef_ann_exact_by_recall": (0, []),
    }
    text = metrics.REGISTRY.render(served.worker.gauges())
    assert "namespace=" not in text and "column=" not in text


# The alarm and the loop.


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
    # An operator's own number of clusters stands.
    with served.store.transaction() as db:
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='ann_tuning'").fetchone()


def run_loop(served, count):
    """Ask `count` queries, one after the other's sample; how often the direction of the loop changed."""
    probed, turns, last = [], 0, 0
    for number in range(count):
        served.nearest(number)
        served.settle()
        probed += [probes for _, probes, _ in served.tunings()] or [1]
        step = np.sign(probed[-1] - probed[-2]) if len(probed) > 1 else 0
        if step:
            turns += bool(last) and step != last
            last = step
    return turns


def test_low_recall_leads_to_more_clusters_or_a_scan(served, monkeypatch):
    taker = served.start()
    turns = run_loop(served, 400)
    [(place, probes, scanned)] = served.tunings()
    assert place == ("ns", "v") and probes > 1 and turns <= 1
    assert scanned  # On vectors without any structure a quarter of the clusters does not hold enough.
    assert gauge(taker, "reef_ann_exact_by_recall") == {place: 1}
    assert gauge(taker, "reef_ann_probes") == {place: probes}
    assert all(set(served.nearest(n)) == set(served.right(n)) for n in range(50))
    # So do later processes, but not with the switch off, and the row goes with the namespace.
    again = Store(served.store.path)
    with again.transaction() as db:
        assert ann.exact_planned(db, "ns", "v")
        monkeypatch.setattr(settings, "disabled", {"recall-loop"})
        assert not ann.exact_planned(db, "ns", "v") and ann.tuned_columns(db) == []
    with again.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='ns'")
        assert db.execute("SELECT count(*) FROM ann_tuning").fetchone()[0] == 0


def test_a_scanned_column_is_probed_again_once_its_tuning_is_deleted(served):
    with served.store.transaction() as db:
        k = ann.newest_clusters(db, "ns", "v")
    with served.store.transaction(write=True) as db:
        db.execute(ann.TUNING_DDL)
        db.execute("INSERT INTO ann_tuning VALUES('ns','v',?,?,'')", (k, k))
        # A rebuild trains as many clusters for as many vectors, and so keeps the scan.
        index.rebuild(served.store, db, "ns")
    ivf.maintain(served.store, "ns")
    served.start()
    counted = Counted()
    assert served.nearest(0) == served.right(0)
    served.settle()
    assert served.tunings() == [(("ns", "v"), k, True)] and counted.samples() == {}
    with served.store.transaction(write=True) as db:
        db.execute("DELETE FROM ann_tuning WHERE name='ns' AND col='v'")
    served.nearest(0)
    served.settle()
    assert served.tunings() == [] and counted.samples() == {"measured": 1}


def test_ample_recall_leads_to_fewer_clusters(served, monkeypatch):
    monkeypatch.setattr(sampler, "WINDOW", 30)
    monkeypatch.setattr(ann, "EXACT_PROBE_FRACTION", 1.0)
    monkeypatch.setattr(settings, "probe_fraction", 0.95)
    served.start()
    with served.store.transaction() as db:
        k = ann.newest_clusters(db, "ns", "v")
    before = ann.probes(k)
    assert not served.tunings()
    run_loop(served, 31)
    [(_, after, scanned)] = served.tunings()
    assert after == int(before * 0.9) and not scanned


def test_the_switch_leaves_the_probe_count_alone(served, monkeypatch):
    monkeypatch.setattr(settings, "disabled", {"recall-loop"})
    served.start()
    counted = Counted()
    for number in range(60):
        served.nearest(number)
    served.settle()
    assert counted.samples() == {"measured": 60} and served.tunings() == []


def test_samples_from_before_a_change_do_not_count_for_the_next(served, monkeypatch):
    taker = served.start()
    stats = held(served, monkeypatch)
    for number in range(100):
        served.nearest(number)
    release(served, stats)
    [(_, probes, _)] = served.tunings()
    assert probes == 2  # Changed once: the later samples had probed one cluster.
    assert not taker._columns["ns", "v"].recalls


def test_a_probe_count_follows_the_number_of_clusters(monkeypatch):
    monkeypatch.setattr(settings, "min_probes", 4)
    assert ann.probes(100, ann.Tuning(12, 100)) == 12
    assert ann.probes(200, ann.Tuning(12, 100)) == 24
    assert ann.probes(50, ann.Tuning(3, 100)) == 4
    # A scan holds until the next training, and then the most that is probed is tried.
    assert ann.probes(100, ann.Tuning(40, 100)) == 40
    assert ann.probes(400, ann.Tuning(40, 100)) == 100 == ann.EXACT_PROBE_FRACTION * 400
    monkeypatch.setenv("REEF_ANN_PROBES", "7")
    assert ann.probes(100, ann.Tuning(40, 100)) == 7


# Shadow comparison.


def planted(source, expr, schema):
    """A path with a switch that forgets a match when there are many."""
    count = counted_right(source, expr, schema)
    if "planted" in settings.disabled or count is None:
        return count
    return count - (count > 300)


counted_right = IndexedSource._count_filtered


def count_request(cats):
    return {"aggregate_by": {"n": ["Count"]}, "filters": ["Or", [["cat", "Eq", cat] for cat in cats]]}


@pytest.fixture
def shadowed(served, monkeypatch):
    monkeypatch.setitem(plan.SWITCHES, "planted", plan.Switch("", frozenset({"count-index"})))
    monkeypatch.setenv("REEF_SHADOW_PATHS", "planted, vector-cache")
    monkeypatch.setattr(settings, "attribute_cap", 10)
    return served


def test_a_wrong_answer_of_a_shadowed_path_is_found(shadowed, monkeypatch, caplog):
    monkeypatch.setattr(IndexedSource, "_count_filtered", planted)
    monkeypatch.setenv("REEF_RECALL_SAMPLE", "0.5")
    shadowed.start()
    counted, asked = Counted(), 0
    mismatch = "reef_shadow_mismatch_total", "path", "planted"
    with caplog.at_level(logging.WARNING, logger="reef.sampler"):
        while not counted.since(*mismatch) and asked < 500:
            result = shadowed.ask(count_request([asked % 5, (asked + 1) % 5]))
            assert result == {"aggregations": {"n": 479}}  # The planted fault: 480 are right.
            shadowed.settle()
            asked += 1
    assert counted.since(*mismatch) == 1
    assert "has another answer without the path planted: " in caplog.text
    assert '"filters":["Or",[["cat","Eq",' in caplog.text


def test_equal_answers_and_other_paths_raise_no_alarm(shadowed, monkeypatch, caplog):
    monkeypatch.setattr(IndexedSource, "_count_filtered", planted)
    shadowed.start()
    counted = Counted()
    assert shadowed.ask(count_request([1])) == {"aggregations": {"n": 240}}
    shadowed.settle()
    assert counted.samples("shadow") == {"compared": 1}
    assert counted.since("reef_shadow_compared_total", "path", "planted") == 1
    # A sort comes to neither switch, and an approximate search is not repeatable.
    shadowed.ask({"rank_by": ["id", "asc"], "limit": 3})
    shadowed.nearest(0)
    shadowed.settle()
    assert counted.samples("shadow") == {"compared": 1, "unaffected": 1}
    shadowed.ask({"rank_by": ["v", "kNN", shadowed.queries[0]], "limit": 3})
    shadowed.settle()
    assert counted.samples("shadow") == {"compared": 2, "unaffected": 1}
    assert counted.since("reef_shadow_mismatch_total", "path", "planted") == 0
    assert caplog.records == []


def test_a_query_after_a_write_is_not_compared(shadowed, monkeypatch):
    shadowed.start()
    counted, stats = Counted(), held(shadowed, monkeypatch)
    shadowed.ask(count_request([1]))
    write(shadowed.store, "ns", {"patch_rows": [{"id": 1, "cat": 3}]})
    release(shadowed, stats)
    assert counted.samples("shadow") == {"stale": 1}


def test_a_path_is_switched_off_for_its_own_context_only(shadowed):
    shadowed.start()
    settings.disabled.add("other")
    with sampler._switched_off("planted") as without:
        assert "other" in settings.disabled and "x" not in settings.disabled
        assert not without.reached
        assert "planted" in settings.disabled and without.reached
        # Another thread, such as that of a query, does not see it.
        seen = []
        thread = threading.Thread(target=lambda: seen.append("planted" in settings.disabled))
        thread.start()
        thread.join()
        assert seen == [False]
    assert "planted" not in settings.disabled


def test_the_worker_has_a_job_for_samples(served):
    assert served.start() is served.worker.sampler
    assert SAMPLE in served.worker._jobs


# Through the server.


@pytest.fixture
def server(served):
    app = create_app(served.store.path, API_KEY)
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as client:
        settle(client)
        yield client


def test_metadata_names_a_column_that_is_scanned_instead(served, server):
    metadata = server.get("/v2/namespaces/ns/metadata").json()
    assert "exact_vector_columns" not in metadata
    for number in range(200):
        body = {"rank_by": ["v", "ANN", served.queries[number]], "limit": 10}
        path = server.post("/v2/namespaces/ns/query", json=body).headers["x-reef-plan"]
        settle(server)
    assert path == "vector-exact"
    assert server.get("/v2/namespaces/ns/metadata").json() == metadata | {"exact_vector_columns": ["v"]}
    assert 'reef_ann_exact_by_recall{namespace="ns",column="v"} 1' in server.get("/metrics").text


def test_the_server_offers_queries_for_comparison(shadowed, server, monkeypatch):
    monkeypatch.setattr(IndexedSource, "_count_filtered", planted)
    counted = Counted()
    for _ in range(3):
        answer = server.post("/v2/namespaces/ns/query", json=count_request([1, 2]))
        assert answer.json()["aggregations"] == {"n": 479}
    settle(server)
    assert counted.since("reef_shadow_mismatch_total", "path", "planted") == 3
