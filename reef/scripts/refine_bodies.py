"""Compare proofs/Bodies.lean with the encoder, the decoder and the converter of stored documents."""

import base64
import json
import math
import os
import random
import re
import resource
import sqlite3
import struct
import subprocess
import sys
import tempfile
from collections import Counter
from contextlib import closing
from pathlib import Path
from unittest import mock

import numpy as np

from reef import bodies, rewrite
from reef.layout import Codec, read_layout
from reef.store import Store

ROOT = Path(__file__).parents[1]
MODEL = "proofs/Bodies.lean"
NUMBER = re.compile(rb"-?[0-9][0-9.eE+-]*")
NUMPY = {"f32": "<f4", "f16": "<f2", "i8": "i1"}
PATTERNS = {"f32": "<u4", "f16": "<u2", "i8": "u1"}
NAMES = ("vec", "half", "small", 'odd "é, name', ":y", "back\\slash", "tab\there", "名", "a")
OTHERS = ("text", "n", "tags", "sparse", "multi", 'x","vec":[1.0]', "z\x01\x1f\x7f")
CHARACTERS = [chr(code) for code in range(128)] + list('é名🪸\u2028"\\[]{},:') + [',"vec":[1.0,2.0]']
STORED = {
    "id": "uint",
    "text": {"type": "string", "full_text_search": True},
    "n": "int",
    "tags": "[]string",
    "vec": {"type": "[4]f32", "ann": True},
    "half": "[3]f16",
    "small": "[2]i8",
    'odd "é, name': "[2]f32",
    "multi": {"type": "[][2]f32", "ann": {"late_interaction": True}},
    "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
}
STACK_BYTES = 1 << 30
SEALED = {"encryption": {"mode": "customer-managed", "key_name": "k"}, "sharding": {"num_shards": 3}}


def bits(number):
    """Return the bit pattern of a double."""
    return struct.unpack("<Q", struct.pack("<d", number))[0]


def double(pattern):
    """Return the double of a bit pattern."""
    return struct.unpack("<d", struct.pack("<Q", pattern))[0]


def tokens(value):
    """Return a value as the driver of the model reads and shows it."""
    kind = type(value)
    if value is None:
        return ["n"]
    if kind is bool:
        return ["t" if value else "f"]
    if kind is int:
        return [f"i{value}"]
    if kind is float:
        return [f"d{bits(value)}"]
    if kind is str:
        return ["s" + value.encode().hex()]
    if kind is list:
        return [f"a{len(value)}", *(token for one in value for token in tokens(one))]
    if kind is dict:
        members = (token for k, v in value.items() for token in (*tokens(k), *tokens(v)))
        return [f"o{len(value)}", *members]
    raise AssertionError(f"Not a JSON value: {value!r}")


def shown(document):
    """Return the tokens of a document in one string."""
    return " ".join(tokens(document))


def number_table(*texts):
    """Return the pattern and the text of each floating-point number in JSON texts."""
    canonical, others = {}, {}
    for text in texts:
        for found in set(NUMBER.findall(text)):
            if not set(found) & set(b".eE"):
                continue
            try:
                number = float(found)
            except ValueError:
                continue
            written = repr(number).encode()
            canonical[written] = bits(number)
            if found != written:
                others[found] = bits(number)
    return ",".join(f"{value}:{text.hex()}" for text, value in (*canonical.items(), *others.items()))


def schema_line(vectors):
    """Return the vector columns as the model reads them."""
    return ",".join(f"{name.encode().hex()}:{kind}:{dims}" for name, kind, dims in vectors)


def ask(lean, lines):
    """Return the answers of the model to the lines; any diagnostic of Lean is a failure.

    The definitions of the model recurse once for each byte of a name, which can have 65,536 bytes,
    so Lean gets a larger stack.
    """
    _, most = resource.getrlimit(resource.RLIMIT_STACK)
    wanted = STACK_BYTES if most == resource.RLIM_INFINITY else min(STACK_BYTES, most)
    resource.setrlimit(resource.RLIMIT_STACK, (wanted, most))
    with tempfile.NamedTemporaryFile("w", suffix=".txt") as cases:
        cases.writelines(line + "\n" for line in lines)
        cases.flush()
        result = subprocess.run(
            [lean, "-DwarningAsError=true", "--run", MODEL, cases.name],
            cwd=ROOT,
            text=True,
            stdout=subprocess.PIPE,
            check=True,
        )
    answers = result.stdout.splitlines()
    if len(answers) != len(lines):
        raise AssertionError(f"{len(answers)} answers to {len(lines)} cases")
    return answers


def element(rng, kind):
    """Return a finite number that the declared type holds exactly."""
    if kind == "i8":
        return rng.choice((-128, -1, 0, 32, 127, rng.randrange(-128, 128)))
    width = 4 if kind == "f32" else 2
    while True:
        pattern = rng.choice((0, 1, 1 << (8 * width - 1), rng.getrandbits(8 * width)))
        number = float(np.frombuffer(pattern.to_bytes(width, "little"), dtype=NUMPY[kind])[0])
        if math.isfinite(number):
            return number


def odd_vector(rng, kind, dims):
    """Return a value that is not a vector of its declared type, or that rounding may make one."""
    vector = [element(rng, kind) for _ in range(dims)]
    at = rng.randrange(dims)
    choice = rng.randrange(9)
    if choice == 0:
        vector.append(vector[0])
    elif choice == 1:
        vector.pop()
    elif choice == 2:
        vector[at] = rng.choice((0.1, 1e300, 5e-324, 2.0**-150, 65520.0, 3.4028235677973366e38))
    elif choice == 3:
        vector[at] = rng.choice((128, -129, 1, 2**70, True, None, "1", [1.0]))
    elif choice == 4:
        vector[at] = double(bits(float(vector[at])) ^ 1)
    elif choice == 5:
        return base64.b64encode(bytes(dims)).decode()
    elif choice == 6:
        return {"a": 1.5}
    elif choice == 7:
        return []
    else:
        vector[at] = rng.gauss(0, 1)
    return vector


def words(rng):
    """Return a string with characters that JSON escapes and texts that look like members."""
    return "".join(rng.choices(CHARACTERS, k=rng.randrange(8)))


def other(rng, depth=0):
    """Return any other JSON value."""
    choice = rng.randrange(6 if depth > 2 else 8)
    if choice < 2:
        return words(rng)
    if choice == 2:
        return rng.choice((None, True, False))
    if choice == 3:
        return rng.choice((0, -1, 9, 10, 2**63, -(2**64), rng.randrange(-(10**9), 10**9)))
    if choice < 6:
        number = double(rng.getrandbits(64))
        return number if math.isfinite(number) and choice == 4 else rng.gauss(0, 1)
    if choice == 6:
        return [other(rng, depth + 1) for _ in range(rng.randrange(4))]
    return {words(rng): other(rng, depth + 1) for _ in range(rng.randrange(4))}


def generated(rng):
    """Return (vector columns, document) with every kind of vector and of other member."""
    chosen = rng.sample(NAMES, rng.randrange(5))
    vectors = tuple(sorted((name, rng.choice(tuple(NUMPY)), rng.randrange(1, 7)) for name in chosen))
    members = [(name, other(rng)) for name in rng.sample(OTHERS, rng.randrange(4))]
    spoiled = rng.random() < 0.25
    for name, kind, dims in vectors:
        chance = rng.random()
        if chance < 0.1:
            continue
        if chance < 0.2:
            members.append((name, None))
        elif spoiled and chance < 0.6:
            members.append((name, odd_vector(rng, kind, dims)))
        else:
            members.append((name, [element(rng, kind) for _ in range(dims)]))
    rng.shuffle(members)
    first = ("id", rng.choice((rng.randrange(2**64), words(rng))))
    members.insert(0 if rng.random() < 0.9 else rng.randrange(len(members) + 1), first)
    return vectors, dict(members)


def long_headers():
    """Yield documents whose header has one byte less than the limit, exactly as many, and one more."""
    around = len(json.dumps([["", "i8", 1]], separators=(",", ":")))
    for length in (65535, 65536, 65537):
        name = "n" * (length - around)
        yield ((name, "i8", 1),), {"id": 1, name: [7]}


def document_case(vectors, row):
    """Return (line for the model, what the real code answers) for a document."""
    text = bodies.encode(row)
    binary = bodies.encode_binary(row, vectors)
    found = []
    with closing(one_document()) as db:
        for name, reference in bodies.references(binary).items():
            db.execute("UPDATE payloads SET body=?", (binary,))
            db.execute("UPDATE vectors SET vec=?", (reference,))
            (data,) = db.execute(f"SELECT {bodies.VECTOR} FROM vectors").fetchone()
            found.append(f"{name.encode().hex()}:{reference}:{data.hex()}")
    answers = [
        text.hex(),
        binary.hex(),
        str(bodies.size(binary)),
        shown(bodies.decode(text)),
        shown(bodies.decode(binary)),
        bodies.converted(text, vectors, 2).hex(),
        bodies.converted(binary, vectors, 1).hex(),
        ",".join(found),
    ]
    line = "|".join(("document", schema_line(vectors), number_table(text), shown(row)))
    return line, "|".join(answers)


def one_document():
    """Return a database with one document, for the SQL expression that follows references."""
    db = sqlite3.connect(":memory:")
    db.executescript(
        """CREATE TABLE payloads(pid,body); CREATE TABLE docs(name,key,pid);
        CREATE TABLE vectors(name,key,vec); INSERT INTO payloads VALUES(1,NULL);
        INSERT INTO docs VALUES('n','k',1); INSERT INTO vectors VALUES('n','k',NULL)"""
    )
    return db


def text_case(vectors, text):
    """Return (line for the model, what the real converter answers) for a body in or near format 1."""
    converted = bodies.converted(text, vectors, 2)
    back = bodies.converted(converted, vectors, 1)
    line = "|".join(("text", schema_line(vectors), number_table(text), text.hex()))
    return line, f"{converted.hex()}|{back.hex()}"


def rewritten(rng, vectors, row):
    """Return text that Python may read as a document but Reef would not write, or that is no JSON."""
    text = bodies.encode(row)
    choice = rng.randrange(8)
    if choice == 0:
        return json.dumps(row, ensure_ascii=rng.random() < 0.5).encode()
    if choice == 1:
        return json.dumps(row, separators=(",", ":"), ensure_ascii=True).encode()
    if choice == 2:
        numbers = list(NUMBER.finditer(text))
        one = rng.choice(numbers) if numbers else None
        if one is None:
            return text
        new = rng.choice((b"NaN", b"Infinity", b"-0", b"1e999", b"01", one[0] + b"0", one[0] + b"e0"))
        return text[: one.start()] + new + text[one.end() :]
    if choice == 3:
        return text[:-1] + b"," + text[1:]
    if choice == 4:
        return text[: rng.randrange(1, len(text))].decode(errors="ignore").encode() or b"{"
    if choice == 5:
        at = rng.randrange(1, len(text))
        added = rng.choice(list(b' ,:"[]{}0.\\\n'))
        return (text[:at] + bytes([added]) + text[at:]).decode(errors="ignore").encode()
    if choice == 6:
        return json.dumps(
            dict(reversed(row.items())), separators=(",", ":"), ensure_ascii=False
        ).encode()
    return text


def numbers_cases(rng, count):
    """Return lines and answers about single numbers: every f16 and i8, and many others at the edges."""
    cases = []
    for kind, dtype in NUMPY.items():
        width = np.dtype(dtype).itemsize
        if width < 4:
            patterns = np.arange(2 ** (8 * width), dtype=PATTERNS[kind])
        else:
            near = [base + step for base in (0, 2**23, 2**31, 2**31 + 2**23) for step in range(64)]
            near += [0x7F7FFFFF, 0xFF7FFFFF, 0x3F800000, 1, 0x80000001]
            patterns = np.array(near + [rng.getrandbits(32) for _ in range(count)], dtype="<u4")
        patterns = patterns[np.isfinite(patterns.view(dtype))]
        dims = len(patterns)
        zero = 0 if kind == "i8" else 0.0
        body = bodies.encode_binary({"id": 1, "v": [zero] * dims}, (("v", kind, dims),))
        numbers = bodies.decode(body[: -dims * width] + patterns.tobytes())["v"]
        packed = bodies.encode_binary({"id": 1, "v": numbers}, (("v", kind, dims),))
        back = np.frombuffer(packed[-dims * width :], dtype=PATTERNS[kind])
        for start in range(0, dims, 1000):
            part = slice(start, start + 1000)
            line = ",".join(map(str, patterns[part].tolist()))
            answers = zip(numbers[part], back[part].tolist(), strict=True)
            cases.append(
                (f"widen|{kind}|{line}", ",".join(f"{tokens(number)[0]} {p}" for number, p in answers))
            )
        if kind == "i8":
            continue
        doubles = []
        for number in rng.choices(numbers, k=count):
            pattern = bits(number)
            doubles += [pattern, pattern ^ 1, pattern ^ (1 << 63), pattern ^ (1 << rng.randrange(64))]
            doubles.append(rng.getrandbits(64))
        doubles = [one for one in doubles if math.isfinite(double(one))]
        for start in range(0, len(doubles), 1000):
            part = doubles[start : start + 1000]
            found = []
            for one in part:
                body = bodies.encode_binary({"v": [double(one)]}, (("v", kind, 1),))
                end = int.from_bytes(body[-width:], "little")
                found.append(str(end) if bodies.is_binary(body) else "-")
            cases.append((f"narrow|{kind}|{','.join(map(str, part))}", ",".join(found)))
    return cases


def check_number_texts(rng, count):
    """Check what the theorems assume of the text of numbers; return how many were looked at."""
    halves = np.arange(2**16, dtype="<u2").view("<f2").astype("<f8").tolist()
    singles = np.array([rng.getrandbits(32) for _ in range(count)], dtype="<u4").view("<f4")
    with np.errstate(invalid="ignore"):
        singles = singles.astype("<f8").tolist()
    numbers = halves + singles + [double(rng.getrandbits(64)) for _ in range(count)]
    numbers = [number for number in numbers if math.isfinite(number)]
    for number in numbers:
        text = bodies.encode(number)
        lawful = (
            NUMBER.fullmatch(text) and set(text) & set(b".eE") and set(text) <= set(b"0123456789+-.eE")
        )
        if not lawful or bits(json.loads(text)) != bits(number):
            raise AssertionError(f"The text of {number!r} breaks the assumption of the model: {text}")
    return len(numbers)


def stored_row(rng, number):
    """Return a document that a client may write under the schema STORED."""
    row = {
        "text": words(rng),
        "n": rng.choice((None, rng.randrange(-5, 5))),
        "tags": [words(rng) for _ in range(rng.randrange(3))],
        "vec": [rng.gauss(0, 1) for _ in range(4)],
        "half": [rng.gauss(0, 1) for _ in range(3)],
        "small": [rng.randrange(-128, 128) for _ in range(2)],
        'odd "é, name': [0.1, -0.0],
        "multi": [[1, 0.1]] * rng.randrange(1, 3),
        "sparse": {"a": 0.1, "f32": 2},
    }
    members = list(row.items())
    rng.shuffle(members)
    dropped = rng.sample(("text", "n", "tags", "sparse"), rng.randrange(3))
    return {"id": number, **{name: value for name, value in members if name not in dropped}}


def payloads(store, name):
    """Return {key: encoded document} of a namespace, opened with its key."""
    with store.transaction() as db:
        codec = Codec(read_layout(db, name), store.keys)
        rows = db.execute("SELECT key,body FROM docs JOIN payloads USING(pid) WHERE name=?", (name,))
        return {key: codec.open(key, body) for key, body in rows.fetchall()}


def indexed(store, name):
    """Return {(key, column): bytes} of the vectors as the index reads them, and how many are references.

    A reference that the index does not follow, which it shows as a number, is given as no bytes.
    """
    with store.transaction() as db:
        sql = bodies.resolved(db, "SELECT key,col,vec FROM vectors WHERE name=?")
        rows = {
            (key, col): data if isinstance(data, bytes) else b""
            for key, col, data in db.execute(sql, (name,))
        }
        sql = "SELECT count(*) FROM vectors WHERE name=? AND typeof(vec)='integer'"
        return rows, db.execute(sql, (name,)).fetchone()[0]


def store_cases(rng, count, directory):
    """Compare documents that a store wrote and reef.rewrite converted there and back.

    Returns (cases, problems).
    """
    keys = Path(directory) / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(b"k" * 32).decode()}))
    cases, problems = [], []
    small_steps = mock.patch.multiple(rewrite, FIRST_ROWS=7, MIN_ROWS=5)
    settings = {"REEF_KEYS_FILE": str(keys), bodies.FORMAT_VARIABLE: str(bodies.JSON_FORMAT)}
    with small_steps, mock.patch.dict(os.environ, settings):
        store = Store(Path(directory) / "bodies.db")
        for name, options in (("plain", {}), ("sealed", SEALED)):
            rows = [stored_row(rng, number) for number in range(count // 2)]
            body = {"schema": STORED, "distance_metric": "euclidean_squared", "upsert_rows": rows}
            with store.transaction(write=True) as db:
                store.write(db, name, body | options)
        names = ("plain", "sealed")
        with store.transaction() as db:
            columns = {name: bodies.dense(store.info(db, name)["wanted_schema"]) for name in names}
        before = {name: payloads(store, name) for name in names}
        total = sum(map(len, before.values()))
        if rewrite.rewrite(store, 2).converted != total or rewrite.rewrite(store, 2).converted:
            problems.append("The runs to format 2 did not convert every document once")
        binary = {name: payloads(store, name) for name in names}
        vectors, references = indexed(store, "plain")
        if not references or references != len(vectors):
            problems.append(f"{references} of {len(vectors)} vectors are references")
        if rewrite.rewrite(store, 1).converted != total or rewrite.rewrite(store, 1).converted:
            problems.append("The runs to format 1 did not convert every document once")
        after = {name: payloads(store, name) for name in names}
        copies, references = indexed(store, "plain")
        if references:
            problems.append(f"{references} references are left without a document of format 2")
    for name in names:
        for key, text in before[name].items():
            line, _ = text_case(columns[name], text)
            cases.append((line, f"{binary[name][key].hex()}|{after[name][key].hex()}"))
            if name == "plain":
                line, answer = document_case(columns[name], json.loads(text))
                found = answer.split("|")[-1]
                through = ",".join(
                    f"{column.encode().hex()}:{reference}:{(vectors[key, column] or b'').hex()}"
                    for column, reference in bodies.references(binary[name][key]).items()
                )
                cases.append((line, answer.removesuffix(found) + through))
                for column, kind, dims in columns[name]:
                    data = vectors[key, column] or b""
                    whole = len(data) == dims * np.dtype(NUMPY[kind]).itemsize
                    if (
                        not whole
                        or np.frombuffer(data, dtype=NUMPY[kind]).astype("<f4").tobytes()
                        != (copies[key, column])
                    ):
                        problems.append(f"The index has another vector {column} of {key} now")
    return cases, problems


def edge_columns(length):
    """Return the vector columns of a schema whose document headers have this many bytes."""
    around = len(json.dumps([["", "f32", 3]] * 2, separators=(",", ":")))
    first = (length - around) // 2
    return {"a" * first: "[3]f32", "b" * (length - around - first): "[3]f32"}


def written_cases(rng, count, directory):
    """Compare documents that a store wrote in format 2 itself; return (cases, problems).

    The namespaces beside the first have headers around the number of bytes that the index reads of
    a document to find its vectors. Each is written, patched and copied.
    """
    cases, problems = [], []
    with mock.patch.dict(os.environ, {bodies.FORMAT_VARIABLE: "2"}):
        store = Store(Path(directory) / "written.db")
    namespaces = {"mixed": (STORED, [stored_row(rng, number) for number in range(count)])}
    for length in range(bodies._HEAD_BYTES - 6, bodies._HEAD_BYTES + 7):
        columns = edge_columns(length)
        rows = [
            {"id": number, "n": 1} | {name: [rng.gauss(0, 1) for _ in range(3)] for name in columns}
            for number in range(3)
        ]
        namespaces[f"header-{length}"] = {"id": "uint", "n": "int"} | columns, rows
    for name, (schema, rows) in namespaces.items():
        body = {"schema": schema, "distance_metric": "euclidean_squared", "upsert_rows": rows}
        store.submit(name, body)
        patched = [{"id": row["id"], "n": 7} for row in rows[::2]]
        store.submit(name, {"patch_rows": patched})
        store.submit(f"{name}-copy", {"copy_from_namespace": name})
        with store.transaction() as db:
            columns = bodies.dense(store.info(db, name)["wanted_schema"])
        given = {str(row["id"]): row for row in rows}
        for one in (name, f"{name}-copy"):
            stored = payloads(store, one)
            vectors, references = indexed(store, one)
            if references != len(columns) * len(rows) or len(stored) != len(rows):
                problems.append(f"{one}: {references} references, {len(stored)} documents")
            for key, body in stored.items():
                line, answer = document_case(columns, bodies.decode(body))
                fields = answer.split("|")
                fields[1] = body.hex()
                fields[-1] = ",".join(
                    f"{column.encode().hex()}:{reference}:{vectors.get((key, column), b'').hex()}"
                    for column, reference in bodies.references(body).items()
                )
                cases.append((line, "|".join(fields)))
                for column, kind, _ in columns:
                    if vectors.get((key, column)) != np.array(given[key][column], NUMPY[kind]).tobytes():
                        problems.append(f"{one}: the index has another vector {column} of {key}")
    return cases, problems


def main():
    """Compare all cases; return 1 on a difference."""
    lean = os.getenv("LEAN", "lean")
    seed = int(os.getenv("REEF_REFINE_SEED", "1"))
    count = int(os.getenv("REEF_REFINE_CASES", "3000"))
    rng = random.Random(seed)
    checked = check_number_texts(rng, 20 * count)
    cases = {"numbers": numbers_cases(rng, count), "documents": [], "texts": []}
    made = [generated(rng) for _ in range(count)]
    made += long_headers()
    cases["documents"] = [document_case(vectors, row) for vectors, row in made]
    for vectors, row in made[:count]:
        cases["texts"].append(text_case(vectors, rewritten(rng, vectors, row)))
    with tempfile.TemporaryDirectory() as directory:
        cases["stored"], problems = store_cases(rng, max(20, count // 10), directory)
        cases["written"], found = written_cases(rng, max(10, count // 30), directory)
        problems += found
    answers = iter(ask(lean, [line for group in cases.values() for line, _ in group]))
    differences = 0
    for group, pairs in cases.items():
        kinds = Counter()
        for (line, real), model in zip(pairs, answers, strict=False):
            fields = real.split("|")
            if group == "documents":
                kinds["format 2" if fields[1][:2] == "02" else "kept as text"] += 1
                kinds["not converted, vector first"] += fields[1] != fields[5]
            elif group == "texts":
                kinds["format 2" if fields[0][:2] == "02" else "kept as text"] += 1
            if real != model:
                differences += 1
                if differences <= 5:
                    print(
                        f"DIFFERENCE in {group}\n case  {line[:2000]}\n real  {real[:2000]}\n model {model[:2000]}"
                    )
        print(f"{group}: {len(pairs)} cases compared {dict(kinds) or ''}")
    print(f"number texts: {checked} checked against the assumption; seed {seed}")
    for problem in problems[:5]:
        print(f"PROBLEM in the store: {problem}")
    if differences or problems:
        print(f"{differences} differences, {len(problems)} problems in the store")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
