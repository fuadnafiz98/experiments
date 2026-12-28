"""Long operand lists are checked as a whole, with the same outcome as checking each operand."""

import uuid

import pytest

from reef import filters
from reef.filters import compile_filter

PLAIN = [str(uuid.UUID(int=number << 64)) for number in range(300)]
LISTS = {
    "integers": ("uint", list(range(300))),
    "negative": ("int", [-1, *range(299)]),
    "negative for uint": ("uint", [-1, *range(299)]),
    "too large": ("uint", [2**64, *range(299)]),
    "booleans among integers": ("uint", [True, *range(299)]),
    "null among integers": ("uint", [None, *range(299)]),
    "nested": ("uint", [[1], *range(299)]),
    "not finite": ("uint", [float("nan"), *range(299)]),
    "uuids": ("uuid", PLAIN),
    "upper case": ("uuid", [PLAIN[299].upper(), *PLAIN[:299]]),
    "two uuids in one text": ("uuid", [",".join(PLAIN[:2]), *PLAIN[2:]]),
    "no uuid": ("uuid", ["x", *PLAIN]),
    "integers for uuid": ("uuid", list(range(300))),
    "empty": ("uuid", []),
}


def outcome(kind, operands, stored):
    try:
        test = compile_filter(["a", "In", operands], {"a": kind, "id": "uint"})
    except ValueError as exc:
        return str(exc)
    return [test({"id": 1, "a": value}) for value in stored]


@pytest.mark.parametrize("name", LISTS)
def test_a_list_is_checked_like_its_operands(name, monkeypatch):
    kind, operands = LISTS[name]
    stored = [None, *(PLAIN[:3] + PLAIN[299:] if kind == "uuid" else [0, 1, 298, 5000])]
    whole = outcome(kind, operands, stored)
    monkeypatch.setattr(filters, "_plain_operands", lambda values, kind: False)
    assert whole == outcome(kind, operands, stored)


@pytest.mark.parametrize("name", ["integers", "uuids"])
def test_a_plain_list_is_not_converted_one_by_one(name, monkeypatch):
    kind, operands = LISTS[name]
    converted = []
    scalar = filters._scalar
    monkeypatch.setattr(filters, "_scalar", lambda *args: converted.append(args) or scalar(*args))
    compile_filter(["a", "In", operands], {"a": kind, "id": "uint"})
    assert len(converted) < 10
