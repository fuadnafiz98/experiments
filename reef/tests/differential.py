"""Generated requests answered by the scan, by the index with its switchable paths off, and with all on.

`Harness.differential` sends each request through the HTTP application three times: with
REEF_INDEX=0, which is the oracle, with every path named in `index_settings.disabled` switched off,
and with everything on. The three response texts must be equal, errors included, except for the
times, the state of the reader cache, and the billing of the shapes in DIFFERS_TODAY. The last two
must also report the same plan, unless the request passed a switch in CHANGES_PLAN.

Worlds (namespaces) and requests depend only on the seed, the profile, the family and the index that
a failure prints, so `differential(profile, family, 1, first=index)` repeats it alone. A world of at
most 400 documents crosses no default threshold, so the shrunk profile draws small ones, and every
new threshold in index_settings has to be added there.
"""

import asyncio
import base64
import json
import os
import random
import re
import struct
import time
import traceback
from collections import Counter
from contextlib import contextmanager
from functools import lru_cache
from itertools import count as numbers
from sys import float_info
from unittest import mock
from uuid import UUID

from reef import (
    ann,
    attributes,
    bodies,
    builder,
    bulk,
    config,
    counts,
    deadline,
    grams,
    index,
    ivf,
    ordered,
    predicate,
    source,
    text,
    text_index,
    vector_cache,
    walk,
    writes,
)
from reef.api import PLAN_HEADER, create_app
from reef.config import index_settings
from reef.index_meta import valid
from reef.layout import read_layout
from reef.plan import SWITCHES
from reef.store import Plan
from reef.worker import MAINTAIN, Worker

KEY = "differential"
REQUESTS_PER_WORLD = 50
PROFILES = ("default", "shrunk")
MODES = ("switches", "pinned", "extensions", "interleaved", "format2")
PRODUCT_NODES = predicate.MAX_NODES


SHRUNK_SETTINGS = {
    "train_min": (16, 40),
    "growth": (2, 4),
    "migrate": (3, 8),
    "filter_budget": (1, 5, 40),
    "attribute_cap": (1, 5, 40),
    "posting_budget": (1, 10, 60),
}
OTHER_SETTINGS = {
    "sample_per_centroid",
    "max_sample",
    "iterations",
    "drain_pause",
    "probe_fraction",
    "min_probes",
    "disabled",
}
SHRUNK_CONSTANTS = {
    (attributes, "WRITE_BATCH"): (3, 7),
    (attributes, "CANDIDATE_FRACTION"): (1, 4),
    (attributes, "MATCHING_KEY_BUDGET"): (3, 40, 500_000),
    (attributes, "MAX_POSTING_BYTES"): (6, 40, 256),
    (attributes, "MAX_STREAM_OPERANDS"): (1, 3, 1000),
    (bulk, "PAGE"): (1, 7, 40),
    (ordered, "MAX_CONDITIONS"): (1, 100),
    (source, "WALKED_PER_READ"): (1, 16, 100_000),
    (source, "SCAN_COST"): (0, 4, 100_000),
    (source, "PER_DEPTH"): (1, 4),
    (source, "PER_GROWTH"): (2, 4),
    (source, "MIN_TESTED"): (1, 3, 32),
    (source, "TESTED_SHARE"): (1, 8, 1000),
    (source, "TESTED_MOST"): (1, 2, 1000),
    (text_index, "KEY_BATCH"): (3, 7),
    (text_index, "MIN_STREAM_BATCH"): (1, 3),
    (text_index, "VECTOR_BATCH"): (3, 7),
    (text_index, "MAX_UNION_POSTINGS"): (0, 20, 500_000),
    (text_index, "MAX_STREAM_TERMS"): (1, 2, 256),
    (text_index, "MAX_FILTER_POSTINGS"): (5, 4096),
    (text_index, "MAX_EXPRESSION_DEPTH"): (2, 64),
    (text_index, "MAX_TESTED_PAGE"): (0, 5, 1000),
    (text_index, "MIN_TESTED_KEYS"): (1, 3, 256),
    (text_index, "READ_PER_TEST"): (0, 1, 1000),
    (ann, "SCAN_BATCH_ROWS"): (3, 7),
    (ann, "MIN_FETCH_CHUNK"): (1, 3),
    (ann, "FETCH_CHUNK_PER_NEEDED"): (1, 4),
    (ann, "STABLE_DIMS"): (2, 8192),
    (ann, "KEY_BATCH"): (2, 7, 1000),
    (source, "SIZE_BATCH"): (2, 1000),
    (vector_cache, "SCORE_ROWS"): (1, 5, 512),
    (vector_cache, "CHANGED_SHARE"): (0, 0.02, 1),
    (vector_cache, "RELOAD_SHARE"): (0.05, 0.25, 2),
    (ivf, "LOG_ROWS"): (5, 50, 100_000),
    (predicate, "MAX_NODES"): (3, 300),
    (predicate, "MAX_DEPTH"): (1, 16),
    (walk, "SELECTIVE"): (0, 2, 8),
    (counts, "MAX_GROUPS"): (3, 10_000),
    (grams, "MAX_GRAMS"): (1, 24),
    (grams, "KEPT"): (1, 2, 4),
    (grams, "COMMON"): (1, 2, 20),
    (counts, "MAX_MEMBERSHIPS"): (20, 10_000_000),
}


def draw_thresholds(rng, profile):
    """Draw the (object, attribute, value) thresholds that a world is written and queried under."""
    if profile == "default":
        return []
    places = [(index_settings, name, choices) for name, choices in SHRUNK_SETTINGS.items()]
    places += [(*place, choices) for place, choices in SHRUNK_CONSTANTS.items()]
    return [(owner, name, rng.choice(choices)) for owner, name, choices in places]


class Everything(set):
    """A set of every name but `kept`, so no path has to be registered to be switched off."""

    def __init__(self, kept=()):
        self.kept = kept
        self.asked = set()

    def __contains__(self, name):
        self.asked.add(name)
        return name not in self.kept


class Nothing(Everything):
    """An empty set that remembers which names were looked up."""

    def __contains__(self, name):
        self.asked.add(name)
        return False


@contextmanager
def replaced(*values):
    """Set each (object, attribute, value) while the block runs."""
    before = [(owner, name, getattr(owner, name)) for owner, name, _ in values]
    try:
        for place in values:
            setattr(*place)
        yield
    finally:
        for place in before:
            setattr(*place)


@contextmanager
def environment(**values):
    """Set environment variables (None removes one) while the block runs."""
    before = {name: os.environ.get(name) for name in values}

    def put(items):
        for name, value in items.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    try:
        put(values)
        yield
    finally:
        put(before)


LONG = "long " * 60
ODD = ["\0", "a\0b", 'say "hi"', "back\\slash", "\ud7ff", "\ue000", "a\ud7ff", "a\ue000", "𝄞", "é", ""]
WORDS = (
    "reef reefs coral corals run running runs runner the and of water waters café cafe CAFÉ naïve "
    "naive Straße strasse kelp Kelp KELP tide tides tidal tid ab abc abcd zebra 10 9 42 don't "
    'anticonstitutionnellement 𝄞 \ue000x a\0b back\\slash "quoted" 珊瑚 emoji🐠 \ud7ff a\ud7ff a\ud7ffb a\ue000'
).split(" ")
VALUES = {
    "string": ["w", "x", "y", "Y", "10", "9", "apple", "apple pie", "Apfel", LONG, LONG + "b", *ODD],
    "uint": [0, 1, 2, 3, 9, 10, 2**53 + 1, 2**63 - 1, 2**63, 2**63 + 1, 2**64 - 1],
    "int": [0, 1, 2, 3, -1, -3, 10, -(2**63), 2**63 - 1, 2**53 + 1],
    "float": [0.0, -0.0, 0.1, 0.2, 0.3, 1, 1.5, -2.5, 1e16, 1e300, -1e300, 5e-324]
    + [0.30000000000000004, 1 / 3, float_info.max],
    "bool": [True, False],
    "uuid": [str(UUID(int=step * 0x0123456789ABCDEF)) for step in range(6)],
    "datetime": [
        "2024-01-31T23:59:59.123Z",
        "2024-01-31T23:59:59.123999+00:00",
        "2024-02-01",
        "2024-02-01T01:00:00+01:00",
        "2024-02-29T12:00:00",
        "1969-12-31T23:59:59.999Z",
        "0001-01-01T00:00:00Z",
        "9999-12-31T23:59:59Z",
    ],
}
SCALARS = {
    "s": "string",
    "cat": "string",
    "u": "uint",
    "n": "int",
    "f": "float",
    "b": "bool",
    "g": "uuid",
    "d": "datetime",
}
ARRAYS = {name + "s": "[]" + kind for name, kind in SCALARS.items() if name != "cat"}
FILTERABLE = SCALARS | ARRAYS
HIDDEN = {
    "hidden": {"type": "string", "filterable": False},
    "rank": {"type": "int", "filterable": False},
}
TEXTS = ("title", "body", "words")
DIMENSIONS = 3
VECTORS = {"v": "f32", "h": "f16", "c": "i8"}
CATEGORIES = ["w", "w", "w", "w", "w", "x", "y", "z", "10", "9"]
ANALYZERS = [
    True,
    {"stemming": True, "remove_stopwords": True},
    {"ascii_folding": True},
    {"case_sensitive": True, "k1": 2.0, "b": 0.0},
    {"tokenizer": "whitespace", "k1": 0.5, "b": 1.0, "k3": 1.0},
    {"max_token_length": 5, "stemming": True},
    {"tokenizer": "word_v2", "ascii_folding": True},
]


def _chance(rng, probability):
    return rng.random() < probability


def _some(rng, choices, low, high):
    return rng.choices(choices, k=rng.randint(low, high))


def _value(rng, kind):
    if kind.startswith("[]"):
        if _chance(rng, 0.1):
            return [LONG] * rng.randint(1, 2) if kind == "[]string" else []
        return _some(rng, VALUES[kind[2:]], 0, 4)
    if kind == "string" and _chance(rng, 0.7):
        return rng.choice(CATEGORIES)
    return rng.choice(VALUES[kind])


def _vector(rng, name):
    """Return one of so few vectors that whole vectors repeat, the zero vector among them."""
    if VECTORS.get(name) == "i8":
        return rng.choices([-128, -1, 0, 0, 1, 127], k=DIMENSIONS)
    return rng.choices([0, 0, 1, -1, 0.5, 0.1, 100.25], k=DIMENSIONS)


def _text(rng, low=0, high=12):
    words = rng.choices(WORDS, [1 / (rank + 1) for rank in range(len(WORDS))], k=rng.randint(low, high))
    return rng.choice([" ", " ", ". ", "\n"]).join(words)


def _words(rng, low, high):
    return " ".join(_some(rng, WORDS[:24] if _chance(rng, 0.8) else WORDS, low, high))


def _document(rng, key):
    row = {"id": key, "blob": base64.b64encode(rng.randbytes(3)).decode()}
    for name, kind in FILTERABLE.items():
        row[name] = _value(rng, kind)
    row["cat"] = rng.choice(CATEGORIES)
    row["title"], row["body"] = _text(rng), _text(rng, 1, 5)
    row["words"] = _some(rng, WORDS, 0, 5)
    row["hidden"], row["rank"] = rng.choice(CATEGORIES), rng.choice([0, 1, 2, 10])
    row["sparse"] = {rng.choice("pqr"): rng.choice([0.1, 1, -2]) for _ in range(rng.randint(0, 3))}
    for name in sorted(row.keys() - {"id"}):
        if _chance(rng, 0.15):
            row[name] = None
        elif _chance(rng, 0.1):
            del row[name]
    row["late"] = [_vector(rng, "late") for _ in range(rng.randint(0, 3))]
    return row | {name: _vector(rng, name) for name in VECTORS}


def _schema(rng, id_kind):
    matching = {"filterable": True, "glob": True, "regex": True, "fuzzy": True}
    schema = FILTERABLE | {
        "id": id_kind,
        "blob": "bytes",
        **HIDDEN,
        "title": {"type": "string", "full_text_search": rng.choice(ANALYZERS), **matching},
        "body": {"type": "string", "full_text_search": rng.choice(ANALYZERS)},
        "words": {
            "type": "[]string",
            "full_text_search": rng.choice([True, {"tokenizer": "pre_tokenized_array"}]),
        },
        "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
        "late": {"type": f"[][{DIMENSIONS}]f32", "ann": rng.choice([False, {"late_interaction": True}])},
    }
    metrics = ["cosine_distance", "euclidean_squared", "dot_product"]
    for name, element in VECTORS.items():
        settings = True if _chance(rng, 0.6) else {"distance_metric": rng.choice(metrics)}
        schema[name] = {"type": f"[{DIMENSIONS}]{element}", "ann": settings}
    schema["s"] = {"type": "string", "glob": True, "fuzzy": True, "filterable": True}
    return schema


def _identifiers(rng, kind):
    """Return distinct ids whose text order differs from their numeric order."""
    if kind == "uuid":
        return [str(UUID(int=rng.getrandbits(128))) for _ in range(450)]
    plain = rng.sample(range(2_000), 430)
    if kind == "uint":
        special = [value for value in VALUES["uint"] if value > 2_000]
        ids = special + plain
    else:
        ids = [*ODD, "a", "B", "007", *map(str, plain)]
    ids = list(dict.fromkeys(ids))
    front = rng.sample(ids[:20], 10)
    rest = [key for key in ids if key not in front]
    rng.shuffle(rest)
    return front + rest


class World:
    """Three to four related namespaces in the shared database, with the values requests draw from."""

    def __init__(self, name, rng, thresholds):
        self.thresholds = thresholds
        self.id_kind = rng.choice(["uint", "string", "uuid"])
        self.metric = rng.choice(["cosine_distance", "euclidean_squared"])
        self.schema = _schema(rng, self.id_kind)
        size = rng.choice([0, 1, rng.randint(2, 12), rng.randint(13, 60), *[rng.randint(61, 400)] * 3])
        self.ids = _identifiers(rng, self.id_kind)[: max(4, size + size // 10)]
        self.main, self.branch, self.other, self.sealed = (f"{name}-{part}" for part in "abce")
        self.script = self._writes(rng, size)
        self.names = list(dict.fromkeys(namespace for namespace, _ in self.script))

    def pick(self, rng):
        """Pick the namespace of one request, mostly the one with the longest history."""
        return rng.choice([self.main, self.main, *self.names])

    def _create(self, rng, namespace, keys):
        body = {"schema": self.schema, "distance_metric": self.metric, "create_namespace": True}
        if keys:
            body["upsert_rows"] = [_document(rng, key) for key in keys]
        return namespace, body

    def _changes(self, rng, namespace, scale):
        """Make replacements, patches and deletes, then upserts that bring some deleted ids back."""
        keys = rng.sample(self.ids, min(scale, len(self.ids)))
        half = len(keys) // 2
        yield namespace, {"upsert_rows": [_document(rng, key) for key in keys[:half]]}
        patches = []
        for key in keys[half:]:
            row = _document(rng, key)
            fields = rng.sample(sorted(row.keys() - {"id", *VECTORS, "late"}), rng.randint(1, 4))
            patches.append({"id": key} | {name: row[name] for name in fields})
        deleted = rng.sample(keys, len(keys) // 3)
        yield namespace, {"patch_rows": patches}
        yield namespace, {"deletes": deleted}
        back = deleted[: len(deleted) // 2]
        yield namespace, {"upsert_rows": [_document(rng, key) for key in back]}

    def _writes(self, rng, size):
        def changes(namespace, scale):
            return [step for step in self._changes(rng, namespace, scale) if any(step[1].values())]

        first = self.ids[: size - size // 5]
        script = [self._create(rng, self.main, first)]
        if size:
            script += changes(self.main, max(3, size // 5))
            if _chance(rng, 0.3):
                analyzer = {"type": "string", "full_text_search": rng.choice(ANALYZERS)}
                script.append((self.main, {"schema": {"body": analyzer}}))
            if _chance(rng, 0.4):
                shown = {name: spec | {"filterable": True} for name, spec in HIDDEN.items()}
                script.append((self.main, {"schema": shown}))
        script.append((self.branch, {"branch_from_namespace": self.main}))
        if size:
            script += changes(self.branch, max(3, size // 6))
            script += changes(self.main, max(3, size // 12))
        script.append(self._create(rng, self.other, rng.sample(self.ids, min(len(self.ids), size // 2))))
        if _chance(rng, 0.35):
            target = {"mode": "customer-managed", "key_name": "k"}
            copy = {"source_namespace": self.main, "dest_encryption": target}
            script.append((self.sealed, {"copy_from_namespace": copy}))
        return script


_ORDER = ["Lt", "Lte", "Gt", "Gte"]
_PATTERNS = ["a*", "*pp*", "?", "[wx]", "[!w]*", "{w,x,10}", "*\ue000", "Y", "*", "[", "re*f*"]


def _operand(rng, world, name):
    """Return a value of the attribute's element type, or now and then null or another type."""
    roll = rng.random()
    if roll < 0.04:
        return None
    if roll < 0.06:
        return rng.choice([True, 1, "x", 1.5, -1, [], ["w"], 2**64, {}])
    if name == "id":
        return rng.choice(world.ids)
    kind = FILTERABLE[name].removeprefix("[]")
    if kind == "datetime" and _chance(rng, 0.2):
        return rng.choice([0, -1, 1_706_745_599_123, 2**70, -(2**70)])
    return _value(rng, kind)


def _value_leaf(rng, world):
    name = rng.choice([*FILTERABLE, "cat", "id", "id"])
    if FILTERABLE.get(name, "").startswith("[]"):
        ops = ["Contains", "ContainsAny", "Eq", *("Any" + op for op in _ORDER), *_ORDER]
        op = rng.choice(
            [*ops, "Contains", "ContainsAny", "NotContains", "NotContainsAny", "NotEq", "In"]
        )
        if op in ("Eq", "NotEq", "In", *_ORDER):
            values = [_operand(rng, world, name) for _ in range(rng.randint(0, 3))]
            return [name, op, None if _chance(rng, 0.1) else values]
    else:
        op = rng.choice(["Eq", "Eq", "In", "In", "NotEq", "NotIn", *_ORDER, *_ORDER])
    if op.removeprefix("Not") in ("In", "ContainsAny"):
        return [name, op, [_operand(rng, world, name) for _ in range(rng.choice([0, 1, 2, 3, 12]))]]
    return [name, op, _operand(rng, world, name)]


def _interval(rng, world, name):
    """Return an And of comparisons of one attribute, which the ordered index reads as one range."""
    ops = [rng.choice(["Gt", "Gte"]), rng.choice(["Lt", "Lte"]), *rng.sample(_ORDER, rng.randint(0, 1))]
    return ["And", [[name, op, _operand(rng, world, name)] for op in ops]]


REGEXES = [
    "^a",
    "re+f",
    "[",
    "10|9",
    "x$",
    "pple",
    "(?i)KELP",
    "ap(ple|fel)",
    "ap(ple|.)",
    "a\\x00b",
    "or.l",
]


def _pattern_leaf(rng):
    roll = rng.randrange(4)
    if roll == 0:
        return [rng.choice(["s", "title"]), "Regex", rng.choice(REGEXES)]
    if roll == 1:
        steps = [{"min_query_chars": 3, "distance": 0}, {"min_query_chars": 6, "distance": 1}]
        options = {"max_edit_distance": steps, "case_sensitive": _chance(rng, 0.5)}
        word = rng.choice(["coral", "corral", "aple pie"])
        return [rng.choice(["s", "title"]), "Fuzzy", word, options]
    op = rng.choice(["Glob", "NotGlob", "IGlob", "NotIGlob"])
    return [rng.choice(["s", "ss", "title"]), op, rng.choice(_PATTERNS)]


def word_leaf(rng, prefix=0.25):
    """Return a condition on the words of a text."""
    name = rng.choice(TEXTS)
    op = "Contains" + rng.choice(["AllTokens", "AnyToken", "AnyToken", "TokenSequence"])
    query = _words(rng, 0 if _chance(rng, 0.1) else 1, 3)
    if name == "words" or _chance(rng, 0.2):
        query = query.split(" ")
    if not _chance(rng, prefix):
        return [name, op, query]
    if isinstance(query, str):
        query = query[: rng.randint(1, len(query))] if query else query
    return [name, op, query, {"last_as_prefix": True}]


def make_filter(rng, world, words=0.12, depth=0):
    """Return a filter over every operator, with empty and single-child And and Or among its nodes."""
    roll = rng.random()
    if depth < 3 and roll < 0.35:
        size = rng.choice([0, 1, 1, 2, 2, 3])
        children = [make_filter(rng, world, words, depth + 1) for _ in range(size)]
        return [rng.choice(["And", "And", "Or"]), children]
    if depth < 3 and roll < 0.42:
        return ["Not", make_filter(rng, world, words, depth + 1)]
    if _chance(rng, words):
        return word_leaf(rng)
    if _chance(rng, 0.08):
        return _interval(rng, world, rng.choice([*SCALARS, "id"]))
    if _chance(rng, 0.08):
        return _pattern_leaf(rng)
    if _chance(rng, 0.03):
        return rng.choice([["hidden", "Eq", "w"], ["hidden", "In", ["w", "x"]], ["rank", "Gt", 1]])
    if _chance(rng, 0.01):
        return rng.choice([["nope", "Eq", 1], ["s", "Near", "x"], ["And"], []])
    return _value_leaf(rng, world)


def _paged(rng, body, offset=0.35):
    body[rng.choice(["limit", "top_k"])] = rng.choice([1, 2, 3, 5, 10, 25, 100, 1000, 9000])
    if _chance(rng, offset):
        body["offset"] = rng.choice([0, 1, 2, 7, 30, 500])
    return body


def _projected(rng, body):
    names = ["id", "s", "f", "d", "u", "title", "ns", "sparse", "late", "blob", *VECTORS]
    roll = rng.random()
    if roll < 0.15:
        body["include_attributes"] = _chance(rng, 0.7)
    elif roll < 0.4:
        body["include_attributes"] = rng.sample(names, rng.randint(0, 4))
    elif roll < 0.5:
        body["exclude_attributes"] = rng.sample(names, rng.randint(0, 4))
    return body


def _maybe_filtered(rng, world, body, probability=0.6):
    if _chance(rng, probability):
        body["filters"] = make_filter(rng, world)
    return body


def ordered_request(rng, world):
    """Return a request sorted by one attribute or by several."""
    names = [*SCALARS, "id", "id", "title"]
    pairs = [
        [name, rng.choice(["asc", "desc"])] for name in rng.sample(names, rng.choice([1, 1, 1, 2, 3]))
    ]
    if _chance(rng, 0.2):
        pairs[1:] = [["id", rng.choice(["asc", "asc", "desc"])]]
    elif _chance(rng, 0.15):
        pairs = [[name, rng.choice(["asc", "desc"])] for name in rng.sample(["u", "n", "f", "d"], 2)]
        pairs += rng.choice([[], [["id", "asc"]]])
    body = _maybe_filtered(rng, world, {"rank_by": pairs[0] if len(pairs) == 1 else pairs})
    if pairs[0][0] in SCALARS and _chance(rng, 0.15):
        body["filters"] = _interval(rng, world, pairs[0][0])
    return _projected(rng, _paged(rng, body))


def _aggregates(rng, simple):
    if not simple and _chance(rng, 0.3):
        distinct = {f"d{i}": ["CountDistinct", rng.choice([*SCALARS, "id"])] for i in range(2)}
        return {"n": ["Count"], **distinct} if _chance(rng, 0.5) else {"d": distinct["d0"]}
    choices = [["Count"], ["Count", rng.choice([*FILTERABLE, "id"])]]
    if not simple:
        number = rng.choice(["u", "n", "f"])
        scalar = rng.choice([*SCALARS, "id"])
        choices += [
            [rng.choice(["Sum", "Avg", "Min", "Max"]), number],
            [rng.choice(["Min", "Max", "Distinct", "CountDistinct"]), scalar],
            ["ApproxPercentile", number, rng.choice([0, 0.5, 0.99, 1])],
            ["Sum", ["Cast", "float", number]],
            ["Max", ["DateTrunc", "day", "d"]],
            ["Sum", ["Greatest", "n", 0]],
            ["Max", ["Sub", "d", "d"]],
            ["Avg", ["Cast", "int", "f"]],
        ]
    return {f"a{i}": rng.choice(choices) for i in range(rng.randint(1, 3))}


def count_request(rng, world):
    """Return a request for counts and other aggregates over the rows of a filter."""
    body = {
        "aggregate_by": {"n": ["Count"]} if _chance(rng, 0.6) else _aggregates(rng, _chance(rng, 0.3))
    }
    return _maybe_filtered(rng, world, body, 0.85)


def group_request(rng, world):
    """Return a request for aggregates per value of attributes, of array elements or of expressions."""
    groups = []
    for _ in range(rng.choice([1, 1, 1, 2])):
        roll = rng.random()
        if roll < 0.55:
            groups.append(rng.choice([*SCALARS, "f", "cat"]))
        elif roll < 0.8:
            groups.append({"each": ["ForEachUnique", rng.choice([*ARRAYS, "cat"])]})
        elif roll < 0.9:
            groups.append(
                {"day": [rng.choice(["DateTrunc", "DatePart"]), rng.choice(["day", "hour"]), "d"]}
            )
        else:
            groups.append(rng.choice([*ARRAYS, "id", {"same": "s"}, {"half": ["Div", "n", 2]}]))
    aggregates = {"n": ["Count"]} if _chance(rng, 0.6) else _aggregates(rng, False)
    body = {"aggregate_by": aggregates, "group_by": groups}
    if _chance(rng, 0.5):
        _paged(rng, body)
    return _maybe_filtered(rng, world, body)


def _bm25_leaf(rng, prefix=0.0):
    name = rng.choice(TEXTS)
    query = _words(rng, 0 if _chance(rng, 0.03) else 1, 5)
    if name == "words" or _chance(rng, 0.1):
        query = query.split(" ")
    if not _chance(rng, prefix):
        return [name, "BM25", query]
    if isinstance(query, str):
        query = query[: rng.randint(1, len(query))] if query else query
    return [name, "BM25", query, {"last_as_prefix": True}]


def _bm25(rng, prefix=0.0):
    roll = rng.random()
    if roll < 0.7:
        return _bm25_leaf(rng, prefix)
    if roll < 0.9:
        return [rng.choice(["Sum", "Max"]), [_bm25_leaf(rng, prefix) for _ in range(rng.randint(1, 3))]]
    return ["Product", rng.choice([0, 0.5, 3]), _bm25_leaf(rng, prefix)]


def bm25_request(rng, world):
    """Return a request that ranks texts without a filter."""
    return _projected(rng, _paged(rng, {"rank_by": _bm25(rng)}))


def bm25_filter_request(rng, world):
    """Return a request that ranks texts with a filter, often one that is read as a stream."""
    body = _maybe_filtered(rng, world, bm25_request(rng, world), 1)
    if _chance(rng, 0.3):
        categories = rng.choice(["w", ["w"], ["w", "x", "9"]])
        body["filters"] = ["cat", "Eq" if categories == "w" else "In", categories]
        if _chance(rng, 0.3):
            body["filters"] = ["And", [body["filters"]]]
    return body


def word_filter_request(rng, world):
    """Return a request with a condition on words, for a page, a count or groups."""
    clause = word_leaf(rng)
    if _chance(rng, 0.2):
        clause = ["Not", clause]
    if _chance(rng, 0.6):
        clause = [rng.choice(["And", "And", "Or"]), [clause, make_filter(rng, world, 0.3, 2)]]
    family = rng.choice([ordered_request, ordered_request, count_request, group_request])
    return family(rng, world) | {"filters": clause}


def prefix_request(rng, world):
    """Return a request that takes the last word of a text as a prefix, to rank or to filter."""
    if _chance(rng, 0.3):
        return ordered_request(rng, world) | {"filters": word_leaf(rng, prefix=1)}
    return _maybe_filtered(rng, world, _projected(rng, _paged(rng, {"rank_by": _bm25(rng, 0.9)})), 0.5)


def _score(rng, world, depth=0):
    roll = rng.randrange(11)
    if roll <= 1:
        return _bm25_leaf(rng, 0.1)
    if roll == 2:
        return ["Attribute", "u"]
    if roll == 3:
        value = rng.choice(
            [["Attribute", rng.choice("un")], ["Dist", ["Attribute", rng.choice("nf")], 2]]
        )
        return ["Saturate", value, {"midpoint": rng.choice([1, 10]), "exponent": rng.choice([1, 0.5])}]
    if roll == 4:
        origin = rng.choice(["2024-02-01T00:00:00Z", "2020-01-01"])
        return ["Decay", ["Dist", ["Attribute", "d"], origin], {"midpoint": rng.choice(["7d", "1w"])}]
    if roll == 5:
        return ["sparse", "SparseKNN", {"p": 1, "q": rng.choice([0.5, -1])}]
    if roll == 6 and depth < 2:
        weight = rng.choice([0.5, 2, 0])
        return ["Product", *rng.sample([weight, _score(rng, world, depth + 1)], 2)]
    if roll == 8:
        parts = [rng.choice([0, 0.1]), ["Attribute", rng.choice("nfu")], ["Attribute", "u"]]
        return [rng.choice(["Max", "Max", "Sum"]), rng.sample(parts, rng.randint(1, 3))]
    if roll == 9:
        distance = ["Dist", ["Attribute", rng.choice("nfu")], rng.choice([0, 0.5, 2**53])]
        return ["Decay", distance, {"midpoint": rng.choice([0.5, 3]), "exponent": rng.choice([1, 2])}]
    if roll == 10 and depth < 2:
        inner = [_score(rng, world, depth + 1) for _ in range(rng.randint(1, 2))]
        value = inner[0] if len(inner) == 1 else [rng.choice(["Sum", "Max"]), inner]
        return [rng.choice(["Saturate", "Decay"]), value, {"midpoint": rng.choice([0.5, 3])}]
    return make_filter(rng, world, 0.3, 2)


def formula_request(rng, world):
    """Return a request for scores computed from texts, attributes and conditions together."""
    scores = [_score(rng, world) for _ in range(rng.randint(1, 3))]
    if _chance(rng, 0.7):
        scores.append(_bm25_leaf(rng))
    body = {"rank_by": [rng.choice(["Sum", "Sum", "Max"]), scores]}
    return _projected(rng, _paged(rng, _maybe_filtered(rng, world, body, 0.4)))


def _target(rng, name):
    roll = rng.random()
    if roll < 0.1:
        return [0] * DIMENSIONS
    if roll < 0.13:
        return [1e200, 0, 1]
    vector = _vector(rng, name) if roll < 0.7 or name == "c" else [rng.gauss(0, 1) for _ in range(3)]
    if roll > 0.9:
        return base64.b64encode(struct.pack(f"<{DIMENSIONS}f", *vector)).decode()
    return vector


def vector_request(rng, world):
    """Return a request for the nearest vectors without a filter."""
    name = rng.choice([*VECTORS, *VECTORS, *VECTORS, "late"])
    target = (
        _target(rng, name) if name != "late" else [_vector(rng, name) for _ in range(rng.randint(1, 2))]
    )
    body = {"rank_by": [name, rng.choice(["ANN", "ANN", "kNN"]), target]}
    if _chance(rng, 0.1):
        body["distance_metric"] = rng.choice(["cosine_distance", "euclidean_squared"])
    return _projected(rng, _paged(rng, body))


def vector_filter_request(rng, world):
    """Return a request for the nearest vectors among the rows of a filter."""
    return _maybe_filtered(rng, world, vector_request(rng, world), 1)


def sparse_request(rng, world):
    """Return a request for the best sparse vectors, half of them among the rows of a filter."""
    weights = {name: rng.choice([1, 0.5, -1, 0, 7]) for name in rng.sample("pqrz", rng.randint(0, 4))}
    body = {"rank_by": ["sparse", "SparseKNN", weights]}
    return _projected(rng, _maybe_filtered(rng, world, _paged(rng, body), 0.5))


def per_request(rng, world):
    """Return a request for at most a few results per value of some attributes."""
    family = rng.choice(
        [ordered_request, bm25_request, bm25_filter_request, formula_request, vector_request]
    )
    body = family(rng, world)
    total = body.pop("limit", None) or body.pop("top_k")
    names = rng.sample(["cat", "s", "b", "ss", "u", "f", "id"], rng.choice([1, 1, 2]))
    return body | {"limit": {"total": total, "per": {"attributes": names, "limit": rng.randint(1, 3)}}}


def highlight_request(rng, world):
    """Return a request for values computed for the rows of a page: fragments, distances and scores."""
    family = rng.choice(
        [bm25_request, bm25_request, bm25_filter_request, prefix_request, vector_request]
    )
    body = family(rng, world)
    computed = {}
    if _chance(rng, 0.75):
        options = {"fragment_by": rng.choice(["word", "sentence", "paragraph", "none"])}
        if _chance(rng, 0.5):
            options["include_offsets"] = rng.choice(["codepoints", "utf-8", "utf-16"])
        name = rng.choice(["title", "title", "body", "body", "words"])
        clauses = [[name, "BM25", _words(rng, 1, 3)] for _ in range(2)]
        clauses.append([name, "ContainsTokenSequence", _words(rng, 1, 2)])
        clauses.append([name, "ContainsAnyToken", _words(rng, 1, 1), {"last_as_prefix": True}])
        if _chance(rng, 0.85):
            options["rank_fragments_by"] = rng.choice(clauses)
        computed["marked"] = ["Highlight", name, options]
    if _chance(rng, 0.4):
        name = rng.choice([*VECTORS])
        computed["distance"] = [name, "VectorDist", _vector(rng, name)]
    if _chance(rng, 0.3) or not computed:
        computed["score"] = _bm25(rng, 0.2)
    return body | {"compute_attributes": computed}


def multi_request(rng, world):
    """Return a request with several queries over one snapshot, some of them fused."""
    fuse = _chance(rng, 0.4)
    ranked = [ordered_request, bm25_request, bm25_filter_request, vector_filter_request, per_request]
    choices = ranked if fuse else [*ranked, count_request, count_request, group_request, formula_request]
    parts = [rng.choice(choices)(rng, world) for _ in range(rng.randint(2 if fuse else 1, 4))]
    if _chance(rng, 0.2):
        parts.append(rng.choice(parts))
    body = {"queries": parts}
    if fuse:
        options = {
            "rank_constant": rng.choice([1, 60]),
            "weights": [rng.choice([1, 0.3]) for _ in parts],
        }
        body["rerank_by"] = ["RRF", options] if _chance(rng, 0.5) else ["RRF"]
        if _chance(rng, 0.6):
            _paged(rng, body)
    return body


FAMILIES = {
    "ordered": ordered_request,
    "count": count_request,
    "group": group_request,
    "bm25": bm25_request,
    "bm25_filter": bm25_filter_request,
    "word_filter": word_filter_request,
    "prefix": prefix_request,
    "formula": formula_request,
    "vector": vector_request,
    "vector_filter": vector_filter_request,
    "per": per_request,
    "highlight": highlight_request,
    "multi": multi_request,
    "sparse": sparse_request,
}


def _spoil(rng, body):
    """Break a request in one place; every path has to refuse it with the same words."""
    part = rng.choice(body["queries"]) if "queries" in body and _chance(rng, 0.7) else body
    limits = [0, -1, 10_001, "5", None, 2.5, {"total": 5, "per": 1}, {"total": 0}]
    changes = [
        {"limit": rng.choice(limits)},
        {"limit": 5, "top_k": 5},
        {"offset": rng.choice([-1, 10_000, "1", None])},
        {"include_attributes": ["nope"]},
        {"include_attributes": True, "exclude_attributes": []},
        {"rank_by": rng.choice([None, [], ["nope", "asc"], ["v", "ANN", [1]], ["hidden", "BM25", "x"]])},
        {"rank_by": ["v", "ANN", [1, "x", 0]]},
        {"aggregate_by": {"n": ["Sum", "s"]}},
        {"aggregate_by": {}},
        {"group_by": ["nope"]},
        {"filters": rng.choice([["nope", "Eq", 1], ["u", "Eq", -1], ["d", "Gt", "soon"], "x", ["Not"]])},
        {"distance_metric": "manhattan"},
        {"surprise": 1},
    ]
    part.update(rng.choice(changes))
    return body


def make_request(rng, world, family):
    """Return one request body of a family; about one in sixteen is invalid on purpose."""
    body = json.loads(json.dumps(FAMILIES[family](rng, world)))
    if _chance(rng, 0.1):
        body["vector_encoding"] = "base64"
    if _chance(rng, 0.05):
        body["consistency"] = {"level": rng.choice(["strong", "eventual"])}
    return _spoil(rng, body) if _chance(rng, 0.06) else body


DISTANCES = [0, 0.0, 0.5, 1, 1.0, 2, -1, 0.29289321881345254, 1e-9, 100, 10100.25, -0.5, 1e308]


def extend_request(rng, body):
    """Let a request use what config.extensions allows, where it has a place for it."""
    parts = body.get("queries", [body])
    for part in parts if isinstance(parts, list) else []:
        if not isinstance(part, dict):
            continue
        rank = part.get("rank_by")
        if isinstance(rank, list) and len(rank) == 3 and rank[1] in ("ANN", "kNN"):
            if _chance(rng, 0.8):
                part["max_distance"] = rng.choice(DISTANCES)
        if _chance(rng, 0.05):
            unknown = ["surprise", rng.choice(["Eq", "NotEq", "In"]), rng.choice([None, 1, ["a"]])]
            part["filters"] = ["And", [part["filters"], unknown]] if part.get("filters") else unknown
    return body


def _bounded(expr):
    """Whether equality conditions alone bound the documents a filter can match."""
    if not isinstance(expr, list) or len(expr) < 2:
        return False
    if expr[0] in ("And", "Or") and isinstance(expr[1], list):
        return (any if expr[0] == "And" else all)(map(_bounded, expr[1]))
    return expr[1] in ("Eq", "In", "Contains", "ContainsAny")


def _loses_prefix(query):
    """Whether some analyzer drops every word of a query, so nothing is left to take as a prefix."""
    return any(
        text.tokenize_query(query, config, last_as_prefix=True)[1] is None for config in ANALYZERS
    )


def _exact_text(expr):
    """Whether a ranking combines BM25 leaves only, none of them with a prefix."""
    if not isinstance(expr, list) or len(expr) < 2:
        return False
    if expr[0] in ("Sum", "Max") and isinstance(expr[1], list):
        return all(map(_exact_text, expr[1]))
    if expr[0] == "Product":
        return any(map(_exact_text, expr[1:]))
    if expr[1] != "BM25":
        return False
    return len(expr) < 4 or not expr[3].get("last_as_prefix") or _loses_prefix(expr[2])


def _nearest(expr):
    return isinstance(expr, list) and len(expr) == 3 and expr[1] in ("ANN", "kNN")


DIFFERS_TODAY = {
    "filter bounded by equality conditions": lambda part: _bounded(part.get("filters")),
    "ranking by exact words": lambda part: _exact_text(part.get("rank_by")),
    "nearest vectors": lambda part: _nearest(part.get("rank_by")),
}


def _streamed(part, op):
    """Whether a ranking by exact words has a filter that amounts to one condition with `op`."""
    if not (_exact_text(part.get("rank_by")) and _bounded(part.get("filters"))):
        return False
    return attributes.normalised(part["filters"])[1] == op


def _single_nearest(part):
    limit = part.get("limit", part.get("top_k"))
    return _nearest(part.get("rank_by")) and limit == 1 and not part.get("offset")


DIFFERS_WHEN_ENABLED = {
    "normalise": lambda part: _streamed(part, "Eq"),
    "in-stream": lambda part: _streamed(part, "In"),
    "term-budget": lambda part: _exact_text(part.get("rank_by")) and _bounded(part.get("filters")),
    "wide-vector": _single_nearest,
}


CHANGES_PLAN = {"computed-page", "normalise", "in-stream", "term-budget", "wide-vector"}
CHANGES_PLAN |= {
    "walk-documents",
    "walk-predicate",
    "walk-two-keys",
    "count-predicate",
    "group-predicate",
}
CHANGES_PLAN |= {"text-ranges", "float-equality", "array-ranges", "glob-prefix"}
CHANGES_PLAN |= {"pattern-grams", "fuzzy-grams"}
CHANGES_PLAN |= {
    "matching-predicate",
    "bm25-filter",
    "bm25-filter-composite",
    "bm25-prefix",
    "vector-membership",
    "per-deepen",
    "pinned-index",
    "sparse-index",
    "formula-columns",
}


def accounting_differs(body, shapes=DIFFERS_TODAY):
    """Whether any part of a request is one of the `shapes`; computed attributes always scan."""
    parts = body.get("queries", [body])
    return isinstance(parts, list) and any(
        isinstance(part, dict) and "compute_attributes" not in part and shape(part)
        for part in parts
        for shape in shapes.values()
    )


_TIMES = re.compile(rb'"(server_total_ms|query_execution_ms|lock_wait_ms)":[0-9]+')
_CACHE = re.compile(rb'"cache_hit_ratio":[0-9.]+,"cache_temperature":"[a-z]+"')
_WRITTEN = re.compile(rb'"last_included_write_at":"[^"]*"')
COLD = b'"cache_hit_ratio":0.0,"cache_temperature":"cold"'
_READ = re.compile(rb'"(?:billable_logical_bytes_queried|exhaustive_search_count)":([0-9]+)')


class Difference(AssertionError):
    """Two paths answered one request differently."""


class Answer:
    """The status, text and plan of one response; the text is split into result and accounts."""

    def __init__(self, status, text, plan=None):
        self.status, self.text, self.plan = status, text, plan
        self.result, mark, accounts = text.rpartition(b',"billing":')
        if not mark:
            self.result, accounts = text, b""
        accounts = _TIMES.sub(rb'"\1":0', accounts)
        self.read = [int(amount) for amount in _READ.findall(accounts)]
        self.unread = _READ.sub(b"", accounts)

    def differs(self, scan, exempt, most=None):
        """Return what differs from the answer of the scan, or None.

        An exempt request may be billed anything up to what the answer `most` (the scan) was.
        """
        if 500 in (self.status, scan.status):
            return "unhandled exception"
        if self.status != scan.status:
            return "status"
        if self.result != scan.result:
            return "result"
        if self.unread != _CACHE.sub(COLD, scan.unread):
            return "accounts"
        if exempt:
            above = any(map(int.__gt__, self.read, (most or scan).read))
            return "billed more than a scan" if above else None
        return None if self.read == scan.read else "billing"


EVERY_DOCUMENT = {"rank_by": ["id", "asc"], "limit": 1000, "include_attributes": True}


class Looks:
    """An event that is set once it has been looked at `most` times."""

    def __init__(self, most):
        self.left = most

    def is_set(self):
        self.left -= 1
        return self.left < 0

    def wait(self, timeout):
        return self.is_set()


class Harness:
    """One application on one database that holds every world built so far."""

    def __init__(self, path, seed, mode=None, database="differential.db"):
        """Open the application; `mode` is one of MODES, or None.

        None compares settled namespaces with all paths on or off.
        """
        self.seed = seed
        self.mode = mode
        self.single = Counter()
        self.pinned = []
        self.app = create_app(path / database, KEY)
        self.store = self.app.state.startup.store
        self.loop = asyncio.new_event_loop()
        self.worlds = {}
        self.statuses = Counter()
        self.twins = numbers()
        spans = lru_cache(maxsize=20_000)(lambda *args, find=text._raw_spans: tuple(find(*args)))
        self.memory = text, "_raw_spans", spans
        self.format1 = None
        if mode == "format2":
            self.store.body_format = bodies.BINARY_FORMAT
            with mock.patch.dict(os.environ, {bodies.FORMAT_VARIABLE: str(bodies.JSON_FORMAT)}):
                self.format1 = Harness(path, seed, database="format1.db")

    def close(self):
        """Release the event loop."""
        if self.format1:
            self.format1.close()
        self.loop.run_until_complete(self.loop.shutdown_default_executor())
        self.loop.close()

    def run(self, coroutine):
        """Run one test body; all of its requests share one task, so worker threads are kept."""
        return self.loop.run_until_complete(coroutine)

    async def send(self, method, path, body=None):
        """Return an Answer of the application, called without a client or a socket in between."""
        sent = []
        data = b"" if body is None else json.dumps(body).encode()
        headers = [(b"authorization", f"Bearer {KEY}".encode()), (b"content-type", b"application/json")]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": headers,
            "client": ("127.0.0.1", 1),
            "server": ("127.0.0.1", 80),
        }
        messages = [{"type": "http.request", "body": data, "more_body": False}]

        async def receive():
            return messages.pop() if messages else await asyncio.Event().wait()

        async def collect(message):
            sent.append(message)

        try:
            await self.app(scope, receive, collect)
        except Exception:
            return Answer(500, traceback.format_exc(limit=-4).encode())
        plan = dict(sent[0]["headers"]).get(PLAN_HEADER.encode())
        text = b"".join(message.get("body", b"") for message in sent)
        return Answer(sent[0]["status"], text, plan and plan.decode())

    async def write(self, namespace, body):
        """Apply a write that has to succeed."""
        answer = await self.send("POST", f"/v2/namespaces/{namespace}", body)
        assert answer.status == 200, (namespace, answer.text[:500])

    async def world(self, profile, number):
        """Return world `number` of a profile, written on first use under its own thresholds."""
        if (profile, number) not in self.worlds:
            rng = random.Random(f"{self.seed}/{profile}/world/{number}")
            world = World(f"{profile}-{number}", rng, draw_thresholds(rng, profile))
            hurry = index_settings, "drain_pause", 0
            with replaced(hurry, *world.thresholds), environment(REEF_INDEX=None):
                for namespace, body in world.script:
                    await self.write(namespace, body)
                if number % 3 == 1:
                    self.misplace(world.main, rng)
                self.verify(world.names)
            world.script.clear()
            self.worlds[profile, number] = world
        return self.worlds[profile, number]

    def misplace(self, name, rng):
        """Give a document an integer as its float, which no request can.

        The ordered index holds such an entry behind all others, although the value belongs to the
        front.
        """
        with self.store.transaction(write=True) as db:
            info = self.store.info(db, name)
            rows = sorted(self.store.documents(db, name), key=lambda row: str(row["id"]))
            if not rows:
                return
            row = rng.choice(rows) | {"f": -12345}
            layout = info["wanted_schema"], info["metric"]
            self.store._persist(
                db, name, {}, Plan(layout, *layout, {row["id"]: row}, [], {}, True, None)
            )
            unsortable = "SELECT count(*) FROM ordered WHERE name=? AND field='f' AND value=?"
            assert db.execute(unsortable, (name, ordered.UNSORTABLE)).fetchone()[0] == 1

    def verify(self, names):
        """Fail unless every namespace that can have an index has a complete one."""
        with self.store.transaction() as db:
            for name in names:
                if not read_layout(db, name).encrypted:
                    assert index.current(db, self.store.info(db, name)), name
                assert index.verify(self.store, db, name) == [], name

    async def scan(self, namespace, body):
        """Return the Answer of the scan, which is the oracle."""
        if self.mode == "interleaved":
            with replaced((index, "indexed", lambda db, info: False)):
                return await self.ask(namespace, body)
        with environment(REEF_INDEX="0"):
            return await self.ask(namespace, body)

    async def ask(self, namespace, body, disabled=frozenset()):
        """Return an Answer of the paths that are not `disabled`."""
        with replaced((index_settings, "disabled", disabled)):
            return await self.send("POST", f"/v2/namespaces/{namespace}/query", body)

    async def pin(self, world):
        """Pin the namespaces of a world, and no others."""
        if self.pinned == world.names:
            return
        for names, value in (self.pinned, None), (world.names, {"replicas": 2}):
            for name in names:
                body = {"pinning": value}
                answer = await self.send("PATCH", f"/v1/namespaces/{name}/metadata", body)
                assert answer.status == 200, (name, answer.text[:500])
        self.pinned = world.names

    async def alone(self, namespace, body, scan):
        """Return what differs, as in compare, when one path at a time is switched off, or None."""
        nothing = Nothing()
        enabled = await self.ask(namespace, body, nothing)
        asked = nothing.asked & {"pinned-index"} if self.mode == "pinned" else nothing.asked
        for name in sorted(asked):
            assert name in SWITCHES, f"{name} is missing from plan.SWITCHES"
            self.single[name] += 1
            answer = await self.ask(namespace, body, frozenset({name}))
            if self.mode == "pinned":
                answer.unread = _CACHE.sub(COLD, answer.unread)
            exempt = accounting_differs(body, DIFFERS_TODAY | DIFFERS_WHEN_ENABLED)
            if found := answer.differs(scan, exempt):
                return f"{found} (scan against all paths but {name})", {"scan": scan, "paths": answer}
            led_to = SWITCHES[name].paths
            if (
                answer.plan != enabled.plan
                and led_to
                and not led_to & {*(enabled.plan or "").split(",")}
                and not await self.stopped_by_nodes(namespace, body, enabled.plan, led_to)
            ):
                what = f"plan {enabled.plan} is not one of {name}, without which it is {answer.plan}"
                return what, {"enabled": enabled, "without": answer}
        return None

    async def stopped_by_nodes(self, namespace, body, plan, led_to):
        """Return whether only the shrunk limit on the conditions of a filter kept a path from its plan.

        A path that compiles one more condition can reach the limit in a filter that without it stops
        earlier. With the limit of the product the path has to lead to one of its plans.
        """
        if predicate.MAX_NODES == PRODUCT_NODES:
            return False
        with replaced((predicate, "MAX_NODES", PRODUCT_NODES)):
            answer = await self.ask(namespace, body)
        return answer.plan != plan and bool(led_to & {*(answer.plan or "").split(",")})

    async def across_formats(self, namespace, body, answers):
        """Return what differs, as in compare, from the same runs on documents in format 1, or None.

        Only the time of the last write may differ, not the billing of any shape, nor the plan.
        """
        other = self.format1
        expected = {
            "scan": await other.scan(namespace, body),
            "today": await other.ask(namespace, body, Everything()),
            "enabled": await other.ask(namespace, body),
        }
        for run, answer in expected.items():
            written = _WRITTEN.search(answers[run].unread)
            if written:
                answer.unread = _WRITTEN.sub(written[0], answer.unread)
            found = answers[run].differs(answer, exempt=False)
            if not found and answers[run].plan != answer.plan:
                found = f"plan {answer.plan} {answers[run].plan}"
            if found:
                return f"{found} (format 1 against format 2)", {"format1": answer, run: answers[run]}
        return None

    async def compare(self, namespace, body):
        """Return (what differs, the answers by run), or None when all agree."""
        alone = self.mode in ("switches", "pinned")
        scan = await self.scan(namespace, body)
        everything = Everything({"pinned-index"} if self.mode == "pinned" else ())
        today = await self.ask(namespace, body, everything)
        enabled = await self.ask(namespace, body) if everything.asked else today
        if self.mode == "pinned":
            for answer in (today, enabled):
                answer.unread = _CACHE.sub(COLD, answer.unread)
        answers = {"scan": scan, "today": today, "enabled": enabled}
        self.statuses[scan.status] += 1
        if found := today.differs(scan, accounting_differs(body)):
            return f"{found} (scan against today's index paths)", answers
        if found := enabled.differs(today, accounting_differs(body, DIFFERS_WHEN_ENABLED), scan):
            return f"{found} (new paths disabled against enabled)", answers
        if enabled.plan != today.plan and not everything.asked & CHANGES_PLAN:
            return f"plan {today.plan} {enabled.plan} (new paths disabled against enabled)", answers
        if self.format1:
            return await self.across_formats(namespace, body, answers)
        return await self.alone(namespace, body, scan) if alone else None

    async def cases(self, profile, family, first, count):
        """Yield (index, rng, namespace, body) of generated requests, with their thresholds set."""
        for number in range(first, first + count):
            world = await self.world(profile, number // REQUESTS_PER_WORLD)
            if self.format1:
                await self.format1.world(profile, number // REQUESTS_PER_WORLD)
            rng = random.Random(f"{self.seed}/{profile}/{family}/{number}")
            namespace = world.pick(rng)
            body = make_request(rng, world, family)
            if self.mode == "pinned":
                await self.pin(world)
            with self.conditions(profile, world):
                if self.mode == "extensions":
                    body = extend_request(rng, body)
                yield number, rng, namespace, body

    @contextmanager
    def conditions(self, profile, world):
        """Yield what the requests to a world are answered under."""
        allowed = config.extensions
        if self.mode == "extensions":
            allowed = frozenset({"strict-filters", "max-distance"})
        probes = "all" if profile == "shrunk" else None
        with (
            replaced(self.memory, (config, "extensions", allowed), *world.thresholds),
            environment(REEF_INDEX=None, REEF_ANN_PROBES=probes),
        ):
            yield

    async def differential(self, profile, family, count, first=0):
        """Raise Difference for the first request the paths answer differently."""
        async for number, _, namespace, body in self.cases(profile, family, first, count):
            if found := await self.compare(namespace, body):
                smallest = await self.reduce(namespace, body)
                what, answers = await self.compare(namespace, smallest) or found
                raise Difference(
                    self.report(profile, family, number, namespace, what, smallest, answers, body)
                )

    async def interleaved(self, profile, count, first=0):
        """Send `count` requests to worlds that are still being written and indexed, as with a worker.

        Raises Difference like differential(); `first` is the number of the first world.
        """
        left = count
        for number in numbers(first):
            if left <= 0:
                return
            rng = random.Random(f"{self.seed}/{profile}/interleaved/{number}")
            world = World(f"{profile}-live-{number}", rng, draw_thresholds(rng, profile))
            if len(world.ids) < 60:
                continue
            settings = (index_settings, "drain_pause", 0), (builder, "GROUP_ROWS", rng.choice([4, 20]))
            self.store.worker = Worker(self.store, dict.fromkeys((builder.BUILD, MAINTAIN)))
            try:
                with replaced(*settings), self.conditions(profile, world):
                    async for namespace, family, body in self.live(rng, world):
                        self.statuses[await self.stage(namespace)] += 1
                        if found := await self.compare(namespace, body):
                            smallest = await self.reduce(namespace, body)
                            what, answers = await self.compare(namespace, smallest) or found
                            place = profile, f"interleaved/{family}", number, namespace
                            raise Difference(self.report(*place, what, smallest, answers, body))
                        left -= 1
                    self.verify(world.names)
            finally:
                self.store.worker = None

    async def live(self, rng, world):
        """Yield (namespace, family, body) of requests while the script of a world is applied."""
        script, world.names = world.script, []
        for _ in range(rng.randint(1, 3)):
            options = rng.sample(ANALYZERS, 2)
            for text_options in options[: rng.randint(1, 2)]:
                spec = {"type": "string", "full_text_search": text_options}
                script.append((world.main, {"schema": {rng.choice(["title", "body"]): spec}}))
            shown = _chance(rng, 0.5)
            hidden = {name: spec | {"filterable": shown} for name, spec in HIDDEN.items()}
            script.append((world.main, {"schema": hidden}))
            changes = world._changes(rng, world.main, max(3, len(world.ids) // 10))
            script += [change for change in changes if any(change[1].values())]

        def requests(most):
            for _ in range(rng.randint(0, most)):
                family = rng.choice([*FAMILIES])
                yield world.pick(rng), family, make_request(rng, world, family)

        for namespace, body in script:
            await self.write(namespace, body)
            world.names = list(dict.fromkeys([*world.names, namespace]))
            for request in requests(3):
                yield request
            for _ in range(rng.choice([0, 1, 2, 5])):
                self.work(rng.choice(world.names), Looks(rng.randint(1, 12)))
                for request in requests(2):
                    yield request
        for name in world.names:
            while self.work(name, Looks(rng.randint(8, 12))):
                for request in requests(1):
                    yield request
            ivf.maintain(self.store, name)
        for request in requests(8):
            yield request

    def work(self, name, stop):
        """Do some of the index work that a namespace waits for; return whether anything changed.

        That is one step of a build, or else the training and moving of vectors until `stop` is set.
        """
        with self.store.transaction(write=True) as db:
            if builder.unfinished_sets(db, name):
                builder._step_sets(self.store, db, name, 0.0)
                return True
            if not valid(db, self.store.info(db, name)):
                return False
            before = db.execute("SELECT max(gen),min(gen) FROM ivf WHERE name=?", (name,)).fetchone()
        ivf.run_maintenance(self.store, name, stop)
        with self.store.transaction() as db:
            after = db.execute("SELECT max(gen),min(gen) FROM ivf WHERE name=?", (name,)).fetchone()
        return tuple(after) != tuple(before)

    async def stage(self, name):
        """Return what a namespace is waiting for: "building", "draining" or "settled"."""
        with self.store.transaction() as db:
            if builder.unfinished_sets(db, name):
                return "building"
            columns = db.execute(
                "SELECT count(DISTINCT gen) FROM ivf WHERE name=? GROUP BY col", (name,)
            )
            return "draining" if any(count > 1 for (count,) in columns) else "settled"

    def report(self, profile, family, number, namespace, what, smallest, answers, body):
        """Return the text of a failure: how to repeat it, the reduced request and its answers."""
        lines = [
            f"{what}",
            f"seed={self.seed} profile={profile} family={family} index={number} namespace={namespace}",
            f"reduced request: {json.dumps(smallest, ensure_ascii=True)}",
        ]
        for run, answer in answers.items():
            lines.append(f"{run}: {answer.status} {answer.text[:1500].decode()}")
        lines.append(f"generated request: {json.dumps(body, ensure_ascii=True)}")
        return "\n".join(lines)

    async def reduce(self, namespace, body):
        """Return the request with everything removed that the difference does not need."""
        smaller = True
        while smaller:
            smaller = False
            for candidate in _reductions(body):
                if await self.compare(namespace, candidate):
                    body, smaller = candidate, True
                    break
        return body

    async def deadlines(self, profile, family, count, first=0):
        """Send requests that may run out of time: each gives the whole answer or 503.

        Half of them have 1 to 5 ms of real time. The other half read a clock that advances by a
        fixed step at every check, so they expire at a point that the seed decides.
        """
        async for number, rng, namespace, body in self.cases(profile, family, first, count):
            whole = await self.ask(namespace, body)
            limit = rng.randint(1, 5) / 1000
            step = rng.choice([1e-5, 1e-4, 1e-3])
            clock = time.monotonic if number % 2 else map(step.__mul__, numbers()).__next__
            clocked = replaced((deadline, "monotonic", clock))
            with environment(REEF_QUERY_TIMEOUT_SECONDS=str(limit)), clocked:
                hurried = await self.ask(namespace, body)
            self.statuses["late" if hurried.status == 503 else "in time"] += 1
            if hurried.status == 503 and deadline.TIMEOUT_VARIABLE.encode() in hurried.text:
                continue
            if found := hurried.differs(whole, False):
                answers = {"whole": whole, "hurried": hurried}
                what = f"{found} (with a deadline of {limit} s)"
                raise Difference(
                    self.report(profile, family, number, namespace, what, body, answers, body)
                )

    async def filter_writes(self, profile, count, first=0):
        """Compare filter writes whose limit is just met, just exceeded or not near.

        Two branches take the same write, one with the new paths disabled. The scan decides which
        documents it matches and what it leaves behind.
        """
        async for number, rng, namespace, _ in self.cases(profile, "count", first, count):
            world = await self.world(profile, number // REQUESTS_PER_WORLD)
            expr = make_filter(rng, world)
            matching = await self.scan(namespace, EVERY_DOCUMENT | {"filters": expr})
            before = _rows(await self.scan(namespace, EVERY_DOCUMENT))
            matched = [row["id"] for row in _rows(matching)] if matching.status == 200 else None
            limit = 1000 if matched is None else max(0, len(matched) + rng.choice([-1, 0, 0, 1]))
            partial = _chance(rng, 0.5)
            operation = rng.choice(["delete_by_filter", "patch_by_filter"])
            patch = {name: _value(rng, SCALARS[name]) for name in rng.sample(sorted(SCALARS), 2)}
            write = {"filters": expr, "patch": patch} if operation == "patch_by_filter" else expr
            body = {operation: write, "return_affected_ids": True, f"{operation}_allow_partial": partial}
            today, left_today = await self._write_twin(namespace, body, limit, Everything())
            answer, after = await self._write_twin(namespace, body, limit, frozenset())
            self.statuses[answer.status] += 1

            where = f"seed={self.seed} profile={profile} index={number} namespace={namespace}"
            where += f" limit={limit} {json.dumps(body)}"
            assert answer.status == today.status, where
            assert _TIMES.sub(b"", answer.text) == _TIMES.sub(b"", today.text), where
            assert after == left_today, where
            if matched is None or len(matched) > limit and not partial:
                assert answer.status == (matching.status if matched is None else 400), where
                assert after == before, where
                continue
            response = json.loads(answer.text)
            affected = response.get("deleted_ids", []) + response.get("patched_ids", [])
            assert len(affected) == min(limit, len(matched)) and set(affected) <= set(matched), where
            assert response.get("rows_remaining", False) == (len(matched) > limit), where
            kept = [row for row in before if row["id"] not in affected]
            assert [row for row in after if row["id"] not in affected] == kept, where
            assert len(after) == len(kept if operation == "delete_by_filter" else before), where

    async def _write_twin(self, namespace, body, limit, disabled):
        """Return (Answer, documents left) of a filter write to a branch that is checked and deleted."""
        twin = f"twin-{next(self.twins)}"
        await self.write(twin, {"branch_from_namespace": namespace})
        limits = dict.fromkeys(writes.FILTER_LIMITS, limit)
        with replaced((index_settings, "disabled", disabled), (writes, "FILTER_LIMITS", limits)):
            answer = await self.send("POST", f"/v2/namespaces/{twin}", body)
        self.verify([twin])
        left = _rows(await self.scan(twin, EVERY_DOCUMENT))
        await self.send("DELETE", f"/v2/namespaces/{twin}")
        return answer, left


def _rows(answer):
    return json.loads(answer.text)["rows"]


def _reductions(node):
    """Yield copies of a JSON value with one thing removed or replaced by a part of itself."""
    if isinstance(node, dict):
        for name in node:
            yield {key: value for key, value in node.items() if key != name}
        if isinstance(node.get("queries"), list):
            yield from (part for part in node["queries"] if isinstance(part, dict))
        for name, value in node.items():
            yield from (node | {name: smaller} for smaller in _reductions(value))
    elif isinstance(node, list):
        if len(node) == 2 and node[0] in ("And", "Or") and isinstance(node[1], list):
            yield from node[1]
        elif len(node) == 2 and node[0] == "Not":
            yield node[1]
        for position in range(len(node)):
            yield node[:position] + node[position + 1 :]
        for position, value in enumerate(node):
            for smaller in _reductions(value):
                yield [*node[:position], smaller, *node[position + 1 :]]
    elif isinstance(node, str) and len(node) > 1:
        yield node[: len(node) // 2]
        yield node[len(node) // 2 :]
        if " " in node:
            words = node.split(" ")
            yield from (" ".join(words[:i] + words[i + 1 :]) for i in range(len(words)))
    elif type(node) is int and node > 1:
        yield node // 2
        yield node - 1
