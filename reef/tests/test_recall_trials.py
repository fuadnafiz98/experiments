"""A column that is scanned because probing found too little is tried again, and does not oscillate."""

import pytest
from conftest import write
from test_recall_sampler import Counted, count_request, gauge, run_loop, served, shadowed  # noqa: F401

from reef import ann, index, ivf, metrics, sampler
from reef.config import index_settings as settings
from reef.worker import MAINTAIN

PLACE = ("ns", "v")
RESULTS = "reef_ann_recall_samples_total"


def tried():
    return metrics.REGISTRY.counter(RESULTS, result="tried")


def ask(served, count):  # noqa: F811
    """Ask `count` queries and return how many of them were trial samples."""
    before = tried()
    for number in range(count):
        served.nearest(number)
        served.settle()
    return tried() - before


def clusters(served):  # noqa: F811
    with served.store.transaction() as db:
        return ann.newest_clusters(db, "ns", "v")


def scanned_for_recall(served):  # noqa: F811
    """Let the loop find that the column needs a scan, on vectors without any structure."""
    served.start()
    served.worker._jobs[MAINTAIN] = lambda name, stop: ivf.run_maintenance(served.store, name, stop)
    run_loop(served, 400)
    [(place, _, scanned)] = served.tunings()
    assert (place, scanned) == (PLACE, True)


def rebuild(served):  # noqa: F811
    with served.store.transaction(write=True) as db:
        index.rebuild(served.store, db, "ns")
    served.settle()


def change(served, first, count):  # noqa: F811
    for number in range(first, first + count):
        write(served.store, "ns", {"patch_rows": [{"id": number, "cat": 1}]})


def test_a_scan_stays_until_something_changed_and_then_after_each_failed_trial(served, monkeypatch):  # noqa: F811
    scanned_for_recall(served)
    assert ask(served, 30) == 0
    # The namespace has 1200 vectors, and each write replaces one.
    change(served, 0, 20)
    assert ask(served, 10) == 0
    before = served.tunings()
    rebuild(served)
    # Probing would find 0.94 of the right answers: not enough above the floor of 0.9 to change.
    assert ask(served, 60) == sampler.TRIAL_SAMPLES
    assert served.tunings() == before
    assert all(set(served.nearest(n)) == set(served.right(n)) for n in range(20))
    # The stated number of changed documents.
    monkeypatch.setattr(ann, "CHANGED_SHARE", 0.1)
    change(served, 0, 59)
    assert ask(served, 20) == 0
    change(served, 59, 1)
    # A trial that is under the floor ends as soon as that is clear.
    served.worker.sampler.floor = 0.99
    assert ask(served, 40) == sampler.MIN_SAMPLES and served.tunings() == before
    assert ask(served, 40) == 0


def test_a_column_that_probing_serves_well_again_is_probed(served, monkeypatch):  # noqa: F811
    scanned_for_recall(served)
    # As many clusters as now hold nearly all answers may be probed.
    monkeypatch.setattr(ann, "EXACT_PROBE_FRACTION", 0.9)
    with served.store.transaction(write=True) as db:
        k = ann.newest_clusters(db, "ns", "v")
        db.execute("UPDATE ann_tuning SET probes=?", (k,))
        assert ann.exact_planned(db, "ns", "v")
    assert ask(served, 30) == 0  # Nothing has happened to the column since.
    rebuild(served)
    before = metrics.REGISTRY.counter("reef_ann_tunings_total", direction="fewer")
    assert ask(served, 49) == 49
    assert served.tunings() == [(PLACE, k, True)]
    assert ask(served, 1) == 1
    assert served.tunings() == [(PLACE, int(0.9 * k), False)]
    assert metrics.REGISTRY.counter("reef_ann_tunings_total", direction="fewer") == before + 1
    assert gauge(served.worker.sampler, "reef_ann_exact_by_recall") == {PLACE: 0}
    # From now on its searches are sampled like others, and nothing is on trial.
    assert ask(served, 30) == 0 and served.tunings() == [(PLACE, int(0.9 * k), False)]


@pytest.mark.parametrize("passes", [True, False])
def test_a_recall_near_the_floor_changes_the_column_once_per_event(served, monkeypatch, passes):  # noqa: F811
    """Probing is good on trial and bad afterwards, or is in between: no endless back and forth."""
    scanned_for_recall(served)
    taker = served.worker.sampler
    taker.floor = 0.99  # More than probing finds.
    judge, directions = taker._judge, []
    good = 1.0 if passes else (1 + taker.floor) / 2 - 0.001
    monkeypatch.setattr(taker, "_judge", lambda sample, tried, _: judge(sample, tried, good))
    inc = metrics.inc

    def noted(name, **labels):
        if name == "reef_ann_tunings_total":
            directions.append(labels["direction"])
        inc(name, **labels)

    monkeypatch.setattr(metrics, "inc", noted)
    for _ in range(2):
        rebuild(served)
        run_loop(served, 400)
        assert served.tunings()[0][2]
        assert ask(served, 60) == 0
    # A trial that is well above the floor leads to one round trip for each rebuild, others to none.
    assert directions.count("fewer") == (2 if passes else 0)
    assert passes or directions == []


def test_no_trial_against_the_settings_of_the_operator(served, monkeypatch):  # noqa: F811
    scanned_for_recall(served)
    rebuild(served)
    k = clusters(served)
    with served.store.transaction() as db:
        assert ann.trial(db, "ns", "v") == (int(ann.EXACT_PROBE_FRACTION * k), k)
        monkeypatch.setenv("REEF_ANN_PROBES", "all")
        assert ann.trial(db, "ns", "v") is None
        monkeypatch.delenv("REEF_ANN_PROBES")
        monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "100000")
        assert ann.trial(db, "ns", "v") is None
        monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
        monkeypatch.setattr(settings, "disabled", {"recall-loop"})
        assert ann.trial(db, "ns", "v") is None


def test_a_query_that_only_came_to_the_switch_is_not_compared(shadowed, monkeypatch):  # noqa: F811
    """The plan of the answer that the client got is none that the switch leads to."""
    monkeypatch.setenv("REEF_SHADOW_PATHS", "matching-predicate")
    shadowed.start()
    counted = Counted()
    # Sorted by the index: the switch may be looked up, but the plan is another than its own.
    body = {"rank_by": ["id", "asc"], "limit": 3, "filters": ["cat", "NotEq", 1]}
    shadowed.ask(body)
    shadowed.settle()
    assert counted.samples("shadow") == {"unaffected": 1}
    assert metrics.REGISTRY.counter("reef_shadow_compared_total", path="matching-predicate") == 0
    assert shadowed.ask(count_request([1])) == {"aggregations": {"n": 240}}
