"""Compile typed document expressions for aggregate and group keys."""

import math
import operator
from datetime import UTC, datetime, timedelta

from . import config
from .schema import type_of

NUMERIC = {"int", "uint", "float"}
INTEGER_RANGES = {"int": (-(2**63), 2**63 - 1), "uint": (0, 2**64 - 1)}
_BINARY = {
    "Add": operator.add,
    "Sub": operator.sub,
    "Mul": operator.mul,
    "Div": operator.truediv,
    "Least": min,
    "Greatest": max,
}
_UNITS = ("day", "hour", "minute", "second")
# What the extension "date-units" adds to them.
_LONG_UNITS = {
    "DateTrunc": ("week", "month", "quarter", "year"),
    "DatePart": ("weekday", "month", "year"),
}


def _checked(value, kind):
    if kind == "float":
        if math.isfinite(value):
            return float(value)
    elif INTEGER_RANGES[kind][0] <= value <= INTEGER_RANGES[kind][1]:
        return value
    raise ValueError(f"Aggregate expression overflow for {kind}")


def _convert(value, kind):
    if kind == "float":
        try:
            return _checked(float(value), kind)
        except OverflowError as exc:
            raise ValueError("Aggregate expression overflow for float") from exc
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("Expected a finite aggregate operand")
        fractional, _ = math.modf(value)
        value = int(value) + (1 if fractional >= 0.5 else -1 if fractional <= -0.5 else 0)
    return _checked(value, kind)


def _datetime(value):
    parsed = datetime.fromisoformat(value)
    try:
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("Aggregate datetime is outside the supported range") from exc


def _wire_datetime(value):
    return value.replace(tzinfo=None).isoformat(timespec="milliseconds") + "000000Z"


def _truncated(value, unit):
    """The start of the unit of time that a UTC datetime lies in; a week starts on Monday."""
    smaller = _UNITS[_UNITS.index(unit) + 1 :] if unit in _UNITS else _UNITS[1:]
    value = value.replace(microsecond=0, **dict.fromkeys(smaller, 0))
    if unit == "week":
        return value - timedelta(days=value.weekday())
    if unit == "month":
        return value.replace(day=1)
    if unit == "quarter":
        return value.replace(month=value.month - (value.month - 1) % 3, day=1)
    if unit == "year":
        return value.replace(month=1, day=1)
    return value


def _binary(op, kind, a, b):
    if kind == "datetime":
        a, b = _datetime(a), _datetime(b)
        if op == "Sub":
            duration = a - b
            return (duration.days * 86400 + duration.seconds) * 1000 + duration.microseconds // 1000
        return _wire_datetime(_BINARY[op](a, b))
    if op == "Div":
        if not b:
            raise ValueError("Aggregate expression division by zero")
        if kind != "float":
            quotient = abs(a) // abs(b)
            return _checked(-quotient if (a < 0) != (b < 0) else quotient, kind)
    return _checked(_BINARY[op](a, b), kind)


def compile_expression(expr, schema):
    """Return a result type and row evaluator, counting syntax nodes before evaluation."""
    remaining = 16

    def consume():
        nonlocal remaining
        remaining -= 1
        if remaining < 0:
            raise ValueError("Aggregate expression exceeds 16 nodes")

    def compile_node(node):
        consume()
        if isinstance(node, str):
            if node != "id" and node not in schema:
                raise ValueError(f"Unknown attribute {node!r}")
            return type_of(schema.get(node)), lambda row: row.get(node)
        if not isinstance(node, list) or len(node) != 3 or not isinstance(node[0], str):
            raise ValueError("Invalid aggregate expression")
        op, first, second = node
        if op == "Cast":
            if not isinstance(first, str) or first not in NUMERIC:
                raise ValueError("Cast requires an int, uint, or float target")
            kind, get = compile_node(second)
            if kind not in NUMERIC:
                raise ValueError("Cast requires a numeric expression")

            def cast(row):
                value = get(row)
                return None if value is None else _convert(value, first)

            return first, cast
        if op in ("DateTrunc", "DatePart"):
            units = _UNITS[::-1]
            if "date-units" in config.extensions:
                units += _LONG_UNITS[op]
            if first not in units:
                raise ValueError(
                    f"Invalid date expression unit {first!r}: "
                    f"expected {', '.join(units[:-1])} or {units[-1]}"
                )
            kind, get = compile_node(second)
            if kind != "datetime":
                raise ValueError(f"{op} requires a datetime")

            def date(row):
                value = get(row)
                if value is None:
                    return None
                parsed = _datetime(value)
                if op == "DatePart":
                    return parsed.isoweekday() if first == "weekday" else getattr(parsed, first)
                return _wire_datetime(_truncated(parsed, first))

            return ("uint" if op == "DatePart" else "datetime"), date
        if op not in _BINARY:
            raise ValueError(f"Unknown aggregate operator {op!r}")
        first_literal = type(first) in (int, float)
        second_literal = type(second) in (int, float)
        if first_literal and second_literal:
            raise ValueError("A binary aggregate expression requires a typed operand")

        def literal(value, kind):
            consume()
            if kind not in NUMERIC:
                raise ValueError("A numeric literal requires a numeric operand")
            if kind != "float" and type(value) is float and not value.is_integer():
                raise ValueError(
                    f"A fractional literal requires a float operand; Cast the {kind} operand to float"
                )
            converted = _convert(value, kind)
            return kind, lambda row: converted

        if first_literal:
            b_kind, right = compile_node(second)
            a_kind, left = literal(first, b_kind)
        else:
            a_kind, left = compile_node(first)
            b_kind, right = literal(second, a_kind) if second_literal else compile_node(second)
        if a_kind != b_kind or (
            a_kind not in NUMERIC and not (a_kind == "datetime" and op in {"Sub", "Least", "Greatest"})
        ):
            raise ValueError(f"{op} requires matching numeric types or supported datetime operands")

        def binary(row):
            a, b = left(row), right(row)
            return None if a is None or b is None else _binary(op, a_kind, a, b)

        return ("int" if a_kind == "datetime" and op == "Sub" else a_kind), binary

    return compile_node(expr)
