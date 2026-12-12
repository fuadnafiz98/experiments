"""A JSON Schema validator with @cfworker/json-schema's semantics and error messages.

eve validates plain JSON Schema tool input with ``@cfworker/json-schema`` (vendored into eve's
``compiled/`` directory). This module ports its ``validate``, ``dereference`` and ``Validator``
so a failed check reads exactly as it does in eve: the same ``OutputUnit`` list (``keyword``,
``keywordLocation``, ``instanceLocation``, ``error``), in the same order.

Not ported: ``format`` checks. eve deletes ``format`` from every subschema before it builds a
validator (``tools/json-schema-validator.ts``), so the format table is never consulted.

Python mapping of JavaScript types: ``bool`` is ``boolean`` (never ``number``), ``int`` and
``float`` are ``number``, ``None`` is ``null``, ``list``/``tuple`` are ``array``, ``dict`` is
``object``. Regular expressions use Python's ``re``.
"""

from __future__ import annotations

import re
import urllib.parse
from collections.abc import Mapping
from decimal import Decimal
from typing import Any, TypedDict

from eve_python.protocol.events.json import js_number, js_stringify


class OutputUnit(TypedDict):
    instanceLocation: str
    keyword: str
    keywordLocation: str
    error: str


class ValidationResult(TypedDict):
    valid: bool
    errors: list[OutputUnit]


_SCHEMA_KEYWORD = {
    "additionalItems",
    "unevaluatedItems",
    "items",
    "contains",
    "additionalProperties",
    "unevaluatedProperties",
    "propertyNames",
    "not",
    "if",
    "then",
    "else",
}
_SCHEMA_ARRAY_KEYWORD = {"prefixItems", "items", "allOf", "anyOf", "oneOf"}
_SCHEMA_MAP_KEYWORD = {
    "$defs",
    "definitions",
    "properties",
    "patternProperties",
    "dependentSchemas",
}
_IGNORED_KEYWORD = {
    "id",
    "$id",
    "$ref",
    "$schema",
    "$anchor",
    "$vocabulary",
    "$comment",
    "default",
    "enum",
    "const",
    "required",
    "dependentRequired",
    "type",
    "maximum",
    "minimum",
    "exclusiveMaximum",
    "exclusiveMinimum",
    "multipleOf",
    "maxLength",
    "minLength",
    "pattern",
    "format",
    "maxItems",
    "minItems",
    "uniqueItems",
    "maxProperties",
    "minProperties",
}

_INITIAL_BASE_URI = "https://github.com/cfworker"

# Annotations cfworker stores on schema objects as non-enumerable properties.
_ABSOLUTE_URI = "__absolute_uri__"
_ABSOLUTE_REF = "__absolute_ref__"
_ABSOLUTE_RECURSIVE_REF = "__absolute_recursive_ref__"
_HIDDEN = (_ABSOLUTE_URI, _ABSOLUTE_REF, _ABSOLUTE_RECURSIVE_REF)


class _Notes:
    """The lookup key under which ``dereference`` keeps its per-schema annotations."""


_NOTES: object = _Notes()


def escape_pointer(text: str) -> str:
    return text.replace("~", "~0").replace("/", "~1")


def encode_pointer(text: str) -> str:
    return urllib.parse.quote(escape_pointer(text), safe=";,/?:@&=+$-_.!~*'()").replace("#", "%23")


_URI_CHAR = re.compile(r"^[A-Za-z0-9._~!$&'()*+,;=:@/?-]$")
_PERCENT = re.compile(r"^%[0-9A-Fa-f]{2}$")
_UNRESERVED = re.compile(r"^[A-Za-z0-9._~-]$")


def _normalize_fragment(fragment: str) -> str:
    out = ""
    index = 0
    while index < len(fragment):
        char = fragment[index]
        triple = fragment[index : index + 3]
        if char == "%" and _PERCENT.match(triple):
            decoded = chr(int(triple[1:], 16))
            out += decoded if _UNRESERVED.match(decoded) else triple.upper()
            index += 3
            continue
        out += char if _URI_CHAR.match(char) else urllib.parse.quote(char, safe="")
        index += 1
    return out


class _Url:
    """The parts of WHATWG ``URL`` cfworker uses: resolution and the hash."""

    def __init__(self, href: str) -> None:
        base, _, fragment = href.partition("#")
        self.base = base
        self.hash = f"#{fragment}" if fragment else ""

    @property
    def href(self) -> str:
        return self.base + self.hash


def _resolve(reference: str, base: _Url) -> _Url:
    url = _Url(urllib.parse.urljoin(base.base, reference))
    if url.hash:
        url.hash = "#" + _normalize_fragment(url.hash[1:])
    return url


def _annotation(lookup: Mapping[Any, Any], schema: Mapping[str, Any], key: str) -> str | None:
    notes: dict[int, dict[str, str]] = lookup.get(_NOTES, {})
    found = notes.get(id(schema), {}).get(key)
    return found


def dereference(
    schema: Any,
    lookup: dict[Any, Any] | None = None,
    base_uri: _Url | None = None,
    base_pointer: str = "",
) -> dict[Any, Any]:
    if lookup is None:
        lookup = {}
    if base_uri is None:
        base_uri = _Url(_INITIAL_BASE_URI)
    if isinstance(schema, dict):
        schema_id = schema.get("$id") or schema.get("id")
        if schema_id:
            url = _resolve(schema_id, base_uri)
            if len(url.hash) > 1:
                lookup[url.href] = schema
            else:
                url.hash = ""
                if base_pointer == "":
                    base_uri = url
                else:
                    dereference(schema, lookup, base_uri)
    elif schema is not True and schema is not False:
        return lookup
    uri = base_uri.href + (f"#{base_pointer}" if base_pointer else "")
    if uri in lookup and lookup[uri] is not schema:
        raise ValueError(f'Duplicate schema URI "{uri}".')
    lookup[uri] = schema
    if schema is True or schema is False:
        return lookup
    notes = lookup.setdefault(_NOTES, {}).setdefault(id(schema), {})
    notes.setdefault(_ABSOLUTE_URI, uri)
    if schema.get("$ref") and _ABSOLUTE_REF not in notes:
        notes[_ABSOLUTE_REF] = _resolve(schema["$ref"], base_uri).href
    if schema.get("$recursiveRef") and _ABSOLUTE_RECURSIVE_REF not in notes:
        notes[_ABSOLUTE_RECURSIVE_REF] = _resolve(schema["$recursiveRef"], base_uri).href
    if schema.get("$anchor"):
        lookup[_resolve("#" + schema["$anchor"], base_uri).href] = schema
    for key, sub in schema.items():
        if key in _IGNORED_KEYWORD:
            continue
        pointer = f"{base_pointer}/{encode_pointer(key)}"
        if isinstance(sub, list):
            if key in _SCHEMA_ARRAY_KEYWORD:
                for index, item in enumerate(sub):
                    dereference(item, lookup, base_uri, f"{pointer}/{index}")
        elif key in _SCHEMA_MAP_KEYWORD:
            if isinstance(sub, dict):
                for sub_key, item in sub.items():
                    dereference(item, lookup, base_uri, f"{pointer}/{encode_pointer(sub_key)}")
        else:
            dereference(sub, lookup, base_uri, pointer)
    return lookup


def deep_compare_strict(a: Any, b: Any) -> bool:
    if _js_type(a) != _js_type(b):
        return False
    if isinstance(a, (list, tuple)):
        if not isinstance(b, (list, tuple)) or len(a) != len(b):
            return False
        return all(deep_compare_strict(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, dict):
        if not isinstance(b, dict) or len(a) != len(b):
            return False
        return all(key in b and deep_compare_strict(a[key], b[key]) for key in a)
    return bool(a == b)


def _js_type(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if value is None or isinstance(value, (dict, list, tuple)):
        return "object"
    return type(value).__name__


def _strict_equal(a: Any, b: Any) -> bool:
    """JavaScript ``===`` on primitives (``true !== 1``)."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (dict, list, tuple)) or isinstance(b, (dict, list, tuple)):
        return a is b
    return bool(a == b) and _js_type(a) == _js_type(b)


def ucs2length(text: str) -> int:
    """The number of code points, counting a surrogate pair once (as cfworker does)."""
    return len(text)


def _num(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return js_number(value)
    return str(value)


def _decompose(value: float) -> tuple[int, int]:
    _sign, digits, exponent = Decimal(repr(abs(value))).as_tuple()
    assert isinstance(exponent, int)
    return int("".join(str(d) for d in digits) or "0"), exponent


def _is_multiple_of(value: float, divisor: float) -> bool:
    import math

    if not math.isfinite(value) or not math.isfinite(divisor) or divisor <= 0:
        return False
    n, ne = _decompose(value)
    d, de = _decompose(divisor)
    shift = ne - de
    if shift >= 0:
        return (n * 10**shift) % d == 0
    return n % (d * 10 ** (-shift)) == 0


def _js_regex(source: str) -> re.Pattern[str]:
    return re.compile(source)


def _instance_type(instance: Any) -> str:
    if isinstance(instance, bool):
        return "boolean"
    if isinstance(instance, (int, float)):
        return "number"
    if isinstance(instance, str):
        return "string"
    if instance is None:
        return "null"
    if isinstance(instance, (list, tuple)):
        return "array"
    if isinstance(instance, dict):
        return "object"
    raise TypeError(f'Instances of "{_js_typeof(instance)}" type are not supported.')


def _js_typeof(value: Any) -> str:
    if callable(value):
        return "function"
    return "undefined" if value is None else "object"


def _is_integral(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and value == value and value.is_integer()


class _Evaluated(dict[Any, bool]):
    """cfworker's ``evaluated`` record: ``Object.create(parent)`` reads through to the parent."""

    def __init__(self, parent: _Evaluated | None = None) -> None:
        super().__init__()
        self.parent = parent

    def has(self, key: Any) -> bool:
        node: _Evaluated | None = self
        while node is not None:
            if dict.get(node, key):
                return True
            node = node.parent
        return False

    def own_and_inherited(self) -> dict[Any, bool]:
        chain: list[_Evaluated] = []
        node: _Evaluated | None = self
        while node is not None:
            chain.append(node)
            node = node.parent
        merged: dict[Any, bool] = {}
        for level in reversed(chain):
            merged.update(level)
        return merged


def validate(
    instance: Any,
    schema: Any,
    draft: str = "2019-09",
    lookup: dict[str, Any] | None = None,
    short_circuit: bool = True,
    recursive_anchor: Any = None,
    instance_location: str = "#",
    schema_location: str = "#",
    evaluated: _Evaluated | None = None,
) -> ValidationResult:
    if lookup is None:
        lookup = dereference(schema)
    if evaluated is None:
        evaluated = _Evaluated()
    if schema is True:
        return {"valid": True, "errors": []}
    if schema is False:
        return {
            "valid": False,
            "errors": [
                {
                    "instanceLocation": instance_location,
                    "keyword": "false",
                    "keywordLocation": instance_location,
                    "error": "False boolean schema.",
                }
            ],
        }
    instance_type = _instance_type(instance)
    s = schema
    loc = schema_location
    at = instance_location
    errors: list[OutputUnit] = []

    def unit(keyword: str, keyword_location: str, error: str) -> OutputUnit:
        return {
            "instanceLocation": at,
            "keyword": keyword,
            "keywordLocation": keyword_location,
            "error": error,
        }

    def sub(
        value: Any,
        subschema: Any,
        value_location: str,
        location: str,
        anchor: Any = None,
        record: _Evaluated | None = None,
    ) -> ValidationResult:
        return validate(
            value,
            subschema,
            draft,
            lookup,
            short_circuit,
            anchor,
            value_location,
            location,
            record,
        )

    sub.short_circuit = short_circuit  # type: ignore[attr-defined]
    if s.get("$recursiveAnchor") is True and recursive_anchor is None:
        recursive_anchor = s
    if s.get("$recursiveRef") == "#":
        refs = lookup.get(_annotation(lookup, s, _ABSOLUTE_RECURSIVE_REF) or "")
        target = s if recursive_anchor is None else recursive_anchor
        anchor = refs if recursive_anchor is None else recursive_anchor
        keyword_location = f"{loc}/$recursiveRef"
        result = sub(instance, target, at, keyword_location, anchor, evaluated)
        if not result["valid"]:
            errors.append(unit("$recursiveRef", keyword_location, "A subschema had errors."))
            errors.extend(result["errors"])

    ref = s.get("$ref")
    if ref is not None:
        absolute = _annotation(lookup, s, _ABSOLUTE_REF)
        if (absolute or ref) not in lookup:
            message = f'Unresolved $ref "{ref}".'
            if absolute and absolute != ref:
                message += f'  Absolute URI "{absolute}".'
            known = [key for key in lookup if isinstance(key, str)]
            message += "\nKnown schemas:\n- " + "\n- ".join(known)
            raise ValueError(message)
        target = lookup[absolute or ref]
        keyword_location = f"{loc}/$ref"
        result = sub(instance, target, at, keyword_location, recursive_anchor, evaluated)
        if not result["valid"]:
            errors.append(unit("$ref", keyword_location, "A subschema had errors."))
            errors.extend(result["errors"])
        if draft in ("4", "7"):
            return {"valid": len(errors) == 0, "errors": errors}

    type = s.get("type")
    if isinstance(type, list):
        matched = any(
            instance_type == candidate
            or (candidate == "integer" and instance_type == "number" and _is_integral(instance))
            for candidate in type
        )
        if not matched:
            expected = '", "'.join(str(t) for t in type)
            errors.append(
                unit(
                    "type",
                    f"{loc}/type",
                    f'Instance type "{instance_type}" is invalid. Expected "{expected}".',
                )
            )
    elif type == "integer":
        if instance_type != "number" or not _is_integral(instance):
            errors.append(
                unit(
                    "type",
                    f"{loc}/type",
                    f'Instance type "{instance_type}" is invalid. Expected "{type}".',
                )
            )
    elif type is not None and instance_type != type:
        errors.append(
            unit(
                "type",
                f"{loc}/type",
                f'Instance type "{instance_type}" is invalid. Expected "{type}".',
            )
        )

    if "const" in s:
        const = s["const"]
        same = (
            deep_compare_strict(instance, const)
            if instance_type in ("object", "array")
            else _strict_equal(instance, const)
        )
        if not same:
            errors.append(
                unit("const", f"{loc}/const", f"Instance does not match {js_stringify(const)}.")
            )
    if "enum" in s:
        values = s["enum"]
        same = (
            any(deep_compare_strict(instance, value) for value in values)
            if instance_type in ("object", "array")
            else any(_strict_equal(instance, value) for value in values)
        )
        if not same:
            errors.append(
                unit(
                    "enum",
                    f"{loc}/enum",
                    f"Instance does not match any of {js_stringify(values)}.",
                )
            )
    if "not" in s:
        keyword_location = f"{loc}/not"
        if sub(instance, s["not"], at, keyword_location, recursive_anchor)["valid"]:
            errors.append(unit("not", keyword_location, 'Instance matched "not" schema.'))

    matched_records: list[_Evaluated] = []
    passes_anchor = recursive_anchor if s.get("$recursiveAnchor") is True else None
    if "anyOf" in s:
        keyword_location = f"{loc}/anyOf"
        start = len(errors)
        any_valid = False
        for index, subschema in enumerate(s["anyOf"]):
            record = _Evaluated(evaluated)
            result = sub(
                instance, subschema, at, f"{keyword_location}/{index}", passes_anchor, record
            )
            errors.extend(result["errors"])
            any_valid = any_valid or result["valid"]
            if result["valid"]:
                matched_records.append(record)
        if any_valid:
            del errors[start:]
        else:
            errors.insert(
                start, unit("anyOf", keyword_location, "Instance does not match any subschemas.")
            )
    if "allOf" in s:
        keyword_location = f"{loc}/allOf"
        start = len(errors)
        all_valid = True
        for index, subschema in enumerate(s["allOf"]):
            record = _Evaluated(evaluated)
            result = sub(
                instance, subschema, at, f"{keyword_location}/{index}", passes_anchor, record
            )
            errors.extend(result["errors"])
            all_valid = all_valid and result["valid"]
            if result["valid"]:
                matched_records.append(record)
        if all_valid:
            del errors[start:]
        else:
            errors.insert(
                start,
                unit("allOf", keyword_location, "Instance does not match every subschema."),
            )
    if "oneOf" in s:
        keyword_location = f"{loc}/oneOf"
        start = len(errors)
        matches = 0
        for index, subschema in enumerate(s["oneOf"]):
            record = _Evaluated(evaluated)
            result = sub(
                instance, subschema, at, f"{keyword_location}/{index}", passes_anchor, record
            )
            errors.extend(result["errors"])
            if result["valid"]:
                matched_records.append(record)
                matches += 1
        if matches == 1:
            del errors[start:]
        else:
            errors.insert(
                start,
                unit(
                    "oneOf",
                    keyword_location,
                    f"Instance does not match exactly one subschema ({matches} matches).",
                ),
            )

    if instance_type in ("object", "array"):
        for record in matched_records:
            evaluated.update(dict(record.items()))
    if "if" in s:
        keyword_location = f"{loc}/if"
        conditional = _Evaluated()
        if sub(instance, s["if"], at, keyword_location, recursive_anchor, conditional)["valid"]:
            evaluated.update(dict(conditional.items()))
            if "then" in s:
                result = sub(instance, s["then"], at, f"{loc}/then", recursive_anchor, evaluated)
                if not result["valid"]:
                    errors.append(
                        unit("if", keyword_location, 'Instance does not match "then" schema.')
                    )
                    errors.extend(result["errors"])
        elif "else" in s:
            result = sub(instance, s["else"], at, f"{loc}/else", recursive_anchor, evaluated)
            if not result["valid"]:
                errors.append(
                    unit("if", keyword_location, 'Instance does not match "else" schema.')
                )
                errors.extend(result["errors"])

    if instance_type == "object":
        _validate_object(instance, s, loc, at, errors, evaluated, unit, sub, recursive_anchor)
    elif instance_type == "array":
        _validate_array(instance, s, loc, at, errors, evaluated, unit, sub, recursive_anchor)
    elif instance_type == "number":
        _validate_number(instance, s, loc, errors, unit, draft)
    elif instance_type == "string":
        _validate_string(instance, s, loc, errors, unit)
    return {"valid": len(errors) == 0, "errors": errors}


def _validate_object(
    instance: dict[str, Any],
    s: Mapping[str, Any],
    loc: str,
    at: str,
    errors: list[OutputUnit],
    evaluated: _Evaluated,
    unit: Any,
    sub: Any,
    anchor: Any,
) -> None:
    short_circuit = _short_circuit_of(sub)
    if "required" in s:
        for key in s["required"]:
            if key not in instance:
                errors.append(
                    unit(
                        "required",
                        f"{loc}/required",
                        f'Instance does not have required property "{key}".',
                    )
                )
    keys = list(instance)
    if "minProperties" in s and len(keys) < s["minProperties"]:
        errors.append(
            unit(
                "minProperties",
                f"{loc}/minProperties",
                f"Instance does not have at least {_num(s['minProperties'])} properties.",
            )
        )
    if "maxProperties" in s and len(keys) > s["maxProperties"]:
        errors.append(
            unit(
                "maxProperties",
                f"{loc}/maxProperties",
                f"Instance does not have at least {_num(s['maxProperties'])} properties.",
            )
        )
    if "propertyNames" in s:
        keyword_location = f"{loc}/propertyNames"
        for key in instance:
            result = sub(
                key, s["propertyNames"], f"{at}/{encode_pointer(key)}", keyword_location, anchor
            )
            if not result["valid"]:
                errors.append(
                    unit(
                        "propertyNames",
                        keyword_location,
                        f'Property name "{key}" does not match schema.',
                    )
                )
                errors.extend(result["errors"])
    if "dependentRequired" in s:
        keyword_location = f"{loc}/dependantRequired"
        for key, required in s["dependentRequired"].items():
            if key in instance:
                for dependency in required:
                    if dependency not in instance:
                        errors.append(
                            unit(
                                "dependentRequired",
                                keyword_location,
                                f'Instance has "{key}" but does not have "{dependency}".',
                            )
                        )
    if "dependentSchemas" in s:
        for key, subschema in s["dependentSchemas"].items():
            keyword_location = f"{loc}/dependentSchemas"
            if key in instance:
                result = sub(
                    instance,
                    subschema,
                    at,
                    f"{keyword_location}/{encode_pointer(key)}",
                    anchor,
                    evaluated,
                )
                if not result["valid"]:
                    errors.append(
                        unit(
                            "dependentSchemas",
                            keyword_location,
                            f'Instance has "{key}" but does not match dependant schema.',
                        )
                    )
                    errors.extend(result["errors"])
    if "dependencies" in s:
        keyword_location = f"{loc}/dependencies"
        for key, dependency in s["dependencies"].items():
            if key not in instance:
                continue
            if isinstance(dependency, list):
                for required in dependency:
                    if required not in instance:
                        errors.append(
                            unit(
                                "dependencies",
                                keyword_location,
                                f'Instance has "{key}" but does not have "{required}".',
                            )
                        )
            else:
                result = sub(
                    instance, dependency, at, f"{keyword_location}/{encode_pointer(key)}", anchor
                )
                if not result["valid"]:
                    errors.append(
                        unit(
                            "dependencies",
                            keyword_location,
                            f'Instance has "{key}" but does not match dependant schema.',
                        )
                    )
                    errors.extend(result["errors"])

    this_evaluated: dict[str, bool] = {}
    stop = False
    if "properties" in s:
        keyword_location = f"{loc}/properties"
        for key, subschema in s["properties"].items():
            if key not in instance:
                continue
            result = sub(
                instance[key],
                subschema,
                f"{at}/{encode_pointer(key)}",
                f"{keyword_location}/{encode_pointer(key)}",
                anchor,
            )
            this_evaluated[key] = True
            if result["valid"]:
                evaluated[key] = True
            else:
                stop = short_circuit
                errors.append(
                    unit("properties", keyword_location, f'Property "{key}" does not match schema.')
                )
                errors.extend(result["errors"])
                if stop:
                    break
    if not stop and "patternProperties" in s:
        keyword_location = f"{loc}/patternProperties"
        for pattern, subschema in s["patternProperties"].items():
            regex = _js_regex(pattern)
            for key in instance:
                if not regex.search(key):
                    continue
                result = sub(
                    instance[key],
                    subschema,
                    f"{at}/{encode_pointer(key)}",
                    f"{keyword_location}/{encode_pointer(pattern)}",
                    anchor,
                )
                this_evaluated[key] = True
                if result["valid"]:
                    evaluated[key] = True
                else:
                    stop = short_circuit
                    errors.append(
                        unit(
                            "patternProperties",
                            keyword_location,
                            f'Property "{key}" matches pattern "{pattern}" but does not match '
                            "associated schema.",
                        )
                    )
                    errors.extend(result["errors"])
    if not stop and "additionalProperties" in s:
        keyword_location = f"{loc}/additionalProperties"
        for key in instance:
            if this_evaluated.get(key):
                continue
            result = sub(
                instance[key],
                s["additionalProperties"],
                f"{at}/{encode_pointer(key)}",
                keyword_location,
                anchor,
            )
            if result["valid"]:
                evaluated[key] = True
            else:
                stop = short_circuit
                errors.append(
                    unit(
                        "additionalProperties",
                        keyword_location,
                        f'Property "{key}" does not match additional properties schema.',
                    )
                )
                errors.extend(result["errors"])
    elif not stop and "unevaluatedProperties" in s:
        keyword_location = f"{loc}/unevaluatedProperties"
        for key in instance:
            if evaluated.has(key):
                continue
            result = sub(
                instance[key],
                s["unevaluatedProperties"],
                f"{at}/{encode_pointer(key)}",
                keyword_location,
                anchor,
            )
            if result["valid"]:
                evaluated[key] = True
            else:
                errors.append(
                    unit(
                        "unevaluatedProperties",
                        keyword_location,
                        f'Property "{key}" does not match unevaluated properties schema.',
                    )
                )
                errors.extend(result["errors"])


def _validate_array(
    instance: list[Any] | tuple[Any, ...],
    s: Mapping[str, Any],
    loc: str,
    at: str,
    errors: list[OutputUnit],
    evaluated: _Evaluated,
    unit: Any,
    sub: Any,
    anchor: Any,
) -> None:
    short_circuit = _short_circuit_of(sub)
    length = len(instance)
    if "maxItems" in s and length > s["maxItems"]:
        errors.append(
            unit(
                "maxItems",
                f"{loc}/maxItems",
                f"Array has too many items ({length} > {_num(s['maxItems'])}).",
            )
        )
    if "minItems" in s and length < s["minItems"]:
        errors.append(
            unit(
                "minItems",
                f"{loc}/minItems",
                f"Array has too few items ({length} < {_num(s['minItems'])}).",
            )
        )
    index = 0
    stop = False
    if "prefixItems" in s:
        keyword_location = f"{loc}/prefixItems"
        prefix = s["prefixItems"]
        bound = min(len(prefix), length)
        while index < bound:
            result = sub(
                instance[index],
                prefix[index],
                f"{at}/{index}",
                f"{keyword_location}/{index}",
                anchor,
            )
            evaluated[index] = True
            if not result["valid"]:
                stop = short_circuit
                errors.append(unit("prefixItems", keyword_location, "Items did not match schema."))
                errors.extend(result["errors"])
                if stop:
                    break
            index += 1
    if "items" in s:
        keyword_location = f"{loc}/items"
        items = s["items"]
        if isinstance(items, list):
            bound = min(len(items), length)
            while index < bound:
                result = sub(
                    instance[index],
                    items[index],
                    f"{at}/{index}",
                    f"{keyword_location}/{index}",
                    anchor,
                )
                evaluated[index] = True
                if not result["valid"]:
                    stop = short_circuit
                    errors.append(unit("items", keyword_location, "Items did not match schema."))
                    errors.extend(result["errors"])
                    if stop:
                        break
                index += 1
        else:
            while index < length:
                result = sub(instance[index], items, f"{at}/{index}", keyword_location, anchor)
                evaluated[index] = True
                if not result["valid"]:
                    stop = short_circuit
                    errors.append(unit("items", keyword_location, "Items did not match schema."))
                    errors.extend(result["errors"])
                    if stop:
                        break
                index += 1
        if not stop and "additionalItems" in s:
            keyword_location = f"{loc}/additionalItems"
            while index < length:
                result = sub(
                    instance[index], s["additionalItems"], f"{at}/{index}", keyword_location, anchor
                )
                evaluated[index] = True
                if not result["valid"]:
                    stop = short_circuit
                    errors.append(
                        unit(
                            "additionalItems",
                            keyword_location,
                            "Items did not match additional items schema.",
                        )
                    )
                    errors.extend(result["errors"])
                index += 1
    if "contains" in s:
        min_contains = s.get("minContains")
        max_contains = s.get("maxContains")
        if length == 0 and min_contains is None:
            errors.append(
                unit(
                    "contains",
                    f"{loc}/contains",
                    "Array is empty. It must contain at least one item matching the schema.",
                )
            )
        elif min_contains is not None and length < min_contains:
            errors.append(
                unit(
                    "minContains",
                    f"{loc}/minContains",
                    f"Array has less items ({length}) than minContains ({_num(min_contains)}).",
                )
            )
        else:
            keyword_location = f"{loc}/contains"
            start = len(errors)
            found = 0
            for position in range(length):
                result = sub(
                    instance[position], s["contains"], f"{at}/{position}", keyword_location, anchor
                )
                if result["valid"]:
                    evaluated[position] = True
                    found += 1
                else:
                    errors.extend(result["errors"])
            if found >= (min_contains or 0):
                del errors[start:]
            if min_contains is None and found == 0:
                errors.insert(
                    start,
                    unit(
                        "contains", keyword_location, "Array does not contain item matching schema."
                    ),
                )
            elif min_contains is not None and found < min_contains:
                errors.append(
                    unit(
                        "minContains",
                        f"{loc}/minContains",
                        f"Array must contain at least {_num(min_contains)} items matching schema. "
                        f"Only {found} items were found.",
                    )
                )
            elif max_contains is not None and found > max_contains:
                errors.append(
                    unit(
                        "maxContains",
                        f"{loc}/maxContains",
                        f"Array may contain at most {_num(max_contains)} items matching schema. "
                        f"{found} items were found.",
                    )
                )
    if not stop and "unevaluatedItems" in s:
        keyword_location = f"{loc}/unevaluatedItems"
        while index < length:
            if evaluated.has(index):
                index += 1
                continue
            result = sub(
                instance[index], s["unevaluatedItems"], f"{at}/{index}", keyword_location, anchor
            )
            evaluated[index] = True
            if not result["valid"]:
                errors.append(
                    unit(
                        "unevaluatedItems",
                        keyword_location,
                        "Items did not match unevaluated items schema.",
                    )
                )
                errors.extend(result["errors"])
            index += 1
    if s.get("uniqueItems"):
        for i in range(length):
            first = instance[i]
            duplicate = next(
                (
                    j
                    for j in range(length)
                    if i != j
                    and (
                        _strict_equal(first, instance[j])
                        or (
                            isinstance(first, (dict, list, tuple))
                            and deep_compare_strict(first, instance[j])
                        )
                    )
                ),
                None,
            )
            if duplicate is not None:
                errors.append(
                    unit(
                        "uniqueItems",
                        f"{loc}/uniqueItems",
                        f"Duplicate items at indexes {i} and {duplicate}.",
                    )
                )
                break


def _validate_number(
    instance: float,
    s: Mapping[str, Any],
    loc: str,
    errors: list[OutputUnit],
    unit: Any,
    draft: str,
) -> None:
    n = _num(instance)
    minimum = s.get("minimum")
    maximum = s.get("maximum")
    exclusive_minimum = s.get("exclusiveMinimum")
    exclusive_maximum = s.get("exclusiveMaximum")
    if draft == "4":
        if minimum is not None and (
            (exclusive_minimum is True and instance <= minimum) or instance < minimum
        ):
            between = "or equal to " if exclusive_minimum else ""
            errors.append(
                unit("minimum", f"{loc}/minimum", f"{n} is less than {between} {_num(minimum)}.")
            )
        if maximum is not None and (
            (exclusive_maximum is True and instance >= maximum) or instance > maximum
        ):
            between = "or equal to " if exclusive_maximum else ""
            errors.append(
                unit("maximum", f"{loc}/maximum", f"{n} is greater than {between} {_num(maximum)}.")
            )
    else:
        if minimum is not None and instance < minimum:
            errors.append(unit("minimum", f"{loc}/minimum", f"{n} is less than {_num(minimum)}."))
        if maximum is not None and instance > maximum:
            errors.append(
                unit("maximum", f"{loc}/maximum", f"{n} is greater than {_num(maximum)}.")
            )
        if exclusive_minimum is not None and instance <= exclusive_minimum:
            errors.append(
                unit(
                    "exclusiveMinimum",
                    f"{loc}/exclusiveMinimum",
                    f"{n} is less than {_num(exclusive_minimum)}.",
                )
            )
        if exclusive_maximum is not None and instance >= exclusive_maximum:
            errors.append(
                unit(
                    "exclusiveMaximum",
                    f"{loc}/exclusiveMaximum",
                    f"{n} is greater than or equal to {_num(exclusive_maximum)}.",
                )
            )
    if "multipleOf" in s and not _is_multiple_of(instance, s["multipleOf"]):
        errors.append(
            unit(
                "multipleOf",
                f"{loc}/multipleOf",
                f"{n} is not a multiple of {_num(s['multipleOf'])}.",
            )
        )


def _validate_string(
    instance: str, s: Mapping[str, Any], loc: str, errors: list[OutputUnit], unit: Any
) -> None:
    min_length = s.get("minLength")
    max_length = s.get("maxLength")
    length = 0 if min_length is None and max_length is None else ucs2length(instance)
    if min_length is not None and length < min_length:
        errors.append(
            unit(
                "minLength",
                f"{loc}/minLength",
                f"String is too short ({length} < {_num(min_length)}).",
            )
        )
    if max_length is not None and length > max_length:
        errors.append(
            unit(
                "maxLength",
                f"{loc}/maxLength",
                f"String is too long ({length} > {_num(max_length)}).",
            )
        )
    if "pattern" in s and not _js_regex(s["pattern"]).search(instance):
        errors.append(unit("pattern", f"{loc}/pattern", "String does not match pattern."))


def _short_circuit_of(sub: Any) -> bool:
    return bool(getattr(sub, "short_circuit", True))


class Validator:
    def __init__(self, schema: Any, draft: str = "2019-09", short_circuit: bool = True) -> None:
        self.schema = schema
        self.draft = draft
        self.short_circuit = short_circuit
        self.lookup = dereference(schema)

    def validate(self, instance: Any) -> ValidationResult:
        return validate(instance, self.schema, self.draft, self.lookup, self.short_circuit)
