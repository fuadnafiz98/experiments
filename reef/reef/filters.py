"""Compile the public filter expression format into row predicates."""

import math
import operator
import re
from bisect import bisect_left, bisect_right
from datetime import UTC, datetime
from functools import lru_cache

from . import deadline
from .cjk import COMPOUND_TOKENIZERS
from .config import index_settings
from .schema import (
    _scalar,
    is_vector_type,
    parse_datetime,
    plain_uuids,
    type_of,
    untyped_attributes,
)
from .text import analyze, phrase_spans, tokenize, tokenize_phrase, tokenize_query

_COMPARISONS = {"Lt": operator.lt, "Lte": operator.le, "Gt": operator.gt, "Gte": operator.ge}
_NEGATIONS = {"NotEq", "NotIn", "NotContains", "NotContainsAny", "NotGlob", "NotIGlob"}
_TEXT = {"ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"}
_ARRAY_VALUES = {"In", "ContainsAny"}
MAX_FILTER_NESTING = 64
_ELEMENT_OPERATORS = {"Contains", "ContainsAny", *("Any" + op for op in _COMPARISONS)}


class UnknownOperator(ValueError):
    pass


def matches(row, expr, schema=None, new=None):
    """Match one row. For repeated evaluation use compile_filter."""
    return compile_filter(expr, schema, allow_ref_new=new is not None)(row, new)


def candidate_safe(expr, schema):
    """Whether a validated query filter can skip rows without hiding a comparison error.

    An empty array of an attribute without a type compares with null and with arrays only.
    """
    if len(expr) == 2:
        if expr[0] == "Not":
            return candidate_safe(expr[1], schema)
        return all(candidate_safe(child, schema) for child in expr[1])
    name, op, value = expr[:3]
    if op in _COMPARISONS and name in untyped_attributes(schema):
        return value is None or isinstance(value, (list, tuple))
    kind = type_of(schema.get(name)) or ""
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
    """Compile one filter node inside ``_depth`` logical operators."""
    deadline.check()
    if expr is None and _depth == 0:
        return lambda row, new=None: True
    if _depth > MAX_FILTER_NESTING:
        raise ValueError(f"Filter is nested more than {MAX_FILTER_NESTING} levels deep")
    if not isinstance(expr, (list, tuple)) or not expr:
        raise ValueError("Invalid filter expression")
    name = expr[0]
    if not isinstance(name, str) or not name:
        raise ValueError("Expected a filter operator or attribute name")
    if len(expr) == 2:
        if name == "Not":
            child = _compile_filter(expr[1], schema, allow_ref_new=allow_ref_new, _depth=_depth + 1)
            return lambda row, new=None: not child(row, new)
        if name not in {"And", "Or"} or not isinstance(expr[1], (list, tuple)):
            raise ValueError(
                f"Invalid filter that begins with {name!r}: expected [attribute, operator, value], "
                "['And' or 'Or', filters] or ['Not', filter]"
            )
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


def _plain_operands(values, kind):
    """Whether a list holds only integers or UUIDs of the attribute's type, written as Reef stores them."""
    types = set(map(type, values))
    if types == {int} and kind in ("int", "uint"):
        least, most = (0, 2**64) if kind == "uint" else (-(2**63), 2**63)
        return least <= min(values) and max(values) < most
    return types == {str} and kind == "uuid" and plain_uuids(values)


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
        values = _array(expected)
        if not _plain_operands(values, kind):
            values = [convert(value, operand=True) for value in values]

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
            """Whether a value stands in the given relation to the operand.

            A missing value sorts before every other one.
            """
            if value is None or right is None:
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
    if op in {"Glob", "IGlob"}:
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
        if set(map(type, value)) <= {str, int, bool}:
            return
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
    """{character: all characters that IGlob takes for the same} for those that have others.

    Planes above the first two have no letters with case.
    """
    groups = {}
    for code in range(0x20000):
        char = chr(code)
        key = _case_key(char)
        if key != char:
            groups.setdefault(key, {key}).add(char)
    return {char: frozenset(group) for group in groups.values() for char in group}


@lru_cache(maxsize=1)
def _cased():
    """The characters of _case_variants() in order."""
    return sorted(_case_variants())


def _class_variants(ranges):
    """The ranges to add to the ranges of a glob character class so that it ignores case."""
    joined = []
    for low, high in sorted(ranges):
        if joined and low <= joined[-1][1]:
            joined[-1] = joined[-1][0], max(joined[-1][1], high)
        else:
            joined.append((low, high))
    variants, cased = _case_variants(), _cased()
    added = set()
    for low, high in joined:
        for char in cased[bisect_left(cased, low) : bisect_right(cased, high)]:
            added.update(other for other in variants[char] if not low <= other <= high)
    return [(char, char) for char in sorted(added)]


MAX_GLOB_NESTING = 100
_DIRECTORIES = re.compile(r"(?:\*\*/)+")
_NAMED_CLASS = re.compile(r"\[:([a-z]{0,8}):\]")
_NAMED_CLASS_RANGES = {
    "alnum": ("09", "AZ", "az"),
    "alpha": ("AZ", "az"),
    "blank": ("\t\t", "  "),
    "cntrl": ("\x00\x1f", "\x7f\x7f"),
    "digit": ("09",),
    "graph": ("!~",),
    "lower": ("az",),
    "print": (" ~",),
    "punct": ("!/", ":@", "[`", "{~"),
    "space": ("\t\r", "  "),
    "upper": ("AZ",),
    "xdigit": ("09", "AF", "af"),
}


def _glob_class(pattern, start, case_insensitive):
    """(RE2 character class, position of its last character) of the glob class that opens at `start`.

    Named classes such as [:digit:] hold ASCII characters only, also when case is ignored. The syntax
    is that of https://docs.rs/globset/latest/globset/#syntax, where an unknown name stands for "[".
    """
    i = start + 1
    negated = pattern[i : i + 1] in ("!", "^")
    first = i = i + negated
    ranges, named = [], []
    last = ranges
    while i < len(pattern) and (pattern[i] != "]" or i == first):
        if name := _NAMED_CLASS.match(pattern, i):
            last = named
            last += _NAMED_CLASS_RANGES.get(name[1], ("[[",))
            i = name.end()
        elif pattern[i] == "-" and i != first and pattern[i + 1 : i + 2] not in ("", "]"):
            low, _ = last.pop()
            last = ranges
            last.append((low, pattern[i + 1]))
            if pattern[i + 1] < low:
                raise ValueError("Invalid glob character range")
            i += 2
        else:
            last = ranges
            last.append((pattern[i], pattern[i]))
            i += 1
    if i >= len(pattern):
        raise ValueError("Unterminated glob character class")
    if case_insensitive:
        ranges += _class_variants(ranges)
        if {"AZ", "az"} & {*named}:
            named += _NAMED_CLASS_RANGES["alpha"]
    contents = "".join(f"{re.escape(low)}-{re.escape(high)}" for low, high in ranges + named)
    return f"[{'^' if negated else ''}{contents}]", i


@lru_cache(maxsize=256)
def _glob_regex(pattern, *, case_insensitive=False):
    """Translate glob syntax to an RE2 expression with bounded compilation.

    As in globset, "**/" alone matches every text, while before something else it ends in "/".
    """
    if len(pattern) > 1024:
        raise ValueError("Glob pattern exceeds complexity limit")
    if _DIRECTORIES.fullmatch(pattern):
        return _regex("(?s).*")

    def literal(char):
        """The regular expression of one plain character.

        It avoids (?i), which would also match the long s for s, unlike the reference.
        """
        same = _case_variants().get(char) if case_insensitive else None
        return f"[{''.join(sorted(same))}]" if same else re.escape(char)

    result = ["(?s)"]
    nesting = 0
    begins = True
    i = 0
    while i < len(pattern):
        char = pattern[i]
        opens = char == "{" or (char == "," and nesting > 0)
        if char == "\\":
            i += 1
            if i == len(pattern):
                raise ValueError("Unterminated glob escape")
            result.append(literal(pattern[i]))
        elif char == "[":
            deadline.check()
            expression, i = _glob_class(pattern, i, case_insensitive)
            result.append(expression)
        elif char == "{":
            nesting += 1
            if nesting > MAX_GLOB_NESTING:
                raise ValueError(f"Glob alternation is nested more than {MAX_GLOB_NESTING} levels deep")
            result.append("(?:")
        elif char == "}":
            if not nesting:
                raise ValueError("Unexpected glob alternation close")
            nesting -= 1
            result.append(")")
        elif opens:
            result.append("|")
        elif char == "*" and pattern[i : i + 3] == "**/" and (begins or pattern[i - 1] == "/"):
            result.append("(?:.*/)?")
            i += 2
        elif char == "*":
            result.append(".*")
        elif char == "?":
            result.append(".")
        else:
            result.append(literal(char))
        begins = opens
        i += 1
    if nesting:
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


_PLAIN_TOKENIZERS = {"whitespace", "word_v0", "word_v1", "word_v2", "word_v3", "word_v4"}


def _phrase_possible(words, config):
    """A quick test of a text that is false only if its tokens do not contain `words` in a row.

    A token is a piece of the text in lower case, unless it was stemmed or folded. Between two tokens
    in a row stand no letters or digits, except those of a token that was left out because it is
    longer than max_token_length. The lower case of a sigma depends on the letters around it. The
    older tokenizers skip a digit that is joined to certain characters outside ASCII.
    """
    tokenizer = config.get("tokenizer", "word_v4")
    ascii_only = config.get("ascii_folding") or tokenizer in ("word_v0", "word_v1", "word_v2")
    if (
        "phrase-prefilter" in index_settings.disabled
        or tokenizer not in _PLAIN_TOKENIZERS
        or config.get("stemming")
        or any("σ" in word or "ς" in word for word in words)
    ):
        return lambda part: True
    cased, stopwords = config.get("case_sensitive"), config.get("remove_stopwords")
    in_a_row = re.compile("[^A-Za-z0-9]*".join(map(re.escape, words)))
    too_long = re.compile(rb"[^\t-\r ]{%d}" % (config.get("max_token_length", 39) + 1))

    def possible(part):
        if ascii_only and not part.isascii():
            return True
        text = part if cased else part.lower()
        if stopwords:
            return all(word in text for word in words)
        encoded = part.encode(errors="surrogatepass")
        return in_a_row.search(text) is not None or too_long.search(encoded) is not None

    return possible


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
        tokenizer = config.get("tokenizer") if isinstance(config, dict) else None
        query = tokenize_phrase(expected, config)
        size = len(query)
        pretokenized = tokenizer == "pre_tokenized_array"
        possible = _phrase_possible(query, config if isinstance(config, dict) else {})

        def contains_sequence(actual):
            if tokenizer in COMPOUND_TOKENIZERS:
                return any(phrase_spans(analyze(part, config), query) for part in _strings(actual))
            parts = (actual,) if pretokenized else _strings(actual)
            for part in parts:
                if not possible(part):
                    continue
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
    """Whether a substring of the text is within the distance of the query.

    This is Myers' bit-vector algorithm with free leading text, so that a match may start anywhere.
    """
    if distance == 0:
        return query in text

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
