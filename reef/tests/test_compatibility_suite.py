"""Replay the compatibility suite and keep its records in step with the API map."""

from collections import Counter

import pytest

from compatibility import record, runner

CASES, PENDING = record.load_manifest()


@pytest.mark.parametrize("case", CASES, ids=[case["id"] for case in CASES])
def test_reef_behaves_as_recorded(case):
    outcome = runner.run_case(case)
    assert outcome.agrees, runner.explain(outcome)


def test_every_row_has_one_case_that_agrees_with_the_api_map():
    statuses = record.map_statuses()
    shown = Counter(row for case in CASES for row in record.rows_of(case))
    assert [row for row, count in shown.items() if count > 1] == []
    disagreeing = [
        (case["id"], row, statuses[row])
        for case in CASES
        if case["id"] not in PENDING
        for row in record.rows_of(case)
        if (statuses[row] == "done") != (case["classification"] == "done")
        or (row == case["id"] and statuses[row] != case["classification"])
    ]
    assert disagreeing == []


def test_every_open_row_has_a_case_or_a_reason():
    open_rows = {
        row for row, status in record.map_statuses().items() if status in ("partial", "missing")
    }
    skipped = record.skipped_rows()
    assert len(skipped) == len(set(skipped))
    assert {case["id"] for case in CASES} >= PENDING
    shown = {row for case in CASES for row in record.rows_of(case)}
    assert open_rows - shown - set(skipped) == set()
    assert set(skipped) - open_rows == set()


def test_a_gap_says_what_differs():
    for case in CASES:
        gap = case["classification"] != "done"
        assert case["classification"] in record.CLASSIFICATIONS
        assert gap == ("difference" in case), case["id"]
        assert gap == any("documented" in step for step in case["steps"]), case["id"]
        assert all(("documented" in step) == ("observed" in step) for step in case["steps"]), case["id"]


def step(**expectations):
    return {"method": "GET", "path": "/v2/namespaces/none/metadata", **expectations}


def case(classification, *steps):
    return {"id": "X1", "title": "x", "url": "u", "classification": classification, "steps": list(steps)}


ANSWERED, REFUSED = {"status": 200}, {"status": 404, "body": [["error", "contains", "none"]]}


@pytest.mark.parametrize(
    ("recorded", "result", "agrees"),
    [
        (case("done", step(expect=REFUSED)), "done", True),
        (case("done", step(expect=ANSWERED)), "changed", False),
        (case("missing", step(documented=ANSWERED, observed=REFUSED)), "missing", True),
        (case("missing", step(documented=REFUSED, observed=ANSWERED)), "done", False),
        (case("partial", step(documented=ANSWERED, observed={"status": 500})), "changed", False),
    ],
)
def test_the_runner_notices_gaps_that_close_or_change(recorded, result, agrees):
    outcome = runner.run_case(recorded)
    assert (outcome.result, outcome.agrees) == (result, agrees)


def test_only_listed_cases_are_tolerated(monkeypatch, capsys):
    failing = case("done", step(expect=ANSWERED))
    monkeypatch.setattr(runner.logging, "disable", lambda: None)
    monkeypatch.setattr(runner, "load_manifest", lambda: ([failing], {"X1"}))
    assert runner.main([]) == 1
    assert runner.main(["--allow-pending"]) == 0
    monkeypatch.setattr(runner, "load_manifest", lambda: ([failing], set()))
    assert runner.main(["--allow-pending"]) == 1
    assert "X1 (x) is recorded as done but answers differently" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("check", "found", "wanted", "holds"),
    [
        ("equals", True, 1, False),
        ("equals", runner.ABSENT, None, False),
        ("close", [0.1, 0.20001], [0.1, 0.2], True),
        ("close", [0.1], [0.1, 0.2], False),
        ("absent", [runner.ABSENT, 1], True, False),
        ("absent", runner.ABSENT, True, True),
        ("differs", runner.ABSENT, 1, False),
    ],
)
def test_checks(check, found, wanted, holds):
    assert runner.CHECKS[check](found, wanted) is holds


def test_short_forms_and_paths():
    body = {"rows": {"$rows": [2, {"id": "$n", "text": {"$repeat": ["ab", 2]}}]}}
    rows = runner.expanded(body)
    assert rows == {"rows": [{"id": 1, "text": "abab"}, {"id": 2, "text": "abab"}]}
    assert runner.look_up(rows, "rows.*.id") == [1, 2]
    assert runner.look_up(rows, "rows.2.id") is runner.ABSENT
