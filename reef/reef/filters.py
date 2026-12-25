"""Compile the public filter expression format into row predicates."""

import math
import operator
import re
from datetime import UTC, datetime
from functools import lru_cache

from . import deadline
from .config import index_settings
from .schema import _scalar, is_vector_type, parse_datetime, type_of
from .text import tokenize, tokenize_query

_COMPARISONS = {"Lt": operator.lt, "Lte": operator.le, "Gt": operator.gt, "Gte": operator.ge}
_NEGATIONS = {"NotEq", "NotIn", "NotContains", "NotContainsAny", "NotGlob", "NotIGlob"}
_TEXT = {"ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"}
_ARRAY_VALUES = {"In", "ContainsAny"}
_ELEMENT_OPERATORS = {"Contains", "ContainsAny", *("Any" + op for op in _COMPARISONS)}


class UnknownOperator(ValueError):
    pass


def matches(row, expr, schema=None, new=None):
    """Match one row. For repeated evaluation use compile_filter."""
    return compile_filter(expr, schema, allow_ref_new=new is not None)(row, new)


def candidate_safe(expr, schema):
    """Whether a validated query filter can skip rows without hiding a comparison error."""
    if len(expr) == 2:
        if expr[0] == "Not":
            return candidate_safe(expr[1], schema)
        return all(candidate_safe(child, schema) for child in expr[1])
    name, op, value = expr[:3]
    kind = type_of(schema.get(name)) or ""
    # Array comparisons reach a null element only when the earlier elements tie.
    return not (
        op in _COMPARISONS
        and kind.startswith("[]")
        and isinstance(value, (list, tuple))
        and None in value
    )


def compile_filter(expr, schema=None, *, allow_ref_new=True):
    """Return a callable accepting a row and optional conditional write values.

    Under a query deadline the callable checks it periodically, so a scan stops on time.
    """
    return deadline.guard(_compile_filter(expr, schema, allow_ref_new=allow_ref_new))


def _compile_filter(expr, schema, *, allow_ref_new, _depth=0):
    """Compile one filter node; ``_depth`` bounds nesting."""
    if expr is None and _depth == 0:
        return lambda row, new=None: True
    if _depth >= 64 or not isinstance(expr, (list, tuple)) or not expr:
        raise ValueError("Invalid filter expression")
    name = expr[0]
    if not isinstance(name, str) or not name:
        raise ValueError("Expected a filter operator or attribute name")
    if len(expr) == 2:
        if name == "Not":
            child = _compile_filter(expr[1], schema, allow_ref_new=allow_ref_new, _depth=_depth + 1)
            return lambda row, new=None: not child(row, new)
        if name not in {"And", "Or"} or not isinstance(expr[1], (list, tuple)):
            raise ValueError("Invalid logical filter")
        children = [
            _compile_filter(child, schema, allow_ref_new=allow_ref_new, _depth=_depth + 1)
            for child in expr[1]
        ]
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
    typ = field.get("type")
    if op in _TEXT:
        if schema is not None and field.get("full_text_search") in (False, None):
            raise ValueError(f"{name} requires full_text_search")
    elif op == "Regex":
        if typ not in {None, "string"}:
            raise ValueError("Regex requires a string attribute")
        if schema is not None and not field.get("regex"):
            raise ValueError(f"{name} requires regex")
    elif op in {"Fuzzy", "Glob", "IGlob"}:
        if typ not in {None, "string", "[]string"}:
            raise ValueError(f"{op} requires a string or []string attribute")
        if op == "Fuzzy" and schema is not None and not field.get("fuzzy"):
            raise ValueError(f"{name} requires fuzzy")
        if op != "Fuzzy" and not field.get("glob") and not field.get("filterable", True):
            raise ValueError(f"{name} requires glob")
    elif field.get("filterable") is False or typ == "bytes" or is_vector_type(typ):
        raise ValueError(f"{name} is not filterable")

    if isinstance(expected, dict):
        if set(expected) != {"$ref_new"} or not isinstance(expected["$ref_new"], str):
            raise ValueError("Invalid filter value")
        if not allow_ref_new:
            raise ValueError("$ref_new is only valid in a write condition")
        reference = expected["$ref_new"]
        _prepare(op, None, name, field, options, dynamic=True)

        def evaluate(row, new=None):
            if new is None:
                raise ValueError("$ref_new is only valid in a write condition")
            return _prepare(op, new.get(reference), name, field, options)(row.get(name)) != negate

        return evaluate

    test = _prepare(op, expected, name, field, options)
    return lambda row, new=None: test(row.get(name)) != negate


def _equal(left, right):
    if isinstance(left, bool) or isinstance(right, bool):
        return type(left) is type(right) and left == right
    if isinstance(left, (list, tuple)) and isinstance(right, (list, tuple)):
        return len(left) == len(right) and all(_equal(a, b) for a, b in zip(left, right))
    return left == right


def _array(value):
    return value if isinstance(value, (list, tuple)) else ()


def _datetime(value, attribute=None):
    """Milliseconds since the epoch; an error about a string names the attribute, if given."""
    if value is None:
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        dt = parse_datetime(value, attribute)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = dt - datetime(1970, 1, 1, tzinfo=UTC)
        return (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
    raise ValueError("Invalid datetime filter value")


def _prepare(op, expected, name, field, options, dynamic=False):
    """The test of one condition on the value of attribute `name`, before a negation is applied."""
    if not dynamic:
        _validate_literal(expected)
    if op in _ARRAY_VALUES and not dynamic and not isinstance(expected, (list, tuple)):
        raise ValueError(f"{op} requires an array value")
    typ = field.get("type")
    kind = typ.removeprefix("[]") if isinstance(typ, str) else None
    array_field = typ is not None and typ != kind
    if kind is not None and not array_field and op in _ELEMENT_OPERATORS:
        raise ValueError(f"{op} requires an array attribute")

    def convert(value, *, operand=False):
        if kind is None or value is None:
            return value
        if kind == "datetime":
            return _datetime(value, name if operand else None)
        if not operand and kind != "uuid":
            return value
        try:
            return _scalar(value, kind, False)
        except ValueError as exc:
            raise ValueError(f"{exc} for attribute {name!r}") from exc

    def convert_whole(value, *, operand=False):
        if array_field and value is not None:
            if not isinstance(value, (list, tuple)):
                raise ValueError(f"Expected {typ} array")
            return [convert(item, operand=operand) for item in value]
        return convert(value, operand=operand)

    if op == "Eq":
        value = convert_whole(expected, operand=True)
        return lambda actual: _equal(convert_whole(actual), value)
    if op == "Contains":
        value = convert(expected, operand=True)
        return lambda actual: any(_equal(convert(item), value) for item in _array(actual))
    if op in _ARRAY_VALUES:
        values = [convert(value, operand=True) for value in _array(expected)]

        # The type that all operands other than nulls have after convert(). Only an equal value of the
        # same type, or null for null, is equal to one.
        exact = {"string": str, "uuid": str, "int": int, "uint": int, "datetime": int}.get(kind)
        if exact and "in-set" not in index_settings.disabled:
            members = frozenset(values)

            def contains(value):
                actual = convert(value)
                return (actual is None or type(actual) is exact) and actual in members

        else:

            def contains(value):
                actual = convert(value)
                return any(_equal(actual, expected) for expected in values)

        def intersects(actual):
            return any(contains(item) for item in _array(actual))

        if op == "ContainsAny" or array_field:
            return intersects
        if kind is not None:
            return contains
        return lambda actual: (
            intersects(actual) if isinstance(actual, (list, tuple)) else contains(actual)
        )
    cmp = op.removeprefix("Any")
    if cmp in _COMPARISONS:
        normalize = convert_whole if op == cmp else convert
        right = normalize(expected, operand=True)

        def compare(value):
            if value is None or right is None:
                # Missing values sort before every non-null value.
                return _COMPARISONS[cmp](value is not None, right is not None)
            left = normalize(value)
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
    if op in _TEXT:
        return _token_test(op, expected, field.get("full_text_search"), options, dynamic=dynamic)
    if dynamic:
        if op == "Fuzzy":
            _fuzzy_test("", options)
        return None
    if not isinstance(expected, str):
        raise ValueError(f"{op} requires a string")
    # Pattern matches can be slow per value, so they check the query deadline each time.
    if op in {"Glob", "IGlob"}:
        # IGlob ignores case character by character, see _case_key. Lowercasing both sides would change
        # the ranges of the pattern, and a lower case can have two characters or depend on its neighbours.
        pattern = _glob_regex(expected, case_insensitive=op == "IGlob")

        def glob(actual):
            deadline.check()
            return any(pattern.fullmatch(value) is not None for value in _strings(actual))

        return glob
    if op == "Regex":
        pattern = _regex(expected)

        def regex(actual):
            deadline.check()
            return isinstance(actual, str) and pattern.search(actual) is not None

        return regex
    fuzzy = _fuzzy_test(expected, options)

    def fuzzy_checked(actual):
        deadline.check()
        return fuzzy(actual)

    return fuzzy_checked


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


def _case_key(char):
    """What IGlob compares: the lower case if it is one character, where a final sigma is a sigma."""
    lower = char.lower()
    return "σ" if lower == "ς" else lower if len(lower) == 1 else char


@lru_cache(maxsize=1)
def _case_variants():
    """{character: all characters that IGlob takes for the same} for those that have others."""
    groups = {}
    for code in range(0x20000):  # no planes above the first two have letters with case
        char = chr(code)
        key = _case_key(char)
        if key != char:
            groups.setdefault(key, {key}).add(char)
    return {char: frozenset(group) for group in groups.values() for char in group}


def _class_variants(contents):
    """The characters to add to a glob character class so that it ignores case."""
    variants = _case_variants()
    added = set()
    i = 0
    while i < len(contents):
        low = high = contents[i]
        if contents[i + 1 : i + 2] == "-" and i + 2 < len(contents):
            high = contents[i + 2]
            i += 2
        i += 1
        # A wide range is cheaper to go through by the letters that have case.
        if ord(high) - ord(low) < len(variants):
            inside = map(chr, range(ord(low), ord(high) + 1))
        else:
            inside = (char for char in variants if low <= char <= high)
        for char in inside:
            added.update(other for other in variants.get(char, ()) if not low <= other <= high)
    return "".join(sorted(added))


@lru_cache(maxsize=256)
def _glob_regex(pattern, *, case_insensitive=False):
    """Translate glob syntax to an RE2 expression with bounded compilation."""
    if len(pattern) > 1024:
        raise ValueError("Glob pattern exceeds complexity limit")

    def literal(char):
        # Not (?i), which also takes ſ for s; the reference does not.
        same = _case_variants().get(char) if case_insensitive else None
        return f"[{''.join(sorted(same))}]" if same else re.escape(char)

    result = ["(?s)"]
    group = False
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if char == "\\":
            i += 1
            if i == len(pattern):
                raise ValueError("Unterminated glob escape")
            result.append(literal(pattern[i]))
        elif char == "[":
            start = i + 1
            negated = start < len(pattern) and pattern[start] in "!^"
            start += negated
            end = pattern.find("]", start + 1)
            if end < 0:
                raise ValueError("Unterminated glob character class")
            contents = pattern[start:end].replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")
            if contents[0] in "^-":
                contents = "\\" + contents
            if case_insensitive:
                contents = _class_variants(pattern[start:end]) + contents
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
            result.append(literal(char))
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


def _token_test(op, expected, config, options, *, dynamic=False):
    prefix = options.get("last_as_prefix", False)
    if not isinstance(prefix, bool) or set(options) - {"last_as_prefix"}:
        raise ValueError("Invalid token filter options")
    if prefix and op == "ContainsTokenSequence":
        raise ValueError("ContainsTokenSequence does not support last_as_prefix")
    if dynamic:
        return None
    if not isinstance(expected, (str, list)):
        raise ValueError("Expected a string or token array")
    query, prefix_token = tokenize_query(expected, config, last_as_prefix=prefix)
    if not query and prefix_token is None:
        return lambda actual: False

    if op == "ContainsTokenSequence":
        size = len(query)
        pretokenized = isinstance(config, dict) and config.get("tokenizer") == "pre_tokenized_array"

        def contains_sequence(actual):
            parts = (actual,) if pretokenized else _strings(actual)
            for part in parts:
                tokens = tokenize(part, config)
                if any(tokens[start : start + size] == query for start in range(len(tokens) - size + 1)):
                    return True
            return False

        return contains_sequence

    required = set(query)

    def test(actual):
        tokens = set(tokenize(actual, config))
        prefix_match = prefix_token is not None and any(
            token.startswith(prefix_token) for token in tokens
        )
        if op == "ContainsAnyToken":
            return prefix_match or not required.isdisjoint(tokens)
        return required <= tokens and (prefix_token is None or prefix_match)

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
        raise ValueError(
            "Fuzzy requires max_edit_distance thresholds, "
            'for example [{"min_query_chars": 6, "distance": 1}]'
        )
    distance, last_threshold = None, 0
    for threshold in thresholds:
        if not isinstance(threshold, dict) or set(threshold) != {"min_query_chars", "distance"}:
            raise ValueError("Invalid Fuzzy threshold")
        minimum = threshold.get("min_query_chars")
        edits = threshold.get("distance")
        if type(minimum) is not int or type(edits) is not int or not 0 <= edits <= 2:
            raise ValueError("Invalid Fuzzy threshold")
        if minimum < 3 * (edits + 1) or minimum <= last_threshold:
            raise ValueError(
                "Invalid Fuzzy threshold order or minimum: "
                "min_query_chars must be at least 3 times (distance + 1) and increase"
            )
        last_threshold = minimum
        if len(expected) >= minimum:
            distance = edits
    if distance is None:
        return lambda actual: False
    fold = str if sensitive else str.casefold
    query = fold(expected)
    pieces = [""] if "fuzzy-prefilter" in index_settings.disabled else _pieces(query, distance + 1)

    def test(actual):
        for text in map(fold, _strings(actual)):
            if any(piece in text for piece in pieces) and _fuzzy_substring(query, text, distance):
                return True
        return False

    return test


def _pieces(query, count):
    """`query` cut into `count` pieces, one of which any text within `count` - 1 edits contains.

    The pieces do not overlap, so each edit changes at most one of them.
    """
    cuts = [len(query) * i // count for i in range(count + 1)]
    return [query[start:end] for start, end in zip(cuts, cuts[1:])]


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
