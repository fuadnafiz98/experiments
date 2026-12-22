"""Scans that skip unread vectors or start from postings answer and bill exactly like full scans."""

import base64
import gzip
import json
import random

import pytest
from fastapi.testclient import TestClient

from reef import source as source_module
from reef.api import GZIP_LEVEL, create_app
from reef.config import index_settings
from reef.models import search
from reef.source import IndexedSource, ListSource, unread_vectors, without_members
from reef.store import Store, encode

SCHEMA = {
    "cat": "string",
    "n": "int",
    "big": "uint",
    "f": "float",
    "tags": "[]string",
    "nums": "[]int",
    "long": "string",
    # Its strings look like the start of an array member once the key's comma is in front of them.
    "x,": "string",
    "g": {"type": "string", "glob": True, "filterable": True},
    "text": {"type": "string", "full_text_search": True},
    "sparse": "{}f16",
    "vec": {"type": "[4]f32", "ann": True},
    "small": {"type": "[3]i8", "ann": True},
    ":": {"type": "[2]f32", "ann": True},
    'a"b\\': {"type": "[2]f32", "ann": True},
}
VECTORS = {"vec", "small", ":", 'a"b\\'}
IDS = {"uint": int, "string": lambda i: f"k{i}é", "uuid": lambda i: f"{i:08x}-0000-4000-8000-{i:012x}"}


def document(rng, key):
    """A document with every vector, in random attribute order, and random missing or null scalars."""
    row = {
        "cat": rng.choice("abcde"),
        "n": rng.choice([-5, 0, 1, 2, 2**60]),
        "big": rng.choice([0, 2**63 + 1, 2**64 - 1]),
        "f": rng.choice([0.1, 0.2, 0.3, 1e16, -1e16]),
        "tags": rng.sample(["r", "g", "b", ',"vec":[1]'], rng.randrange(4)),
        "nums": rng.choices([1, 2, 3], k=rng.randrange(3)),
        "long": rng.choice(["s", "L" * 254, "L" * 255]),
        "x,": rng.choice([":[1,2]", ":[", "y"]),
        "g": rng.choice(["a.txt", ',"vec":[1,2]', '\\",\\"vec\\":[']),
        "text": " ".join(rng.choices(["coral", "reef", "fish"], k=rng.randrange(5))),
        "sparse": {"vec": round(rng.random(), 2), ":": 1.0},
    }
    row = {name: None if rng.random() < 0.1 else value for name, value in row.items()}
    row = {name: value for name, value in row.items() if rng.random() > 0.1}
    row |= {
        "vec": [round(rng.gauss(0, 1), 3) for _ in range(4)],
        "small": [rng.randrange(-128, 128) for _ in range(3)],
        ":": [rng.random(), 1.0],
        'a"b\\': [0.0, rng.random()],
    }
    names = list(row)
    rng.shuffle(names)
    return {"id": key} | {name: row[name] for name in names}


def write(store, name, body):
    with store.transaction(write=True) as db:
        store.write(db, name, body)


def seed(store, name, kind="uint", count=240):
    rng = random.Random(count)
    ids = [IDS[kind](i) for i in range(count)]
    rng.shuffle(ids)
    write(
        store,
        name,
        {
            "schema": {"id": kind, **SCHEMA},
            "distance_metric": "cosine_distance",
            "upsert_rows": [document(rng, key) for key in ids],
        },
    )
    return ids


FILTERS = [
    None,
    ["cat", "Eq", "a"],
    ["cat", "Eq", None],
    ["cat", "NotEq", "a"],
    ["cat", "In", ["a", "b", "zzz"]],
    ["cat", "NotIn", ["a", "b"]],
    ["big", "Eq", 2**64 - 1],
    ["n", "Lt", 1],
    ["n", "Gte", 2],
    ["f", "Lte", 0.2],
    ["tags", "Contains", "r"],
    ["tags", "ContainsAny", ["r", "g"]],
    ["tags", "Eq", ["r", "g"]],
    ["tags", "Eq", ["r", "r"]],
    ["tags", "Eq", []],
    ["nums", "AnyLt", 2],
    ["long", "Eq", "L" * 254],
    ["long", "Eq", "L" * 255],
    ["g", "Glob", "a*"],
    ["id", "Eq", "nothing"],
    ["And", [["cat", "Eq", "a"], ["f", "Gt", 0.1]]],
    ["And", [["cat", "Eq", "b"], ["Not", ["g", "Glob", "a*"]]]],
    ["Or", [["cat", "Eq", "a"], ["n", "Eq", 2]]],
    ["Or", [["cat", "Eq", "a"], ["n", "Gt", 2]]],
    ["Not", ["cat", "Eq", "a"]],
    # Fails on documents whose first number is 1, wherever the other clause puts them.
    ["And", [["cat", "Eq", "a"], ["nums", "Lt", [1, None]]]],
    ["And", [["nums", "Lt", [1, None]], ["cat", "Eq", "zzz"]]],
    ["cat", "Eq", 5],
]
SHAPES = [
    {"aggregate_by": {"n": ["Count"], "s": ["Sum", "f"], "m": ["Max", "n"]}},
    {"aggregate_by": {"n": ["Count"], "s": ["Sum", "f"]}, "group_by": ["cat"], "limit": 3},
    {"aggregate_by": {"n": ["Count"]}, "group_by": [{"t": ["ForEachUnique", "tags"]}]},
    {"aggregate_by": {"n": ["Count", "vec"]}, "group_by": ["n"]},
    {"rank_by": ["f", "asc"], "limit": 7},
    {"rank_by": ["n", "desc"], "limit": 5, "offset": 3, "include_attributes": True},
    {"rank_by": [["cat", "desc"], ["n", "asc"]], "limit": 200, "include_attributes": ["small", "n"]},
    {"rank_by": ["big", "asc"], "limit": 9, "exclude_attributes": ["vec", "text"]},
    {"rank_by": ["cat", "asc"], "limit": {"total": 9, "per": {"attributes": ["small"], "limit": 1}}},
    {"rank_by": ["vec", "VectorDist", [1, 0, 0, 1]], "limit": 9, "include_attributes": [":"]},
    {"rank_by": ["text", "BM25", "coral reef"], "limit": 6, "include_attributes": True},
    # A prefix always needs the scan, and its statistics every document.
    {"rank_by": ["text", "BM25", "coral re", {"last_as_prefix": True}], "limit": 6},
    {
        "rank_by": ["n", "asc"],
        "limit": 4,
        "compute_attributes": {"d": ["vec", "VectorDist", [1, 0, 0, 1]]},
    },
]


def outcome(source, body, info):
    try:
        return search(source, body, info["schema"], info["metric"])[0]
    except ValueError as exc:
        return type(exc), str(exc)


def compare(store, name, bodies):
    """Check answers, and accounting of scan-shaped queries, against decoding every document."""
    with store.transaction() as db:
        info = store.info(db, name)
        pairs = list(store.scan(db, name))
        rows, size = [row for row, _ in pairs], sum(length for _, length in pairs)
        for body in bodies:
            indexed = IndexedSource(store, db, info)
            assert outcome(indexed, body, info) == outcome(ListSource(rows), body, info), body
            if indexed.accounted:
                assert (indexed.examined, indexed.size) == (len(rows), size), body
            assert indexed.count == len(rows)


@pytest.fixture
def paths(monkeypatch):
    """Names of the read paths taken, with caps that let postings replace most filtered scans."""
    monkeypatch.setattr(index_settings, "attribute_cap", 5)
    monkeypatch.setattr(source_module.attributes, "CANDIDATE_FRACTION", 1)
    # Sorts and aggregations answered without reading documents have their own tests (test_r9_*).
    for name in ("_first_ordered", "_aggregate_rows", "count_matches", "count_values"):
        monkeypatch.setattr(IndexedSource, name, lambda *args: None)
    taken = []
    for name in ("_matching", "_scan_partial", "all"):
        original = getattr(IndexedSource, name)

        def record(self, *args, name=name, original=original):
            if (rows := original(self, *args)) is not None:
                taken.append(name)
            return rows

        monkeypatch.setattr(IndexedSource, name, record)
    return taken


@pytest.mark.parametrize("kind", IDS)
def test_every_shape_and_filter_matches_the_full_scan(tmp_path, paths, kind):
    store = Store(tmp_path / "x.db")
    ids = seed(store, "ns", kind)
    bodies = [shape | {"filters": expr} for shape in SHAPES for expr in FILTERS]
    compare(store, "ns", bodies)
    assert paths.count("_matching") > 100 and paths.count("_scan_partial") > 50
    rng = random.Random(1)
    write(store, "branch", {"branch_from_namespace": "ns"})
    write(store, "copy", {"copy_from_namespace": "ns"})
    write(
        store, "ns", {"deletes": ids[:60], "patch_rows": [{"id": key, "cat": "a"} for key in ids[60:70]]}
    )
    write(store, "branch", {"upsert_rows": [document(rng, key) for key in ids[:20]]})
    for name in ("ns", "branch", "copy"):
        compare(store, name, rng.sample(bodies, 120))
    write(store, "ns", {"deletes": ids})
    compare(store, "ns", rng.sample(bodies, 40))


def test_multi_queries_share_scans_and_account_once(tmp_path, paths):
    store = Store(tmp_path / "x.db")
    seed(store, "ns")
    rng = random.Random(5)
    parts = [shape | {"filters": expr} for shape in SHAPES for expr in FILTERS[:20]]
    compare(store, "ns", [{"queries": rng.sample(parts, rng.randrange(2, 5))} for _ in range(150)])
    ranked = [part for part in parts if "rank_by" in part and "compute_attributes" not in part]
    outer = {"rerank_by": ["RRF"], "limit": {"total": 9, "per": {"attributes": [":"], "limit": 1}}}
    compare(store, "ns", [outer | {"queries": rng.sample(ranked, 2)} for _ in range(60)])
    assert set(paths) == {"_matching", "_scan_partial", "all"}
    # A part that reads a vector an earlier partial scan left out reads whole documents, once.
    paths.clear()
    compare(store, "ns", [{"queries": [SHAPES[4], SHAPES[8], SHAPES[4]]}])
    assert paths == ["_scan_partial", "all"]


def test_candidates_bill_like_the_path_they_replace(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db")
    seed(store, "ns")
    body = {"aggregate_by": {"n": ["Count"]}, "filters": ["cat", "Eq", "a"]}
    with store.transaction() as db:
        info = store.info(db, "ns")
        found = {}
        for cap in (1024, 5):
            monkeypatch.setattr(index_settings, "attribute_cap", cap)
            source = IndexedSource(store, db, info)
            found[cap] = outcome(source, body, info)["aggregations"]["n"], source.examined, source.size
    matches, examined, size = found[1024]
    # Below the cap, only the documents read were ever billed; above it, the whole namespace was.
    assert matches == examined < 60
    assert found[5][:2] == (matches, 240) and found[5][2] > size


def test_only_cut_text_that_must_be_a_vector_member():
    rng = random.Random(3)
    openings = unread_vectors({"rank_by": ["n", "asc"], "include_attributes": ["vec"]}, SCHEMA)
    # A name that could follow a closing quote is ambiguous, so it is always decoded.
    assert set(openings) == VECTORS - {":"}
    for key in range(300):
        row = document(rng, key)
        rest = json.loads(without_members(encode(row), openings.values()))
        assert rest == {name: value for name, value in row.items() if name not in openings}
        assert list(rest) == [name for name in row if name not in openings]
    for row in ({"id": 1}, {"id": 1, "vec": None}, {"vec": [1.5], "id": 1}, {"id": 1, "vec": []}):
        assert json.loads(without_members(encode(row), openings.values())).get("vec") in (None, [1.5])
    for name in (",", "]x", "}", ":y"):
        assert not unread_vectors({}, {name: {"type": "[2]f32"}})
    assert not unread_vectors({}, {"multi": {"type": "[][2]f32"}, "sparse": "{}f16"})


@pytest.mark.parametrize(
    "part",
    [
        {"filters": ["And", [["vec", "Eq", 1]]]},
        {"rank_by": ["vec", "ANN", [1]]},
        {"rank_by": ["Sum", [["x", "BM25", "y"], ["vec", "VectorDist", [1]]]]},
        {"aggregate_by": {"n": ["Count", "vec"]}},
        {"group_by": [{"g": "vec"}]},
        {"compute_attributes": {"d": ["vec", "VectorDist", [1]]}},
        {"limit": {"per": {"attributes": ["vec"], "limit": 1}}},
    ],
)
def test_a_named_vector_is_read(part):
    assert "vec" not in unread_vectors(part, SCHEMA)
    assert "small" in unread_vectors(part, SCHEMA)


def test_http_answers_match_without_an_index(tmp_path, monkeypatch):
    """Encrypted, sharded, pinned and plain namespaces against REEF_INDEX=0, performance included."""
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"local": base64.b64encode(bytes(range(32))).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    monkeypatch.setattr(index_settings, "attribute_cap", 5)
    rng = random.Random(9)
    rows = [document(rng, i) for i in range(120)]
    layouts = {
        "plain": {},
        "pinned": {},
        "sharded": {"sharding": {"num_shards": 3}},
        "sealed": {"encryption": {"mode": "customer-managed", "key_name": "local"}},
    }
    auth = {"Authorization": "Bearer local"}
    with TestClient(create_app(tmp_path / "x.db", "local"), headers=auth) as client:
        for name, layout in layouts.items():
            body = {"schema": {"id": "uint", **SCHEMA}, "distance_metric": "cosine_distance"}
            response = client.post(f"/v2/namespaces/{name}", json=body | layout | {"upsert_rows": rows})
            assert response.is_success, response.text
        pin = client.patch("/v1/namespaces/pinned/metadata", json={"pinning": {"replicas": 1}})
        assert pin.is_success
        warm = client.post("/v2/namespaces/pinned/query", json=SHAPES[0])
        assert warm.is_success
        for name in layouts:
            for shape, expr in rng.sample([(s, f) for s in SHAPES for f in FILTERS], 60):
                answers = []
                for enabled in "10":
                    monkeypatch.setenv("REEF_INDEX", enabled)
                    response = client.post(
                        f"/v2/namespaces/{name}/query", json=shape | {"filters": expr}
                    )
                    answer = response.json()
                    if response.is_success:
                        assert list(answer)[-2:] == ["billing", "performance"]
                        assert answer["performance"].pop("server_total_ms") >= 0
                        assert answer["performance"].pop("query_execution_ms") >= 0
                        if "BM25" in str(shape) and name in ("plain", "sharded"):
                            # The text index bills the documents it fetches, not a scan.
                            del answer["performance"]["exhaustive_search_count"]
                            del answer["billing"]["billable_logical_bytes_queried"]
                    answers.append((response.status_code, answer))
                assert answers[0] == answers[1], (name, shape, expr)


def test_compression_level_changes_only_the_encoding(client):
    rows = [{"id": i, "vector": [i / 7, 0.5]} for i in range(200)]
    url = "/v2/namespaces/pages"
    assert client.post(url, json={"distance_metric": "cosine_distance", "upsert_rows": rows}).is_success
    pages = {}
    for encoding in ("gzip", "identity"):
        body = {"rank_by": ["id", "asc"], "limit": 200, "include_attributes": True}
        request = client.build_request(
            "POST", url + "/query", json=body, headers={"Accept-Encoding": encoding}
        )
        response = client.send(request, stream=True)
        raw = b"".join(response.iter_raw())
        assert response.headers.get("content-encoding") == ("gzip" if encoding == "gzip" else None)
        page = json.loads(gzip.decompress(raw) if encoding == "gzip" else raw)
        answer = {"rows": page["rows"]}
        assert page["billing"]["billable_logical_bytes_returned"] == len(encode(answer))
        pages[encoding] = answer, page["billing"]
    assert pages["gzip"] == pages["identity"]
    assert len(pages["gzip"][0]["rows"]) == 200
    assert GZIP_LEVEL == 1


def test_scan_order_is_the_order_of_sorted_keys(tmp_path, monkeypatch):
    """Float sums depend on row order, so candidates must follow the scan's order."""
    store = Store(tmp_path / "x.db")
    values = [1e16, 1.0, -1e16, 1.0, 0.1, 0.7]
    rows = [{"id": f"{i}{'é' if i % 3 else 'z'}", "f": values[i % 6], "c": i % 3} for i in range(120)]
    write(store, "ns", {"upsert_rows": rows[::-1]})
    monkeypatch.setattr(index_settings, "attribute_cap", 1)
    monkeypatch.setattr(source_module.attributes, "CANDIDATE_FRACTION", 1)
    compare(
        store, "ns", [{"aggregate_by": {"s": ["Sum", "f"]}, "filters": ["c", "Eq", c]} for c in range(3)]
    )
