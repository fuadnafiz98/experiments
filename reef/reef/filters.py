"""Compile the public filter expression format into row predicates."""

import math
import operator
import re
from datetime import UTC, datetime
from functools import lru_cache
from uuid import UUID

_COMPARISONS = {"Lt": operator.lt, "Lte": operator.le, "Gt": operator.gt, "Gte": operator.ge}
_NEGATIONS = {"NotEq", "NotIn", "NotContains", "NotContainsAny", "NotGlob", "NotIGlob"}
_TEXT = {"ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"}
_ARRAY_VALUES = {"In", "ContainsAny"}


class UnknownOperator(ValueError):
    pass


def matches(row, expr, schema=None, new=None):
    """Match one row. For repeated evaluation use compile_filter."""
    return compile_filter(expr, schema)(row, new)


def compile_filter(expr, schema=None, *, _depth=0):
    """Return a callable accepting a row and optional conditional write values."""
    if expr is None and _depth == 0:
        return lambda row, new=None: True
    if _depth >= 64 or not isinstance(expr, (list, tuple)) or not expr:
        raise ValueError("Invalid filter expression")
    name = expr[0]
    if not isinstance(name, str) or not name:
        raise ValueError("Expected a filter operator or attribute name")
    if len(expr) == 2:
        if name == "Not":
            child = compile_filter(expr[1], schema, _depth=_depth + 1)
            return lambda row, new=None: not child(row, new)
        if name not in {"And", "Or"} or not isinstance(expr[1], (list, tuple)):
            raise ValueError("Invalid logical filter")
        children = [compile_filter(child, schema, _depth=_depth + 1) for child in expr[1]]
        combine = all if name == "And" else any
        return lambda row, new=None: combine(child(row, new) for child in children)
    if len(expr) not in {3, 4} or not isinstance(expr[1], str):
        raise ValueError("Expected [attribute, operator, value, options?]")

    raw_op, expected = expr[1:3]
    negate = raw_op in _NEGATIONS
    op = raw_op[3:] if negate else raw_op
    options = expr[3] if len(expr) == 4 else {}
    if not isinstance(options, dict) or (len(expr) == 4 and op not in _TEXT | {"Fuzzy"}):
        raise ValueError("Invalid filter options")
    field = (schema or {}).get(name, {})
    if isinstance(field, str):
        field = {"type": field}
    if op in _TEXT:
        if schema is not None and field.get("full_text_search") in (False, None):
            raise ValueError(f"{name} requires full_text_search")
    elif op in {"Regex", "Fuzzy"}:
        if schema is not None and not field.get(op.lower(), False):
            raise ValueError(f"{name} requires {op.lower()}")
    elif op in {"Glob", "IGlob"}:
        if field.get("glob") is False or (not field.get("glob") and field.get("filterable") is False):
            raise ValueError(f"{name} requires glob")
    elif field.get("filterable") is False:
        raise ValueError(f"{name} is not filterable")

    if isinstance(expected, dict):
        if set(expected) != {"$ref_new"} or not isinstance(expected["$ref_new"], str):
            raise ValueError("Invalid filter value")
        reference = expected["$ref_new"]
        _prepare(op, None, field, options, dynamic=True)

        def evaluate(row, new=None):
            if new is None:
                raise ValueError("$ref_new is only valid in a write condition")
            return _prepare(op, new.get(reference), field, options)(row.get(name)) != negate

        return evaluate

    test = _prepare(op, expected, field, options)
    return lambda row, new=None: test(row.get(name)) != negate


def _equal(left, right):
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    return left == right


def _array(value):
    return value if isinstance(value, (list, tuple)) else ()


def _datetime(value):
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = dt - datetime(1970, 1, 1, tzinfo=UTC)
        return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
    raise ValueError("Invalid datetime filter value")


def _prepare(op, expected, field, options, dynamic=False):
    if not dynamic:
        _validate_literal(expected)
    if op in _ARRAY_VALUES and not dynamic and not isinstance(expected, (list, tuple)):
        raise ValueError(f"{op} requires an array value")
    typ = field.get("type")
    kind = typ.removeprefix("[]") if isinstance(typ, str) else None

    def convert(value):
        if kind == "uuid" and value is not None:
            if not isinstance(value, str):
                raise ValueError("Invalid UUID filter value")
            return str(UUID(value))
        return _datetime(value) if kind == "datetime" else value

    def convert_whole(value):
        if typ in {"[]datetime", "[]uuid"} and value is not None:
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"Expected {typ} array")
            return [convert(item) for item in value]
        return convert(value)

    if op == "Eq":
        value = convert_whole(expected)
        return lambda actual: _equal(convert_whole(actual), value)
    if op == "In":
        values = [convert_whole(value) for value in _array(expected)]
        return lambda actual: any(_equal(convert_whole(actual), value) for value in values)
    if op == "Contains":
        value = convert(expected)
        return lambda actual: any(_equal(convert(item), value) for item in _array(actual))
    if op == "ContainsAny":
        values = [convert(value) for value in _array(expected)]
        return lambda actual: any(
            _equal(convert(item), value) for item in _array(actual) for value in values
        )
    cmp = op.removeprefix("Any")
    if cmp in _COMPARISONS:
        right = convert(expected)

        def compare(value):
            if value is None or right is None:
                # Missing values sort before every non-null value.
                return _COMPARISONS[cmp](value is not None, right is not None)
            left = convert(value)
            if isinstance(left, bool) != isinstance(right, bool):
                raise ValueError(f"Incompatible values for {op}")
            try:
                return _COMPARISONS[cmp](left, right)
            except TypeError as exc:
                raise ValueError(f"Incompatible values for {op}") from exc

        if op == cmp:
            return compare
        return lambda actual: any(compare(value) for value in _array(actual))

    if op not in _TEXT | {"Glob", "IGlob", "Regex", "Fuzzy"}:
        raise UnknownOperator(f"Unknown operator: {op}")
    if dynamic:
        return None
    if op in _TEXT:
        return _token_test(op, expected, field.get("full_text_search"), options)
    if not isinstance(expected, str):
        raise ValueError(f"{op} requires a string")
    if op in {"Glob", "IGlob"}:
        fold = str.lower if op == "IGlob" else str
        pattern = _glob_regex(fold(expected))
        return lambda actual: any(
            pattern.fullmatch(fold(value)) is not None for value in _strings(actual)
        )
    if op == "Regex":
        pattern = _regex(expected)
        return lambda actual: isinstance(actual, str) and pattern.search(actual) is not None
    return _fuzzy_test(expected, options)


def _strings(actual):
    if isinstance(actual, str):
        return (actual,)
    return (value for value in _array(actual) if isinstance(value, str))


def _validate_literal(value, depth=0):
    if isinstance(value, (list, tuple)) and depth < 8:
        for item in value:
            _validate_literal(item, depth + 1)
    elif value is None or isinstance(value, (str, bool, int)):
        return
    elif isinstance(value, float) and math.isfinite(value):
        return
    else:
        raise ValueError("Invalid filter literal")


@lru_cache(maxsize=256)
def _glob_regex(pattern):
    """Translate glob syntax to an RE2 expression with bounded compilation."""
    if len(pattern) > 1024:
        raise ValueError("Glob pattern exceeds complexity limit")
    result = ["(?s)"]
    group = False
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\":
            i += 1
            if i == len(pattern):
                raise ValueError("Unterminated glob escape")
            result.append(re.escape(pattern[i]))
        elif char == "[":
            start = i + 1
            negated = start < len(pattern) and pattern[start] in "!^"
            start += negated
            end = pattern.find("]", start + 1)
            if end < 0:
                raise ValueError("Unterminated glob character class")
            contents = pattern[start:end].replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
            if contents.startswith("^"):
                contents = "\\" + contents
            result.append("[" + ("^" if negated else "") + contents + "]")
            i = end
        elif char == "{":
            if group:
                raise ValueError("Nested glob alternation")
            group = True
            result.append("(?:")
        elif char == "}":
            if not group:
                raise ValueError("Unexpected glob alternation close")
            group = False
            result.append(")")
        elif char == "," and group:
            result.append("|")
        elif char == "*" and pattern[i : i + 3] == "**/" and (i == 0 or pattern[i - 1] == "/"):
            result.append("(?:.*/)?")
            i += 2
        elif char == "*":
            result.append(".*")
        elif char == "?":
            result.append(".")
        else:
            result.append(re.escape(char))
        i += 1
    if group:
        raise ValueError("Unterminated glob alternation")
    return _regex("".join(result))


@lru_cache(maxsize=256)
def _regex(pattern):
    try:
        import re2
    except ImportError as exc:
        raise ValueError("Regex requires google-re2") from exc
    options = re2.Options()
    options.log_errors = False
    try:
        return re2.compile(pattern, options=options)
    except re2.error as exc:
        raise ValueError("Invalid regular expression") from exc


def _token_test(op, expected, config, options):
    from .ranking import tokenize

    prefix = options.get("last_as_prefix", False)
    if not isinstance(prefix, bool) or set(options) - {"last_as_prefix"}:
        raise ValueError("Invalid token filter options")
    if not isinstance(expected, (str, list)):
        raise ValueError("Expected a string or token array")
    query = tokenize(expected, config)

    def test(actual):
        if not query or actual is None:
            return False
        tokens = tokenize(actual, config)
        last_match = (
            any(token.startswith(query[-1]) for token in tokens) if prefix else query[-1] in tokens
        )
        if op == "ContainsAnyToken":
            return last_match or any(token in tokens for token in query[:-1])
        if op == "ContainsAllTokens":
            return last_match and all(token in tokens for token in query[:-1])
        size = len(query)
        for start in range(len(tokens) - size + 1):
            candidate = tokens[start : start + size]
            if candidate[:-1] == query[:-1] and (
                candidate[-1].startswith(query[-1]) if prefix else candidate[-1] == query[-1]
            ):
                return True
        return False

    return test


def _fuzzy_test(expected, options):
    thresholds = options.get("max_edit_distance")
    sensitive = options.get("case_sensitive", True)
    if (
        not isinstance(thresholds, list)
        or not thresholds
        or not isinstance(sensitive, bool)
        or set(options) - {"case_sensitive", "max_edit_distance"}
    ):
        raise ValueError("Fuzzy requires max_edit_distance thresholds")
    distance, last_threshold = None, 0
    for threshold in thresholds:
        if not isinstance(threshold, dict) or set(threshold) != {"min_query_chars", "distance"}:
            raise ValueError("Invalid Fuzzy threshold")
        minimum = threshold.get("min_query_chars")
        edits = threshold.get("distance")
        if type(minimum) is not int or type(edits) is not int or not 0 <= edits <= 2:
            raise ValueError("Invalid Fuzzy threshold")
        if minimum < 3 * (edits + 1) or minimum <= last_threshold:
            raise ValueError("Invalid Fuzzy threshold order or minimum")
        last_threshold = minimum
        if len(expected) >= minimum:
            distance = edits
    if distance is None:
        return lambda actual: False
    fold = str if sensitive else str.casefold
    query = fold(expected)
    return lambda actual: any(_fuzzy_substring(query, fold(text), distance) for text in _strings(actual))


def _fuzzy_substring(query, text, distance):
    if distance == 0:
        return query in text

    # Myers bit-vector Levenshtein distance, with free leading text so
    # every position is a potential substring start.
    masks = {}
    for idx, char in enumerate(query):
        masks[char] = masks.get(char, 0) | 1 << idx
    high_bit = 1 << (len(query) - 1)
    mask = (1 << len(query)) - 1
    positive, negative, score = mask, 0, len(query)
    for char in text:
        equality = masks.get(char, 0)
        vertical = equality | negative
        horizontal = (((equality & positive) + positive) ^ positive) | equality
        add = negative | ~(horizontal | positive)
        subtract = positive & horizontal
        score += bool(add & high_bit) - bool(subtract & high_bit)
        if score <= distance:
            return True
        add <<= 1
        subtract <<= 1
        positive = (subtract | ~(vertical | add)) & mask
        negative = add & vertical & mask
    return False
