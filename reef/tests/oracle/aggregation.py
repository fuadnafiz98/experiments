"""Aggregations over plain documents, optionally grouped, with the documented expressions."""

import math
from fractions import Fraction
from itertools import product

from .values import Ambiguous, Rejected, comparable, kind, wire

_RANGES = {"int": (-(2**63), 2**63 - 1), "uint": (0, 2**64 - 1)}
_UNIT_MS = {"second": 1000, "minute": 60_000, "hour": 3_600_000, "day": 86_400_000}


def _in_range(value, typ):
    if typ in _RANGES:
        low, high = _RANGES[typ]
        if not low <= value <= high:
            raise Rejected(f"{value} is no {typ}")
    elif math.isinf(value):
        raise Rejected("float overflow")
    return value


def _cast(value, typ):
    if typ == "float":
        return float(value)
    if isinstance(value, float):
        # To the nearest integer, halfway cases away from zero.
        size = math.floor(abs(Fraction(value)) + Fraction(1, 2))
        value = -size if value < 0 else size
    return _in_range(value, typ)


def _divide(a, b, typ):
    if b == 0:
        raise Rejected("division by zero")
    if typ == "float":
        return a / b
    return math.trunc(Fraction(a, b))


def evaluate(expr, doc, schema):
    """(type, value or None) of an expression; datetimes are milliseconds since the epoch."""
    if isinstance(expr, str):
        typ = kind(schema, expr)
        return typ, comparable(doc.get(expr), typ)
    op, first, second = expr
    if op == "Cast":
        value = evaluate(second, doc, schema)[1]
        return first, None if value is None else _cast(value, first)
    if op in ("DateTrunc", "DatePart"):
        value = evaluate(second, doc, schema)[1]
        if op == "DateTrunc":
            return "datetime", None if value is None else value - value % _UNIT_MS[first]
        if value is None:
            return "uint", None
        if first == "day":
            return "uint", int(wire(value, "datetime")[8:10])
        size, modulus = {"second": (1000, 60), "minute": (60_000, 60), "hour": (3_600_000, 24)}[first]
        return "uint", value // size % modulus
    numbers = [isinstance(side, (int, float)) for side in (first, second)]
    if any(isinstance(side, float) and not side.is_integer() for side in expr[1:]):
        other = second if numbers[0] else first
        if evaluate(other, doc, schema)[0] != "float":
            raise Ambiguous("how a fraction becomes the integer type of the other operand")
    sides = [None if number else evaluate(side, doc, schema) for number, side in zip(numbers, expr[1:])]
    typ = (sides[0] or sides[1])[0]
    if any(side and side[0] != typ for side in sides):
        raise Rejected("operands of different types")
    a, b = (
        _cast(raw, typ) if number else side[1] for number, raw, side in zip(numbers, expr[1:], sides)
    )
    if a is None or b is None:
        return ("int" if typ == "datetime" and op == "Sub" else typ), None
    if op in ("Least", "Greatest"):
        return typ, min(a, b) if op == "Least" else max(a, b)
    if typ == "datetime":
        return "int", a - b
    result = {
        "Add": lambda: a + b,
        "Sub": lambda: a - b,
        "Mul": lambda: a * b,
        "Div": lambda: _divide(a, b, typ),
    }[op]()
    return typ, _in_range(result, typ)


def _one(op, typ, values):
    """The value of one aggregation over the non-null values, or None where it is omitted."""
    if op == "Sum":
        if typ in _RANGES:
            return _in_range(sum(values), typ)
        return math.fsum(values) if values else 0
    if op == "CountDistinct":
        return len(set(values))
    if op == "Distinct":
        return [wire(value, typ) for value in sorted(set(values))]
    if not values:
        return None
    if op == "Avg":
        return float(sum(map(Fraction, values)) / len(values))
    return wire({"Min": min, "Max": max}[op](values), typ)


def aggregate(docs, spec, schema):
    """Nulls are ignored; Sum of nothing is 0 and Avg/Min/Max of nothing are omitted."""
    result = {}
    for label, (op, *args) in spec.items():
        if op == "Count":
            result[label] = len(docs)
            continue
        pairs = [evaluate(args[0], doc, schema) for doc in docs]
        typ = pairs[0][0] if pairs else None
        value = _one(op, typ, [value for _, value in pairs if value is not None])
        if value is not None:
            result[label] = value
    return result


def group_aggregate(docs, spec, group_by, schema, *, limit=10_000, offset=0):
    """Groups sorted by key, nulls first; ForEachUnique puts a document in one group per distinct
    element (none for an empty array, the null group for a missing array)."""
    fields = [
        (entry, entry) if isinstance(entry, str) else next(iter(entry.items())) for entry in group_by
    ]
    groups, types = {}, {}
    for doc in docs:
        choices = []
        for alias, expr in fields:
            explode = isinstance(expr, list) and expr[0] == "ForEachUnique"
            typ, value = evaluate(expr[1] if explode else expr, doc, schema)
            types[alias] = typ.removeprefix("[]") if explode else typ
            choices.append(set(value) if explode and value is not None else {value})
        for key in product(*choices):
            groups.setdefault(key, []).append(doc)
    ordered = sorted(groups, key=lambda key: [(value is not None, value) for value in key])
    page = ordered[offset : offset + limit]
    result = [
        {alias: wire(value, types[alias]) for (alias, _), value in zip(fields, key)}
        | aggregate(groups[key], spec, schema)
        for key in page
    ]
    for key in set(ordered) - set(page):
        try:
            aggregate(groups[key], spec, schema)
        except Rejected as error:
            raise Ambiguous("only a group outside the page has an invalid value") from error
    return result
