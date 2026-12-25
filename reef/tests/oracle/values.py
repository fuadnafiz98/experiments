"""Interpret written attribute values the way the API reference documents their storage."""

import re
from datetime import date, timedelta
from uuid import UUID

_ISO = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d+))?)?)?(Z|[+-]\d{2}:\d{2})?"
)


class Ambiguous(Exception):
    """Raised where the reference does not pin down the semantics of an input."""


class Rejected(Exception):
    """Raised where the reference answers a request with HTTP 400."""


def kind(schema, name):
    if name == "id":
        entry = schema.get("id", "uint")
    else:
        entry = schema.get(name)
    return entry.get("type") if isinstance(entry, dict) else entry


def datetime_ms(text):
    """Return milliseconds since the epoch; a missing zone means UTC and sub-ms digits are dropped."""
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


def datetime_text(ms):
    """Return the wire form of a datetime: UTC with nine fractional digits."""
    days, rest = divmod(ms, 86_400_000)
    seconds, thousandths = divmod(rest, 1000)
    clock = f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}.{thousandths:03}000000Z"
    return f"{(date(1970, 1, 1) + timedelta(days=days)).isoformat()}T{clock}"


def wire(value, typ):
    """Return what a response shows for a comparable value."""
    return datetime_text(value) if typ == "datetime" and value is not None else value


def scalar(value, typ):
    """Return the comparable form of one non-null scalar of the given attribute type."""
    if typ == "datetime":
        return datetime_ms(value)
    if typ == "float":
        return float(value)
    if typ == "uuid":
        return str(UUID(value))
    return value


def comparable(value, typ):
    if value is None:
        return None
    if typ and typ.startswith("[]"):
        return [scalar(item, typ[2:]) for item in value]
    return scalar(value, typ)
