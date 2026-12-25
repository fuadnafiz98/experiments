"""Reef's HTTP answers, from the index and from the scan, against the independent tests/oracle.

Every seed gives three namespaces, one for each type of id. Each is built by upserts, a replacement,
patches, deletes and filter writes, whose expected state the oracle computes itself, so part of it is
in the index and part was written after the index was trained. REEF_ORACLE_SEEDS lists the seeds.

Ids and their order must be equal, except between documents whose scores are equal within 1e-9 but
computed from different values: floating point may order those either way, and tally counts them.
Scores and float aggregates must agree within 1e-9 relative (absolute below 1), all else exactly.
"""

import copy
import json
import os
import random
from collections import Counter
from uuid import UUID

import pytest
from conftest import API_KEY, settle
from fastapi.testclient import TestClient

from reef import attributes, source, walk
from reef.api import create_app
from reef.config import index_settings
from tests.oracle.analyzer import reef_tokens
from tests.oracle.compare import compare, tally, undecided
from tests.oracle.filters import matches
from tests.oracle.query import fuse, run
from tests.oracle.tokens import analyzer
from tests.oracle.values import Ambiguous, Rejected

SEEDS = [int(seed) for seed in os.getenv("REEF_ORACLE_SEEDS", "0,1,2").split(",")]
ID_TYPES = ("uint", "uuid", "string")
PER_FAMILY = 13  # times 8 families and 3 namespaces: 312 queries for each seed
METRIC = "cosine_distance"

WORDS = (
    "reef coral corals tide tides tidal kelp crab crabs running runner runs shoal shell "
    "sand sandy wave waves wavy"
).split()
STOPPED = "the of and with".split()
FOLDED = "café cafe naïve Kelp REEF".split()
STRINGS = [
    *("reef", "Reef", "coral reef", "coral.md", "docs/coral.md", "docs/a/b/coral.md"),
    *("a-b_c", "x[1]", "tide{2}", "café", "", "crab, crab", "back\\slash", "10", "9", "珊瑚"),
]
CATS = ["w", "w", "w", "x", "x", "y", "Z", "10", "9"]
UUIDS = [str(UUID(int=step * 0x0123456789ABCDEF0123456789ABCDEF)) for step in range(6)]
DATES = [
    *("2024-01-31T23:59:59.123Z", "2024-01-31T23:59:59.123999+00:00", "2024-02-01"),
    *("2024-02-01T01:00:00+01:00", "2024-02-29T12:00:00", "1969-12-31T23:59:59.999Z"),
    *("1969-12-31", "2024-02-29T12:30:30-05:30", "2025-12-31T00:00:00.5Z"),
]
# A Dist origin with more digits is the subject of test_dist_cuts_its_origin_to_milliseconds.
MILLISECOND_DATES = [text for text in DATES if "999+" not in text]
UINTS = [0, 1, 2, 3, 3, 10, 2**53 + 1, 2**63 + 1]
INTS = [0, 1, 1, 2, -1, -3, 10, 2**53 + 1, -(2**53) - 3]
FLOATS = [0.0, 0.1, 0.2, 0.30000000000000004, 1, 1.5, 2.5, -2.5, -0.5, 1e6]


def schema_of(rng, id_type):
    text = {"stemming": False, "remove_stopwords": False}
    analyzed = {"stemming": True, "remove_stopwords": True, "ascii_folding": True}
    return {
        "id": id_type,
        "v": {"type": "[4]f32", "ann": True},
        "h": {"type": "[3]f16", "ann": {"distance_metric": "euclidean_squared"}},
        "c": {"type": "[3]i8", "ann": True},
        "late": {
            "type": "[][3]f32",
            "ann": {
                "late_interaction": True,
                "distance_metric": rng.choice([METRIC, "euclidean_squared"]),
            },
        },
        "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
        "u": "uint",
        "n": "int",
        "f": "float",
        "b": "bool",
        "g": "uuid",
        "d": "datetime",
        "e": "datetime",
        "cat": "string",
        "s": {"type": "string", "filterable": True, "glob": True, "regex": True, "fuzzy": True},
        "tags": {"type": "[]string", "filterable": True, "fuzzy": True},
        "nums": "[]int",
        "days": "[]datetime",
        "title": {"type": "string", "full_text_search": text},
        "body": {
            "type": "string",
            "full_text_search": analyzed | rng.choice([{}, {"k1": 2.0, "b": 0.3, "k3": 1.0}, {"b": 0}]),
        },
        "words": {"type": "[]string", "full_text_search": text | {"b": 1}},
        "terms": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    }


def text_of(rng, high=9):
    pool = rng.choice([WORDS[:6], WORDS, WORDS + STOPPED + FOLDED])
    return " ".join(rng.choices(pool, [1 / (at + 1) for at in range(len(pool))], k=rng.randint(0, high)))


def vector_of(rng, field, *, exact=False):
    """A vector; an exact one has coordinates that f16 holds, so rounding cannot matter."""
    size = 4 if field == "v" else 3
    if rng.random() < 0.05:
        return [0] * size
    if field == "c":
        return rng.choices(range(-4, 5), k=size)
    if exact or rng.random() < 0.3:
        return [rng.randint(-8, 8) / 8 for _ in range(size)]
    return [rng.uniform(-2, 2) for _ in range(size)]


def document(rng, key):
    row = {
        "u": rng.choice(UINTS),
        "n": rng.choice(INTS),
        "f": rng.choice([*FLOATS, round(rng.uniform(-9, 9), 3)]),
        "b": rng.random() < 0.5,
        "g": rng.choice(UUIDS),
        "d": rng.choice(DATES),
        "e": rng.choice(DATES),
        "cat": rng.choice(CATS),
        "s": rng.choice(STRINGS),
        "tags": rng.choices(["red", "blue", "gold", "Green"], k=rng.randint(0, 3)),
        "nums": rng.choices(range(-2, 4), k=rng.randint(0, 3)),
        "days": rng.choices(DATES, k=rng.randint(0, 2)),
        "title": text_of(rng),
        "body": text_of(rng, 14),
        "words": [text_of(rng, 3) for _ in range(rng.randint(0, 3))],
        "terms": rng.choices(["Reef", "reef", "coral reef", "tide"], k=rng.randint(0, 3)),
        "sparse": {d: rng.choice([0.1, 1, 2.5, -1]) for d in rng.sample("pqrst", rng.randint(0, 4))},
    }
    for name in list(row):
        if rng.random() < 0.12:
            if rng.random() < 0.5:
                del row[name]
            else:
                row[name] = None
    row["late"] = [vector_of(rng, "late") for _ in range(rng.randint(0, 3))]
    return {"id": key} | row | {name: vector_of(rng, name) for name in "vhc"}


def ids_of(rng, id_type):
    if id_type == "uuid":
        return [str(UUID(int=rng.getrandbits(128))) for _ in range(190)]
    numbers = rng.sample(range(2000), 185) + [2**53 + 1, 2**63 - 1, 2**63, 2**63 + 1, 2**64 - 1]
    rng.shuffle(numbers)
    if id_type == "uint":
        return numbers
    return [str(number) if at % 3 else f"é{number}" for at, number in enumerate(numbers)]


class World:
    """A namespace and the documents that the oracle expects in it."""

    def __init__(self, client, seed, id_type):
        rng = random.Random(f"{seed}/{id_type}")
        self.client, self.name = client, f"{id_type}-{seed}"
        self.schema = schema_of(rng, id_type)
        self.eager = id_type != "uint"
        self.state = {}
        ids = ids_of(rng, id_type)
        self.upsert(
            [document(rng, key) for key in ids[:120]], schema=self.schema, distance_metric=METRIC
        )
        settle(client)
        self.upsert([document(rng, key) for key in rng.sample(ids[:120], 25) + ids[120:]])
        patched = rng.sample(ids, 25)
        patches = [
            {
                name: value
                for name, value in document(rng, key).items()
                if name == "id" or name not in ("v", "h", "c", "late") and rng.random() < 0.3
            }
            for key in patched
        ]
        self.write({"patch_rows": patches})
        for patch in patches:
            self.state[patch["id"]] |= patch
        deleted = rng.sample(ids, 20)
        self.write({"deletes": deleted})
        for key in deleted:
            del self.state[key]
        condition = ["And", [["cat", "Eq", "w"], ["n", "Lt", 1]]]
        self.write({"patch_by_filter": {"filters": condition, "patch": {"cat": "x", "f": 2.5}}})
        for row in self.state.values():
            if matches(row, condition, self.schema):
                row |= {"cat": "x", "f": 2.5}
        condition = ["id", "In", rng.sample(sorted(self.state), 3)]
        gone = [key for key, row in self.state.items() if matches(row, condition, self.schema)]
        self.write({"delete_by_filter": condition})
        for key in gone:
            del self.state[key]
        settle(client)
        self.docs = [
            {name: value for name, value in row.items() if value is not None}
            for row in self.state.values()
        ]

    def write(self, body):
        answer = self.client.post(f"/v2/namespaces/{self.name}", json=copy.deepcopy(body))
        assert answer.status_code == 200, answer.text

    def upsert(self, rows, **options):
        self.write(options | {"upsert_rows": rows})
        self.state.update((row["id"], dict(row)) for row in rows)

    def ask(self, body, monkeypatch, *, scan):
        if self.eager:
            # Take the index also where reading a namespace of this size would be cheaper.
            monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
            monkeypatch.setattr(source, "SCAN_COST", 100_000)
            monkeypatch.setattr(walk, "SELECTIVE", 2)
        monkeypatch.setenv("REEF_INDEX", "0" if scan else "1")
        return self.client.post(f"/v2/namespaces/{self.name}/query", json=body)


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    """A function that builds each namespace once, with an index trained on a few dozen documents."""
    before = vars(index_settings).copy()
    vars(index_settings).update(train_min=32, migrate=16, drain_pause=0)
    app = create_app(tmp_path_factory.mktemp("oracle") / "reef.db", API_KEY)
    built = {}
    with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as client:

        def get(seed, id_type):
            if (seed, id_type) not in built:
                built[seed, id_type] = World(client, seed, id_type)
            return built[seed, id_type]

        yield get
    vars(index_settings).update(before)


# --------------------------------------------------------------------------------------------------
# Requests, one function for each family.

GLOBS = [
    *("reef*", "*reef", "*e*", "?eef", "[Rr]eef", "[!r]*", "[a-c]*", "{coral,reef}*", "*.{md,txt}"),
    *("docs/**/coral.md", "**/coral.md", "docs/*", "x\\[1\\]", "tide\\{?\\}", "*", "", "caf?", "9"),
    *("*[0-9]*", "[]x]*", "[a-]*", "REEF", "CORAL*", "??"),
]
REGEXES = [
    *("reef", "^reef", r"\Areef\z", "(?i)REEF", "[ao]l", r"^\d+", r"\w+-\w", "c(o|r)", "e{2}", "^.{4}$"),
    *("^[^c]", r"\bcoral\b", "a.c", "(coral|crab).*(reef|crab)"),
]
ORDER = ["Lt", "Lte", "Gt", "Gte"]
POOLS = {"u": UINTS, "n": INTS, "f": FLOATS, "g": UUIDS, "d": DATES, "cat": CATS, "s": STRINGS}
ELEMENTS = {"tags": ["red", "blue", "gold", "Green", "none"], "nums": range(-3, 5), "days": DATES}


def token_leaf(rng):
    field = rng.choice(["title", "body", "words"])
    query = " ".join(rng.choices(WORDS[:10], k=rng.randint(1, 3)))
    if rng.random() < 0.3:
        return [field, "ContainsTokenSequence", query]
    operator = rng.choice(["ContainsAllTokens", "ContainsAnyToken"])
    if rng.random() < 0.3:
        return [field, operator, query[: rng.randint(1, len(query))].strip(), {"last_as_prefix": True}]
    return [field, operator, query]


def leaf(rng, docs):
    field = rng.choice([*POOLS, *POOLS, *ELEMENTS, "b", "id", "text", "terms"])
    if field == "text":
        return token_leaf(rng)
    if field == "terms":
        operator = rng.choice(["ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"])
        return [
            field,
            operator,
            rng.choices(["Reef", "reef", "coral reef", "tide"], k=rng.randint(1, 2)),
        ]
    if field == "b":
        return [field, rng.choice(["Eq", "NotEq", *ORDER]), rng.choice([True, False, None])]
    if field == "id":
        some = [doc["id"] for doc in rng.sample(docs, 4)]
        operator = rng.choice(["Eq", "NotEq", "In", "NotIn", *ORDER])
        return [field, operator, some if operator.endswith("In") else some[0]]
    if field in ELEMENTS:
        pool = ELEMENTS[field]
        shape = rng.randrange(6)
        if shape == 0:
            return [
                field,
                rng.choice(["Eq", "NotEq"]),
                rng.choice([None, [], rng.choice(docs).get(field)]),
            ]
        if shape == 1:
            operator = rng.choice(["In", "NotIn", "ContainsAny", "NotContainsAny"])
            return [field, operator, rng.sample(list(pool), rng.randint(0, 3))]
        if shape == 2:
            return [field, "Any" + rng.choice(ORDER), rng.choice(list(pool))]
        if shape == 3 and field == "tags":
            operator = rng.choice(["Glob", "NotGlob", "IGlob", "NotIGlob"])
            return [field, operator, rng.choice(["*e*", "g*", "G*", "[!r]*", "?ed", "{red,blue}"])]
        return [field, rng.choice(["Contains", "NotContains"]), rng.choice(list(pool))]
    if field == "s" and rng.random() < 0.7:
        shape = rng.randrange(5)
        if shape == 0:
            return [field, "Regex", rng.choice(REGEXES)]
        if shape == 1:
            steps = [{"min_query_chars": 3, "distance": 0}, {"min_query_chars": 6, "distance": 1}]
            options = {"max_edit_distance": steps + [{"min_query_chars": 9, "distance": 2}]}
            if rng.random() < 0.5:
                options["case_sensitive"] = rng.random() < 0.5
            query = rng.choice(
                ["re", "ree", "Reef", "corl reef", "corral", "crab crab", "coralref", "docs/corl"]
            )
            return [field, "Fuzzy", query, options]
        return [field, rng.choice(["Glob", "NotGlob", "IGlob", "NotIGlob"]), rng.choice(GLOBS)]
    pool = POOLS[field]
    operator = rng.choice(["Eq", "NotEq", "In", "NotIn", *ORDER])
    if operator.endswith("In"):
        return [field, operator, rng.sample(pool, rng.randint(0, 4))]
    value = None if rng.random() < 0.1 else rng.choice(pool)
    return [field, operator, value.upper() if field == "g" and value and rng.random() < 0.3 else value]


def filters(rng, docs, depth=0):
    roll = rng.random()
    if depth < 3 and roll < 0.3:
        width = rng.randint(1, 3)
        return [rng.choice(["And", "And", "Or"]), [filters(rng, docs, depth + 1) for _ in range(width)]]
    if depth < 3 and roll < 0.4:
        return ["Not", filters(rng, docs, depth + 1)]
    return leaf(rng, docs)


def paged(rng, body, docs, *, per=0.0, filtered=0.5):
    if rng.random() < filtered:
        body["filters"] = filters(rng, docs)
    limit = rng.choice([1, 2, 5, 10, 40, 500])
    if rng.random() < per:
        attributes = rng.choice([["cat"], ["cat", "b"], ["n"], ["tags"], ["d"]])
        body["limit"] = {"total": limit, "per": {"attributes": attributes, "limit": rng.randint(1, 3)}}
    else:
        body[rng.choice(["limit", "top_k"])] = limit
    if rng.random() < 0.3:
        body["offset"] = rng.randint(0, 30)
    return body


def filter_request(rng, docs):
    return {"rank_by": ["id", rng.choice(["asc", "desc"])], "filters": filters(rng, docs), "limit": 1000}


def vector_request(rng, docs):
    field = rng.choice(["v", "h", "c", "late"])
    if field == "late":
        target = [vector_of(rng, field, exact=True) for _ in range(rng.randint(1, 3))]
    else:
        target = rng.choice(docs)[field] if rng.random() < 0.2 else vector_of(rng, field, exact=True)
    body = {"rank_by": [field, rng.choice(["ANN", "kNN"]), target]}
    if field in "vc" and rng.random() < 0.4:
        body["distance_metric"] = rng.choice(["cosine_distance", "euclidean_squared"])
    return paged(rng, body, docs, per=0.15)


def bm25(rng):
    field = rng.choice(["title", "title", "body", "words", "terms"])
    if field == "terms":
        return [
            field,
            "BM25",
            rng.choices(["Reef", "reef", "coral reef", "tide", "none"], k=rng.randint(1, 3)),
        ]
    words = rng.choices(WORDS + (FOLDED if field == "body" else []), k=rng.randint(1, 4))
    if rng.random() < 0.2:
        words.append(words[0])
    if rng.random() < 0.25:
        return [field, "BM25", " ".join([*words, rng.choice(WORDS)[:3]]), {"last_as_prefix": True}]
    return [field, "BM25", " ".join(words)]


def text_request(rng, docs):
    return paged(rng, {"rank_by": bm25(rng)}, docs, per=0.15)


def sparse(rng):
    return [
        "sparse",
        "SparseKNN",
        {d: rng.choice([0.3, 1, 2]) for d in rng.sample("pqrsx", rng.randint(1, 3))},
    ]


def formula(rng, docs, depth=0):
    if depth < 2 and rng.random() < 0.6:
        shape = rng.randrange(4)
        if shape < 2:
            return ["Sum", [formula(rng, docs, depth + 1) for _ in range(rng.randint(1, 3))]]
        if shape == 2:
            return ["Max", [formula(rng, docs, depth + 1) for _ in range(rng.randint(2, 3))]]
        parts = [rng.choice([0, 0.5, 2, 3.25]), formula(rng, docs, depth + 1)]
        return ["Product", *(parts if rng.random() < 0.7 else reversed(parts))]
    shape = rng.randrange(7)
    if shape <= 1:
        return bm25(rng)
    if shape == 2:
        return leaf(rng, docs)
    if shape == 3:
        return sparse(rng)
    if shape == 4:
        return ["Max", [rng.choice([0, 1, 2.5]), ["Attribute", rng.choice("nf")]]]
    options = {"midpoint": rng.choice([0.5, 2, 100])} | ({"exponent": 2} if rng.random() < 0.3 else {})
    operator = rng.choice(["Saturate", "Decay"])
    if shape == 5:
        return [operator, ["Attribute", rng.choice("unf")], options]
    if rng.random() < 0.5:
        return [operator, ["Dist", ["Attribute", rng.choice("nf")], rng.choice([0, 1.5, -2])], options]
    options["midpoint"] = rng.choice(["6h", "1.5d", "52w", 1000])
    return [operator, ["Dist", ["Attribute", "d"], rng.choice(MILLISECOND_DATES)], options]


def formula_request(rng, docs):
    return paged(rng, {"rank_by": formula(rng, docs)}, docs, per=0.1)


SORTABLE = ["u", "n", "f", "b", "g", "d", "cat", "s", "id"]


def order_request(rng, docs):
    names = rng.sample(SORTABLE, rng.choice([1, 1, 2, 3]))
    keys = [[name, rng.choice(["asc", "desc"])] for name in names]
    name = rng.choice(["rank_by", "order_by"])
    body = {name: keys if len(keys) > 1 or rng.random() < 0.2 else keys[0]}
    if rng.random() < 0.2:
        body["compute_attributes"] = {
            "score": rng.choice([bm25, sparse])(rng),
            "distance": ["v", "VectorDist", vector_of(rng, "v", exact=True)],
        }
    return paged(rng, body, docs, per=0.2)


def number(rng, depth=0):
    """(type, expression) of a numeric expression."""
    shape = rng.randrange(6) if depth < 2 else 0
    if shape <= 1:
        name = rng.choice("nuf")
        return {"n": "int", "u": "uint", "f": "float"}[name], name
    if shape == 2:
        target = rng.choice(["int", "uint", "float"])
        return target, ["Cast", target, number(rng, depth + 1)[1]]
    if shape == 3:
        return "int", ["Sub", *rng.sample(["d", "e"], 2)]
    if shape == 4:
        return "uint", ["DatePart", rng.choice(["second", "minute", "hour", "day"]), rng.choice("de")]
    kind, operand = number(rng, depth + 1)
    literal = rng.choice([1, 2, 3, -2] if kind != "uint" else [1, 2, 3])
    operator = rng.choice(["Add", "Sub", "Mul", "Div", "Least", "Greatest"])
    pair = [operand, literal]
    if rng.random() < 0.3:
        rng.shuffle(pair)
    return kind, [operator, *pair]


def aggregates(rng):
    result = {}
    for label in rng.sample(["m1", "m2", "m3", "m4"], rng.randint(1, 4)):
        operator = rng.choice(["Count", "Sum", "Avg", "Min", "Max", "Distinct", "CountDistinct"])
        if operator == "Count":
            result[label] = [operator]
        elif operator in ("Sum", "Avg"):
            result[label] = [operator, number(rng)[1]]
        else:
            other = rng.choice(
                [number(rng)[1], *("d", "g", "b", "cat", "s", "id", ["Greatest", "d", "e"])]
            )
            result[label] = [operator, other]
    return result


def aggregate_request(rng, docs):
    body = {"aggregate_by": aggregates(rng)}
    return body | ({"filters": filters(rng, docs)} if rng.random() < 0.6 else {})


def group_request(rng, docs):
    unit = rng.choice(["second", "minute", "hour", "day"])
    choices = [
        *("cat", "n", "u", "b", "g", "s", "d", "f"),
        *({"tag": ["ForEachUnique", "tags"]}, {"num": ["ForEachUnique", "nums"]}),
        *({"day": ["ForEachUnique", "days"]}, {"at": ["DateTrunc", unit, "d"]}),
        *({"part": ["DatePart", unit, "e"]}, {"half": ["Div", "n", 2]}),
    ]
    simple = rng.random() < 0.5
    body = {
        "aggregate_by": {"count": ["Count"]} if simple else aggregates(rng),
        "group_by": rng.sample(choices, rng.choice([1, 1, 2, 3])),
    }
    if rng.random() < 0.5:
        body["filters"] = filters(rng, docs)
    if rng.random() < 0.5:
        body[rng.choice(["limit", "top_k"])] = rng.randint(1, 20)
        if rng.random() < 0.5:
            body["offset"] = rng.randint(0, 12)
    return body


def multi_request(rng, docs):
    ranked = [vector_request, text_request, formula_request, order_request]
    if rng.random() < 0.3:
        parts = [
            rng.choice([*ranked, aggregate_request, group_request]) for _ in range(rng.randint(1, 3))
        ]
        return {"queries": [part(rng, docs) for part in parts]}
    parts = [rng.choice(ranked)(rng, docs) for _ in range(rng.randint(2, 3))]
    options = {}
    if rng.random() < 0.5:
        options["rank_constant"] = rng.randint(1, 100)
    if rng.random() < 0.5:
        options["weights"] = [rng.choice([0.5, 1, 2, 3.25]) for _ in parts]
    body = {"queries": parts, "rerank_by": ["RRF", options] if options else ["RRF"]}
    if rng.random() < 0.8:
        paged(rng, body, docs, per=0.2, filtered=0)
    return body


FAMILIES = {
    "filter": filter_request,
    "vector": vector_request,
    "text": text_request,
    "formula": formula_request,
    "order": order_request,
    "aggregate": aggregate_request,
    "group": group_request,
    "multi": multi_request,
}

# --------------------------------------------------------------------------------------------------

counted = Counter()
plans = Counter()
INDEX_PLANS = {"candidates", "vector-exact", "bm25-filtered", "bm25-stream"}
INDEX_PLANS |= {"ordered-walk", "count-index", "group-index"}


def content(answer):
    """The part of a response that the scan and the index must give alike, byte for byte."""
    body = answer.json()
    return answer.status_code, json.dumps(
        {name: body[name] for name in body.keys() - {"performance"}}, sort_keys=True
    )


def problems_of(world, body, monkeypatch):
    """What the oracle, the index and the scan disagree about for one request."""
    counted["requests"] += 1
    try:
        with analyzer(reef_tokens):
            expected = run(world.docs, world.schema, METRIC, copy.deepcopy(body))
    except Rejected as error:
        expected = error
    except Ambiguous:
        counted["left out as ambiguous"] += 1
        return []
    problems, contents = [], []
    if not isinstance(expected, Rejected) and any(map(undecided, expected.get("legs", ()))):
        # Fuse the order that Reef gives the parts, once it is found to be a right one.
        counted["fusions of an ambiguous order"] += 1
        parts = world.ask({"queries": body["queries"]}, monkeypatch, scan=True).json()
        problems += compare({"results": expected["legs"]}, parts)
        pages = [[row["id"] for row in part["rows"]] for part in parts["results"]]
        expected = {"results": [fuse(pages, world.docs, world.schema, body)]}
    for scan in (True, False):
        answer = world.ask(body, monkeypatch, scan=scan)
        where = "scan" if scan else f"index ({answer.headers.get('x-reef-plan')})"
        counted["scan" if scan else "index"] += 1
        if not scan:
            plans.update((answer.headers.get("x-reef-plan") or "none").split(","))
        contents.append(content(answer))
        if isinstance(expected, Rejected):
            counted["refused with 400"] += 1
            if answer.status_code != 400:
                problems.append(f"{where}: {answer.status_code}, expected 400: {expected}")
        elif answer.status_code != 200:
            problems.append(f"{where}: {answer.status_code} {answer.text[:200]}")
        else:
            problems += [f"{where}: {problem}" for problem in compare(expected, answer.json())]
    billed = [json.loads(text) for _, text in contents]
    for part in billed:
        part.pop("billing", None)
    if billed[0] != billed[1]:
        problems.append("the index and the scan answer differently")
    return problems


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("id_type", ID_TYPES)
@pytest.mark.parametrize("seed", SEEDS)
def test_http_answers_match_the_oracle(worlds, monkeypatch, seed, id_type, family):
    world = worlds(seed, id_type)
    rng = random.Random(f"{seed}/{id_type}/{family}")
    failures = []
    for number in range(PER_FAMILY):
        body = FAMILIES[family](rng, world.docs)
        if problems := problems_of(world, body, monkeypatch):
            failures.append(
                f"{number}: {json.dumps(body, ensure_ascii=False)}\n  " + "\n  ".join(problems[:4])
            )
    assert not failures, f"{len(failures)} of {PER_FAMILY} requests differ\n" + "\n".join(failures[:6])


def test_the_run_compared_what_it_claims():
    """Runs last: enough was compared, little was left open, and the index answered from the index."""
    print(dict(counted), dict(tally), dict(plans))
    if counted["requests"] < len(SEEDS) * len(ID_TYPES) * len(FAMILIES) * PER_FAMILY:
        pytest.skip("only part of the requests ran")
    assert counted["left out as ambiguous"] * 50 < counted["requests"]
    assert tally["undecided by an ambiguous tie"] * 50 < counted["requests"]
    assert tally["ambiguous ties"] * 20 < tally["rows"]
    assert INDEX_PLANS <= plans.keys()
