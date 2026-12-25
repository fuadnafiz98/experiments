"""Differential driver: python driver.py <checkout_project_dir> <out.json> <mode> [seed] [nqueries]

mode: fixed  -> deterministic cases for parts A and B
      random -> seeded randomized differential (part C)
Each query is executed with REEF_INDEX=1 (posting budget default and tiny) and REEF_INDEX=0.
"""

import base64
import json
import os
import random
import sys
import uuid

checkout, out, mode = sys.argv[1], sys.argv[2], sys.argv[3]
seed = int(sys.argv[4]) if len(sys.argv) > 4 else 1
nq = int(sys.argv[5]) if len(sys.argv) > 5 else 3000
sys.path.insert(0, checkout)
os.chdir(checkout)
SCR = os.path.dirname(os.path.abspath(__file__))
tag = "cand" if "wt/perf" in checkout else "base"
work = os.path.join(SCR, f"run-{mode}-{tag}-{seed}")
os.makedirs(work, exist_ok=True)
for f in os.listdir(work):
    os.remove(os.path.join(work, f))

# test-only key material generated deterministically, not a secret
keyfile = os.path.join(work, "keys.json")
json.dump({"k1": base64.b64encode(bytes(range(32))).decode()}, open(keyfile, "w"))
access = os.path.join(work, "access.json")
json.dump([{"key": "scopedkey", "prefix": "sc", "permissions": ["read", "write"]}], open(access, "w"))
os.environ["REEF_KEYS_FILE"] = keyfile
os.environ["REEF_READ_KEY"] = "readerkey"
os.environ["REEF_ACCESS_FILE"] = access
os.environ["REEF_INDEX"] = "1"

import reef  # noqa: E402

assert reef.__file__.startswith(checkout), reef.__file__
from fastapi.testclient import TestClient  # noqa: E402

from reef import source as src_mod  # noqa: E402
from reef import text_index  # noqa: E402
from reef.api import create_app  # noqa: E402
from reef.config import index_settings  # noqa: E402

HITS = {"count_all": 0, "bm25_page": 0, "stream": 0}
if hasattr(src_mod.IndexedSource, "count_all"):
    orig_count_all = src_mod.IndexedSource.count_all

    def count_all(self):
        HITS["count_all"] += 1
        return orig_count_all(self)

    src_mod.IndexedSource.count_all = count_all
if hasattr(text_index, "bm25_page"):
    orig_page = text_index.bm25_page

    def bm25_page(*a, **k):
        HITS["bm25_page"] += 1
        return orig_page(*a, **k)

    text_index.bm25_page = bm25_page
orig_stream = text_index._stream


def stream(*a, **k):
    HITS["stream"] += 1
    return orig_stream(*a, **k)


text_index._stream = stream

ADMIN = "adminkey-for-differential-tests-0123456789"
app = create_app(os.path.join(work, "db.sqlite3"), ADMIN)
client = TestClient(app, raise_server_exceptions=False)
client.__enter__()
H = {"Authorization": f"Bearer {ADMIN}"}
RESULTS = []
DEFAULT_BUDGET = index_settings.posting_budget


def call(method, path, body=None, key=ADMIN):
    r = client.request(method, path, json=body, headers={"Authorization": f"Bearer {key}"})
    try:
        payload = r.json()
    except Exception:
        payload = r.text
    return {"status": r.status_code, "body": payload}


def write(ns, body, key=ADMIN):
    r = call("POST", f"/v2/namespaces/{ns}", body, key)
    if r["status"] != 200:
        RESULTS.append({"id": f"write:{ns}:{len(RESULTS)}", "write": True, "resp": r, "req": body})
    return r


def q(label, ns, body, route="v2", key=ADMIN, variants=("idx1", "idx0", "idx1_b3")):
    path = f"/v2/namespaces/{ns}/query" if route == "v2" else f"/v1/namespaces/{ns}/query"
    rec = {"id": label, "ns": ns, "req": body, "route": route}
    for v in variants:
        os.environ["REEF_INDEX"] = "0" if v == "idx0" else "1"
        index_settings.posting_budget = int(v.split("_b")[1]) if "_b" in v else DEFAULT_BUDGET
        before = dict(HITS)
        rec[v] = call("POST", path, body, key)
        rec[v + "_hits"] = {k: HITS[k] - before[k] for k in HITS}
    os.environ["REEF_INDEX"] = "1"
    index_settings.posting_budget = DEFAULT_BUDGET
    RESULTS.append(rec)
    return rec


FTS = {"type": "string", "full_text_search": True}
COUNT = {"aggregate_by": {"n": ["Count"]}}


def fixed():
    # ---------- A. Count ----------
    q("A.missing", "nope", COUNT)
    write("emptyns", {"upsert_rows": [{"id": 1, "t": "x"}]})
    write("emptyns", {"deletes": [1]})
    q("A.empty_after_delete", "emptyns", COUNT)
    r = call("POST", "/v1/namespaces/schemaonly/schema", {"t": {"type": "string"}})
    RESULTS.append({"id": "A.schemaonly.create", "write": True, "resp": r})
    q("A.schemaonly", "schemaonly", COUNT)
    write("schemaonly2", {"schema": {"t": FTS}, "upsert_rows": []})
    q("A.schema_upsert_empty", "schemaonly2", COUNT)

    rows = [
        {"id": i, "t": f"row {i} café 海 " + "é" * (i % 7), "n": i % 5 if i % 3 else None}
        for i in range(1, 301)
    ]
    write("a1", {"schema": {"t": FTS}, "upsert_rows": rows})
    q("A.basic", "a1", COUNT)
    write("a1", {"deletes": list(range(1, 40))})
    q("A.after_delete", "a1", COUNT)
    write("a1", {"patch_rows": [{"id": i, "n": 99, "t": "patched ✓"} for i in range(40, 80)]})
    q("A.after_patch", "a1", COUNT)
    write("a1", {"upsert_rows": [{"id": i, "t": "overwritten" * 50} for i in range(80, 120)]})
    q("A.after_overwrite", "a1", COUNT)
    write("a1", {"patch_rows": [{"id": i, "n": None} for i in range(120, 140)]})
    q("A.after_patch_null", "a1", COUNT)
    write("a1copy", {"copy_from_namespace": "a1"})
    q("A.copy", "a1copy", COUNT)
    write("a1branch", {"branch_from_namespace": "a1"})
    q("A.branch", "a1branch", COUNT)
    write("a1branch", {"deletes": [200, 201], "upsert_rows": [{"id": 5000, "t": "new"}]})
    q("A.branch_after_write", "a1branch", COUNT)
    q("A.branch_parent_after_child_write", "a1", COUNT)
    write("a1branch2", {"branch_from_namespace": "a1branch"})
    q("A.branch_of_branch", "a1branch2", COUNT)
    big = [
        {"id": f"s{i}", "t": "漢字テキスト😀" * 300 + "\u0000\u2028" + str(i), "blob": "x" * 5000}
        for i in range(30)
    ]
    write("unicode", {"schema": {"t": FTS}, "upsert_rows": big})
    q("A.unicode_large", "unicode", COUNT)
    multi = {
        "aggregate_by": {"a": ["Count"], "b": ["Count"], "c": ["Count"], "z": ["Count"], "é": ["Count"]}
    }
    q("A.multi_labels", "a1", multi)
    q("A.mixed_sum", "a1", {"aggregate_by": {"n": ["Count"], "s": ["Sum", "n"]}})
    q("A.mixed_countdistinct", "a1", {"aggregate_by": {"n": ["Count"], "d": ["CountDistinct", "n"]}})
    q("A.count_field", "a1", {"aggregate_by": {"n": ["Count"], "f": ["Count", "n"]}})
    q("A.count_field_only", "a1", {"aggregate_by": {"f": ["Count", "n"]}})
    q("A.count_id", "a1", {"aggregate_by": {"f": ["Count", "id"]}})
    q("A.filters", "a1", {**COUNT, "filters": ["n", "Eq", 99]})
    q("A.filters_null", "a1", {**COUNT, "filters": None})
    q("A.group_by", "a1", {**COUNT, "group_by": ["n"]})
    q("A.limit", "a1", {**COUNT, "limit": 5})
    q("A.top_k", "a1", {**COUNT, "top_k": 5})
    q("A.offset", "a1", {**COUNT, "offset": 1})
    q("A.rank_by", "a1", {**COUNT, "rank_by": ["id", "asc"]})
    q("A.include", "a1", {**COUNT, "include_attributes": True})
    q("A.exclude", "a1", {**COUNT, "exclude_attributes": ["t"]})
    q("A.consistency_eventual", "a1", {**COUNT, "consistency": {"level": "eventual"}})
    q("A.consistency_bad", "a1", {**COUNT, "consistency": {"level": "weird"}})
    q(
        "A.consistency_extra",
        "a1",
        {**COUNT, "consistency": {"level": "strong", "max_staleness_seconds": 5}},
    )
    q(
        "A.consistency_stale_bad",
        "a1",
        {**COUNT, "consistency": {"level": "eventual", "max_staleness_seconds": 0}},
    )
    q("A.vector_encoding", "a1", {**COUNT, "vector_encoding": "base64"})
    q("A.vector_encoding_bad", "a1", {**COUNT, "vector_encoding": "hex"})
    q("A.queries", "a1", {"queries": [COUNT, COUNT]})
    q("A.queries_mixed", "a1", {"queries": [COUNT, {"aggregate_by": {"f": ["Count", "n"]}}]})
    q("A.distance_metric", "a1", {**COUNT, "distance_metric": "cosine_distance"})
    q("A.compute_attributes", "a1", {**COUNT, "compute_attributes": {}})
    q("A.unknown_field", "a1", {**COUNT, "bogus": 1})
    for i, bad in enumerate(
        [
            {},
            None,
            [],
            "Count",
            {"n": []},
            {"n": ["Count", 1, 2]},
            {"n": ["count"]},
            {"n": "Count"},
            {"n": ["Count", None]},
            {"n": [None]},
            {str(k): ["Count"] for k in range(9)},
            {"n": ["Count", "missingattr"]},
            {"n": ["Sum"]},
            {"n": ["Count"], "m": ["Bogus"]},
            {"": ["Count"]},
            {"n": ["Count", "n"], "m": ["Count", 3]},
        ]
    ):
        q(f"A.invalid_spec_{i}", "a1", {"aggregate_by": bad})
    q("A.body_not_object", "a1", ["aggregate_by"])
    q("A.body_empty", "a1", {})
    q("A.v1_legacy", "a1", COUNT, route="v1")
    q("A.readonly_key", "a1", COUNT, key="readerkey")
    write("sc_ns", {"upsert_rows": [{"id": i} for i in range(50)]})
    q("A.scoped_key_ok", "sc_ns", COUNT, key="scopedkey")
    q("A.scoped_key_denied", "a1", COUNT, key="scopedkey")
    q("A.no_key", "a1", COUNT, key="wrong")
    r = call("PATCH", "/v1/namespaces/a1copy/metadata", {"read_only": True})
    RESULTS.append({"id": "A.readonly_ns.set", "write": True, "resp": r})
    q("A.readonly_ns", "a1copy", COUNT)
    write(
        "enc", {"encryption": {"mode": "customer-managed", "key_name": "k1"}, "upsert_rows": rows[:50]}
    )
    q("A.encrypted", "enc", COUNT)
    write("shard", {"sharding": {"num_shards": 4}, "upsert_rows": rows[:77]})
    q("A.sharded", "shard", COUNT)
    write("pinned", {"upsert_rows": rows[:33]})
    r = call("PATCH", "/v1/namespaces/pinned/metadata", {"pinning": {"replicas": 1}})
    RESULTS.append({"id": "A.pinned.set", "write": True, "resp": r})
    q("A.pinned", "pinned", COUNT)
    # string / uuid ids, null-heavy docs
    write("nulls", {"upsert_rows": [{"id": str(uuid.UUID(int=i)), "a": None} for i in range(20)]})
    q("A.nulls_strids", "nulls", COUNT)
    write(
        "uuids",
        {
            "schema": {"id": "uuid"},
            "upsert_rows": [{"id": str(uuid.UUID(int=i * 7919)).upper()} for i in range(25)],
        },
    )
    q("A.uuid_ids", "uuids", COUNT)
    # deadline
    os.environ["REEF_QUERY_TIMEOUT_SECONDS"] = "0.000000001"
    q("A.deadline_tiny", "a1", COUNT)
    os.environ.pop("REEF_QUERY_TIMEOUT_SECONDS")
    # metadata (payload_totals refactor)
    for ns in ("a1", "a1branch", "unicode", "enc", "emptyns", "shard"):
        RESULTS.append(
            {
                "id": f"A.metadata.{ns}",
                "meta": True,
                "resp": call("GET", f"/v1/namespaces/{ns}/metadata"),
            }
        )

    # ---------- B. BM25 ----------
    texts = [
        "coral reef fish",
        "coral reef",
        "reef",
        "the coral",
        "fish fish fish reef",
        "deep blue sea coral",
        "the and of",
        "ünïcödé coral",
        "珊瑚礁 魚",
        "coral coral coral coral",
    ]
    for kind in ("uint", "string", "uuid", "inferred_int", "inferred_str"):

        def mk(i):
            if kind in ("uint", "inferred_int"):
                return i
            if kind == "uuid":
                return str(uuid.UUID(int=(i * 2654435761) % (1 << 128)))
            return str(i)

        schema = {"t": FTS}
        if kind in ("uint", "string", "uuid"):
            schema["id"] = kind
        docs = [{"id": mk(i), "t": texts[i % len(texts)], "w": i % 4} for i in range(1, 121)]
        ns = f"b_{kind}"
        write(ns, {"schema": schema, "upsert_rows": docs})
        queries = {
            "single": "coral",
            "multi": "coral reef",
            "repeat": "coral coral reef",
            "stop": "the and of",
            "nomatch": "zzzz",
            "empty": "",
            "cjk": "珊瑚礁",
            "uni": "ünïcödé",
            "fish": "fish",
        }
        for qn, text in queries.items():
            for lim in (1, 3, 12, 13, 50, 200):
                q(f"B.{kind}.{qn}.lim{lim}", ns, {"rank_by": ["t", "BM25", text], "limit": lim})
            q(f"B.{kind}.{qn}.off", ns, {"rank_by": ["t", "BM25", text], "limit": 5, "offset": 10})
            q(
                f"B.{kind}.{qn}.deepoff",
                ns,
                {"rank_by": ["t", "BM25", text], "limit": 10, "offset": 9000},
            )
            q(
                f"B.{kind}.{qn}.prefix",
                ns,
                {"rank_by": ["t", "BM25", text, {"last_as_prefix": True}], "limit": 10},
            )
            q(f"B.{kind}.{qn}.opt_none", ns, {"rank_by": ["t", "BM25", text, None], "limit": 10})
            q(
                f"B.{kind}.{qn}.opt_false",
                ns,
                {"rank_by": ["t", "BM25", text, {"last_as_prefix": False}], "limit": 10},
            )
        q(f"B.{kind}.list_query", ns, {"rank_by": ["t", "BM25", ["coral", "reef"]], "limit": 20})
        q(f"B.{kind}.badopt", ns, {"rank_by": ["t", "BM25", "coral", {"x": 1}], "limit": 20})
        q(
            f"B.{kind}.sum",
            ns,
            {"rank_by": ["Sum", [["t", "BM25", "coral"], ["t", "BM25", "reef"]]], "limit": 15},
        )
        q(
            f"B.{kind}.max",
            ns,
            {"rank_by": ["Max", [["t", "BM25", "coral"], ["t", "BM25", "fish"]]], "limit": 15},
        )
        q(f"B.{kind}.product", ns, {"rank_by": ["Product", 2, ["t", "BM25", "coral"]], "limit": 15})
        q(f"B.{kind}.product0", ns, {"rank_by": ["Product", 0, ["t", "BM25", "coral"]], "limit": 15})
        q(
            f"B.{kind}.attr",
            ns,
            {"rank_by": ["Sum", [["t", "BM25", "coral"], ["Attribute", "w"]]], "limit": 15},
        )
        q(
            f"B.{kind}.filtered",
            ns,
            {"rank_by": ["t", "BM25", "coral"], "filters": ["w", "Eq", 1], "limit": 15},
        )
        q(
            f"B.{kind}.filtered_in",
            ns,
            {"rank_by": ["t", "BM25", "coral"], "filters": ["w", "In", [1, 2]], "limit": 15},
        )
        q(
            f"B.{kind}.include",
            ns,
            {"rank_by": ["t", "BM25", "coral"], "limit": 15, "include_attributes": ["w"]},
        )
        q(
            f"B.{kind}.compute",
            ns,
            {
                "rank_by": ["t", "BM25", "coral"],
                "limit": 15,
                "compute_attributes": {"s": ["t", "BM25", "reef"]},
            },
        )
        q(
            f"B.{kind}.multi_q",
            ns,
            {
                "queries": [
                    {"rank_by": ["t", "BM25", "coral"], "limit": 7},
                    {"rank_by": ["t", "BM25", "reef"], "limit": 7},
                ]
            },
        )
        q(
            f"B.{kind}.rrf",
            ns,
            {
                "queries": [
                    {"rank_by": ["t", "BM25", "coral"], "limit": 7},
                    {"rank_by": ["t", "BM25", "reef"], "limit": 7},
                ],
                "rerank_by": ["RRF"],
                "limit": 5,
            },
        )
        q(
            f"B.{kind}.per",
            ns,
            {
                "rank_by": ["t", "BM25", "coral"],
                "limit": {"per": {"attributes": ["w"], "limit": 2}, "total": 6},
            },
        )
        # updates after indexing
        write(ns, {"patch_rows": [{"id": mk(i), "t": "coral"} for i in range(1, 121, 9)]})
        write(ns, {"deletes": [mk(i) for i in range(2, 121, 11)]})
        write(ns, {"upsert_rows": [{"id": mk(i), "w": 3} for i in range(3, 121, 13)]})
        for lim in (1, 10, 40, 500):
            q(f"B.{kind}.after_upd.lim{lim}", ns, {"rank_by": ["t", "BM25", "coral reef"], "limit": lim})
    # ids 2 vs 10 ties
    write("ties_int", {"upsert_rows": [{"id": i, "t": "same text"} for i in (2, 10, 1, 100, 20, 3)]})
    write(
        "ties_str",
        {"upsert_rows": [{"id": s, "t": "same text"} for s in ("2", "10", "1", "100", "20", "3")]},
    )
    for ns in ("ties_int", "ties_str"):
        for lim in (1, 2, 3, 6):
            q(f"B.{ns}.lim{lim}", ns, {"rank_by": ["t", "BM25", "same"], "limit": lim})
            q(f"B.{ns}.lim{lim}.off1", ns, {"rank_by": ["t", "BM25", "same"], "limit": lim, "offset": 1})
    # FTS options
    for opt_name, cfg in {
        "stem": {"stemming": True, "remove_stopwords": True},
        "case": {"case_sensitive": True},
        "fold": {"ascii_folding": True},
        "b0": {"b": 0},
        "k1": {"k1": 0.0001},
        "ws": {"tokenizer": "whitespace"},
        "arr": "pre",
    }.items():
        ns = f"opt_{opt_name}"
        if cfg == "pre":
            schema = {
                "t": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}}
            }
            docs = [{"id": i, "t": texts[i % 10].split()} for i in range(60)]
        else:
            schema = {"t": {"type": "string", "full_text_search": cfg}}
            docs = [
                {"id": i, "t": texts[i % 10] + (" Coral Running runs" if i % 3 else "")}
                for i in range(60)
            ]
        r = write(ns, {"schema": schema, "upsert_rows": docs})
        for text in ("coral", "Coral run", "the", "ünïcödé coral", "running", "coral reef fish"):
            for lim in (2, 25, 100):
                q(f"B.{ns}.{text}.{lim}", ns, {"rank_by": ["t", "BM25", text], "limit": lim})
            if cfg == "pre":
                q(f"B.{ns}.{text}.list", ns, {"rank_by": ["t", "BM25", text.split()], "limit": 10})
    # many identical docs large enough for streaming batches
    write(
        "bulk",
        {
            "schema": {"id": "uint", "t": FTS},
            "upsert_rows": [{"id": i, "t": "reef coral" if i % 2 else "reef"} for i in range(2500)],
        },
    )
    for lim in (1, 10, 1024, 1300, 3000):
        q(f"B.bulk.reef.{lim}", "bulk", {"rank_by": ["t", "BM25", "reef"], "limit": min(lim, 10000)})
        q(
            f"B.bulk.coralreef.{lim}",
            "bulk",
            {"rank_by": ["t", "BM25", "reef coral"], "limit": min(lim, 10000)},
        )
    q("B.bulk.offset", "bulk", {"rank_by": ["t", "BM25", "reef"], "limit": 50, "offset": 2400})


def gen_text(rng, vocab):
    n = rng.choice([0, 1, 2, 3, 5, 8])
    return " ".join(rng.choice(vocab) for _ in range(n))


def randomized():
    rng = random.Random(seed)
    vocab = [
        "coral",
        "reef",
        "fish",
        "the",
        "and",
        "blue",
        "sea",
        "珊瑚",
        "ünï",
        "deep",
        "kelp",
        "a",
        "of",
        "shark",
    ]
    namespaces = []
    for nsi in range(6):
        kind = ["uint", "string", "uuid", "inferred_int", "inferred_str", "uint"][nsi]
        ndocs = rng.randint(200, 3000)
        texts_pool = [gen_text(rng, vocab) for _ in range(rng.randint(3, 25))]  # heavy duplicates

        def mk(i, kind=kind):
            if kind in ("uint", "inferred_int"):
                return i
            if kind == "uuid":
                return str(uuid.UUID(int=(i * 2654435761 + 17) % (1 << 128)))
            return str(i)

        schema = {
            "t": {
                "type": "string",
                "full_text_search": rng.choice([True, {"stemming": True}, {"remove_stopwords": True}]),
            }
        }
        if kind in ("uint", "string", "uuid"):
            schema["id"] = kind
        name = f"r{nsi}"
        ids = list(range(ndocs * 2))
        rng.shuffle(ids)
        ids = ids[:ndocs]
        docs = [{"id": mk(i), "t": rng.choice(texts_pool), "w": rng.randint(0, 5)} for i in ids]
        for k in range(0, len(docs), 500):
            write(
                name,
                {"schema": schema, "upsert_rows": docs[k : k + 500]}
                if k == 0
                else {"upsert_rows": docs[k : k + 500]},
            )
        namespaces.append((name, mk, ids, texts_pool))
    shapes = 0
    while shapes < nq:
        name, mk, ids, pool = rng.choice(namespaces)
        r = rng.random()
        if r < 0.06:
            op = rng.choice(["delete", "patch", "upsert"])
            sel = rng.sample(ids, min(len(ids), rng.randint(1, 40)))
            if op == "delete":
                write(name, {"deletes": [mk(i) for i in sel]})
            elif op == "patch":
                write(
                    name,
                    {
                        "patch_rows": [
                            {"id": mk(i), "t": rng.choice(pool + [gen_text(rng, vocab)])} for i in sel
                        ]
                    },
                )
            else:
                write(name, {"upsert_rows": [{"id": mk(i), "t": rng.choice(pool)} for i in sel]})
            continue
        shapes += 1
        if r < 0.35:
            body = {
                "aggregate_by": {
                    rng.choice(["n", "c", "x"]): ["Count"] for _ in range(rng.randint(1, 3))
                }
            }
            extra = rng.random()
            if extra < 0.15:
                body["consistency"] = {"level": "eventual"}
            elif extra < 0.25:
                body["filters"] = ["w", "Gte", rng.randint(0, 5)]
            elif extra < 0.3:
                body["aggregate_by"]["s"] = ["Sum", "w"]
            elif extra < 0.35:
                body["aggregate_by"]["f"] = ["Count", "t"]
            elif extra < 0.4:
                body["aggregate_by"] = {"n": ["Count", 1, 2]}
        else:
            text = gen_text(rng, vocab) if rng.random() < 0.6 else rng.choice(pool)
            expr = ["t", "BM25", text]
            if rng.random() < 0.1:
                expr.append({"last_as_prefix": True})
            body = {"rank_by": expr, "limit": rng.choice([1, 2, 5, 10, 50, 100, 500, 2000])}
            x = rng.random()
            if x < 0.15:
                body["offset"] = rng.choice([1, 7, 100, 1500, 5000])
            elif x < 0.2:
                body["rank_by"] = ["Sum", [expr, ["t", "BM25", rng.choice(vocab)]]]
            elif x < 0.25:
                body["filters"] = ["w", "Eq", rng.randint(0, 5)]
            elif x < 0.3:
                body["include_attributes"] = ["w"]
        q(f"C.{shapes}", name, body)


def fixed2():
    import threading

    r = write("schemaonly3", {"schema": {"t": FTS}})
    RESULTS.append({"id": "A2.schemaonly3.create", "write": True, "resp": r})
    q("A2.schemaonly3", "schemaonly3", COUNT)
    r = write("schemaonly4", {"schema": {"t": FTS}, "create_namespace": True, "upsert_rows": []})
    RESULTS.append({"id": "A2.schemaonly4.create", "write": True, "resp": r})
    q("A2.schemaonly4", "schemaonly4", COUNT)
    big = [
        {
            "id": f"s{i}",
            "t": "漢字テキスト😀" * 200 + "\u2028\u0000" + str(i),
            "blob": "é" * 1500,
            "arr": ["ü"] * 50,
        }
        for i in range(30)
    ]
    write("unicode", {"schema": {"t": FTS}, "upsert_rows": big})
    q("A2.unicode_large", "unicode", COUNT)
    q("A2.unicode_large_filtered", "unicode", {**COUNT, "filters": ["id", "Gte", ""]})
    RESULTS.append(
        {
            "id": "A2.metadata.unicode",
            "meta": True,
            "resp": call("GET", "/v1/namespaces/unicode/metadata"),
        }
    )
    # large namespace + small timeout
    rows = [{"id": 100000 + i, "t": "constant width text"} for i in range(40000)]
    for k in range(0, len(rows), 5000):
        write("large", {"upsert_rows": rows[k : k + 5000]})
    for t in ("0.002", "0.02", "0.2"):
        os.environ["REEF_QUERY_TIMEOUT_SECONDS"] = t
        q(f"A2.large_timeout_{t}", "large", COUNT)
    os.environ.pop("REEF_QUERY_TIMEOUT_SECONDS")
    # concurrency: writes of identical-size docs while counting
    stop = threading.Event()

    def writer():
        i = 200000
        while not stop.is_set():
            write(
                "large", {"upsert_rows": [{"id": i + j, "t": "constant width text"} for j in range(200)]}
            )
            i += 200
            write("large", {"deletes": list(range(i - 100, i))})

    th = threading.Thread(target=writer)
    th.start()
    seen = []
    for n in range(150):
        r = call("POST", "/v2/namespaces/large/query", COUNT)
        b = r["body"]
        seen.append(
            (
                r["status"],
                b.get("aggregations", {}).get("n"),
                b.get("billing", {}).get("billable_logical_bytes_queried"),
                b.get("performance", {}).get("exhaustive_search_count"),
                b.get("performance", {}).get("approx_namespace_size"),
                HITS["count_all"],
            )
        )
    stop.set()
    th.join()
    RESULTS.append({"id": "A2.concurrent", "concurrent": seen})


def fixed3():
    U = {"type": "uint"}
    write(
        "ties_int",
        {
            "schema": {"t": FTS},
            "upsert_rows": [{"id": i, "t": "same text"} for i in (2, 10, 1, 100, 20, 3, 11, 12)],
        },
    )
    write(
        "ties_str",
        {
            "schema": {"t": FTS},
            "upsert_rows": [
                {"id": s, "t": "same text"}
                for s in ("2", "10", "1", "100", "20", "3", "11", "B", "a", "é", "Z")
            ],
        },
    )
    write(
        "ties_uuid",
        {
            "schema": {"id": "uuid", "t": FTS},
            "upsert_rows": [
                {
                    "id": str(uuid.UUID(int=i)).upper() if i % 2 else str(uuid.UUID(int=i)),
                    "t": "same text",
                }
                for i in (2, 10, 1, 100, 0xFFFF << 100, 0xA << 64, 3)
            ],
        },
    )
    for ns in ("ties_int", "ties_str", "ties_uuid"):
        for lim in (1, 2, 3, 6, 11, 20):
            q(f"F3.{ns}.lim{lim}", ns, {"rank_by": ["t", "BM25", "same"], "limit": lim})
            q(
                f"F3.{ns}.lim{lim}.off1",
                ns,
                {"rank_by": ["t", "BM25", "same text"], "limit": lim, "offset": 1},
            )
            q(
                f"F3.{ns}.lim{lim}.off5",
                ns,
                {"rank_by": ["t", "BM25", "same"], "limit": lim, "offset": 5},
            )
    # attribute composite with uint attribute, zero/negative constants
    docs = [
        {"id": i, "t": ["coral reef", "coral", "reef fish", "kelp"][i % 4], "w": i % 3}
        for i in range(1, 80)
    ]
    write("comp", {"schema": {"t": FTS, "w": U}, "upsert_rows": docs})
    for name, expr in {
        "attr": ["Sum", [["t", "BM25", "coral"], ["Attribute", "w"]]],
        "neg": ["Sum", [["t", "BM25", "coral"], -1.5]],
        "neg_only_bm25_match": ["Sum", [["t", "BM25", "coral"], -100]],
        "max0": ["Max", [["t", "BM25", "coral"], 0]],
        "product_half": ["Product", ["t", "BM25", "coral reef"], 0.5],
        "product0": ["Product", 0, ["t", "BM25", "coral"]],
        "field_named_sum": ["t", "BM25", "coral kelp zzz"],
        "missing_term": ["t", "BM25", "coral zzzz"],
    }.items():
        for lim in (1, 5, 100):
            q(f"F3.comp.{name}.{lim}", "comp", {"rank_by": expr, "limit": lim})
    q(
        "F3.comp.highlight",
        "comp",
        {"rank_by": ["t", "BM25", "coral"], "limit": 5, "compute_attributes": {"h": ["Highlight", "t"]}},
    )
    q(
        "F3.comp.compute_bm25_missing",
        "comp",
        {
            "rank_by": ["t", "BM25", "coral"],
            "limit": 5,
            "compute_attributes": {"s": ["t", "BM25", "zzzz kelp"]},
        },
    )
    q(
        "F3.comp.rrf",
        "comp",
        {
            "queries": [
                {"rank_by": ["t", "BM25", "coral"], "limit": 10},
                {"rank_by": ["t", "BM25", "zzz fish"], "limit": 10},
            ],
            "rerank_by": ["RRF"],
            "limit": 8,
        },
    )
    q(
        "F3.comp.filtered_missing",
        "comp",
        {"rank_by": ["t", "BM25", "coral zzzz"], "filters": ["w", "Eq", 1], "limit": 5},
    )
    # posting budget boundary: "coral" has 40 postings (i%4 in 0,1 -> 1..79 => 39 or 40)
    write(
        "budget",
        {
            "schema": {"t": FTS},
            "upsert_rows": [{"id": i, "t": "coral reef" if i < 30 else "reef"} for i in range(100)],
        },
    )
    # coral: 30 postings, reef: 100 postings
    q(
        "F3.budget.coral",
        "budget",
        {"rank_by": ["t", "BM25", "coral"], "limit": 7},
        variants=("idx0", "idx1_b29", "idx1_b30", "idx1_b31", "idx1"),
    )
    q(
        "F3.budget.both",
        "budget",
        {"rank_by": ["t", "BM25", "coral reef"], "limit": 40},
        variants=(
            "idx0",
            "idx1_b2",
            "idx1_b99",
            "idx1_b100",
            "idx1_b129",
            "idx1_b130",
            "idx1_b131",
            "idx1",
        ),
    )
    q(
        "F3.budget.both_off",
        "budget",
        {"rank_by": ["t", "BM25", "reef coral"], "limit": 10, "offset": 25},
        variants=("idx0", "idx1_b129", "idx1_b130", "idx1"),
    )


if mode == "fixed3":
    fixed3()
elif mode == "fixed2":
    fixed2()
elif mode == "fixed":
    fixed()
else:
    randomized()
client.__exit__(None, None, None)
json.dump(
    {"hits": HITS, "results": RESULTS}, open(out, "w"), ensure_ascii=False, indent=0, sort_keys=True
)
print("done", len(RESULTS), HITS)
