"""Reference filter semantics, evaluated recursively on one plain document."""

from functools import cache

from .values import comparable, kind

_NEGATED = {"NotEq", "NotIn", "NotContains", "NotContainsAny", "NotGlob", "NotIGlob"}


def matches(doc, expr, schema):
    op = expr[0]
    if op == "And":
        return all(matches(doc, child, schema) for child in expr[1])
    if op == "Or":
        return any(matches(doc, child, schema) for child in expr[1])
    if op == "Not":
        return not matches(doc, expr[1], schema)
    name, op, operand = expr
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
    if op == "In":
        return value is not None and value in [comparable(item, typ) for item in operand]
    if op == "Contains":
        return value is not None and comparable(operand, element) in value
    if op == "ContainsAny":
        return value is not None and any(comparable(item, element) in value for item in operand)
    if op in _ORDER:
        return _ORDER[op](_rank(value), _rank(comparable(operand, typ)))
    if op.startswith("Any") and op[3:] in _ORDER:
        right = _rank(comparable(operand, element))
        return value is not None and any(_ORDER[op[3:]](_rank(item), right) for item in value)
    if op in {"Glob", "IGlob"}:
        texts = [] if value is None else [value] if isinstance(value, str) else value
        fold = str.lower if op == "IGlob" else str
        return any(glob(fold(operand), fold(text)) for text in texts)
    raise NotImplementedError(op)


def _alternatives(pattern):
    start = pattern.find("{")
    if start < 0:
        return [pattern]
    end = pattern.index("}", start)
    head, tail = pattern[:start], pattern[end + 1 :]
    return [
        head + option + rest
        for option in pattern[start + 1 : end].split(",")
        for rest in _alternatives(tail)
    ]


def glob(pattern, text):
    """Backtracking glob: * any run, ? one char, [..]/[!..] classes with ranges, {a,b}, \\ escapes."""
    return any(_glob(option, text) for option in _alternatives(pattern))


def _glob(pattern, text):
    @cache
    def at(i, j):
        if i == len(pattern):
            return j == len(text)
        char = pattern[i]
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
            return (text[j] in members) != negate and at(end + 1, j + 1)
        if char == "\\":
            return text[j] == pattern[i + 1] and at(i + 2, j + 1)
        return text[j] == char and at(i + 1, j + 1)

    return at(0, 0)
