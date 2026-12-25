"""A filter as SQL over the index: a test of one key, and a statement that selects every matching key.

Only the parts of a filter that the index answers exactly become SQL. The others are the `residual`,
which the engine has to apply to the documents. An application of the predicate picks one of its two
forms: `probe` costs about 5 us per key and stops with the statement it is part of, `members` costs
less per key but SQLite reads all of them first.

Every value and namespace name is a statement parameter, and every lookup names its namespace.
"""

import json
from collections.abc import Callable
from typing import NamedTuple

from . import attributes, bulk, ordered, text_index
from .config import index_settings
from .deadline import check
from .filters import candidate_safe, compile_filter
from .schema import _scalar
from .text import tokenize_query

# Larger filters are not compiled. SQLite refuses expression trees deeper than 1,000 levels, to which
# each term of an And or Or adds one, or two in a subquery of a larger statement. It also refuses
# statements with more than 32,766 parameters and, up to release 3.45, about 24 nested parentheses
# with an operator between them.
MAX_NODES = 300
MAX_PARAMETERS = 30_000
MAX_DEPTH = 16

_NEGATIONS = {"NotEq", "NotIn", "NotContains", "NotContainsAny"}
_LISTS = {"In", "ContainsAny"}
_WORDS = {"ContainsAllTokens", "ContainsAnyToken"}
# Stands for the SQL expression of the tested key until probe() is called.
_KEY = "{key}"


class Predicate(NamedTuple):
    """The keys of the documents that a filter matches, or of a superset if there is a `residual`."""

    # (SQL condition, parameters) of the test whether the key given as an SQL expression matches. A
    # column has to be qualified by its table (docs.key): the lookups have a column `key` too.
    probe: Callable[[str], tuple[str, list]]
    # (statement, parameters) selecting those keys as the column `key`, each once, in no set order.
    members: Callable[[], tuple[str, list]]
    # The filter that members still have to pass, or None.
    residual: list | None
    # How many documents the most selective condition matches, counted up to filter_budget + 1. That
    # number also stands for a filter of which no single condition is one lookup.
    estimate: int


class _Condition(NamedTuple):
    """One SQL condition on _KEY, with its parameters."""

    text: str
    params: tuple = ()
    # The statement with the same parameters that selects the keys, if the condition is one lookup.
    rows: str | None = None


class _NotIndexed(Exception):
    """The index does not answer a condition exactly."""


class _TooLarge(Exception):
    """SQLite might refuse the statement."""


def compile(source, expr, schema):
    """The Predicate of a filter over an IndexedSource, or None when only documents can answer it.

    Raises what compile_filter raises for an invalid filter. A filter that some document can make
    fail is refused, because SQL would skip that document in silence.
    """
    compile_filter(expr, schema, allow_ref_new=False)
    if not source.covered or not candidate_safe(expr, schema):
        return None
    compiler = _Compiler(source, schema)
    try:
        conditions, residual = compiler.conjunction(attributes.normalised(expr))
    except _TooLarge:
        return None
    if not conditions or sum(len(condition.params) for condition in conditions) > MAX_PARAMETERS:
        return None
    estimate, first = _most_selective(source.db, conditions)

    def probe(key):
        return _all(conditions).text.replace(_KEY, key), [*_all(conditions).params]

    def members():
        if first is None:
            text, params = probe("docs.key")
            return f"SELECT docs.key AS key FROM docs WHERE docs.name=? AND {text}", [
                source.name,
                *params,
            ]
        if len(conditions) == 1:
            return first.rows, [*first.params]
        others = _all([condition for condition in conditions if condition is not first])
        text = others.text.replace(_KEY, "found.key")
        return f"SELECT found.key AS key FROM ({first.rows}) AS found WHERE {text}", [
            *first.params,
            *others.params,
        ]

    return Predicate(probe, members, ["And", residual] if residual else None, estimate)


def conjuncts(expr):
    """Filters that all have to match for a validated filter to match."""
    planned = attributes.normalised(expr)
    return planned[1] if len(planned) == 2 and planned[0] == "And" else [planned]


def from_keys(source, found, expr, schema):
    """The Predicate `found` of a filter, started from a few known keys if that is less work.

    An Or, or a comparison that a missing value satisfies, is not one lookup, so without this every
    document is tested for it. Its keys are read here if they are fewer than `found.estimate`.
    """
    children = conjuncts(expr)
    spans, others = source.ranges.spans(children)
    posted, fewest, cap = attributes.fields(schema), None, found.estimate - 1
    for part in [span for span in spans if span.missing] + [one for one in others if one[0] == "Or"]:
        if cap < 0:
            break
        if isinstance(part, ordered.Span):
            keys = source.ranges.keys(part, cap)
        else:
            keys = attributes._Planner(source, posted, cap, source.ranges, exact=True).keys(part)
        if keys is not None:
            fewest, cap = keys, len(keys) - 1
    if fewest is None or not bulk.AVAILABLE:
        return found
    encoded = json.dumps(sorted(fewest))
    if "\\u0000" in encoded:
        # Older SQLite releases end a text of a JSON array there.
        return found
    rows, alone = "SELECT value AS key FROM json_each(?)", len(children) == 1

    def probe(key):
        # The + keeps SQLite from looking up every known key instead of following the caller's order.
        if alone:
            return f"+{key} IN ({rows})", [encoded]
        text, params = found.probe(key)
        return f"(+{key} IN ({rows}) AND {text})", [encoded, *params]

    def members():
        if alone:
            return rows, [encoded]
        text, params = found.probe("known.key")
        return f"SELECT known.key AS key FROM ({rows}) AS known WHERE {text}", [encoded, *params]

    return found._replace(probe=probe, members=members, estimate=len(fewest))


def _all(conditions):
    """The condition that every one of the conditions holds."""
    text = " AND ".join(condition.text for condition in conditions)
    return _Condition(f"({text})", tuple(value for item in conditions for value in item.params))


def _most_selective(db, conditions):
    """(documents, condition) of the lookup that selects the fewest; see Predicate.estimate."""
    fewest, first = index_settings.filter_budget + 1, None
    for condition in conditions:
        if condition.rows is not None:
            check()
            sql = f"SELECT count(*) FROM ({condition.rows} LIMIT ?)"
            found = db.execute(sql, (*condition.params, fewest)).fetchone()[0]
            if first is None or found < fewest:
                fewest, first = found, condition
    return fewest, first


def _lookup(table, name, where, params, *, tested=None, repeats=False):
    """The condition that `table` has an entry of the key that satisfies `where`.

    `tested` replaces `where` in the test. With `repeats` a document can have several such entries.
    """
    # Every table has an index by key, which holds the entries of a document next to each other.
    entries = f"{table} AS leaf INDEXED BY {table}_keys"
    test = f"SELECT 1 FROM {entries} WHERE leaf.name=? AND {tested or where} AND leaf.key={_KEY}"
    # The + keeps SQLite from reading every entry of the namespace in key order for the DISTINCT.
    keys = "DISTINCT +leaf.key" if repeats else "leaf.key"
    rows = f"SELECT {keys} AS key FROM {table} AS leaf WHERE leaf.name=? AND {where}"
    return _Condition(f"EXISTS({test})", (name, *params), rows)


def _after(prefix):
    """The least string above every string that starts with `prefix`, or None if there is none.

    SQLite compares UTF-8 bytes, which is code point order. The surrogates between U+D7FF and U+E000
    are not characters and cannot be bound.
    """
    kept = prefix.rstrip("\U0010ffff")
    if not kept:
        return None
    last = ord(kept[-1]) + 1
    return kept[:-1] + chr(0xE000 if last == 0xD800 else last)


class _Compiler:
    """Translates the conditions of one filter that compile_filter accepted."""

    def __init__(self, source, schema):
        self.source, self.name = source, source.name
        self.ranges = source.ranges
        self.posted = attributes.fields(schema)
        self.texts = text_index.fields(schema)
        self.nodes = 0

    def _count(self, depth=0):
        self.nodes += 1
        if self.nodes > MAX_NODES or depth > MAX_DEPTH:
            raise _TooLarge

    def conjunction(self, expr):
        """(conditions, residual) whose conjunction is the filter; residual filters are not indexed.

        A phrase needs all of its words, so it contributes those and stays in the residual.
        """
        spans, others = self.ranges.spans(expr[1] if len(expr) == 2 and expr[0] == "And" else [expr])
        conditions, residual = [self._range(span) for span in spans], []
        for child in others:
            phrase = len(child) == 3 and child[1] == "ContainsTokenSequence"
            if phrase:
                residual.append(child)
            words = len(child) > 2 and child[1] == "ContainsAllTokens" or phrase
            try:
                conditions += self._every_word(*child) if words else [self.condition(child)]
            except _NotIndexed:
                if not phrase:
                    residual.append(child)
        if not conditions and not residual:
            conditions.append(_Condition("1"))
        return conditions, residual

    def condition(self, expr, depth=0):
        """The _Condition that is exactly the filter, or _NotIndexed."""
        self._count(depth)
        if len(expr) != 2:
            return self._leaf(*expr)
        op, value = expr
        if op == "Not":
            return self._negated(self.condition(value, depth + 1))
        if op == "Or":
            return self._any([self.condition(child, depth + 1) for child in value])
        spans, others = self.ranges.spans(value)
        conditions = [self._range(span) for span in spans]
        conditions += [self.condition(child, depth + 1) for child in others]
        return _all(conditions or [_Condition("1")])

    @staticmethod
    def _negated(condition):
        return _Condition(f"NOT ({condition.text})", condition.params)

    @staticmethod
    def _any(conditions):
        text = " OR ".join(condition.text for condition in conditions or [_Condition("0")])
        return _Condition(f"({text})", tuple(value for item in conditions for value in item.params))

    def _leaf(self, field, op, value, options=None):
        if op in _NEGATIONS:
            return self._negated(self._leaf(field, op[3:], value))
        if op in _LISTS and not value:
            return _Condition("0")
        if op in _WORDS:
            return self._words(field, op, value, options)
        if op in ("Eq", "Contains", *_LISTS):
            return self._equality(field, op, value)
        if (span := self.ranges.single([field, op, value])) is None:
            raise _NotIndexed
        return self._range(span)

    def _equality(self, field, op, value):
        """Eq, In, Contains or ContainsAny: the postings hold each distinct value of a document once."""
        kind = self.posted.get(field)
        if kind is None:
            raise _NotIndexed
        array, kind = kind.startswith("[]"), kind.removeprefix("[]")
        if op == "Eq" and array:
            # The postings do not tell the order and number of the elements.
            raise _NotIndexed
        values = value if op in _LISTS else (value,)
        if not array and None in values:
            if op != "Eq" or attributes.may_be_unposted(kind):
                raise _NotIndexed
            posted = _lookup("attrs", self.name, "leaf.field=?", (field,))
            return self._negated(posted)
        if len(values) > MAX_PARAMETERS and len(set(values)) > MAX_PARAMETERS:
            # Before the work of encoding a list that no statement can hold.
            raise _TooLarge
        encoded = list(
            dict.fromkeys(
                attributes._value(None if item is None else _scalar(item, kind, False))
                for item in values
            )
        )
        if not all(map(attributes.postable, encoded)):
            raise _NotIndexed
        if len(encoded) == 1:
            return _lookup("attrs", self.name, "leaf.field=? AND leaf.value=?", (field, *encoded))
        among = f"leaf.value IN ({','.join('?' * len(encoded))})"
        # A test reads the few values of its key; the + keeps SQLite from seeking every operand.
        return _lookup(
            "attrs",
            self.name,
            f"leaf.field=? AND {among}",
            (field, *encoded),
            tested=f"leaf.field=? AND +{among}",
            repeats=array,
        )

    def _range(self, span):
        self._count()
        where = "leaf.field=?" + "".join(
            f" AND leaf.value{operator}?" for operator, _ in span.conditions
        )
        operands = [operand for _, operand in span.conditions]
        found = _lookup("ordered", self.name, where, (span.field, *operands))
        if not span.missing:
            return found
        # The engine sorts a missing value below every value.
        valued = _lookup("ordered", self.name, "leaf.field=?", (span.field,))
        return self._any([found, self._negated(valued)])

    def _analysed(self, field, value, options):
        """(distinct words, prefix or None) that the condition tests, as filters._token_test does."""
        if field not in self.texts:
            raise _NotIndexed
        prefix = (options or {}).get("last_as_prefix", False)
        words, last = tokenize_query(value, self.texts[field], last_as_prefix=prefix)
        return list(dict.fromkeys(words)), last

    def _word(self, field, words):
        """The condition that a text has one of the words."""
        self._count()
        where = f"leaf.field=? AND leaf.term IN ({','.join('?' * len(words))})"
        params = text_index.stored_field(self.source, field), *words
        return _lookup("postings", self.name, where, params, repeats=len(words) > 1)

    def _prefix(self, field, prefix):
        self._count()
        params = text_index.stored_field(self.source, field), prefix
        where = "leaf.field=? AND leaf.term>=?"
        if (end := _after(prefix)) is not None:
            where, params = where + " AND leaf.term<?", (*params, end)
        return _lookup("postings", self.name, where, params, repeats=True)

    def _every_word(self, field, op, value, options=None):
        """The conditions that hold together when a text has every word."""
        words, prefix = self._analysed(field, value, options)
        conditions = [self._word(field, [word]) for word in words]
        if prefix is not None:
            conditions.append(self._prefix(field, prefix))
        # A query without words matches nothing.
        return conditions or [_Condition("0")]

    def _words(self, field, op, value, options):
        if op == "ContainsAllTokens":
            return _all(self._every_word(field, op, value, options))
        words, prefix = self._analysed(field, value, options)
        conditions = [self._word(field, words)] if words else []
        if prefix is not None:
            conditions.append(self._prefix(field, prefix))
        return conditions[0] if len(conditions) == 1 else self._any(conditions)
