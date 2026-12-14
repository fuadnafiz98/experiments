"""Interpret written attribute values the way the API reference documents their storage."""

import re
from datetime import date

_ISO = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?)?(Z|[+-]\d{2}:\d{2})?"
)


class Ambiguous(Exception):
    """The reference does not pin down the semantics of this input."""


def kind(schema, name):
    if name == "id":
        entry = schema.get("id", "uint")
    else:
        entry = schema.get(name)
    return entry.get("type") if isinstance(entry, dict) else entry


def datetime_ms(text):
    """Milliseconds since the epoch, UTC; a missing zone means UTC and sub-ms digits are dropped."""
    match = _ISO.fullmatch(text)
    if match is None:
        raise ValueError(f"not an ISO 8601 datetime: {text!r}")
    year, month, day, hour, minute, second, fraction, zone = match.groups()
    offset = 0
    if zone and zone != "Z":
        offset = (1 if zone[0] == "+" else -1) * (int(zone[1:3]) * 60 + int(zone[4:6]))
    days = (date(int(year), int(month), int(day)) - date(1970, 1, 1)).days
    minutes = (days * 24 + int(hour or 0)) * 60 + int(minute or 0) - offset
    return (minutes * 60 + int(second or 0)) * 1000 + int((fraction or "0")[:3].ljust(3, "0"))


def scalar(value, typ):
    """Comparable form of one non-null scalar of the given attribute type."""
    if typ == "datetime":
        return datetime_ms(value)
    if typ == "float":
        return float(value)
    return value


def comparable(value, typ):
    if value is None:
        return None
    if typ and typ.startswith("[]"):
        return [scalar(item, typ[2:]) for item in value]
    return scalar(value, typ)
