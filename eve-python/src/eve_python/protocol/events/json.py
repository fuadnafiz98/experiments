"""JSON value types, and JSON text as JavaScript's ``JSON.stringify`` writes it.

Port of ``protocol/session-events/json.ts`` (upstream-eve/packages/eve/src). ``js_stringify``
is ours: eve writes stream lines with ``JSON.stringify``, which formats numbers differently from
Python (``1`` for ``1.0``, ``1e-7`` for ``1e-07``, ``0.00001`` for ``1e-05``). With it, a line we
write is byte-equal to the line eve writes for the same value.
"""

import json
import math
from decimal import Decimal
from typing import Any, TypeGuard

type JsonPrimitive = bool | int | float | str | None
type JsonArray = list[JsonValue]
type JsonObject = dict[str, JsonValue]
type JsonValue = JsonArray | JsonObject | JsonPrimitive


def is_object(value: object) -> TypeGuard[dict[str, Any]]:
    """True for a JSON object: a dict, not a list or null."""
    return isinstance(value, dict)


_dumps = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode


def js_number(value: float) -> str:
    """Formats a float as JavaScript's ``Number.prototype.toString`` does."""
    if not math.isfinite(value):
        return "null"
    if value == 0:
        return "0"
    sign, digits_tuple, exponent = Decimal(repr(value)).as_tuple()
    digits = "".join(str(d) for d in digits_tuple).rstrip("0") or "0"
    assert isinstance(exponent, int)
    k = len(digits)
    # value = 0.digits * 10**n, as in ECMA-262 Number::toString.
    n = exponent + len(digits_tuple)
    prefix = "-" if sign else ""
    if k <= n <= 21:
        body = digits + "0" * (n - k)
    elif 0 < n <= 21:
        body = f"{digits[:n]}.{digits[n:]}"
    elif -6 < n <= 0:
        body = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        mantissa = digits if k == 1 else f"{digits[0]}.{digits[1:]}"
        body = f"{mantissa}e{'+' if e >= 0 else '-'}{abs(e)}"
    return prefix + body


def _has_float(value: object) -> bool:
    if isinstance(value, float):
        return True
    if isinstance(value, dict):
        return any(_has_float(v) for v in value.values())
    if isinstance(value, list | tuple):
        return any(_has_float(v) for v in value)
    return False


def _stringify(value: object) -> str:
    if isinstance(value, float):
        return js_number(value)
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(f"{_dumps(str(k))}:{_stringify(v)}" for k, v in value.items())
            + "}"
        )
    if isinstance(value, list | tuple):
        return "[" + ",".join(_stringify(v) for v in value) + "]"
    return _dumps(value)


def js_stringify(value: object) -> str:
    """``JSON.stringify(value)``: compact, non-ASCII kept, numbers formatted as JavaScript does."""
    if _has_float(value):
        return _stringify(value)
    return _dumps(value)


def js_length(text: str) -> int:
    """A string's ``length`` in JavaScript: its UTF-16 code units."""
    return len(text) + sum(1 for ch in text if ord(ch) > 0xFFFF)
