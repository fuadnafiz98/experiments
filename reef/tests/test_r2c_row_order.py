"""The order of rows, and their division into two requests, change neither data, schema nor answers.

REEF_ROW_ORDER_SETS is the number of random sets of rows, REEF_ROW_ORDER_SEED the seed of the first.
A failure prints the smallest set of rows found that still shows it.
"""

import os
import random
from itertools import count, permutations

import pytest

SETS = int(os.getenv("REEF_ROW_ORDER_SETS", "20"))
SEED = int(os.getenv("REEF_ROW_ORDER_SEED", "1"))

SCALARS = {
    "string": ["", "a", "fox", "Zebra"],
    "int": [-3, 0, 7, 2**62],
    "float": [-0.5, 0.25, 1e30],
    "bool": [True, False],
    "uuid": ["769c134d-07b8-4225-954a-b6cc5ffc320c", "95cdf8be-98a9-4061-8eeb-2702b6bbcb9e"],
    "datetime": ["2024-01-01T00:00:00Z", "2025-06-01T12:00:00+02:00"],
}
DECLARED = ("uuid", "datetime")
EVERYTHING = {"rank_by": ["id", "asc"], "limit": 100, "include_attributes": True}


def value_of(rng, kind, array):
    """A value of the kind, sometimes null; an array is sometimes empty."""
    if rng.random() < 0.2:
        return None
    if array:
        return rng.choices(SCALARS[kind], k=rng.choice([0, 0, 1, 2]))
    return rng.choice(SCALARS[kind])


def random_rows(rng):
    """Rows whose values agree on one type for each attribute, and the schema that they need."""
    shapes = {f"a{i}": (rng.choice([*SCALARS]), rng.random() < 0.6) for i in range(4)}
    schema = {
        name: "[]" * array + kind
        for name, (kind, array) in shapes.items()
        if kind in DECLARED or rng.random() < 0.2
    }
    rows = []
    for key in range(1, rng.choice([2, 3, 3, 4]) + 1):
        row = {name: value_of(rng, *shape) for name, shape in shapes.items() if rng.random() < 0.7}
        rows.append({"id": key, **row})
    return rows, schema


def filters_for(rows):
    """Filters about every attribute, with operands taken from the rows."""
    found = [["id", "Gt", 1]]
    for name in sorted({name for row in rows for name in row} - {"id"}):
        values = [row[name] for row in rows if row.get(name) is not None]
        found += [[name, "Eq", None], [name, "NotEq", None]]
        found += [[name, op, value] for value in values[:2] for op in ("Eq", "NotEq")]
        for element in [element for value in values if isinstance(value, list) for element in value][:2]:
            found += [[name, "Contains", element], [name, "NotContains", element]]
            found += [[name, "ContainsAny", [element]]]
        if values and not isinstance(values[0], list | bool):
            found += [[name, "In", values], [name, "Gte", values[0]], [name, "Lt", values[0]]]
    return found


def divisions(rows):
    """Every order of the rows, in one request and cut into two at every place."""
    for order in permutations(rows):
        for cut in range(len(order)):
            yield [part for part in (order[:cut], order[cut:]) if part]


def outcome(client, name, parts, schema, filters):
    """What a namespace holds and answers after the requests; `name` is left out of it."""
    for part in parts:
        body = {"upsert_rows": list(part)} | ({"schema": schema} if schema else {})
        written = client.post(f"/v2/namespaces/{name}", json=body)
        if written.status_code != 200:
            return {"refused": written.text}
    path = f"/v2/namespaces/{name}/query"
    found = client.post(path, json=EVERYTHING).json()["rows"]
    result = {
        "documents": found,
        "schema": client.get(f"/v2/namespaces/{name}/metadata").json()["schema"],
    }
    answers = []
    for start in range(0, len(filters), 16):
        queries = [
            {"rank_by": ["id", "asc"], "limit": 100, "filters": one}
            for one in filters[start : start + 16]
        ]
        answer = client.post(path, json={"queries": queries}).json()
        answers.append(answer.get("results") or answer["error"])
    return result | {"answers": answers}


def difference(client, names, rows, schema):
    """The first division whose outcome differs from that of the first one, or None."""
    filters = filters_for(rows)
    expected = first = None
    for parts in divisions(rows):
        result = outcome(client, f"order-{next(names)}", parts, schema, filters)
        if expected is None:
            expected, first = result, parts
        elif result != expected:
            changed = [
                part
                for part in result.keys() | expected.keys()
                if result.get(part) != expected.get(part)
            ]
            return {
                "requests": [first, parts],
                "changed": {part: [expected.get(part), result.get(part)] for part in changed},
            }
    return None


def reduced(rows, fails):
    """Leave out rows and attributes while the property still fails."""
    smaller = True
    while smaller:
        smaller = False
        options = [rows[:i] + rows[i + 1 :] for i in range(len(rows))]
        options += [
            [*rows[:i], {key: value for key, value in row.items() if key != name}, *rows[i + 1 :]]
            for i, row in enumerate(rows)
            for name in row
            if name != "id"
        ]
        for option in options:
            if option and fails(option):
                rows, smaller = option, True
                break
    return rows


@pytest.mark.parametrize("seed", range(SEED, SEED + SETS))
def test_order_and_division_of_rows_change_nothing(client, seed):
    rows, schema = random_rows(random.Random(seed))
    names = count()
    if difference(client, names, rows, schema) is None:
        return
    rows = reduced(rows, lambda fewer: difference(client, names, fewer, schema) is not None)
    pytest.fail(f"schema {schema}: {difference(client, names, rows, schema)}")


def test_a_different_outcome_is_noticed(client):
    assert difference(client, count(), [{"id": 1, "a": "x"}, {"id": 2, "a": 1}], {}) is not None
