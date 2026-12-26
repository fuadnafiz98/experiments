"""Trigram index of strings: the documents that can match a Regex, Glob, IGlob or Fuzzy condition.

An attribute has it if its schema asks for `regex`, `glob` or `fuzzy`; see
https://turbopuffer.com/docs/schema#param-regex. A trigram is three neighbouring characters of the
case-folded text. All that a pattern takes for the same character folds to the same text, so one
index serves every condition. The answer is a superset of the matches, or None if a pattern does
not need any trigram, and the engine applies the condition to the documents.

`gram_texts` keeps the folded text of each document, from which a write derives the trigrams to
delete. The elements of an array are joined by U+0000, and no trigram has this character.

Of the trigrams that a text must have, the KEPT rarest are looked up. A condition for which more than
one document in COMMON would have to be looked at is left to the scan. So are the conditions of a
request beyond a budget (see Counts): counting and looking up must not cost more than the scan that
may follow. MAX_NEEDS and MAX_CHOICES bound the statement, as SQLite limits its size and the depth of
its parentheses.
"""

import re
from functools import lru_cache
from typing import NamedTuple

from . import bulk
from .attributes import delete_keys, insert_rows, select_keys, to_index
from .config import index_settings
from .deadline import check
from .filters import _glob_regex, _pieces
from .schema import type_of

TABLES = {"grams": "field,gram,key", "gram_texts": "field,key,text"}
DDL = """
CREATE TABLE IF NOT EXISTS grams(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, gram TEXT NOT NULL, key TEXT NOT NULL,
    PRIMARY KEY(name, field, gram, key)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS gram_texts(
    name TEXT REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, key TEXT NOT NULL, text TEXT NOT NULL,
    PRIMARY KEY(name, field, key)
) WITHOUT ROWID;
"""
UNBUILT = "$grams_unbuilt"
OPTIONS = ("regex", "glob", "fuzzy")
SEPARATOR = "\0"
MAX_GRAMS = 24
KEPT = 4
COMMON = 2
MAX_NESTING = 100
MAX_NEEDS = 200
MAX_CHOICES = 8
READS_PER_DOCUMENT = 32
MIN_READS = 100_000
READS_PER_COUNT = 32
READS_PER_TEST = 4
SURROGATES = range(0xD800, 0xE000)


def fields(schema):
    """The attributes that have trigrams, mapped to their types."""
    return {
        name: type_of(spec)
        for name, spec in schema.items()
        if isinstance(spec, dict)
        and type_of(spec) in ("string", "[]string")
        and any(spec.get(option) for option in OPTIONS)
        and UNBUILT not in spec
    }


def grams(text):
    """The distinct trigrams of a folded text, in the order in which they occur."""
    found = dict.fromkeys(map("".join, zip(text, text[1:], text[2:])))
    return [gram for gram in found if SEPARATOR not in gram]


def entries(row, indexed):
    """The (field, key, folded text) of each attribute of a row that has a trigram."""
    key = str(row["id"])
    for field in row.keys() & indexed.keys():
        value = row[field]
        texts = value if isinstance(value, list) else (value,)
        text = SEPARATOR.join(text.casefold() for text in texts if isinstance(text, str))
        if grams(text):
            yield field, key, text


def insert(db, name, indexed, rows):
    """Add the trigrams of `rows` for the `indexed` fields, in the order of the table."""
    if not indexed:
        return
    texts = [(name, *entry) for row in rows for entry in entries(row, indexed)]
    insert_rows(db, "gram_texts", texts)
    insert_rows(
        db,
        "grams",
        sorted((name, field, gram, key) for _, field, key, text in texts for gram in grams(text)),
    )


def remove(db, name, field, keys):
    """Delete the trigrams of some documents in one attribute."""
    source, args = "gram_texts WHERE name=? AND field=?", (name, field)
    texts = list(select_keys(db, "key,text", source, args, keys))
    db.executemany(
        "DELETE FROM grams WHERE name=? AND field=? AND gram=? AND key=?",
        sorted((name, field, gram, key) for key, text in texts for gram in grams(text)),
    )
    delete_keys(db, source, args, [key for key, _ in texts])


def update(db, name, old, indexed, deleted, changed, patched=None):
    """Maintain the trigrams for one write; the arguments are those of attributes.update."""
    for field in old.keys() - indexed:
        for table in TABLES:
            db.execute(f"DELETE FROM {table} WHERE name=? AND field=?", (name, field))
    for field in old.keys() & indexed:
        keys = [*deleted, *(changed if patched is None or field in patched else ())]
        remove(db, name, field, [str(key) for key in keys])
    insert(db, name, to_index(indexed, patched), changed.values())


class Need(NamedTuple):
    """What a text has if it matches: all `grams`, and one Need of each tuple in `choices`."""

    grams: tuple = ()
    choices: tuple = ()


EVERYTHING = Need()
NOTHING = Need(choices=((),))


def _choice(needs):
    """The Need that one of several holds."""
    if EVERYTHING in needs:
        return EVERYTHING
    return needs[0] if len(needs) == 1 else Need(choices=(tuple(needs),))


class _Unknown(Exception):
    """The syntax of a pattern is not one that _Pattern reads."""


_NUMBER = "(?:0|[1-9][0-9]{0,3})"
_REPEATED = re.compile(rf"(?:([*?])|(\+)|\{{({_NUMBER})(?:,{_NUMBER}?)?\}})\??")
_BRACES = re.compile(r"\{\d")
_GROUP = re.compile(r"\((?:\?(?:P?<\w+>|[a-zA-Z]*(?:-[a-zA-Z]+)?([:)])))?")
_NAMED_CLASS = re.compile(r"\[:\^?\w+:\]")
_HEXADECIMAL = re.compile(r"\\x(?:\{([0-9A-Fa-f]+)\}|([0-9A-Fa-f]{2}))")
_CLASS_ESCAPE = re.compile(r"\\(?:[dDsSwWC]|[pP](?:\{[^}]*\}|[^{]))")
_CONTROL = {"a": "\a", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}


class _Sequence:
    """The atoms of one alternative: finished literal runs, the present one, and choices."""

    def __init__(self):
        self.runs, self.run, self.choices = [], "", []
        self.literal = True

    def add(self, text, least):
        """Add a text that comes at least `least` times, or exactly once if that is None."""
        if least is None:
            self.run += text
            return
        if least:
            self.run += text
        self.end()
        if least:
            self.run = text

    def end(self):
        """Go on after something that is not a literal text."""
        self.runs.append(self.run)
        self.run, self.literal = "", False

    def need(self):
        """The Need of a text that has this sequence."""
        found = {}
        for run in (*self.runs, self.run):
            found |= dict.fromkeys(grams(run.casefold()))
        for need in self.choices:
            found |= dict.fromkeys(need.grams)
        choices = [choice for need in self.choices for choice in need.choices]
        return Need(tuple(found)[:MAX_GRAMS], tuple(choices))


class _Pattern:
    """Reads an expression that RE2 accepted, see https://github.com/google/re2/wiki/Syntax.

    Braces with a number that are no plain repetition, such as {02}, are unknown.
    Flags do not matter: case is folded, and the others concern what is not literal.
    """

    def __init__(self, text):
        self.text, self.at = text, 0

    def match(self, expression):
        """The match of a compiled expression at the present place, which it passes, or None."""
        if found := expression.match(self.text, self.at):
            self.at = found.end()
        return found

    def peek(self):
        """The next character, or an empty string at the end."""
        return self.text[self.at : self.at + 1]

    def alternatives(self, depth=0):
        """The _Sequences up to the end of a group or of the pattern."""
        if depth > MAX_NESTING:
            raise _Unknown
        found = [self.sequence(depth)]
        while self.peek() == "|":
            self.at += 1
            found.append(self.sequence(depth))
        return found

    def least(self):
        """How often the atom before must come, from the repetition that follows it, or None."""
        if (found := self.match(_REPEATED)) is None:
            return None
        if _REPEATED.match(self.text, self.at):
            raise _Unknown
        return 0 if found[1] else 1 if found[2] else int(found[3])

    def sequence(self, depth):
        """The _Sequence up to the next | or closing parenthesis."""
        found = _Sequence()
        while (char := self.peek()) not in ("", "|", ")"):
            if _REPEATED.match(self.text, self.at) or _BRACES.match(self.text, self.at):
                raise _Unknown
            if char == "(":
                self.group(found, depth)
            elif char == "\\":
                self.escape(found)
            elif char == "[":
                self.skip_class()
                self.other(found)
            else:
                self.at += 1
                if char in "^$":
                    self.least()
                elif char == ".":
                    self.other(found)
                else:
                    found.add(char, self.least())
        return found

    def other(self, found):
        """Pass the repetition of an atom that stands for different characters."""
        self.least()
        found.end()

    def group(self, found, depth):
        """Read a group, or flags that hold up to the end of the group around them."""
        opening = self.match(_GROUP)
        if opening[0] == "(" and self.peek() == "?":
            raise _Unknown
        if opening[1] == ")":
            return
        inner = self.alternatives(depth + 1)
        if self.peek() != ")":
            raise _Unknown
        self.at += 1
        least = self.least()
        if len(inner) == 1 and inner[0].literal:
            found.add(inner[0].run, least)
            return
        found.end()
        if least != 0:
            found.choices.append(_choice([one.need() for one in inner]))

    def escape(self, found):
        """Read what begins with a backslash."""
        if self.match(_CLASS_ESCAPE):
            self.other(found)
            return
        if code := self.match(_HEXADECIMAL):
            number = int(code[1] or code[2], 16)
            if number in SURROGATES:
                raise _Unknown
            found.add(chr(number), self.least())
            return
        char = self.text[self.at + 1 : self.at + 2]
        self.at += 2
        if char in _CONTROL:
            found.add(_CONTROL[char], self.least())
        elif char in "bBAz":
            self.least()
        elif char == "Q":
            end = self.text.find("\\E", self.at)
            quoted = self.text[self.at :] if end < 0 else self.text[self.at : end]
            self.at = len(self.text) if end < 0 else end + 2
            if not quoted:
                raise _Unknown
            found.add(quoted[:-1], None)
            found.add(quoted[-1], self.least())
        elif char.isascii() and not char.isalnum():
            found.add(char, self.least())
        else:
            raise _Unknown

    def skip_class(self):
        """Pass a character class."""
        self.at += 1
        self.at += self.peek() == "^"
        self.at += self.peek() == "]"
        while (char := self.peek()) != "]":
            if not char:
                raise _Unknown
            if not self.match(_NAMED_CLASS):
                self.at += 2 if char == "\\" else 1
        self.at += 1


@lru_cache(maxsize=256)
def pattern_need(pattern):
    """The Need of a valid RE2 expression; EVERYTHING if nothing is known."""
    reader = _Pattern(pattern)
    try:
        found = _choice([one.need() for one in reader.alternatives()])
    except (_Unknown, OverflowError, ValueError):
        return EVERYTHING
    if reader.at < len(pattern) or _size(found) > MAX_NEEDS or _depth(found) > MAX_CHOICES:
        return EVERYTHING
    return found


def _size(need):
    return 1 + sum(_size(one) for choice in need.choices for one in choice)


def _depth(need):
    return max((1 + _depth(one) for choice in need.choices for one in choice), default=0)


def fuzzy_need(query, options):
    """The Need of a valid Fuzzy: a text within d edits has one of d + 1 pieces of the query whole.

    Each piece has a trigram, because a query must have 3 * (d + 1) characters.
    """
    distances = [
        threshold["distance"]
        for threshold in options["max_edit_distance"]
        if threshold["min_query_chars"] <= len(query)
    ]
    if not distances:
        return NOTHING
    if not options.get("case_sensitive", True):
        query = query.casefold()
    pieces = _pieces(query, distances[-1] + 1)
    return _choice([Need(tuple(grams(piece.casefold()))[:MAX_GRAMS]) for piece in pieces])


def need(expr, schema):
    """The Need of a valid condition on an attribute with trigrams, or None if there is none."""
    field, operator, operand, *options = expr
    if field not in fields(schema):
        return None
    if operator == "Fuzzy":
        found = EVERYTHING if "fuzzy-grams" in index_settings.disabled else fuzzy_need(operand, *options)
    elif "pattern-grams" in index_settings.disabled:
        return None
    else:
        found = pattern_need(operand if operator == "Regex" else _glob_regex(operand).pattern)
    return None if found == EVERYTHING else found


class _TooCostly(Exception):
    """The trigrams of a request cost as much as a scan."""


class Counts:
    """How many documents of a namespace have each trigram, as far as one request asked for them.

    `left` is how many entries the request may still read. A document read by a scan takes the time
    of more than READS_PER_DOCUMENT entries, a statement that of READS_PER_COUNT, and testing a
    document for the other trigrams of a condition that of READS_PER_TEST.
    """

    def __init__(self, db, name, documents):
        self.db, self.name, self.most = db, name, documents // COMMON
        self.left = max(MIN_READS, READS_PER_DOCUMENT * documents)
        self.known = {}

    def spend(self, reads):
        """Take entries from the budget; raises _TooCostly if it does not have them."""
        self.left -= reads
        if self.left < 0:
            raise _TooCostly

    def of(self, field, gram):
        """How many documents have a trigram, at most one more than `most`."""
        if (field, gram) not in self.known:
            check()
            self.spend(READS_PER_COUNT)
            sql = (
                "SELECT count(*) FROM (SELECT 1 FROM grams WHERE name=? AND field=? AND gram=? LIMIT ?)"
            )
            found = self.db.execute(sql, (self.name, field, gram, self.most + 1)).fetchone()[0]
            self.known[field, gram] = found
            self.spend(found)
        return self.known[field, gram]


class _Compiler:
    """Translates the Need of one attribute into SQL."""

    def __init__(self, counts, field):
        self.counts, self.entry = counts, (counts.name, field)

    def count(self, gram):
        """How many documents have a trigram; see Counts.of."""
        return self.counts.of(self.entry[1], gram)

    def estimate(self, found):
        """At least how many documents have to be looked at to select those of a Need."""
        return min(size for size, _ in self.parts(found))

    def parts(self, found):
        """(documents, trigram or choice) of what is looked up for a Need, the one to start from first."""
        rarest = sorted((self.count(gram), gram) for gram in found.grams)[:KEPT]
        choices = [(sum(map(self.estimate, choice)), choice) for choice in found.choices]
        parts = rarest + choices
        first = min(range(len(parts)), key=lambda i: parts[i][0])
        return [parts.pop(first), *parts]

    def test(self, parts, key):
        """(condition, parameters) that the document `key` has all of the parts."""
        conditions, params = [], []
        for _, part in parts:
            if isinstance(part, str):
                conditions.append(
                    "EXISTS(SELECT 1 FROM grams AS leaf WHERE leaf.name=? AND leaf.field=?"
                    f" AND leaf.gram=? AND leaf.key={key})"
                )
                params += [*self.entry, part]
            else:
                tests = [self.test(self.parts(one), key) for one in part]
                conditions.append(f"({' OR '.join(text for text, _ in tests) or '0'})")
                params += [value for _, values in tests for value in values]
        return f"({' AND '.join(conditions)})", params

    def rows(self, parts):
        """The statement, with the parameters of test(), for the keys of documents with all parts."""
        (_, first), *others = parts
        if isinstance(first, str):
            keys = "SELECT key FROM grams WHERE name=? AND field=? AND gram=?"
        else:
            selected = [self.rows(self.parts(one)) for one in first]
            keys = " UNION ".join(f"SELECT key FROM ({rows})" for rows in selected)
            keys = keys or "SELECT key FROM docs WHERE 0"
        if not others:
            return keys
        text, _ = self.test(others, "held.key")
        return f"SELECT held.key AS key FROM ({keys}) AS held WHERE {text}"


def compiled(source, expr, schema, key):
    """(condition on `key`, statement for the keys, parameters of either) for a valid condition.

    They select a superset of the documents that match. None if the condition needs no trigram, or
    if too many documents have those that it needs, or finding that out costs too much.
    """
    if (found := need(expr, schema)) is None:
        return None
    counts = source.gram_counts
    compiler = _Compiler(counts, expr[0])
    try:
        if (estimate := compiler.estimate(found)) > counts.most:
            return None
        counts.spend(READS_PER_TEST * estimate)
    except _TooCostly:
        return None
    parts = compiler.parts(found)
    text, params = compiler.test(parts, key)
    return text, compiler.rows(parts), params


def keys(source, expr, schema, cap):
    """At most `cap` keys among which are all that can match a valid condition, or None."""
    if (found := compiled(source, expr, schema, "docs.key")) is None:
        return None
    _, rows, params = found
    selected = bulk.keys(source.db, f"({rows}) AS matching WHERE 1", params, limit=cap + 1)
    return set(selected) if len(selected) <= cap else None
