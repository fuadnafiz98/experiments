"""A small validator for the protocol's JSON shapes, in place of eve's zod schemas.

eve validates its event payloads and HTTP bodies with zod (`#compiled/zod`). This module
implements the subset those schemas use, with zod's semantics:

- an object schema accepts unknown keys and drops them from the parsed value (zod's default
  ``z.object``); ``strict=True`` rejects them (``z.strictObject``);
- an optional field may be absent, never ``null``; ``Nullable`` accepts ``null``;
- numbers must be finite; ``Num(integer=True)`` accepts safe integers, including ``1.0``;
- ``bool`` is never a number, although it is an ``int`` in Python;
- a union returns the first member that parses.

Error text follows ``z.prettifyError``: one ``✖ message`` line per issue, followed by
``  → at path`` when the issue has a path.

Plain data and pure functions only. Not on the hot path: the engine builds events with the
builders in :mod:`eve_python.protocol.events`, and schema checks are for tests and for the
optional ``validate`` hook of the stream checker.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, NamedTuple, get_args, get_origin, get_type_hints

MAX_SAFE_INTEGER = 2**53 - 1

PathItem = str | int


class Issue(NamedTuple):
    path: tuple[PathItem, ...]
    message: str


class SchemaError(ValueError):
    """Raised by :meth:`Schema.parse` when a value does not match."""

    def __init__(self, issues: Sequence[Issue]) -> None:
        self.issues = list(issues)
        super().__init__(prettify(self.issues))


def _received(value: object) -> str:
    if value is _MISSING:
        return "undefined"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int | float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list | tuple):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__


def _format_path(path: Sequence[PathItem]) -> str:
    out = ""
    for item in path:
        if isinstance(item, int):
            out += f"[{item}]"
        elif item.isidentifier():
            out += f".{item}" if out else item
        else:
            out += f"[{item!r}]"
    return out


def prettify(issues: Sequence[Issue]) -> str:
    """Formats issues as ``z.prettifyError`` does."""
    lines: list[str] = []
    for issue in issues:
        lines.append(f"✖ {issue.message}")
        if issue.path:
            lines.append(f"  → at {_format_path(issue.path)}")
    return "\n".join(lines)


class _Missing:
    def __repr__(self) -> str:
        return "<missing>"


_MISSING: Any = _Missing()


class Schema:
    """Base class. Subclasses implement :meth:`_check`."""

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        raise NotImplementedError

    def parse(self, value: Any) -> Any:
        """Returns the parsed value (unknown object keys dropped), or raises SchemaError."""
        issues: list[Issue] = []
        parsed = self._check(value, (), issues)
        if issues:
            raise SchemaError(issues)
        return parsed

    def issues(self, value: Any) -> list[Issue]:
        found: list[Issue] = []
        self._check(value, (), found)
        return found

    def is_valid(self, value: Any) -> bool:
        return not self.issues(value)

    def optional(self) -> "Optional":
        return Optional(self)

    def nullable(self) -> "Nullable":
        return Nullable(self)


@dataclass(frozen=True)
class Optional(Schema):
    """A field that may be absent. Only meaningful as a field of :class:`Obj`."""

    inner: Schema

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if value is _MISSING:
            return _MISSING
        return self.inner._check(value, path, issues)


@dataclass(frozen=True)
class Nullable(Schema):
    inner: Schema

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if value is None:
            return None
        return self.inner._check(value, path, issues)


@dataclass(frozen=True)
class Str(Schema):
    min_length: int = 0

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if not isinstance(value, str):
            issues.append(
                Issue(path, f"Invalid input: expected string, received {_received(value)}")
            )
            return value
        if len(value) < self.min_length:
            issues.append(
                Issue(path, f"Too small: expected string to have >={self.min_length} characters")
            )
        return value


@dataclass(frozen=True)
class Num(Schema):
    integer: bool = False
    nonnegative: bool = False

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if isinstance(value, bool) or not isinstance(value, int | float):
            issues.append(
                Issue(path, f"Invalid input: expected number, received {_received(value)}")
            )
            return value
        if isinstance(value, float) and not math.isfinite(value):
            issues.append(Issue(path, "Invalid input: expected number, received number"))
            return value
        if self.integer and (
            (isinstance(value, float) and not value.is_integer()) or abs(value) > MAX_SAFE_INTEGER
        ):
            issues.append(Issue(path, "Invalid input: expected int, received number"))
            return value
        if self.nonnegative and value < 0:
            issues.append(Issue(path, "Too small: expected number to be >=0"))
        return value


@dataclass(frozen=True)
class Bool(Schema):
    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if not isinstance(value, bool):
            issues.append(
                Issue(path, f"Invalid input: expected boolean, received {_received(value)}")
            )
        return value


class Lit(Schema):
    """One of a fixed set of JSON primitives (``z.literal`` or ``z.enum``)."""

    def __init__(self, *values: object) -> None:
        self.values = values

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        for allowed in self.values:
            if value == allowed and type(value) is type(allowed):
                return value
        if len(self.values) == 1:
            issues.append(Issue(path, f"Invalid input: expected {_js(self.values[0])}"))
        else:
            options = "|".join(_js(v) for v in self.values)
            issues.append(Issue(path, f"Invalid option: expected one of {options}"))
        return value


def _js(value: object) -> str:
    if isinstance(value, str):
        return f'"{value}"'
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    return str(value)


@dataclass(frozen=True)
class Never(Schema):
    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        issues.append(Issue(path, f"Invalid input: expected never, received {_received(value)}"))
        return value


@dataclass(frozen=True)
class Arr(Schema):
    item: Schema

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if not isinstance(value, list | tuple):
            issues.append(
                Issue(path, f"Invalid input: expected array, received {_received(value)}")
            )
            return value
        return [self.item._check(entry, (*path, i), issues) for i, entry in enumerate(value)]


@dataclass(frozen=True)
class Record(Schema):
    """``z.record(z.string(), value)``."""

    value: Schema

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if not isinstance(value, dict):
            issues.append(
                Issue(path, f"Invalid input: expected record, received {_received(value)}")
            )
            return value
        return {key: self.value._check(entry, (*path, key), issues) for key, entry in value.items()}


@dataclass(frozen=True)
class Obj(Schema):
    fields: Mapping[str, Schema]
    strict: bool = False

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if not isinstance(value, dict):
            issues.append(
                Issue(path, f"Invalid input: expected object, received {_received(value)}")
            )
            return value
        out: dict[str, Any] = {}
        for key, schema in self.fields.items():
            raw = value.get(key, _MISSING)
            if raw is _MISSING and not isinstance(schema, Optional):
                issues.append(
                    Issue(
                        (*path, key),
                        f"Invalid input: expected {_expected(schema)}, received undefined",
                    )
                )
                continue
            parsed = schema._check(raw, (*path, key), issues)
            if parsed is not _MISSING:
                out[key] = parsed
        if self.strict:
            unknown = [key for key in value if key not in self.fields]
            if unknown:
                keys = ", ".join(f'"{key}"' for key in unknown)
                label = "key" if len(unknown) == 1 else "keys"
                issues.append(Issue(path, f"Unrecognized {label}: {keys}"))
        return out

    @property
    def required_keys(self) -> frozenset[str]:
        return frozenset(k for k, s in self.fields.items() if not isinstance(s, Optional))

    @property
    def optional_keys(self) -> frozenset[str]:
        return frozenset(k for k, s in self.fields.items() if isinstance(s, Optional))

    def extend(self, **fields: Schema) -> "Obj":
        return Obj({**self.fields, **fields}, self.strict)

    def omit(self, *keys: str) -> "Obj":
        return Obj({k: s for k, s in self.fields.items() if k not in keys}, self.strict)


def _expected(schema: Schema) -> str:
    if isinstance(schema, Str):
        return "string"
    if isinstance(schema, Num):
        return "number"
    if isinstance(schema, Bool):
        return "boolean"
    if isinstance(schema, Arr):
        return "array"
    if isinstance(schema, Obj | Record):
        return "object"
    if isinstance(schema, Nullable):
        return _expected(schema.inner)
    return "nonoptional"


class Union(Schema):
    def __init__(self, *options: Schema) -> None:
        self.options = options

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        for option in self.options:
            found: list[Issue] = []
            parsed = option._check(value, path, found)
            if not found:
                return parsed
        issues.append(Issue(path, "Invalid input"))
        return value


@dataclass(frozen=True)
class Lazy(Schema):
    get: Callable[[], Schema] = field(repr=False)

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        return self.get()._check(value, path, issues)


@dataclass(frozen=True)
class JsonValue(Schema):
    """Any JSON value: null, boolean, finite number, string, array, or string-keyed object."""

    def _check(self, value: Any, path: tuple[PathItem, ...], issues: list[Issue]) -> Any:
        if value is None or isinstance(value, bool | str):
            return value
        if isinstance(value, int | float):
            if isinstance(value, float) and not math.isfinite(value):
                issues.append(Issue(path, "Invalid input"))
            return value
        if isinstance(value, list | tuple):
            return [self._check(entry, (*path, i), issues) for i, entry in enumerate(value)]
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for key, entry in value.items():
                if not isinstance(key, str):
                    issues.append(Issue((*path, str(key)), "Invalid input"))
                    continue
                out[key] = self._check(entry, (*path, key), issues)
            return out
        issues.append(Issue(path, "Invalid input"))
        return value


class Drift(TypeError):
    """A schema that no longer matches the TypedDict it validates (eve's ``conforming``)."""


def conforming[TSchema: Obj](typed: type, schema: TSchema) -> TSchema:
    """Checks that an object schema parses to exactly a TypedDict, and returns the schema.

    The port of eve's compile-time ``conforming<T>()(schema)`` (session-events/common.ts). It
    raises :class:`Drift` when the schema has a field the type lacks, lacks a field the type has,
    marks a field optional that the type requires or the reverse, or allows fewer literal values
    than the type.
    """
    hints = get_type_hints(typed, include_extras=True)
    required: frozenset[str] = getattr(typed, "__required_keys__", frozenset())
    optional: frozenset[str] = getattr(typed, "__optional_keys__", frozenset())
    keys = required | optional
    schema_keys = frozenset(schema.fields)
    if keys - schema_keys:
        raise Drift(f"{typed.__name__}: missing from schema: {sorted(keys - schema_keys)}")
    if schema_keys - keys:
        raise Drift(f"{typed.__name__}: missing from type: {sorted(schema_keys - keys)}")
    if required != schema.required_keys:
        raise Drift(
            f"{typed.__name__}: schema rejects some values: required in type "
            f"{sorted(required)}, required in schema {sorted(schema.required_keys)}"
        )
    for key, hint in hints.items():
        allowed = _literal_values(hint)
        field_schema = schema.fields[key]
        if isinstance(field_schema, Optional):
            field_schema = field_schema.inner
        if allowed is not None and isinstance(field_schema, Lit):
            if set(allowed) - set(field_schema.values):
                raise Drift(f"{typed.__name__}.{key}: schema rejects some values: {allowed}")
    return schema


def _literal_values(hint: object) -> tuple[object, ...] | None:
    from typing import Literal, NotRequired, Required

    while get_origin(hint) in (NotRequired, Required):
        hint = get_args(hint)[0]
    if get_origin(hint) is Literal:
        return get_args(hint)
    return None
