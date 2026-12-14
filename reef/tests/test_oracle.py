"""Differential tests: every engine execution path must agree with the independent tests/oracle."""

import copy
import os
import random
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from reef import index as ivf
from reef import readers
from reef.layout import read_layout
from reef.models import search
from reef.source import IndexedSource
from reef.store import Store
from tests.oracle.compare import compare
from tests.oracle.query import run as oracle_run

SEEDS = [int(seed) for seed in os.getenv("REEF_ORACLE_SEEDS", "0,1,2,3,4,5").split(",")]
QUERIES_PER_FAMILY = 7
METRIC = "cosine_distance"
DIMS = 4
# Plain lowercase ASCII words, none of them stopwords. With stemming and stopword removal off,
# the default word_v4 analyzer reduces to str.split(), which is what the oracle tokenizer does.
VOCAB = (
    "amber apple apricot basil bramble cedar cobalt copper delta dune "
    "ember fable fern garnet gale harbor hazel indigo iris jade"
).split()
FTS = {"stemming": False, "remove_stopwords": False}
SCHEMA = {
    "id": "uint",
    "vector": {"type": f"[{DIMS}]f32", "ann": True},
    "v16": {"type": f"[{DIMS}]f16", "ann": True},
    "v8": {"type": f"[{DIMS}]i8", "ann": True},
    "n": "int",
    "f": "float",
    "s": "string",
    "cat": "string",
    "when": "datetime",
    "tags": "[]string",
    "title": {"type": "string", "full_text_search": FTS},
    "body": {"type": "string", "full_text_search": {**FTS, "k1": 2.0, "b": 0.3}},
}
STRINGS = ["apple", "Apricot", "banana", "berry", "Blueberry", "cherry", "apple pie", "date"]
CATS = ["w", "x", "y", "z"]
TAGS = ["blue", "gold", "green", "red"]
INSTANTS = [1_577_836_800_000 + step * 7_777_777_123 for step in range(8)]


def exhaustive(store, namespace, body):
    info, rows = store.snapshot(namespace)
    return search(rows, body, info["schema"], info["metric"])[0]


def sharded(store, namespace, body):
    # Same order as reef.api.search: shard-local top-k merge when eligible, else a full scan.
    with store.transaction() as db:
        info = store.info(db, namespace)
        split = readers.partitioned(store, db, info, body)
        if split is not None:
            return split[0]
        rows, _ = readers.scan(store, db, namespace)
    return search(rows, body, info["schema"], info["metric"])[0]


def indexed(store, namespace, body, probes=10**9):
    # Probing every cluster makes ANN exact, so it is comparable with the oracle.
    with store.transaction() as db, patch.object(ivf.settings, "min_probes", probes):
        info = store.info(db, namespace)
        source = IndexedSource(store, db, info)
        assert source.indexed
        return search(source, body, info["schema"], info["metric"])[0]


# Register new execution paths (persistent ANN, inverted indexes, ...) here. LAYOUTS holds the
# extra namespace-creation options each engine's corpus is written with.
ENGINES = {"exhaustive": exhaustive, "sharded": sharded, "indexed": indexed}
LAYOUTS = {"exhaustive": {}, "sharded": {"sharding": {"num_shards": 4}}, "indexed": {}}
# Small enough that the ~200-document corpora train, retrain and migrate IVF generations.
TRAINING = {"train_min": 32, "migrate": 16}


# ---------------------------------------------------------------------------------------------
# Corpus generation. The script is generated once per seed while tracking the expected state in
# plain dicts, then replayed through Store.write into each engine's namespaces.


def _vector(rng, pool, field):
    if pool and rng.random() < 0.12:
        return list(rng.choice(pool)[field])
    if rng.random() < 0.04:
        return [0] * DIMS
    if field == "v8":
        return [rng.randint(-4, 4) for _ in range(DIMS)]
    return [rng.uniform(-1, 1) for _ in range(DIMS)]


def _datetime(rng):
    ms = rng.choice(INSTANTS) if rng.random() < 0.3 else rng.randrange(INSTANTS[0], INSTANTS[-1])
    moment = datetime(1970, 1, 1, tzinfo=UTC) + timedelta(milliseconds=ms)
    style = rng.randrange(4)
    if style == 0:
        return moment.date().isoformat()
    if style == 1:
        return moment.strftime("%Y-%m-%dT%H:%M:%S")
    if style == 2:
        return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    zone = timezone(timedelta(minutes=rng.choice([330, -240, 60])))
    return moment.astimezone(zone).isoformat(timespec="milliseconds")


def _text(rng, pool, field):
    # Never null: whether null text counts toward BM25's N and mean length is unspecified by the
    # reference (Reef counts it with length 0, Blowfish excludes it), so that class is left out.
    if pool and rng.random() < 0.1:
        return rng.choice(pool)[field]
    weights = [1 / (rank + 1) for rank in range(len(VOCAB))]
    return " ".join(rng.choices(VOCAB, weights, k=rng.randint(1, 8)))


def _maybe(rng, make, null=0.18):
    return None if rng.random() < null else make()


def _document(rng, key, pool):
    doc = {"id": key, **{field: _vector(rng, pool, field) for field in ("vector", "v16", "v8")}}
    doc["n"] = _maybe(rng, lambda: rng.randint(-3, 6))
    doc["f"] = _maybe(rng, lambda: rng.choice([0.5, 1.25, -2.0, round(rng.uniform(-5, 5), 2)]))
    doc["s"] = _maybe(rng, lambda: rng.choice(STRINGS))
    doc["cat"] = _maybe(rng, lambda: rng.choice(CATS))
    doc["when"] = _maybe(rng, lambda: _datetime(rng))
    doc["tags"] = _maybe(rng, lambda: rng.sample(TAGS, rng.randint(0, 3)))
    doc["title"] = _text(rng, pool, "title")
    doc["body"] = _text(rng, pool, "body")
    for field in [name for name, value in doc.items() if value is None]:
        if rng.random() < 0.5:
            del doc[field]  # missing and explicit null must behave the same
    return doc


def _patch(rng, key, pool):
    fresh = _document(rng, key, pool)
    fields = rng.sample(["n", "f", "s", "cat", "when", "tags", "title", "body"], rng.randint(1, 3))
    return {"id": key} | {field: fresh.get(field) for field in fields}


def _plain(row):
    return {name: value for name, value in row.items() if value is not None}


def _mutations(rng, state, script, side, scale):
    pool = list(state.values())
    keys = sorted(state)
    replaced = rng.sample(keys, scale)
    fresh = rng.sample(sorted(set(range(400)) - set(keys)), scale // 2)
    rows = [_document(rng, key, pool) for key in replaced + fresh]
    script.append((side, {"upsert_rows": rows}))
    state.update((row["id"], _plain(row)) for row in rows)
    patches = [_patch(rng, key, pool) for key in rng.sample(sorted(state), scale)]
    patches.append({"id": 10_000, "n": 1})  # patches never create documents
    script.append((side, {"patch_rows": patches}))
    for patch in patches:
        if patch["id"] in state:
            state[patch["id"]] = _plain(state[patch["id"]] | patch)
    deletes = rng.sample(sorted(state), scale)
    script.append((side, {"deletes": deletes + [10_001]}))
    for key in deletes:
        del state[key]


def generate(seed):
    rng = random.Random(seed)
    parent = {}
    rows = []
    for key in rng.sample(range(260), 200):
        rows.append(_document(rng, key, rows))
    script = [("p", {"schema": SCHEMA, "distance_metric": METRIC, "upsert_rows": rows})]
    parent.update((row["id"], _plain(row)) for row in rows)
    _mutations(rng, parent, script, "p", 20)
    script.append(("b", "branch"))
    branch = copy.deepcopy(parent)
    _mutations(rng, branch, script, "b", 20)
    _mutations(rng, parent, script, "p", 8)
    return script, {"p": parent, "b": branch}


class World:
    def __init__(self, path, seed):
        self.store = Store(path)
        script, self.docs = generate(seed)
        for engine, layout in LAYOUTS.items():
            with self.store.transaction(write=True) as db, patch.multiple(ivf.settings, **TRAINING):
                for index, (side, body) in enumerate(script):
                    name = f"{side}-{engine}"
                    if body == "branch":
                        body = {"branch_from_namespace": f"p-{engine}"}
                    elif index == 0:
                        body = body | layout
                    self.store.write(db, name, copy.deepcopy(body))


@pytest.fixture(scope="module")
def worlds(tmp_path_factory):
    cache = {}

    def get(seed):
        if seed not in cache:
            cache[seed] = World(tmp_path_factory.mktemp(f"oracle{seed}") / "reef.db", seed)
        return cache[seed]

    return get


# ---------------------------------------------------------------------------------------------
# Query generation, one generator per family. Each returns a list of request bodies.


def _leaf(rng):
    field = rng.choice(["n", "n", "f", "s", "s", "cat", "when", "tags", "tags", "id"])
    if field == "n":
        op = rng.choice(["Eq", "NotEq", "Lt", "Lte", "Gt", "Gte", "In", "NotIn"])
        if op in ("In", "NotIn"):
            return [field, op, rng.sample(range(-3, 7), rng.randint(1, 4))]
        return [field, op, None if rng.random() < 0.1 else rng.randint(-3, 6)]
    if field == "f":
        return [
            field,
            rng.choice(["Eq", "Lt", "Lte", "Gt", "Gte"]),
            rng.choice([0.5, 1.25, -2.0, 0.0, 3.3]),
        ]
    if field == "s":
        op = rng.choice(["Eq", "NotEq", "Lt", "Gte", "In", "Glob", "NotGlob", "IGlob", "NotIGlob"])
        if op == "In":
            return [field, op, rng.sample(STRINGS, 2)]
        if op.endswith("IGlob"):
            return [field, op, rng.choice(["A*", "*BERRY", "{APPLE,DATE}*", "?LUE*", "*E"])]
        if op.endswith("Glob"):
            patterns = ["a*", "*rr*", "?anana", "[ab]*", "[!ab]*", "{apple,date}*", "b*y", "*", "[A-C]*"]
            return [field, op, rng.choice(patterns)]
        return [field, op, rng.choice(STRINGS)]
    if field == "cat":
        op = rng.choice(["Eq", "NotEq", "In", "NotIn"])
        if op.endswith("In"):
            return [field, op, rng.sample(CATS, 2)]
        return [field, op, None if rng.random() < 0.3 else rng.choice(CATS)]
    if field == "when":
        return [field, rng.choice(["Lt", "Lte", "Gt", "Gte", "Eq"]), _datetime(rng)]
    if field == "tags":
        op = rng.choice(
            ["Contains", "NotContains", "ContainsAny", "NotContainsAny", "Eq", "NotEq", "AnyLt"]
        )
        if op in ("ContainsAny", "NotContainsAny"):
            return [field, op, rng.sample(TAGS, 2)]
        if op in ("Eq", "NotEq"):
            return [field, op, rng.choice([None, [], ["red"], sorted(rng.sample(TAGS, 2))])]
        if op == "AnyLt":
            return [field, op, rng.choice(["c", "gold", "h"])]
        return [field, op, rng.choice(TAGS)]
    op = rng.choice(["Lt", "Gte", "In"])
    return ["id", op, rng.sample(range(300), 3) if op == "In" else rng.randrange(300)]


def _filter(rng, depth=0):
    roll = rng.random()
    if depth < 2 and roll < 0.25:
        return [rng.choice(["And", "Or"]), [_filter(rng, depth + 1) for _ in range(rng.randint(2, 3))]]
    if depth < 2 and roll < 0.35:
        return ["Not", _filter(rng, depth + 1)]
    return _leaf(rng)


def _page(rng, body, *, offset=0.3, limit=30):
    body["limit" if rng.random() < 0.5 else "top_k"] = rng.randint(1, limit)
    if rng.random() < offset:
        body["offset"] = rng.randint(0, 12)
    return body


def vector_queries(rng, docs, count):
    bodies = []
    for _ in range(count):
        field = rng.choice(["vector", "v16", "v8"])
        roll = rng.random()
        if roll < 0.1:
            target = [0] * DIMS
        elif roll < 0.3:
            target = list(rng.choice(docs)[field])
        elif field == "v8":
            target = [rng.randint(-4, 4) for _ in range(DIMS)]
        else:
            # Exactly representable in f16, so storing or not rounding the query cannot matter.
            target = [rng.randint(-8, 8) / 8 for _ in range(DIMS)]
        body = {"rank_by": [field, rng.choice(["ANN", "ANN", "kNN"]), target]}
        if rng.random() < 0.5:
            body["distance_metric"] = rng.choice(["cosine_distance", "euclidean_squared"])
        if body["rank_by"][1] == "kNN" or rng.random() < 0.4:
            body["filters"] = _filter(rng)
        bodies.append(_page(rng, body))
    return bodies


def _bm25(rng, field=None):
    field = field or rng.choice(["title", "body"])
    words = rng.choices(VOCAB, k=rng.randint(1, 3))
    if rng.random() < 0.2:
        words.append(words[0])  # repeated query term
    if rng.random() < 0.1:
        words.append("zzz")
    if rng.random() < 0.25:
        words.append(rng.choice(VOCAB)[: rng.randint(1, 4)])
        return [field, "BM25", " ".join(words), {"last_as_prefix": True}]
    return [field, "BM25", " ".join(words)]


def bm25_queries(rng, docs, count):
    bodies = []
    for _ in range(count):
        shape = rng.randrange(6)
        if shape <= 1:
            expr = _bm25(rng)
        elif shape == 2:
            expr = [rng.choice(["Sum", "Max"]), [_bm25(rng, "title"), _bm25(rng, "body")]]
        elif shape == 3:
            expr = ["Product", rng.choice([0.5, 2, 3.25]), _bm25(rng)]
        elif shape == 4:
            expr = ["Sum", [_bm25(rng), ["Product", 0.75, _leaf(rng)]]]
        else:
            expr = [
                "Max",
                [["Product", 2, _bm25(rng, "title")], ["Sum", [_bm25(rng, "body"), _leaf(rng)]]],
            ]
        body = {"rank_by": expr}
        if rng.random() < 0.4:
            body["filters"] = _filter(rng)
        bodies.append(_page(rng, body))
    return bodies


def filter_queries(rng, docs, count):
    return [
        {"rank_by": ["id", "asc"], "filters": _filter(rng), "limit": 10_000}
        if rng.random() < 0.7
        else _page(rng, {"rank_by": ["id", rng.choice(["asc", "desc"])], "filters": _filter(rng)})
        for _ in range(count)
    ]


NULLABLE = {"n", "f", "s", "cat", "when"}


def order_queries(rng, docs, count):
    bodies = []
    for _ in range(count):
        keys = [
            [field, rng.choice(["asc", "desc"])] for field in rng.sample(sorted(NULLABLE | {"id"}), 2)
        ]
        keys = keys[: rng.randint(1, 2)]
        body = {"rank_by": keys if len(keys) > 1 or rng.random() < 0.3 else keys[0]}
        clauses = [_filter(rng)] if rng.random() < 0.4 else []
        if clauses:
            body["filters"] = clauses[0] if len(clauses) == 1 else ["And", clauses]
        _page(rng, body, limit=60)
        if rng.random() < 0.3:
            total = body.pop("limit", None) or body.pop("top_k")
            body["limit"] = {"total": total, "per": {"attributes": ["cat"], "limit": rng.randint(1, 3)}}
        bodies.append(body)
    return bodies


AGGREGATES = {
    "c": ["Count"],
    "sn": ["Sum", "n"],
    "sf": ["Sum", "f"],
    "an": ["Avg", "n"],
    "af": ["Avg", "f"],
    "mn": ["Min", "n"],
    "xn": ["Max", "n"],
    "ms": ["Min", "s"],
    "xf": ["Max", "f"],
}


def aggregate_queries(rng, docs, count):
    bodies = []
    for _ in range(count):
        labels = rng.sample(sorted(AGGREGATES), rng.randint(1, 5))
        body = {"aggregate_by": {label: AGGREGATES[label] for label in labels}}
        if rng.random() < 0.5:
            body["filters"] = _filter(rng)
        group = rng.choice([None, ["cat"], ["cat", "n"], [{"tag": ["ForEachUnique", "tags"]}], ["s"]])
        if group:
            body["group_by"] = group
            if rng.random() < 0.5:
                _page(rng, body, offset=0.4, limit=12)
        bodies.append(body)
    return bodies


def _leg(rng):
    shape = rng.randrange(3)
    if shape == 0:
        target = [rng.randint(-4, 4) for _ in range(DIMS)]
        leg = {"rank_by": ["v8", "ANN", target], "distance_metric": "euclidean_squared"}
    elif shape == 1:
        leg = {"rank_by": _bm25(rng, "title")}
    else:
        leg = {"rank_by": rng.choice([["n", "desc"], ["id", "desc"], [["cat", "desc"], ["id", "asc"]]])}
    if rng.random() < 0.3:
        leg["filters"] = _filter(rng)
    return _page(rng, leg, offset=0.2, limit=25)


def rrf_queries(rng, docs, count):
    bodies = []
    for _ in range(count):
        legs = [_leg(rng) for _ in range(rng.choice([2, 2, 3]))]
        rerank = ["RRF"]
        options = {}
        if rng.random() < 0.4:
            options["rank_constant"] = rng.randint(1, 100)
        if rng.random() < 0.4:
            options["weights"] = [rng.choice([0.5, 1, 2, 3.25]) for _ in legs]
        if options:
            rerank.append(options)
        body = {"queries": legs, "rerank_by": rerank}
        if rng.random() < 0.7:
            body["limit"] = rng.randint(1, 30)
            if rng.random() < 0.3:
                body["offset"] = rng.randint(0, 5)
        bodies.append(body)
    return bodies


FAMILIES = {
    "vector": vector_queries,
    "bm25": bm25_queries,
    "filter": filter_queries,
    "order": order_queries,
    "aggregate": aggregate_queries,
    "rrf": rrf_queries,
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("seed", SEEDS)
def test_engine_matches_oracle(worlds, seed, family, engine):
    world = worlds(seed)
    failures = []
    for side in ("p", "b"):
        docs = list(world.docs[side].values())
        rng = random.Random(f"{seed}/{family}/{side}")
        for body in FAMILIES[family](rng, docs, QUERIES_PER_FAMILY):
            expected = oracle_run(docs, SCHEMA, METRIC, copy.deepcopy(body))
            result = ENGINES[engine](world.store, f"{side}-{engine}", copy.deepcopy(body))
            if problems := compare(expected, result):
                failures.append(
                    f"seed={seed} ns={side}-{engine} body={body}\n  " + "\n  ".join(problems)
                )
    assert not failures, f"{len(failures)} mismatches\n" + "\n".join(failures[:5])


def test_corpus_exercises_the_interesting_cases(worlds):
    world = worlds(SEEDS[0])
    for side, docs in world.docs.items():
        rows = list(docs.values())
        assert 150 < len(rows) < 260
        assert sum("n" not in row for row in rows) > 10
        assert sum(row.get("tags") == [] for row in rows) > 3
        assert len({tuple(row["v8"]) for row in rows}) < len(rows)  # duplicate vectors tie
        assert any(not any(row["vector"]) for row in rows)
    with world.store.transaction() as db:
        assert read_layout(db, "b-sharded")[0] == 4
        info = world.store.info(db, "p-sharded")
        body = {"rank_by": ["vector", "ANN", [1, 0, 0, 0]], "limit": 5}
        assert readers.partitioned(world.store, db, info, body) is not None
    assert world.docs["p"] != world.docs["b"]


def test_indexed_engine_plans_vector_queries_from_the_index(worlds):
    world = worlds(SEEDS[0])
    with world.store.transaction() as db:
        for side in ("p", "b"):
            name = f"{side}-indexed"
            assert ivf.verify(world.store, db, name) == []
            generations = db.execute("SELECT count(*) FROM centroids WHERE name=?", (name,))
            assert generations.fetchone()[0]
            info = world.store.info(db, name)
            for field in ("vector", "v16", "v8"):
                source = IndexedSource(world.store, db, info)
                body = {"rank_by": [field, "ANN", [1, 0, 0, 1]], "limit": 10}
                with patch.object(ivf.settings, "min_probes", 10**9):
                    assert len(search(source, body, info["schema"], info["metric"])[0]["rows"]) == 10
                assert source.scanned is None and source.examined < source.count


# ---------------------------------------------------------------------------------------------
# The oracle itself, checked against recorded turbopuffer responses (Blowfish compat fixtures at
# 937ca88, compat/fixtures/*.json; requests from compat/src/compat/cli.py register()).

FIXTURE_ROWS = [
    {
        "id": 1,
        "n": 1,
        "name": "alpha",
        "tags": ["red", "blue"],
        "text": "quick brown fox",
        "vector": [1, 0, 0],
    },
    {"id": 2, "n": 2, "name": "beta", "tags": ["blue"], "text": "quick dog", "vector": [0, 1, 0]},
    {"id": 3, "n": 3, "name": "gamma", "tags": [], "text": "slow fox", "vector": [0, 0, 1]},
    {"id": 4, "n": 4, "name": "delta", "text": "brown dog", "vector": [0.5, 0.5, 0]},
]
FIXTURE_SCHEMA = {
    "id": "uint",
    "n": "int",
    "name": "string",
    "tags": "[]string",
    "text": {"type": "string", "full_text_search": True},
    "vector": "[3]f32",
}
FIXTURE_FILTERS = {
    "eq": (["n", "Eq", 2], [2]),
    "noteq": (["n", "NotEq", 2], [1, 3, 4]),
    "in": (["n", "In", [1, 3]], [1, 3]),
    "notin": (["n", "NotIn", [1, 3]], [2, 4]),
    "lt": (["n", "Lt", 3], [1, 2]),
    "lte": (["n", "Lte", 3], [1, 2, 3]),
    "gt": (["n", "Gt", 2], [3, 4]),
    "gte": (["n", "Gte", 2], [2, 3, 4]),
    "contains": (["tags", "Contains", "blue"], [1, 2]),
    "notcontains": (["tags", "NotContains", "blue"], [3, 4]),
    "containsany": (["tags", "ContainsAny", ["red", "blue"]], [1, 2]),
    "notcontainsany": (["tags", "NotContainsAny", ["red"]], [2, 3, 4]),
    "anylt": (["tags", "AnyLt", "blue"], []),
    "anylte": (["tags", "AnyLte", "blue"], [1, 2]),
    "anygt": (["tags", "AnyGt", "blue"], [1]),
    "anygte": (["tags", "AnyGte", "blue"], [1, 2]),
    "glob": (["name", "Glob", "*a*"], [1, 2, 3, 4]),
    "notglob": (["name", "NotGlob", "*a*"], []),
    "iglob": (["name", "IGlob", "*A*"], [1, 2, 3, 4]),
    "and": (["And", [["n", "Gt", 1], ["n", "Lt", 4]]], [2, 3]),
    "or": (["Or", [["n", "Eq", 1], ["n", "Eq", 3]]], [1, 3]),
    "not": (["Not", ["n", "Eq", 1]], [2, 3, 4]),
    "null": (["tags", "Eq", None], [4]),
    "not_null": (["tags", "NotEq", None], [1, 2, 3]),
}
FIXTURE_RANKED = {
    "ann": ({"rank_by": ["vector", "ANN", [1.0, 0.2, 0.1]], "top_k": 4}, [1, 4, 2, 3]),
    "bm25_single": ({"rank_by": ["text", "BM25", "fox"], "top_k": 4}, [3, 1]),
    "bm25_multi": ({"rank_by": ["text", "BM25", "quick fox"], "top_k": 4}, [1, 2, 3]),
    "bm25_prefix": ({"rank_by": ["text", "BM25", "qui", {"last_as_prefix": True}], "top_k": 4}, [1, 2]),
    "score_sum": ({"rank_by": ["Sum", [["n", "Eq", 1], ["n", "Eq", 2]]], "top_k": 4}, [1, 2]),
    "score_product": ({"rank_by": ["Product", 2.0, ["n", "Eq", 1]], "top_k": 4}, [1]),
    "order_desc": ({"rank_by": ["n", "desc"], "top_k": 10}, [4, 3, 2, 1]),
    "order_multiple": ({"rank_by": [["n", "asc"], ["id", "desc"]], "top_k": 10}, [1, 2, 3, 4]),
    "offset": ({"rank_by": ["id", "asc"], "offset": 1, "top_k": 2}, [2, 3]),
    "limit_per": (
        {"rank_by": ["id", "asc"], "limit": {"total": 4, "per": {"attributes": ["name"], "limit": 1}}},
        [1, 2, 3, 4],
    ),
}
FIXTURE_SCORES = {
    "ann": [0.024099886, 0.17192125, 0.80481994, 0.90241],
    "bm25_single": [0.72615427, 0.60996956],
    "bm25_multi": [1.2199391, 0.72615427, 0.72615427],
    "bm25_prefix": [1.0, 1.0],
    "score_sum": [1.0, 1.0],
    "score_product": [2.0],
}


@pytest.mark.parametrize("name", FIXTURE_FILTERS)
def test_oracle_filters_match_recorded_turbopuffer(name):
    expr, ids = FIXTURE_FILTERS[name]
    body = {"rank_by": ["id", "asc"], "top_k": 10, "filters": expr}
    page = oracle_run(FIXTURE_ROWS, FIXTURE_SCHEMA, METRIC, body)["page"]
    assert [entry[0] for entry in page] == ids


@pytest.mark.parametrize("name", FIXTURE_RANKED)
def test_oracle_rankings_match_recorded_turbopuffer(name):
    body, ids = FIXTURE_RANKED[name]
    page = oracle_run(FIXTURE_ROWS, FIXTURE_SCHEMA, METRIC, body)["page"]
    assert [entry[0] for entry in page] == ids
    if name in FIXTURE_SCORES:
        # Recorded values are float32 renderings, and turbopuffer's cosine arithmetic looks
        # float32 too (ann differs by 4e-8 absolute near zero), so allow 1e-7 absolute here.
        assert [entry[1] for entry in page] == pytest.approx(FIXTURE_SCORES[name], rel=1e-6, abs=1e-7)


def test_oracle_aggregates_and_fusion_match_recorded_turbopuffer():
    def run(body):
        return oracle_run(FIXTURE_ROWS, FIXTURE_SCHEMA, METRIC, body)

    totals = {"c": ["Count"], "s": ["Sum", "n"], "lo": ["Min", "n"], "hi": ["Max", "n"]}
    assert run({"aggregate_by": totals})["aggregations"] == {"c": 4, "s": 10, "lo": 1, "hi": 4}
    grouped = run({"aggregate_by": {"c": ["Count"]}, "group_by": ["n"], "top_k": 10})
    assert grouped["aggregation_groups"] == [{"n": n, "c": 1} for n in (1, 2, 3, 4)]
    unique = run({"aggregate_by": {"c": ["Count"]}, "group_by": [{"tag": ["ForEachUnique", "tags"]}]})
    assert unique["aggregation_groups"] == [
        {"tag": None, "c": 1},
        {"tag": "blue", "c": 2},
        {"tag": "red", "c": 1},
    ]
    legs = [{"rank_by": ["id", "asc"], "top_k": 2}, {"rank_by": ["id", "desc"], "top_k": 2}]
    fused = run({"queries": legs, "rerank_by": ["RRF"], "limit": 2})["results"][0]["page"]
    assert [entry[0] for entry in fused] == [1, 4]
    assert [entry[1] for entry in fused] == pytest.approx([0.016393442] * 2, rel=1e-6)


def test_oracle_primitives_against_stdlib():
    import struct
    from fnmatch import fnmatchcase

    from tests.oracle.distance import cosine_distance, round_to
    from tests.oracle.filters import glob

    rng = random.Random(9)
    for _ in range(2000):
        value = rng.uniform(-65000, 65000) * 10 ** rng.randint(-12, 0)
        for dtype, fmt in (("f32", "<f"), ("f16", "<e")):
            assert round_to(value, dtype) == struct.unpack(fmt, struct.pack(fmt, value))[0]
    assert round_to(2**-24 * 1.5, "f16") == 2**-23  # subnormal, ties to even
    assert cosine_distance([0, 0], [1, 2]) == 1.0
    for _ in range(500):
        text = "".join(rng.choices("ab-c", k=rng.randint(0, 6)))
        pattern = "".join(
            rng.choices(["a", "b", "*", "?", "[ab]", "[!a]", "[a-c]"], k=rng.randint(0, 4))
        )
        assert glob(pattern, text) == fnmatchcase(text, pattern), (pattern, text)
    assert glob("{ab,c}*", "cz") and not glob("{ab,c}*", "az")


# ---------------------------------------------------------------------------------------------
# Targeted semantics on small corpora written through the real write path.


def _small(store, engine, name, rows, schema):
    with store.transaction(write=True) as db:
        body = {"schema": schema, "distance_metric": METRIC, "upsert_rows": copy.deepcopy(rows)}
        store.write(db, f"{name}-{engine}", body | LAYOUTS[engine])
    return f"{name}-{engine}"


@pytest.mark.parametrize("engine", ENGINES)
def test_bm25_statistics_span_the_whole_namespace_under_filters(tmp_path, engine):
    # Corpus statistics are namespace-wide (Blowfish DESIGN.md "Corpus statistics", bf-engine
    # README "Corpus statistics are global"); the turbopuffer docs only say filters pre-filter.
    schema = {
        "id": "uint",
        "vector": {"type": "[2]f32", "ann": True},
        "title": SCHEMA["title"],
        "cat": "string",
    }
    rows = [
        {"id": key, "vector": [1, key], "title": text, "cat": "x" if key < 3 else "y"}
        for key, text in enumerate(
            ["amber dune", "amber", "jade jade amber", "fern", "fern fern", "dune"]
        )
    ]
    store = Store(tmp_path / "bm25.db")
    name = _small(store, engine, "bm25", rows, schema)
    body = {"rank_by": ["title", "BM25", "amber dune"], "filters": ["cat", "Eq", "x"], "top_k": 10}
    expected = oracle_run(rows, schema, METRIC, body)
    filtered_only = oracle_run(rows[:3], schema, METRIC, body)
    assert [e[1] for e in expected["page"]] != pytest.approx([e[1] for e in filtered_only["page"]])
    assert not compare(expected, ENGINES[engine](store, name, body))


def test_rows_without_vectors_are_not_candidates():
    # Dense columns always have ann=true in Reef, so upserts must carry them and vector columns
    # cannot be added later: this input class is only reachable below the write path.
    from reef.query import query

    schema = {"id": "uint", "vector": {"type": "[2]f32", "ann": True}}
    rows = [
        {"id": 1, "vector": [1.0, 0.0]},
        {"id": 2},
        {"id": 3, "vector": None},
        {"id": 4, "vector": [0.0, 0.0]},
    ]
    for metric in ("cosine_distance", "euclidean_squared"):
        body = {"rank_by": ["vector", "ANN", [1.0, 1.0]], "top_k": 10}
        expected = oracle_run(rows, schema, metric, body)
        assert [e[0] for e in expected["page"]] == ([1, 4] if metric == "cosine_distance" else [1, 4])
        assert not compare(expected, query(rows, body, schema, metric))


@pytest.mark.parametrize("engine", ENGINES)
def test_attribute_order_puts_nulls_first_ascending(tmp_path, engine):
    schema = {"id": "uint", "vector": {"type": "[2]f32", "ann": True}, "n": "int"}
    rows = [
        {"id": 1, "vector": [1, 0], "n": 2},
        {"id": 2, "vector": [1, 0]},
        {"id": 3, "vector": [1, 0], "n": 1},
    ]
    store = Store(tmp_path / "nulls.db")
    name = _small(store, engine, "nulls", rows, schema)
    body = {"rank_by": ["n", "asc"], "top_k": 10}
    expected = oracle_run(rows, schema, METRIC, body)
    assert [e[0] for e in expected["page"]] == [2, 3, 1]
    assert not compare(expected, ENGINES[engine](store, name, body))


@pytest.mark.parametrize("engine", ENGINES)
def test_product_accepts_weight_after_expression(tmp_path, engine):
    schema = {"id": "uint", "vector": {"type": "[2]f32", "ann": True}, "n": "int"}
    rows = [{"id": 1, "vector": [1, 0], "n": 2}, {"id": 2, "vector": [1, 0], "n": 1}]
    store = Store(tmp_path / "product.db")
    name = _small(store, engine, "product", rows, schema)
    body = {"rank_by": ["Product", ["n", "Eq", 1], 2.0], "top_k": 10}
    expected = oracle_run(rows, schema, METRIC, body)
    assert [(e[0], e[1]) for e in expected["page"]] == [(2, 2.0)]
    assert not compare(expected, ENGINES[engine](store, name, body))
