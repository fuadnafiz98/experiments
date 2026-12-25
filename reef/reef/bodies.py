"""The two forms in which a document is stored, before a namespace's key seals it.

Format 1 is the JSON text of the document. Format 2 keeps its dense vectors as binary numbers:

    1 byte     MARK, which cannot begin a JSON text, so the formats are told apart per document
    2 bytes    length of the header
    header     JSON: [[attribute, element type, dimensions], ...] of the vectors, sorted by name
    4 bytes    for each vector: the length of its JSON text
    JSON text  the document, with the number 0 in the place of each of these vectors
    vectors    in the order of the header, in the declared precision

All numbers are little-endian. The vectors are at the end, so that an index can refer to one by its
distance from there (see reference), which no change of another attribute moves. Either form gives
the other back byte for byte: a document of which that is not true stays in format 1. What Reef
reports as the size of a document is the length of its JSON text in both.
"""

import json
import re
import struct
from functools import lru_cache
from typing import NamedTuple

import numpy as np

from .attributes import select_keys
from .schema import _DENSE, type_of

JSON_FORMAT, BINARY_FORMAT = 1, 2
FORMATS = (JSON_FORMAT, BINARY_FORMAT)
FORMAT_VARIABLE = "REEF_BODY_FORMAT"
MARK = b"\x02"
_PREFIX = struct.Struct("<cH")
_LENGTH_BYTES = 4
# Element types as numpy names them.
_ELEMENTS = {"f32": "<f4", "f16": "<f2", "i8": "i1"}
# The same by the bytes of one number.
_BY_WIDTH = {np.dtype(name).itemsize: name for name in _ELEMENTS.values()}
# The length of a vector in a reference takes this many bits; the rest is its distance from the end.
_REFERENCE_BITS = 20
# What a stored payload counts as, in SQL: the bytes it takes, or would take, in format 1.
SIZE = "coalesce(size,length(body))"
# The binary documents among those of a namespace, as a source for attributes.select_keys.
_BINARY = "docs JOIN payloads USING(pid) WHERE name=? AND size IS NOT NULL"
# The first bytes of a body, which nearly always hold its header.
_HEAD_BYTES = 256


class _Vector(NamedTuple):
    """One vector of the header of a body."""

    name: str
    # The JSON text from the comma before the attribute to the bracket that opens its vector.
    opening: bytes
    dtype: str
    # Where its bytes begin and end, counted from the end of the body: start > stop >= 0.
    start: int
    stop: int


class _Header(NamedTuple):
    vectors: tuple
    # Bytes from the start of the body to the JSON text, and of all vectors.
    before: int
    after: int
    lengths: struct.Struct


def encode(value):
    """Compact UTF-8 JSON bytes; NaN and infinity are rejected."""
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def dense(schema):
    """The attributes that format 2 stores in binary: ((name, element type, dimensions), ...)."""
    found = []
    for name, spec in schema.items():
        kind = type_of(spec)
        match = _DENSE.fullmatch(kind) if isinstance(kind, str) else None
        if match and not match["multi"]:
            found.append((name, match["dtype"], int(match["dims"])))
    return tuple(sorted(found))


def is_binary(data):
    """Whether an encoded document has format 2."""
    return data[:1] == MARK


def _packed(value, dtype, dims):
    """The bytes of a vector, or None if they would not give back exactly these numbers."""
    if not isinstance(value, list) or len(value) != dims:
        return None
    if set(map(type, value)) != {int if dtype == "i8" else float}:
        return None
    if dtype == "i8":
        return struct.pack(f"{dims}b", *value) if min(value) >= -128 and max(value) <= 127 else None
    exact = np.array(value, dtype=np.float64)
    with np.errstate(over="ignore", invalid="ignore"):
        stored = exact.astype(_ELEMENTS[dtype])
    # A number whose sign alone was lost would compare equal, but the conversion keeps signs.
    return stored.tobytes() if np.array_equal(stored.astype(np.float64), exact) else None


def encode_binary(row, vectors):
    """A document in format 2, given dense(schema), or in format 1 if it has no vector for it.

    Also in format 1 if one of its vectors is not made of numbers of the declared type, as an early
    release may have stored it.
    """
    header, lengths, packed, short = [], [], [], None
    for name, dtype, dims in vectors:
        value = row.get(name)
        if value is None:
            continue
        data = _packed(value, dtype, dims)
        if data is None:
            return encode(row)
        short = short or dict(row)
        short[name] = 0
        header.append([name, dtype, dims])
        lengths.append(len(encode(value)))
        packed.append(data)
    if not header:
        return encode(row)
    described = encode(header)
    if len(described) >= 1 << 16:
        return encode(row)
    prefix = _PREFIX.pack(MARK, len(described))
    sizes = struct.pack(f"<{len(lengths)}I", *lengths)
    return b"".join([prefix, described, sizes, encode(short), *packed])


@lru_cache(maxsize=1024)
def _parse(described):
    """The _Header of a body, from its JSON; nearly all documents of a namespace have the same one."""
    entries, vectors = json.loads(described), []
    end = after = sum(np.dtype(_ELEMENTS[dtype]).itemsize * dims for _, dtype, dims in entries)
    for name, dtype, dims in entries:
        size = np.dtype(_ELEMENTS[dtype]).itemsize * dims
        opening = b"," + encode(name) + b":["
        vectors.append(_Vector(name, opening, _ELEMENTS[dtype], end, end - size))
        end -= size
    before = _PREFIX.size + len(described) + _LENGTH_BYTES * len(entries)
    return _Header(tuple(vectors), before, after, struct.Struct(f"<{len(entries)}I"))


def _header(data):
    # The text of a document cut short does not parse either: it lacks bytes at its end.
    if len(data) < _PREFIX.size:
        raise ValueError("A stored document is damaged")
    _, length = _PREFIX.unpack_from(data)
    return _parse(data[_PREFIX.size : _PREFIX.size + length])


def _lengths(data, header):
    """The JSON text length of each vector."""
    if len(data) < header.before:
        raise ValueError("A stored document is damaged")
    return header.lengths.unpack_from(data, header.before - header.lengths.size)


def size(data):
    """The length of the JSON text of an encoded document."""
    if not is_binary(data):
        return len(data)
    header = _header(data)
    # A placeholder is one byte long.
    texts = sum(_lengths(data, header)) - len(header.vectors)
    return len(data) - header.before - header.after + texts


def without_members(data, openings):
    """An encoded document without the flat numeric arrays that start with one of `openings`.

    For format 1; `openings` are `,"name":[` texts. Bodies are compact JSON, where a quote inside a
    string always follows a backslash, so the quote after the comma opens or closes a string. It
    cannot close one: the name would have to start with one of source.AFTER_STRING, which
    source._separable excludes. So it opens a string that is exactly the name, and the colon makes it
    a key holding an array. Only a top-level attribute can match: the only nested objects are sparse
    vectors, whose values are numbers. A dense vector holds numbers only, so the first `]` ends it,
    and removing the text from the leading comma to that bracket leaves the other members byte for
    byte. A vector that is null, or written any other way, does not match and is simply decoded.
    """
    for opening in openings:
        start = data.find(opening)
        if start >= 0:
            end = data.index(b"]", start) + 1
            data = data[:start] + data[end:]
    return data


def holds(data, opening):
    """Whether a document has a vector that starts with an opening; see without_members."""
    if not is_binary(data):
        return opening in data
    return any(one.opening == opening for one in _header(data).vectors)


def short_text(data, openings):
    """The JSON text of a document without the vectors that start with one of `openings`.

    A document of format 2 has the number 0 in their place.
    """
    if not is_binary(data):
        return without_members(data, openings)
    header = _header(data)
    return data[header.before : len(data) - header.after]


def read(data, openings=()):
    """(document, length of its JSON text), both without the vectors that start with one of `openings`.

    Leaving vectors out saves most of the work. The openings are those of source.unread_vectors.
    """
    if not is_binary(data):
        data = without_members(data, openings)
        return json.loads(data), len(data)
    header = _header(data)
    end = len(data)
    length = end - header.before - header.after
    row = json.loads(data[header.before : end - header.after])
    for vector, text in zip(header.vectors, _lengths(data, header), strict=True):
        if vector.opening in openings:
            del row[vector.name]
            # The opening and the placeholder, but not the bracket of the opening.
            length -= len(vector.opening)
        else:
            stored = data[end - vector.start : end - vector.stop]
            row[vector.name] = np.frombuffer(stored, dtype=vector.dtype).tolist()
            length += text - 1
    return row, length


def decode(data, openings=()):
    """The document of read()."""
    return read(data, openings)[0]


def text(data):
    """An encoded document in format 1."""
    return encode(decode(data)) if is_binary(data) else data


def converted(data, vectors, wanted):
    """An encoded document in the `wanted` format, or as it is if that is not possible.

    `vectors` is dense(schema).
    """
    if wanted == JSON_FORMAT or is_binary(data):
        return text(data) if wanted == JSON_FORMAT else data
    if not any(b"," + encode(name) + b":[" in data for name, _, _ in vectors):
        return data
    try:
        binary = encode_binary(json.loads(data), vectors)
    except ValueError:
        return data  # Not a document that Reef writes, which could hold NaN.
    return binary if text(binary) == data else data


def references(data):
    """{attribute: reference} of the vectors in an encoded document of format 2.

    A reference is an integer that tells SQLite where the vector is: see `resolved`. The first
    bytes of the document, up to the end of its header, are enough.
    """
    if not is_binary(data):
        return {}
    return {one.name: _reference(one.start, one.stop) for one in _header(data).vectors}


def _reference(start, stop):
    return start << _REFERENCE_BITS | start - stop


# The column `vec` of the table `vectors`: the bytes of a vector, float32 numbers in the table or, for
# a reference, those of the document in its declared precision.
VECTOR = f"""CASE typeof(vec) WHEN 'integer' THEN
    (SELECT substr(body,-(vec>>{_REFERENCE_BITS}),vec&{(1 << _REFERENCE_BITS) - 1})
    FROM payloads JOIN docs USING(pid) WHERE docs.name=vectors.name AND docs.key=vectors.key)
    ELSE vec END"""
_VEC = re.compile(r"\bvec\b")


def resolved(db, sql):
    """A statement that reads the column vec, changed to follow references if the database may have any."""
    return _VEC.sub(lambda _: VECTOR, sql) if marked(db) else sql


def matrix(blobs, dims):
    """float32 rows from the bytes of vectors as `resolved` statements give them."""
    data = b"".join(blobs)
    # The widest type, so this is so only if every vector has it.
    if len(data) == 4 * dims * len(blobs):
        return np.frombuffer(data, dtype="<f4").reshape(-1, dims)
    return np.array([vector(blob, dims) for blob in blobs], dtype=np.float32).reshape(-1, dims)


def vector(blob, dims=None):
    """One float32 vector from its bytes as a `resolved` statement gives them.

    Without `dims` they have to be float32 numbers, as the index itself holds them.
    """
    dtype = _BY_WIDTH.get(len(blob) / dims) if dims else "<f4"
    if dtype is None:
        raise ValueError("A stored vector is damaged")
    return np.frombuffer(blob, dtype=dtype).astype(np.float32, copy=False)


def stored_references(db, name, keys):
    """{key: references(body)} of those documents of an unencrypted namespace that have format 2."""
    found = {}
    if not marked(db):
        return found
    columns = f"key,substr(body,1,{_HEAD_BYTES})"
    for key, head in select_keys(db, columns, _BINARY, (name,), keys):
        if _PREFIX.unpack_from(head)[1] > _HEAD_BYTES - _PREFIX.size:
            (head,) = db.execute(f"SELECT body FROM {_BINARY} AND key=?", (name, key)).fetchone()
        found[key] = references(head)
    return found


def refer(db, name, found):
    """Let the index refer to vectors in documents of format 2 rather than hold copies.

    `found` maps the keys of the documents to their references().
    """
    # Another vector in place of the same one: no reader can tell, so nothing else has to know.
    db.executemany(
        "UPDATE vectors SET vec=? WHERE name=? AND col=? AND key=? AND typeof(vec)<>'integer'",
        [
            (reference, name, col, key)
            for key, vectors in found.items()
            for col, reference in vectors.items()
        ],
    )


def hold(db, name, key, row, data):
    """Give the index copies of the vectors it refers to in a document of format 2 that is to go."""
    db.executemany(
        "UPDATE vectors SET vec=? WHERE name=? AND col=? AND key=? AND typeof(vec)='integer'",
        [(np.asarray(row[col], dtype="<f4").tobytes(), name, col, key) for col in references(data)],
    )


def binary_keys(db, name, keys):
    """The keys of those documents of a namespace that have format 2."""
    return {key for (key,) in select_keys(db, "key", _BINARY, (name,), keys)}


# PRAGMA user_version is the highest format that documents of the database may have. It is 0 in a
# database without documents of format 2, as in every one written by a release that lacks this module.


class UnknownFormat(ValueError):
    """The database was written by a later release, with documents this one cannot read."""


def check_format(db):
    """Raise UnknownFormat unless this release can read every document."""
    found = db.execute("PRAGMA user_version").fetchone()[0]
    if found > BINARY_FORMAT:
        raise UnknownFormat(
            f"The database has documents of format {found}, and this release reads up to "
            f"{BINARY_FORMAT}; use the release that wrote them"
        )


def marked(db):
    """Whether the database may hold documents of format 2."""
    return db.execute("PRAGMA user_version").fetchone()[0] == BINARY_FORMAT


def mark(db):
    """Note in the caller's write transaction that it stored a document of format 2."""
    if not marked(db):
        db.execute(f"PRAGMA user_version={BINARY_FORMAT}")


def unmark(db):
    """Note in the caller's write transaction that no document has format 2."""
    db.execute("PRAGMA user_version=0")


def has_sizes(db):
    """Whether the table of payloads has the column that format 2 needs."""
    return "size" in {row[1] for row in db.execute("PRAGMA table_info(payloads)")}


def add_sizes(db):
    """Let statements name payloads.size on a read-only connection to a database that lacks it."""
    db.execute("CREATE TEMP VIEW payloads AS SELECT pid,NULL AS size,body FROM main.payloads")


def install(db):
    """Give the database of an earlier release the column payloads.size and triggers that read it."""
    if not has_sizes(db):
        db.execute("ALTER TABLE payloads ADD COLUMN size INTEGER")
    triggers = db.execute(
        """SELECT name,sql FROM sqlite_master WHERE type='trigger'
        AND instr(sql,'length(body)') AND NOT instr(sql,?)""",
        (SIZE,),
    ).fetchall()
    for name, sql in triggers:
        db.execute(f"DROP TRIGGER {name}")
        db.execute(sql.replace("length(body)", SIZE))
