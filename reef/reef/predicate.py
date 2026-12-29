"""A filter as SQL over the index: a test of one key, and a statement that selects every matching key.

Only the parts of a filter that the index answers exactly become SQL; the engine has to apply the
others, the `residual`, to the documents. `probe` costs more per key but stops with the statement it
is part of, while SQLite reads all keys of `members` first. Every value and namespace name is a
statement parameter, and every lookup names its namespace.

Filters above MAX_NODES are not compiled, because SQLite limits the depth, the parameters and the
nested parentheses of a statement. A + before a column keeps SQLite from using an index on it, where
that would read every known key or operand instead of following the caller's order.
"""

import json
from collections.abc import Callable
from typing import NamedTuple

from . import attributes, bulk, grams, ordered, text_index
from .config import index_settings
from .deadline import check
from .filters import candidate_safe, compile_filter
from .schema import type_of
from .text import tokenize_phrase, tokenize_query

MAX_NODES = 300
MAX_PARAMETERS = 30_000
MAX_DEPTH = 16

_NEGATIONS = {"NotEq", "NotIn", "NotContains", "NotContainsAny"}
_LISTS = {"In", "ContainsAny"}
_WORDS = {"ContainsAllTokens", "ContainsAnyToken"}
_KEY = "{key}"
_after = ordered.after


class Predicate(NamedTuple):
    """The keys of the documents that a filter matches, or of a superset if there is a `residual`.

    The key given to `probe` has to be qualified by its table (docs.key), as the lookups have a
    column `key` too. An `estimate` of filter_budget + 1 also stands for a filter of which no single
    condition is one lookup.
    """

    probe: Callable[[str], tuple[str, list]]
    members: Callable[[], tuple[str, list]]
    residual: list | None
    estimate: int


class _Condition(NamedTuple):
    """One SQL condition on _KEY, with its parameters."""

    text: str
    params: tuple = ()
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

    An Or, or a comparison that a missing value satisfies, is not one lookup, so every document
    would be tested for it. Its keys are read here if they are fewer than `found.estimate`.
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
        # Upstream fix: older SQLite releases end a text of a JSON array at U+0000.
        return found
    rows, alone = "SELECT value AS key FROM json_each(?)", len(children) == 1

    def probe(key):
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
    entries = f"{table} AS leaf INDEXED BY {table}_keys"
    test = f"SELECT 1 FROM {entries} WHERE leaf.name=? AND {tested or where} AND leaf.key={_KEY}"
    keys = "DISTINCT +leaf.key" if repeats else "leaf.key"
    rows = f"SELECT {keys} AS key FROM {table} AS leaf WHERE leaf.name=? AND {where}"
    return _Condition(f"EXISTS({test})", (name, *params), rows)


class _Compiler:
    """Translates the conditions of one filter that compile_filter accepted."""

    def __init__(self, source, schema):
        self.source, self.name = source, source.name
        self.ranges = source.ranges
        self.schema = schema
        self.posted = attributes.fields(schema)
        self.texts = text_index.fields(schema)
        self.id_kind = type_of(schema.get("id"))
        self.nodes = 0

    def _count(self, depth=0):
        self.nodes += 1
        if self.nodes > MAX_NODES or depth > MAX_DEPTH:
            raise _TooLarge

    def conjunction(self, expr):
        """(conditions, residual) whose conjunction is the filter; residual filters are not indexed.

        A phrase needs all of its words, and a pattern its first characters or its trigrams, so they
        contribute those and stay in the residual.
        """
        spans, others = self.ranges.spans(expr[1] if len(expr) == 2 and expr[0] == "And" else [expr])
        conditions, residual = [self._range(span) for span in spans], []
        for child in others:
            if len(child) > 2 and child[1] in attributes.PATTERNS:
                conditions += self._pattern(child)
                residual.append(child)
                continue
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

    def _pattern(self, expr):
        """The conditions that hold if a Glob, IGlob, Regex or Fuzzy matches."""
        self._count()
        conditions = []
        if (prefixes := self.ranges.glob_spans(expr)) is not None:
            conditions.append(self._union([self._range(one) for one in prefixes]))
        if (found := grams.compiled(self.source, expr, self.schema, _KEY)) is not None:
            text, rows, params = found
            conditions.append(_Condition(text, tuple(params), rows))
        return conditions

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

    def _union(self, lookups):
        """The condition that one of several lookups finds the key, itself a lookup."""
        if len(lookups) == 1:
            return lookups[0]
        entries = " UNION ALL ".join(one.rows for one in lookups)
        return self._any(lookups)._replace(rows=f"SELECT DISTINCT key FROM ({entries})")

    def _leaf(self, field, op, value, options=None):
        if op in _NEGATIONS:
            return self._negated(self._leaf(field, op[3:], value))
        if op in _LISTS and not value:
            return _Condition("0")
        if op in _WORDS:
            return self._words(field, op, value, options)
        if (span := self.ranges.single([field, op, value])) is not None:
            return self._range(span)
        if op in ("Eq", "Contains", *_LISTS):
            return self._equality(field, op, value)
        raise _NotIndexed

    def _equality(self, field, op, value):
        """The condition of an Eq, In, Contains or ContainsAny, from postings of the distinct values.

        Postings do not tell the order or number of the elements of an array, so a filter for which
        those matter is not answered here.
        """
        kind = self.posted.get(field)
        if kind is None:
            raise _NotIndexed
        array = kind.startswith("[]")
        if op == "Eq" and array or (found := attributes.postings(self.source, field, kind)) is None:
            raise _NotIndexed
        values = value if op in _LISTS else (value,)
        if not array and None in values:
            if op != "Eq" or attributes.may_be_unposted(kind):
                raise _NotIndexed
            posted = _lookup(found.table, self.name, "leaf.field=?", (field,))
            return self._negated(posted)
        if len(values) > MAX_PARAMETERS and len(set(values)) > MAX_PARAMETERS:
            raise _TooLarge
        encoded = list(dict.fromkeys(map(found.encode, values)))
        if None in encoded:
            raise _NotIndexed
        if len(encoded) == 1:
            return _lookup(found.table, self.name, "leaf.field=? AND leaf.value=?", (field, *encoded))
        among = f"leaf.value IN ({','.join('?' * len(encoded))})"
        return _lookup(
            found.table,
            self.name,
            f"leaf.field=? AND {among}",
            (field, *encoded),
            tested=f"leaf.field=? AND +{among}",
            repeats=array,
        )

    def _range(self, span):
        """The condition of one interval of the ordered index.

        A missing value sorts below every value, as in the engine.
        """
        self._count()
        if ordered.is_key(span.field, self.id_kind):
            where, operands = ordered._sql(span.conditions, "leaf.key")
            entries = f"SELECT leaf.key AS key FROM docs AS leaf WHERE leaf.name=?{where}"
            test = f"EXISTS({entries} AND leaf.key={_KEY})"
            return _Condition(test, (self.name, *operands), entries)
        where, operands = ordered._sql(span.conditions, "leaf.value")
        tested, _ = ordered._sql(span.conditions, "leaf.value", tested=True)
        found = _lookup(
            "ordered",
            self.name,
            f"leaf.field=?{where}",
            (span.field, *operands),
            tested=f"leaf.field=?{tested}",
            repeats=span.array,
        )
        if not span.missing:
            return found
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
        if op == "ContainsTokenSequence":
            words = list(dict.fromkeys(tokenize_phrase(value, self.texts[field])))
        conditions = [self._word(field, [word]) for word in words]
        if prefix is not None:
            conditions.append(self._prefix(field, prefix))
        return conditions or [_Condition("0")]

    def _words(self, field, op, value, options):
        if op == "ContainsAllTokens":
            return _all(self._every_word(field, op, value, options))
        words, prefix = self._analysed(field, value, options)
        conditions = [self._word(field, words)] if words else []
        if prefix is not None:
            conditions.append(self._prefix(field, prefix))
        return conditions[0] if len(conditions) == 1 else self._any(conditions)
