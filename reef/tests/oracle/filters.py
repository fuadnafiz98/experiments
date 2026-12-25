"""Reference filter semantics, evaluated recursively on one plain document."""

import re
from functools import cache

from .tokens import config_of, tokens
from .values import Ambiguous, comparable, kind

_NEGATED = {"NotEq", "NotIn", "NotContains", "NotContainsAny", "NotGlob", "NotIGlob"}


def matches(doc, expr, schema):
    op = expr[0]
    if op == "And":
        return all(matches(doc, child, schema) for child in expr[1])
    if op == "Or":
        return any(matches(doc, child, schema) for child in expr[1])
    if op == "Not":
        return not matches(doc, expr[1], schema)
    name, op, operand, *options = expr
    if op in _TOKENS:
        return _TOKENS[op](doc.get(name), operand, schema, name, *options)
    if op == "Fuzzy":
        return any(fuzzy(operand, text, *options) for text in _texts(doc.get(name)))
    if op in _NEGATED:
        return not _test(doc, name, op[3:], operand, schema)
    return _test(doc, name, op, operand, schema)


def _rank(value):
    # Nulls are the lowest value: Lt/Lte match nulls, Gt/Gte never do, and Lt null matches nothing.
    return (0,) if value is None else (1, value)


_ORDER = {
    "Lt": lambda a, b: a < b,
    "Lte": lambda a, b: a <= b,
    "Gt": lambda a, b: a > b,
    "Gte": lambda a, b: a >= b,
}


def _test(doc, name, op, operand, schema):
    typ = kind(schema, name)
    element = typ[2:] if typ and typ.startswith("[]") else typ
    value = comparable(doc.get(name), typ)
    if op == "Eq":
        return value is None if operand is None else value == comparable(operand, typ)
    if op in ("In", "ContainsAny") and None in operand:
        raise Ambiguous("the reference does not say whether a null in a list matches a missing value")
    if op == "Contains":
        return value is not None and comparable(operand, element) in value
    if op == "ContainsAny" or (op == "In" and element != typ):
        # "On an array attribute, In matches documents that contain any of them, like ContainsAny."
        return value is not None and any(comparable(item, element) in value for item in operand)
    if op == "In":
        return value is not None and value in [comparable(item, typ) for item in operand]
    if op in _ORDER:
        return _ORDER[op](_rank(value), _rank(comparable(operand, typ)))
    if op.startswith("Any") and op[3:] in _ORDER:
        right = _rank(comparable(operand, element))
        return value is not None and any(_ORDER[op[3:]](_rank(item), right) for item in value)
    if op in {"Glob", "IGlob"}:
        return any(glob(operand, text, fold=op == "IGlob") for text in _texts(value))
    if op == "Regex":
        # re.ASCII and patterns without look-around or $: there RE2 and Python agree, but for the
        # name of the end of the text, which Python calls \Z.
        pattern = operand.replace(r"\z", r"\Z")
        return value is not None and re.search(pattern, value, re.ASCII) is not None
    raise NotImplementedError(op)


def _texts(value):
    return [] if value is None else [value] if isinstance(value, str) else value


def _query_tokens(text, schema, name, options):
    """(whole tokens, prefix or None) of the query text of a token filter."""
    words = tokens(text, schema, name)
    return (words[:-1], words[-1]) if words and options.get("last_as_prefix") else (words, None)


def _starts(words, prefix):
    return any(word.startswith(prefix) for word in words)


def _all_tokens(value, text, schema, name, options={}):
    words, prefix = _query_tokens(text, schema, name, options)
    have = tokens(value, schema, name)
    if not words and prefix is None:
        return False
    return all(word in have for word in words) and (prefix is None or _starts(have, prefix))


def _any_token(value, text, schema, name, options={}):
    words, prefix = _query_tokens(text, schema, name, options)
    have = tokens(value, schema, name)
    return any(word in have for word in words) or (prefix is not None and _starts(have, prefix))


def _sequence(value, text, schema, name):
    """Consecutive tokens inside one element of an array, or anywhere in one pre-tokenized array."""
    words = tokens(text, schema, name)
    if value is None or not words:
        return False
    whole = isinstance(value, str) or config_of(schema, name).get("tokenizer") == "pre_tokenized_array"
    for part in [value] if whole else value:
        have = tokens(part, schema, name)
        if any(have[at : at + len(words)] == words for at in range(len(have))):
            return True
    return False


_TOKENS = {
    "ContainsAllTokens": _all_tokens,
    "ContainsAnyToken": _any_token,
    "ContainsTokenSequence": _sequence,
}


def fuzzy(query, text, options):
    """Whether some substring of text is within the edit distance that the query's length allows."""
    allowed = [
        step["distance"]
        for step in options["max_edit_distance"]
        if len(query) >= step["min_query_chars"]
    ]
    if not allowed:
        return False
    if not options.get("case_sensitive", True):
        query, text = query.lower(), text.lower()
    # Levenshtein by rows of the query; a match may start anywhere (first row 0) and end anywhere.
    row = [0] * (len(text) + 1)
    for i, char in enumerate(query, 1):
        above, row = row, [i]
        for j, other in enumerate(text, 1):
            row.append(min(above[j] + 1, row[j - 1] + 1, above[j - 1] + (char != other)))
    return min(row) <= allowed[-1]


def _alternatives(pattern):
    # An escaped brace and one inside a character class are plain characters.
    plain = re.match(r"(?:\\.|\[[!^]?.[^\]]*\]|[^{\\])*", pattern, re.DOTALL)
    start = plain.end()
    if start == len(pattern):
        return [pattern]
    end = pattern.index("}", start)
    head, tail = pattern[:start], pattern[end + 1 :]
    return [
        head + option + rest
        for option in pattern[start + 1 : end].split(",")
        for rest in _alternatives(tail)
    ]


@cache
def _variants(char):
    """The characters with the lower case of char, if that is one character; ς counts as σ.

    So ſ is not a variant of s, although both have the upper case S: the reference's IGlob "STRING.*"
    does not match "ſtring.TXT" (fixture m7_regex_glob of the pinned SDK suite).
    """

    def lower(one):
        return one.lower().replace("ς", "σ")

    if len(lower(char)) > 1:
        return {char}
    return {char} | {other for other in map(chr, range(0x20000)) if lower(other) == lower(char)}


def glob(pattern, text, *, fold=False):
    """Backtracking glob: * any run, ? one char, [..]/[!..] classes with ranges, {a,b}, \\ escapes.

    With fold, a character also matches its _variants.
    """
    return any(
        _glob(option, text, _variants if fold else lambda c: {c}) for option in _alternatives(pattern)
    )


def _glob(pattern, text, same):
    @cache
    def at(i, j):
        if i == len(pattern):
            return j == len(text)
        char = pattern[i]
        if i == 0 and pattern.startswith("**/") and at(3, j):
            return True
        if char == "*":
            return at(i + 1, j) or (j < len(text) and at(i, j + 1))
        if j == len(text):
            return False
        if char == "?":
            return at(i + 1, j + 1)
        if char == "[":
            negate = pattern[i + 1] in "!^"
            first = i + 1 + negate
            end = pattern.index("]", first + 1)
            members, k = set(), first
            while k < end:
                if k + 2 < end and pattern[k + 1] == "-":
                    members.update(chr(c) for c in range(ord(pattern[k]), ord(pattern[k + 2]) + 1))
                    k += 3
                else:
                    members.add(pattern[k])
                    k += 1
            return bool(same(text[j]) & members) != negate and at(end + 1, j + 1)
        if char == "\\":
            return pattern[i + 1] in same(text[j]) and at(i + 2, j + 1)
        if char == "/" and pattern[i : i + 4] == "/**/":
            # The directories between two slashes may be none.
            return text[j] == "/" and (at(i + 4, j + 1) or at(i + 1, j + 1))
        return char in same(text[j]) and at(i + 1, j + 1)

    return at(0, 0)
