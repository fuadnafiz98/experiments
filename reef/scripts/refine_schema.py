"""Compare proofs/Schema.lean with the schemas that a real store keeps.

Generated histories of write and schema requests go through Store.submit and Store.update_schema.
After each request the stored schema, both wire forms and their import are compared with the model.
proofs/README-schema.md describes the model. REEF_SCHEMA_SEED and REEF_SCHEMA_TRACES set the seed
and the number of histories.
"""

import base64
import json
import os
import random
import struct
import subprocess
import sys
import tempfile
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path

from reef.config import env_int
from reef.schema import merge_schema, public_schema
from reef.store import Store

PROOF = Path(__file__).resolve().parent.parent / "proofs" / "Schema.lean"
METRIC = "cosine_distance"
FIELDS = ("a", "b", "c", "d", "\u00e9" * 64)
BAD_NAMES = ("", "$x", "$embed_a", "\u00e9" * 65)
SCALARS = ("string", "int", "uint", "float", "uuid", "datetime", "bool", "bytes")
ARRAYS = tuple(f"[]{kind}" for kind in SCALARS[:-1])
VECTOR_ENDS = ("f32", "f16", "i8")
VECTORS = ("[2]f32", "[2]f16", "[2]i8", "[3]f32", "[][2]f32", "{}f16", "[10752]f32")
BAD_KINDS = (
    *("[0]f32", "[02]f32", "[10753]f32", "[99999]i8", "[100000]f32", "[2]f64", "[][2]f16", "[][2]i8"),
    *("[]bytes", "[][]int", "[]{}f16", "text", "", "[2]", "[2]f32 ", None, 3, ["int"]),
)
TOKENIZERS = (
    *(f"word_v{version}" for version in range(5)),
    *("smartcn", "kuromoji", "nori", "whitespace", "pre_tokenized_array"),
)
LANGUAGES = ("english", "german", "swedish", "arabic", "greek", "romanian", "tamil", "turkish")
TEXT_CHOICES = {
    "tokenizer": (*TOKENIZERS, "word_v5", None),
    "language": (*LANGUAGES, None, None, "klingon", 1),
    "max_token_length": (1, 39, 254, 0, 255, None, 40.0, True),
    "case_sensitive": (True, False, False, None),
    "stemming": (True, False, False, 1),
    "remove_stopwords": (True, False, False, "yes"),
    "ascii_folding": (True, False),
    "k1": (0.9, 2, 0, -1.5, True),
    "b": (0, 1, 0.25, 1.0, 1.01, -0.1),
    "k3": (8, 0.5, 0.0, None),
    "unknown": (True,),
}
ANN = (
    *(
        True,
        True,
        True,
        True,
        False,
        None,
        1,
        {},
        {"late_interaction": True},
        {"late_interaction": False},
    ),
    *({"distance_metric": METRIC}, {"distance_metric": "euclidean_squared"}),
    *({"distance_metric": "dot_product"}, {"distance_metric": "manhattan"}, {"distance_metric": None}),
    {"distance_metric": METRIC, "late_interaction": True},
    {"distance_metric": "dot_product", "late_interaction": True},
    {"late_interaction": 1},
    {"other": True},
)
SPARSE = {"distance_metric": "dot_product"}
F32_LIMIT = 2**128 - 2**103
NUMBERS = (0, 1, -1, 2, 0.5, -2.25, 1.0, 127, 128, -128, -129, 65519, 65520, -65520)
WIDE = (2**63 - 1, 2**63, -(2**63), -(2**63) - 1, 2**64 - 1, 2**64, F32_LIMIT - 1, F32_LIMIT)
HUGE = (2**1024 - 2**970 - 1, 2**1024 - 2**970)
STRINGS = ("", "x", "AAAA", "not base64!", "2025-01-31", "\u00e9\U0001f600")
MOMENTS = ("2025-01-31T10:00:00Z", "2025-01-31", "2025-06-01 10:00:00+02:00")
UUIDS = tuple(str(uuid.UUID(int=number * 7919)) for number in range(1, 9))
EXPECTED = {
    *("accepted", "rejected", "unchanged documents", "attribute kept its type"),
    *(
        "vector index change refused",
        "orders agree",
        "one order rejected",
        "drop",
        "retyped after a drop",
        "type change refused",
        "vector drop refused",
        "array retyped as one value",
    ),
    *(
        "metadata imported",
        "answer imported",
        "searchable id imported",
        "settings changed",
        "at a limit",
    ),
}


def packed(*values):
    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode("ascii")


VECTOR_STRINGS = (packed(1, 0.5), packed(1, 2, 3), packed(300, 0), packed(70000, 1), packed(), "AAA=")


class Generator:
    """Requests that mostly suit the schema the store has, and now and then do not."""

    def __init__(self, rng):
        self.rng = rng

    def chance(self, share):
        return self.rng.random() < share

    def text(self):
        if self.chance(0.6):
            return self.rng.choice((True, True, True, False, False, {}, {}, None, "yes"))
        keys = self.rng.sample(sorted(TEXT_CHOICES), self.rng.choice((1, 1, 2, 2, 3, 4)))
        return {key: self.rng.choice(TEXT_CHOICES[key]) for key in keys}

    def kind(self, name, known, established):
        if known and self.chance(0.95):
            return known
        if self.chance(0.02):
            return self.rng.choice(BAD_KINDS)
        if established and name != "id" and self.chance(0.95):
            return self.rng.choice(SCALARS + ARRAYS + ("string", "[]string") * 4)
        if name == "id":
            return self.rng.choice(("uint", "string", "uuid", "uint", "string", "uuid", "int"))
        if name == "vector":
            return self.rng.choice(VECTORS + ("[2]f32",) * 6 + ("bytes", "string"))
        return self.rng.choice(SCALARS + ARRAYS + ("string", "[]string") * 4 + VECTORS)

    def settings(self, name, entry, established):
        rng = self.rng
        kind = self.kind(name, entry and entry["type"], established)
        if self.chance(0.3):
            return kind
        update = {} if entry and self.chance(0.5) else {"type": kind}
        kind = str(kind)
        textual = kind in ("string", "[]string")
        flags = ("regex", "glob", "fuzzy") if textual or self.chance(0.05) else ()
        for key in flags:
            if self.chance(0.25):
                update[key] = rng.choice((True,) * 8 + (False,) * 8 + (None,))
        if self.chance(0.5 if textual else 0.04):
            update["full_text_search"] = self.text()
        if self.chance(0.7 if name == "id" else 0.25):
            update["filterable"] = name == "id" or rng.choice(
                (True,) * 6 + (False,) * 8 + (None, None, 1)
            )
        if self.chance(0.3 if kind.endswith(VECTOR_ENDS) else 0.01):
            update["ann"] = rng.choice(ANN)
        if self.chance(0.5 if kind == "{}f16" else 0.01):
            update["sparse_knn"] = rng.choice((SPARSE, SPARSE, SPARSE, {}, None))
        if self.chance(0.01):
            update["unknown"] = 1
        return update

    def schema(self, known):
        updates = {}
        for _ in range(self.rng.choice((0, 1, 1, 2, 3))):
            pool = ("id", "vector", *FIELDS, *FIELDS, *FIELDS)
            name = self.rng.choice(BAD_NAMES) if self.chance(0.02) else self.rng.choice(pool)
            if known and self.chance(0.15):
                updates[name] = self.rng.choice(({"drop": True},) * 9 + ({"drop": False},))
            else:
                updates[name] = self.settings(name, known.get(name), bool(known))
        return updates

    def scalar(self, kind):
        rng = self.rng
        if self.chance(0.01):
            return self.anything()
        if kind in ("int", "uint"):
            low = 0 if kind == "uint" else -5
            return rng.choice(WIDE) if self.chance(0.01) else rng.randrange(low, 9)
        choices = {
            "string": STRINGS,
            "float": (*NUMBERS, *WIDE, HUGE[self.chance(0.1)]),
            "uuid": UUIDS,
            "datetime": MOMENTS,
            "bool": (True, False),
            "bytes": ("AAAA", "", "AA==", "//8="),
        }
        return rng.choice(choices[kind])

    def anything(self):
        rng = self.rng
        values = [
            None,
            [],
            {},
            {"x": 1},
            {"x": 65520},
            [[1, 2]],
            [[1, 2], packed(1, 2)],
            [None],
            [1, "a"],
        ]
        values += [[1, 0.5], [True, 1], [1, 2], rng.choice(NUMBERS), rng.choice(WIDE), rng.choice(HUGE)]
        values += [rng.choice(STRINGS), rng.choice(VECTOR_STRINGS), rng.choice(MOMENTS), True]
        return rng.choice(values)

    def value(self, name, kind):
        rng = self.rng
        if self.chance(0.04):
            return None if self.chance(0.8) else self.anything()
        if kind == "mixed":
            return rng.choice((1, 2, 0.5, 2, None) if self.chance(0.9) else ([], [1], [0.5], "x"))
        if kind == "{}f16":
            return {key: rng.choice(NUMBERS[:9]) for key in rng.sample(("x", "y", "z"), 2)}
        if kind.endswith(VECTOR_ENDS):
            multi = kind.startswith("[][")
            dims = int(kind.removeprefix("[]")[1:].split("]")[0])
            if dims > 3:
                return [0.5] * dims
            points = NUMBERS if self.chance(0.02) else (0, 1, 2, -3, 1.0)
            vectors = [[rng.choice(points) for _ in range(dims)] for _ in range(rng.choice((1, 2)))]
            if self.chance(0.2):
                vectors[0] = packed(*range(dims))
            return vectors[: rng.choice((0, 1, 2))] if multi else vectors[0]
        if kind.startswith("[]"):
            return [self.scalar(kind[2:]) for _ in range(rng.choice((0, 1, 2, 3)))]
        return self.scalar(kind)

    def guessed(self, name):
        """Return the type that the documents of a batch mostly share for an attribute without one."""
        if name == "vector":
            return self.rng.choice(("[2]f32", "[3]f32"))
        kinds = ("int", "float", "string", "bool", "[]int", "[]float", "[]string", "mixed")
        return self.rng.choice(kinds)

    def rows(self, schema, established):
        rng = self.rng
        count = rng.choice((0, 1, 2, 2, 3, 4, 6) if established or self.chance(0.1) else (1, 2, 3))
        kinds = {name: entry["type"] for name, entry in schema.items()}
        id_kind = kinds.pop("id", None) or rng.choice(("uint", "string"))
        ids = {"string": tuple("abcdefgh"), "uuid": UUIDS}.get(id_kind, range(8))
        rows = [{"id": key} for key in rng.sample(ids, count)]
        names = set(rng.sample(FIELDS, rng.choice((0, 1, 2)))) - kinds.keys()
        if self.chance(0.15):
            names |= {"vector"} - kinds.keys() if not established or self.chance(0.1) else set()
        guesses = {name: self.guessed(name) for name in sorted(names)}
        for row in rows:
            for name, kind in (kinds | guesses).items():
                vector = kind.endswith(VECTOR_ENDS) and kind != "{}f16"
                if vector or self.chance(0.7):
                    row[name] = self.value(name, kind)
            if self.chance(0.003):
                row[rng.choice(BAD_NAMES)] = 1
            if self.chance(0.01):
                row["id"] = rng.choice((None, 1.5, -1, True, "", "z" * 64, "z" * 65, 2**64, [1]))
            if self.chance(0.005):
                del row["id"]
        return rows

    def request(self, info, last):
        rng = self.rng
        known = info["wanted_schema"] if info else {}
        metric = (info and info["metric"]) or rng.choice(
            (METRIC,) * 6 + ("euclidean_squared",) * 2 + (None,)
        )
        body = {}
        if info is None or self.chance(0.1):
            if metric:
                body["distance_metric"] = metric
            if self.chance(0.03):
                body["distance_metric"] = rng.choice((METRIC, "dot_product", "manhattan"))
        if self.chance(0.75):
            body["schema"] = self.schema(known)
            if info is None and self.chance(0.3):
                body["schema"].setdefault("id", rng.choice(("uint", "string", "uuid")))
        if self.chance(0.2):
            body["create_namespace"] = rng.choice((True, True, True, False))
        try:
            merged = merge_schema(known, body.get("schema", {}), metric)
        except ValueError:
            merged = known
        body["upsert_rows"] = self.rows(merged, info is not None)
        texts = [name for name, entry in merged.items() if entry["type"] == "string" and name != "id"]
        if last and texts and body["upsert_rows"] and self.chance(0.3):
            rng.choice(body["upsert_rows"])[rng.choice(texts)] = "\u00e9" * 2048 + rng.choice(("", "x"))
        return body


def edges():
    """Yield requests at the limits of a schema, and orders of a batch that random ones may miss."""

    def rows(*values, name="a"):
        return {"upsert_rows": [{"id": key, name: value} for key, value in enumerate(values)]}

    def changes(**updates):
        return {"schema": updates, "create_namespace": False}

    for size in (1023, 1024):
        wide = {"schema": {f"n{number}": "int" for number in range(size)}, **rows(1, name="n1")}
        yield [wide, {"upsert_rows": [{"id": 1, "one_more": 1}]}]
        yield [{"upsert_rows": [{"id": 1, **{f"n{number}": 1 for number in range(size)}}]}]
    for count in (8, 9):
        vectors = {f"v{number}": {"type": "{}f16"} for number in range(count)}
        yield [{"schema": vectors, **rows(1)}, {"schema": {"v0": {"drop": True}}, "upsert_rows": []}]
        yield [
            {
                "schema": dict(list(vectors.items())[1:]),
                "distance_metric": METRIC,
                **rows([1, 2], name="vector"),
            }
        ]
    kinds = SCALARS + ARRAYS + VECTORS[:-1]
    for kind in kinds:
        first = {"schema": {"id": "uint", "a": kind}, "create_namespace": True, "upsert_rows": []}
        yield [first | {"distance_metric": METRIC}, *(changes(a=other) for other in kinds)]
    for kind, settings in (("[2]f32", ANN), ("[][2]f32", ANN), ("{}f16", (SPARSE, None))):
        key = "sparse_knn" if kind == "{}f16" else "ann"
        for old in ({"type": kind}, *({"type": kind, key: setting} for setting in settings)):
            first = {"schema": {"id": "uint", "a": old}, "create_namespace": True, "upsert_rows": []}
            later = [changes(a={key: setting}) for setting in settings]
            yield [first | {"distance_metric": METRIC}, *later]
    for setting in (True, {}):
        first = {"schema": {"a": {"type": "[2]f32", "ann": setting}}, **rows([1, 2])}
        yield [first]
        yield [first | {"distance_metric": METRIC}, {"upsert_rows": [{"id": 1}]}, rows([2, 1])]
    for values in ((1, 0.5), ([1], [0.5]), ([], 1), (None, 1), (1, "x"), (True, 1), ([True], [1])):
        yield [rows(*values)]
        yield [rows(*reversed(values))]
    for flag in ("glob", "regex", "fuzzy", "full_text_search"):
        for given in ({}, {"filterable": True}, {"filterable": False}):
            spec = {"type": "string", flag: True, **given}
            yield [{"schema": {"id": spec}, "upsert_rows": [{"id": "a"}]}]
    for old in (True, {}, {"k3": 8}, False):
        first = {"schema": {"a": {"type": "string", "full_text_search": old}}, **rows("x")}
        settings = ({"k3": 8}, {"k3": 8.0, "language": "english"}, True, {"k1": 2}, False)
        yield [first, *(changes(a={"full_text_search": setting}) for setting in settings)]
    for text in ({"type": "string", "full_text_search": True}, "[]string"):
        for value in (1, 1.5, True, "x", ["x"], [1]):
            first = ["x"] if text == "[]string" else "x"
            yield [
                {"schema": {"a": text}, **rows(first, first)},
                {"schema": {"a": {"drop": True}}, **rows(value)},
            ]
    yield [
        {"schema": {"a": "string"}, **rows("x")},
        {"schema": {"a": {"drop": True}}, **rows(1)},
        {"schema": {"a": "string"}, "upsert_rows": []},
    ]


def readings(requests):
    """Return what the standard library makes of each string.

    The model leaves parsing to a table.
    """
    strings = set()

    def visit(value):
        if isinstance(value, str):
            strings.add(value)
        for item in (
            value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
        ):
            visit(item)

    visit([body.get("upsert_rows", []) for body in requests])
    found = {"uuid": [], "datetime": [], "bytes": [], "floats": {}}
    for text in sorted(strings):
        for name, parse in (("uuid", uuid.UUID), ("datetime", datetime.fromisoformat)):
            try:
                parse(text)
            except ValueError:
                continue
            found[name].append(text)
        try:
            data = base64.b64decode(text, validate=True)
        except ValueError:
            continue
        found["bytes"].append(text)
        if len(data) % 4 == 0:
            points = [point for (point,) in struct.iter_unpack("<f", data)]
            found["floats"][text] = [int(at) if at.is_integer() else at for at in points]
    return found


def encode(case):
    """Return JSON whose floats have a decimal point and no exponent, as the model expects."""

    def check(value):
        if isinstance(value, float) and "e" in repr(value):
            raise AssertionError(f"{value} would lose its type in the model")
        for item in (
            value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
        ):
            check(item)

    check(case)
    return json.dumps(case)


def evaluate(cases):
    """Return the model's account of each case; any diagnostic of Lean is a failure."""
    lean = os.environ.get("LEAN", "lean")
    version = subprocess.check_output([lean, "--version"], text=True)
    if "version 4.8.0," not in version:
        raise SystemExit(f"Use lean-toolchain, got {version}")
    result = subprocess.run(
        [lean, "-DwarningAsError=true", "--run", str(PROOF)],
        input="".join(encode(case) + "\n" for case in cases),
        text=True,
        stdout=subprocess.PIPE,
        check=True,
    )
    return [json.loads(line) for line in result.stdout.splitlines()]


def wire(schema, metric, metadata):
    """Return a wire form as it reaches a client, that is, through JSON."""
    return json.loads(json.dumps(public_schema(schema, metric, metadata=metadata)))


def imported(shown, metric, metadata):
    """Return the wire form of the schema that a wire form creates, or None if it is refused."""
    try:
        return wire(merge_schema({}, shown, metric), metric, metadata)
    except ValueError:
        return None


def snapshot(store, name):
    """Return the stored record and documents of a namespace, or None."""
    with store.transaction() as db:
        info = store.info(db, name, optional=True)
        return info and (info, list(store.documents(db, name)))


def observe(accepted, state):
    """Return what the model reports, read from the real store."""
    if state is None:
        return {"accepted": accepted, "schema": None}
    schema, metric = state[0]["wanted_schema"], state[0]["metric"]
    metadata, published = wire(schema, metric, True), wire(schema, metric, False)
    return {
        "accepted": accepted,
        "metric": metric,
        "schema": schema,
        "metadata": metadata,
        "published": published,
        "metadata_again": imported(metadata, metric, True),
        "published_again": imported(published, metric, False),
    }


def send(store, name, body):
    """Send one request on the path that the HTTP API takes for it; return whether it was accepted."""
    try:
        if body.keys() == {"schema", "create_namespace"} and body["create_namespace"] is False:
            store.update_schema(name, body["schema"])
        else:
            store.submit(name, body)
    except ValueError:
        return False
    return True


def check_vector_drops(counts, body, before):
    """Check that merge_schema itself refuses to drop a vector, although the store refuses it too."""
    known = before[0]["wanted_schema"] if before else {}
    for name, update in (body.get("schema") or {}).items():
        if update == {"drop": True} and known.get(name, {"type": ""})["type"].endswith(VECTOR_ENDS):
            try:
                merge_schema(known, {name: update}, before[0]["metric"])
            except ValueError:
                counts["vector drop refused"] += 1
            else:
                raise AssertionError(f"merge_schema dropped the vector {name} of {known}")


def note(counts, body, before, accepted, after):
    """Check the theorems' claims on the real store and count what the history exercised."""
    check_vector_drops(counts, body, before)
    counts["accepted" if accepted else "rejected"] += 1
    if not accepted:
        if before != after:
            raise AssertionError(f"A rejected request changed the namespace: {before} {after}")
        counts["unchanged documents"] += bool(before and before[1])
        for name, update in (body.get("schema") or {}).items():
            old = before and before[0]["wanted_schema"].get(name)
            kind = update.get("type") if isinstance(update, dict) else update
            counts["vector index change refused"] += bool(
                old and isinstance(update, dict) and update.keys() & {"ann", "sparse_knn"}
            )
            counts["type change refused"] += bool(old and kind and kind != old["type"])
        return
    schema = after[0]["wanted_schema"]
    counts["at a limit"] += len(schema) == 1024
    metric = after[0]["metric"]
    searchable = any(
        schema["id"].get(key, False) is not False
        for key in ("full_text_search", "regex", "glob", "fuzzy")
    )
    for name, metadata in (("metadata imported", True), ("answer imported", False)):
        shown = wire(schema, metric, metadata)
        again = imported(shown, metric, metadata)
        if again != shown:
            raise AssertionError(f"Sending back {shown} gives {again}")
        if merge_schema(schema, shown, metric) != schema:
            raise AssertionError(f"Sending back {shown} changes {schema}")
        counts[name] += 1
        counts["searchable id imported"] += searchable
    for name, old in before[0]["wanted_schema"].items() if before else ():
        new = schema.get(name)
        if (body.get("schema") or {}).get(name) == {"drop": True}:
            counts["drop"] += 1
            retyped = bool(new) and new["type"] != old["type"]
            counts["retyped after a drop"] += retyped
            counts["array retyped as one value"] += retyped and (
                old["type"].startswith("[]") and not new["type"].startswith("[]")
            )
            continue
        for key in ("type", "ann", "sparse_knn"):
            if new.get(key) != old.get(key):
                raise AssertionError(f"{key} of {name} changed from {old} to {new}")
        counts["attribute kept its type"] += 1
        counts["settings changed"] += new != old


def history(store, name, counts, make):
    """Send the requests that `make` returns; return the case for the model and what the store did."""
    requests, seen, before = [], [], None
    while (body := make(before and before[0], len(requests))) is not None:
        accepted = send(store, name, body)
        after = snapshot(store, name)
        note(counts, body, before, accepted, after)
        requests.append(body)
        seen.append(observe(accepted, after))
        before = after
    return {"strings": readings(requests), "requests": requests}, seen


def main():
    seed = env_int("REEF_SCHEMA_SEED", 1, 0)
    traces = env_int("REEF_SCHEMA_TRACES", 1500, 1)
    rng = random.Random(seed)
    counts, runs = Counter(), []
    with tempfile.TemporaryDirectory() as work:
        store = Store(Path(work) / "state.db")

        def run(make):
            runs.append(history(store, f"n{len(runs)}", counts, make))
            return runs[-1]

        def replay(requests):
            return run(lambda info, at: requests[at] if at < len(requests) else None)

        for requests in edges():
            replay(requests)
        for _ in range(traces):
            generator, length = Generator(rng), rng.choice((1, 2, 3, 5, 8))

            def make(info, at, generator=generator, length=length):
                if at == length:
                    return None
                if generator.chance(0.2 if info else 0.02):
                    known = info["wanted_schema"] if info else {}
                    return {"schema": generator.schema(known), "create_namespace": False}
                return generator.request(info, at == length - 1)

            case, seen = run(make)
            *first, last = case["requests"]
            if len(seen) == length and len(last.get("upsert_rows", ())) > 1:
                shuffled = rng.sample(last["upsert_rows"], len(last["upsert_rows"]))
                _, other = replay([*first, last | {"upsert_rows": shuffled}])
                pair = seen[-1], other[-1]
                if all(end["accepted"] for end in pair):
                    if pair[0] != pair[1]:
                        raise AssertionError(f"Two accepted orders disagree: {case} {pair}")
                    counts["orders agree"] += 1
                elif any(end["accepted"] for end in pair):
                    counts["one order rejected"] += 1
    expected = evaluate([case for case, _ in runs])
    if len(expected) != len(runs):
        raise AssertionError(f"The model answered {len(expected)} of {len(runs)} histories")
    differences = 0
    for (case, seen), spec in zip(runs, expected, strict=True):
        if seen != spec:
            differences += 1
            if differences <= 3:
                at = next(
                    at for at, pair in enumerate(zip(seen, spec, strict=True)) if pair[0] != pair[1]
                )
                print(f"Request {at} of {json.dumps(case)[:3000]}")
                keys = [key for key in seen[at] if seen[at][key] != spec[at].get(key)]
                for key in keys:
                    print(f"  {key}: Reef={seen[at][key]} Lean={spec[at].get(key)}")
    for name in sorted(counts):
        print(f"{counts[name]:7} {name}")
    if differences:
        print(f"Lean and the store differ on {differences} of {len(runs)} histories")
        return 1
    if traces >= 1000 and (missing := EXPECTED - {name for name in counts if counts[name]}):
        print(f"The generator never reached: {sorted(missing)}")
        return 1
    requests = counts["accepted"] + counts["rejected"]
    print(f"Lean and the store agree on {requests} requests in {len(runs)} histories (seed {seed})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
