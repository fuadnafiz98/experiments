import random
from calendar import monthrange
from datetime import UTC, datetime, timedelta
from fractions import Fraction

import pytest
from fastapi.testclient import TestClient

from reef import config
from reef.aggregate_expr import compile_expression
from reef.api import create_app
from reef.query import query


def test_aggregate_int_arithmetic_matches_independent_fraction_oracle():
    schema = {"a": "int", "b": "int"}
    operations = {
        "Add": lambda a, b: a + b,
        "Sub": lambda a, b: a - b,
        "Mul": lambda a, b: a * b,
        "Div": lambda a, b: int(Fraction(a, b)),
        "Least": min,
        "Greatest": max,
    }
    rng = random.Random(7)
    pairs = [
        (rng.randint(-(10**7), 10**7), rng.choice((-1, 1)) * rng.randint(1, 1000)) for _ in range(100)
    ]
    for op, expected in operations.items():
        kind, get = compile_expression([op, "a", "b"], schema)
        assert kind == "int" and get({"a": 0}) is None and get({"b": 1}) is None
        assert [get({"a": a, "b": b}) for a, b in pairs] == [expected(a, b) for a, b in pairs]
    _, get = compile_expression(["Div", ["Add", "a", 3], 2], schema)
    assert get({"a": -8}) == -2
    _, get = compile_expression(["Sub", 2, "b"], schema)
    assert get({"b": 4}) == -2


@pytest.mark.parametrize(
    ("expr", "row", "error"),
    [
        (["Add", "i", "u"], {}, "matching numeric"),
        (["Add", "i", "text"], {}, "matching numeric"),
        (["Add", "i", "absent"], {}, "Unknown attribute"),
        (["Add", 1, 2], {}, "typed operand"),
        (["Add", "i", True], {}, "Invalid aggregate expression"),
        (["Add", "i", 1], {"i": 2**63 - 1}, "overflow"),
        (["Sub", "u", 1], {"u": 0}, "overflow"),
        (["Mul", "f", 10], {"f": 1e308}, "overflow"),
        (["Div", "i", -1], {"i": -(2**63)}, "overflow"),
        (["Div", "i", 0], {"i": 4}, "division by zero"),
        (["Cast", "uint", "i"], {"i": -1}, "overflow"),
        (["Cast", "int", "f"], {"f": float(2**63)}, "overflow"),
        (["Cast", "int", 3], {}, "Invalid aggregate expression"),
        (["DatePart", "week", "at"], {}, "Invalid date expression unit"),
        (["DateTrunc", "hour", "text"], {}, "requires a datetime"),
    ],
)
def test_invalid_aggregate_expression_shapes_and_values(expr, row, error):
    schema = {"i": "int", "u": "uint", "f": "float", "text": "string", "at": "datetime"}
    with pytest.raises(ValueError, match=error):
        _, get = compile_expression(expr, schema)
        get(row)


def test_aggregate_expression_cast_rounding_and_node_limit():
    schema = {"f": "float", "u": "uint"}
    _, cast = compile_expression(["Cast", "int", "f"], schema)
    assert [cast({"f": value}) for value in (1.5, 2.5, -1.5, -2.5, 0.49999999999999994)] == [
        2,
        3,
        -2,
        -3,
        0,
    ]
    expr = "f"
    for _ in range(7):
        expr = ["Add", expr, 1]
    _, get = compile_expression(["Cast", "float", expr], schema)
    assert get({"f": 1.0}) == 8.0
    with pytest.raises(ValueError, match="16 nodes"):
        compile_expression(["Add", expr, 1], schema)


def test_distinct_and_nonnull_count_handle_missing_and_null_values():
    schema = {"name": "string", "value": "int", "absent": "int", "tags": "[]string"}
    rows = [
        {"id": 0, "name": "b", "value": 2},
        {"id": 1, "name": "a", "value": None},
        {"id": 2, "name": "a", "value": 4},
        {"id": 3, "name": None},
        {"id": 4},
    ]
    aggregates = {
        "names": ["Distinct", "name"],
        "unique": ["CountDistinct", "name"],
        "count": ["Count", "name"],
        "all": ["Count"],
        "raised": ["Distinct", ["Add", "value", 3]],
        "empty": ["Distinct", "absent"],
        "zero": ["CountDistinct", "absent"],
        "omitted": ["Avg", "absent"],
    }
    result = query(rows, {"aggregate_by": aggregates}, schema, None)
    assert result == {
        "aggregations": {
            "names": ["a", "b"],
            "unique": 2,
            "count": 3,
            "all": 5,
            "raised": [5, 7],
            "empty": [],
            "zero": 0,
        }
    }
    with pytest.raises(ValueError, match="requires a non-bytes scalar"):
        query(rows, {"aggregate_by": {"bad": ["Distinct", "tags"]}}, schema, None)


def test_api_aggregation_expressions_group_in_utc_and_omit_null_scores(tmp_path):
    base = "/v2/namespaces/events"
    with TestClient(
        create_app(tmp_path / "events.db", "local"), headers={"Authorization": "Bearer local"}
    ) as client:
        rows = [
            {"id": 1, "start": "2025-03-21T12:02:01.100+02:00", "end": "2025-03-21T10:02:02.600Z"},
            {"id": 2, "start": "2025-03-21T09:05:01-01:00", "end": "2025-03-21T10:05:00Z"},
            {"id": 3, "start": "2025-03-21T11:00:00Z", "end": None},
            {"id": 4, "end": "2025-03-21T09:00:00Z"},
        ]
        assert client.post(
            base, json={"schema": {"start": "datetime", "end": "datetime"}, "upsert_rows": rows}
        ).is_success
        response = client.post(
            base + "/query",
            json={
                "group_by": [{"hour": ["DateTrunc", "hour", "start"]}],
                "aggregate_by": {
                    "count": ["Count"],
                    "mean_duration": ["Avg", ["Sub", "end", "start"]],
                    "days": ["Distinct", ["DatePart", "day", "start"]],
                    "first": ["Min", ["Least", "start", "end"]],
                    "last": ["Max", ["Greatest", "start", "end"]],
                },
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["aggregation_groups"] == [
            {"hour": None, "count": 1, "days": []},
            {
                "hour": "2025-03-21T10:00:00.000000000Z",
                "count": 2,
                "mean_duration": 250.0,
                "days": [21],
                "first": "2025-03-21T10:02:01.100000000Z",
                "last": "2025-03-21T10:05:01.000000000Z",
            },
            {"hour": "2025-03-21T11:00:00.000000000Z", "count": 1, "days": [21]},
        ]
        invalid = client.post(
            base + "/query",
            json={"aggregate_by": {"x": ["Sum", ["Div", ["DatePart", "hour", "start"], 0]]}},
        )
        assert invalid.status_code == 400 and "division by zero" in invalid.json()["error"]


def _starts(day):
    """The first day of the week, month, quarter and year of a date, from Python's calendar."""
    year, week, _ = day.isocalendar()
    quarter = next(month for month in (10, 7, 4, 1) if month <= day.month)
    return {
        # The year 1 begins on a Monday, so that no week begins before it.
        "week": day.fromisocalendar(year, week, 1),
        "month": day.replace(day=1),
        "quarter": day.replace(month=quarter, day=1),
        "year": day.replace(month=1, day=1),
    }


def _moments():
    """The first and the last second of many days: ends of months and years, leap days, New Year."""
    days = [datetime(1, 1, 1), datetime(9999, 12, 31), datetime(2000, 2, 29), datetime(1900, 2, 28)]
    for year in (1969, 1970, 2020, 2024, 2025, 2026, 2027):
        days += [datetime(year, 1, 1) + timedelta(days=offset) for offset in range(-7, 8)]
        for month in range(1, 13):
            days += [datetime(year, month, 1), datetime(year, month, monthrange(year, month)[1])]
    for day in days:
        yield day
        yield day.replace(hour=23, minute=59, second=59, microsecond=999000)


def test_long_date_units_follow_the_calendar(monkeypatch):
    monkeypatch.setattr(config, "extensions", {"date-units"})
    schema = {"at": "datetime"}
    truncate = {
        unit: compile_expression(["DateTrunc", unit, "at"], schema)
        for unit in ("week", "month", "quarter", "year", "day")
    }
    parts = {
        unit: compile_expression(["DatePart", unit, "at"], schema)
        for unit in ("weekday", "month", "year", "day")
    }
    assert {kind for kind, _ in truncate.values()} == {"datetime"}
    assert {kind for kind, _ in parts.values()} == {"uint"}
    assert all(get({}) is None and get({"at": None}) is None for _, get in truncate.values())
    assert all(get({}) is None for _, get in parts.values())
    for moment in _moments():
        row = {"at": moment.isoformat(timespec="milliseconds") + "Z"}
        day = moment.date()
        for unit, start in (_starts(day) | {"day": day}).items():
            assert truncate[unit][1](row) == f"{start.isoformat()}T00:00:00.000000000Z", (unit, row)
        expected = {"weekday": day.isoweekday(), "month": day.month, "year": day.year, "day": day.day}
        assert {unit: get(row) for unit, (_, get) in parts.items()} == expected


def test_long_date_units_are_in_utc(monkeypatch):
    monkeypatch.setattr(config, "extensions", {"date-units"})
    _, month = compile_expression(["DateTrunc", "month", "at"], {"at": "datetime"})
    _, year = compile_expression(["DatePart", "year", "at"], {"at": "datetime"})
    for text, utc in [
        ("2025-01-01T00:30:00+02:00", datetime(2024, 12, 1, tzinfo=UTC)),
        ("2024-12-31T23:30:00-02:00", datetime(2025, 1, 1, tzinfo=UTC)),
    ]:
        assert month({"at": text}) == utc.strftime("%Y-%m-%dT00:00:00.000000000Z")
        assert year({"at": text}) == utc.year


def test_long_date_units_are_an_extension(monkeypatch):
    schema = {"at": "datetime"}
    cases = [("DateTrunc", unit) for unit in ("week", "month", "quarter", "year")]
    cases += [("DatePart", unit) for unit in ("weekday", "month", "year")]
    for op, unit in cases:
        with pytest.raises(ValueError, match="expected second, minute, hour or day$"):
            compile_expression([op, unit, "at"], schema)
    monkeypatch.setattr(config, "extensions", {"date-units"})
    for op, unit, expected in [
        ("DateTrunc", "weekday", "day, week, month, quarter or year$"),
        ("DatePart", "week", "day, weekday, month or year$"),
        ("DatePart", ["month"], "day, weekday, month or year$"),
    ]:
        with pytest.raises(ValueError, match=expected):
            compile_expression([op, unit, "at"], schema)
