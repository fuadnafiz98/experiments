"""Inverted index of sparse vectors: SparseKNN rankings without reading every document.

Each attribute with sparse_knn has one row in `sparse_sets`. `sparse_dims` numbers the names of its
dimensions and `sparse_documents` the documents with a vector, both from zero within a set. A row of
`sparse_postings` has the postings of one dimension among one block of BLOCK documents, in any
order: for each, 16 bits of the document's place in the block and the 16 bits of its weight, which
stored documents keep in half precision. A write so changes pages in few places, while a query makes
one lookup per block and dimension. A document keeps its vector too, as 32-bit dimensions followed
by 16-bit weights, from which its postings are found. All numbers are little-endian.

A set is trusted while its `revision` is that of namespace_sizes, which triggers move with every
change of a document, whatever release makes it. Any other set is built again in the background by
builder.step_sparse, and queries read every document meanwhile. A set being built has the documents
up to `cursor`, or old rows to delete while that is null. REFUSED is a complete state too: some
stored vector is not made of half-precision numbers, so only the documents can answer.

A score adds the products in the order of the query's dimensions and carries the rounding error of
each addition, like the builtin sum with which ranking.py scores a document. So equal scores tie
here as they do there. The documents of the page are read and scored again by ranking.py.
"""

import json
import sqlite3
import struct
from itertools import batched, chain, groupby, islice
from operator import itemgetter
from typing import NamedTuple

import numpy as np

from . import attributes, bulk
from .attributes import WRITE_BATCH, insert_rows, select_keys
from .config import index_settings
from .deadline import checked
from .filters import compile_filter
from .index_meta import enabled
from .layout import read_layout
from .ranking import CompensatedSums
from .schema import type_of

BUILDING, SERVING, REFUSED = "building", "serving", "refused"
DDL = """
CREATE TABLE IF NOT EXISTS sparse_sets(
    id INTEGER PRIMARY KEY, name TEXT NOT NULL REFERENCES namespaces ON DELETE CASCADE,
    field TEXT NOT NULL, state TEXT NOT NULL, cursor TEXT, revision INTEGER NOT NULL,
    dims INTEGER NOT NULL DEFAULT 0, documents INTEGER NOT NULL DEFAULT 0, UNIQUE(name, field)
);
CREATE TABLE IF NOT EXISTS sparse_dims(
    set_id INTEGER NOT NULL, dim TEXT NOT NULL, number INTEGER NOT NULL, PRIMARY KEY(set_id, dim)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sparse_documents(
    set_id INTEGER NOT NULL, number INTEGER NOT NULL, key TEXT NOT NULL, vector BLOB NOT NULL,
    PRIMARY KEY(set_id, number), UNIQUE(set_id, key)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS sparse_postings(
    set_id INTEGER NOT NULL, block INTEGER NOT NULL, dim INTEGER NOT NULL, entries BLOB NOT NULL,
    PRIMARY KEY(set_id, block, dim)
) WITHOUT ROWID;
CREATE TRIGGER IF NOT EXISTS sparse_deleted AFTER DELETE ON sparse_sets BEGIN
    DELETE FROM sparse_postings WHERE set_id=old.id;
    DELETE FROM sparse_documents WHERE set_id=old.id;
    DELETE FROM sparse_dims WHERE set_id=old.id;
END;
CREATE TRIGGER IF NOT EXISTS sparse_dropped AFTER DELETE ON index_meta BEGIN
    DELETE FROM sparse_sets WHERE name=old.name;
END;
"""
TABLES = ("sparse_sets", "sparse_dims", "sparse_documents", "sparse_postings")
CLEAR_ROWS = 2000
WALKED = 1000
BLOCK = 4096
_ENTRY_BYTES = 4
_VECTOR_BYTES = 6
_COPIED = {
    "sparse_dims": "dim,number",
    "sparse_documents": "number,key,vector",
    "sparse_postings": "block,dim,entries",
}


class SparseSet(NamedTuple):
    """One sparse_sets row, and whether it follows every change of a document so far."""

    id: int
    field: str
    state: str
    cursor: str | None
    revision: int
    current: bool


def install(db):
    """Create the tables and triggers, in the caller's transaction."""
    statement = ""
    for part in DDL.split(";")[:-1]:
        statement += part + ";"
        if sqlite3.complete_statement(statement):
            db.execute(statement)
            statement = ""


def fields(schema):
    """Names of the attributes that SparseKNN can rank by."""
    return {
        name
        for name, spec in schema.items()
        if type_of(spec) == "{}f16" and isinstance(spec, dict) and spec.get("sparse_knn")
    }


def sets(db, name):
    """{attribute: SparseSet} of a namespace; empty in a file that an older release wrote."""
    try:
        rows = db.execute(
            """SELECT id,field,state,cursor,revision,revision IS rev FROM sparse_sets
            LEFT JOIN namespace_sizes USING(name) WHERE name=?""",
            (name,),
        ).fetchall()
    except sqlite3.OperationalError as error:
        if "no such table" not in str(error):
            raise
        return {}
    return {row[1]: SparseSet(*row[:5], bool(row[5])) for row in rows}


def _revision(db, name):
    row = db.execute("SELECT rev FROM namespace_sizes WHERE name=?", (name,)).fetchone()
    return row and row[0]


def _wanted(db, name):
    """The attributes of a namespace that should have a set."""
    row = db.execute("SELECT schema_json FROM namespaces WHERE name=?", (name,)).fetchone()
    return fields(json.loads(row[0])) if row and '"sparse_knn"' in row[0] else set()


def unfinished(db, name):
    """Whether an attribute of the namespace has no complete set that follows its documents."""
    if not (wanted := _wanted(db, name)) or _revision(db, name) is None:
        return False
    found = sets(db, name)
    return any(
        (one := found.get(field)) is None or one.state == BUILDING or not one.current for field in wanted
    )


def cursors(db, name):
    """How far the build of each unfinished set got: a document key, or None before its start."""
    if not unfinished(db, name):
        return []
    found = sets(db, name)
    unready = [found.get(field) for field in _wanted(db, name)]
    return [
        one.cursor if one is not None and one.current else None
        for one in unready
        if one is None or one.state == BUILDING or not one.current
    ]


def _create(db, name, field, state, revision):
    """Replace the set of an attribute by an empty one; return its ID."""
    db.execute("DELETE FROM sparse_sets WHERE name=? AND field=?", (name, field))
    return db.execute(
        "INSERT INTO sparse_sets(name,field,state,revision) VALUES(?,?,?,?)",
        (name, field, state, revision),
    ).lastrowid


def update(db, name, write):
    """Maintain the sets for one index.IndexedWrite, after the index of the namespace was updated.

    Attributes with sparse_knn exist from the first write to the last, like all vector attributes.
    A set that missed an earlier change is left as it is, which `unfinished` then reports.
    """
    if not (wanted := fields(write.schema)):
        return
    if write.encrypted or not enabled():
        db.execute("DELETE FROM sparse_sets WHERE name=?", (name,))
        return
    revision = _revision(db, name)
    if revision is None:
        return
    accounted = write.removed + len(write.changed)
    found = sets(db, name)
    for field in sorted(wanted):
        one = found.get(field)
        if write.before is None:
            number, cursor = _create(db, name, field, SERVING, revision), None
        elif one is None or one.revision + accounted != revision:
            continue
        else:
            number, cursor = one.id, one.cursor
            db.execute("UPDATE sparse_sets SET revision=? WHERE id=?", (revision, number))
            if one.state == REFUSED or one.state == BUILDING and cursor is None:
                continue
        keys = [str(key) for key in (*write.deleted, *write.changed)]
        rows = write.changed.values()
        if cursor is not None:
            keys = [key for key in keys if key <= cursor]
            rows = [row for row in rows if str(row["id"]) <= cursor]
        replace(db, number, field, keys, rows)


class _Vectors(NamedTuple):
    """Sparse vectors one after the other: their lengths, and all dimensions and weight bits."""

    lengths: list
    dims: np.ndarray
    bits: np.ndarray

    def stored(self):
        """The stored form of each vector."""
        end = 0
        for length in self.lengths:
            start, end = end, end + length
            yield self.dims[start:end].tobytes() + self.bits[start:end].tobytes()

    def postings(self, numbers):
        """(block, dimension, entries) of the vectors of documents with these numbers, sorted."""
        blocks, places = np.divmod(np.repeat(np.array(numbers, dtype=np.int64), self.lengths), BLOCK)
        order = np.lexsort((places, self.dims, blocks))
        blocks, dims = blocks[order], self.dims[order]
        entries = (places << 16 | self.bits)[order].astype("<u4").tobytes()
        changes = (blocks[1:] != blocks[:-1]) | (dims[1:] != dims[:-1])
        starts = np.concatenate([[0], np.flatnonzero(changes) + 1])
        ends = [*starts[1:].tolist(), len(order)]
        found = zip(blocks[starts].tolist(), dims[starts].tolist(), starts.tolist(), ends, strict=True)
        for block, dim, start, end in found:
            yield block, dim, entries[_ENTRY_BYTES * start : _ENTRY_BYTES * end]


def _loaded(stored):
    """The _Vectors with these stored forms."""
    lengths = [len(vector) // _VECTOR_BYTES for vector in stored]
    dims = [np.frombuffer(vector, "<u4", length) for vector, length in zip(stored, lengths, strict=True)]
    bits = [
        np.frombuffer(vector, "<u2", length, 4 * length)
        for vector, length in zip(stored, lengths, strict=True)
    ]
    return _Vectors(lengths, np.concatenate(dims), np.concatenate(bits))


def _known(db, number, names):
    """{name: number} of those dimensions that a set has."""
    known = {}
    for group in batched(names, WRITE_BATCH):
        sql = f"SELECT dim,number FROM sparse_dims WHERE set_id=? AND dim IN ({_marks(group)})"
        known.update(map(tuple, db.execute(sql, (number, *group))))
    return known


def _dimensions(db, number, names):
    """{name: number} of dimensions, of which new ones are added to the set."""
    known = _known(db, number, names)
    if new := [name for name in names if name not in known]:
        added = dict(zip(new, _take(db, number, "dims", len(new)), strict=True))
        rows = ((number, name, added[name]) for name in sorted(new))
        insert_rows(db, "sparse_dims(set_id,dim,number)", rows)
        known |= added
    return known


def _marks(values):
    return ",".join("?" * len(values))


def _take(db, number, counter, count):
    """The next `count` numbers of a counter of a set: `dims` or `documents`."""
    (first,) = db.execute(f"SELECT {counter} FROM sparse_sets WHERE id=?", (number,)).fetchone()
    db.execute(f"UPDATE sparse_sets SET {counter}=? WHERE id=?", (first + count, number))
    return range(first, first + count)


def _encoded(db, number, values):
    """The _Vectors of stored values, or None if one is not made of half-precision numbers."""
    if not all(isinstance(value, dict) for value in values):
        return None
    weights = [*chain.from_iterable(value.values() for value in values)]
    if not set(map(type, weights)) <= {int, float}:
        return None
    try:
        weights = np.array(weights, dtype=np.float64)
    except OverflowError:
        return None
    with np.errstate(over="ignore"):
        half = weights.astype("<f2")
    if not (np.isfinite(weights).all() and np.array_equal(half, weights)):
        return None
    names = [*chain.from_iterable(values)]
    known = _dimensions(db, number, [*dict.fromkeys(names)])
    dims = np.fromiter((known[name] for name in names), "<u4", len(names))
    return _Vectors([len(value) for value in values], dims, half.view("<u2"))


def replace(db, number, field, keys, rows):
    """Replace what a set has for the documents under `keys` by the vectors of `rows`.

    Vectors that did not change cost only a comparison. The set becomes REFUSED if a vector is not
    made of half-precision numbers.
    """
    source = "sparse_documents WHERE set_id=?"
    old = {key: rest for key, *rest in select_keys(db, "key,number,vector", source, (number,), keys)}
    vectors = {str(row["id"]): row[field] for row in rows if row.get(field)}
    encoded = _encoded(db, number, [*vectors.values()])
    if encoded is None:
        db.execute("UPDATE sparse_sets SET state=? WHERE id=?", (REFUSED, number))
        return
    new = dict(zip(vectors, encoded.stored(), strict=True))
    same = {key for key, stored in new.items() if key in old and old[key][1] == stored}
    if gone := [found for key, found in old.items() if key not in same]:
        removed = _loaded([stored for _, stored in gone]).postings([one for one, _ in gone])
        _remove(db, number, removed)
        attributes.delete_keys(db, source, (number,), old.keys() - same)
    if not (added := {key: stored for key, stored in new.items() if key not in same}):
        return
    fresh = [key for key in added if key not in old]
    numbers = dict(zip(fresh, _take(db, number, "documents", len(fresh)), strict=True))
    numbers |= {key: old[key][0] for key in added if key in old}
    insert_rows(
        db,
        "sparse_documents(set_id,number,key,vector)",
        ((number, numbers[key], key, stored) for key, stored in added.items()),
    )
    chosen = _loaded([*added.values()]) if same else encoded
    postings = chosen.postings([numbers[key] for key in added])
    for group in batched(postings, WRITE_BATCH):
        db.execute(
            f"""INSERT INTO sparse_postings(set_id,block,dim,entries)
            VALUES {",".join(["(?,?,?,?)"] * len(group))} ON CONFLICT DO UPDATE
            SET entries=CAST(entries||excluded.entries AS BLOB)""",
            [*chain.from_iterable((number, *posting) for posting in group)],
        )


def _remove(db, number, postings):
    """Take these postings, as _Vectors.postings returns them, out of the rows of a set."""
    changed, emptied = [], []
    for block, group in groupby(postings, key=itemgetter(0)):
        removed = {dim: entries for _, dim, entries in group}
        for some in batched(removed, WRITE_BATCH):
            for dim, entries in _read(db, number, block, some):
                kept = np.frombuffer(entries, "<u4")
                kept = kept[~np.isin(kept, np.frombuffer(removed[dim], "<u4"))]
                if len(kept):
                    changed.append((kept.tobytes(), number, block, dim))
                else:
                    emptied.append((number, block, dim))
    where = "WHERE set_id=? AND block=? AND dim=?"
    db.executemany(f"UPDATE sparse_postings SET entries=? {where}", changed)
    db.executemany(f"DELETE FROM sparse_postings {where}", emptied)


def _read(db, number, block, dims):
    """(dimension, entries) of some dimensions, at most WRITE_BATCH, in one block of a set."""
    sql = f"""SELECT dim,entries FROM sparse_postings
        WHERE set_id=? AND block=? AND dim IN ({_marks(dims)})"""
    return db.execute(sql, (number, block, *dims)).fetchall()


def begin(db, name):
    """The SparseSets that a build has to go on with, after new ones took the place of void ones.

    A void one loses its cursor, so that `clear` deletes its rows first.
    """
    found, revision = sets(db, name), _revision(db, name)
    for field in _wanted(db, name):
        one = found.get(field)
        if one is None:
            _create(db, name, field, BUILDING, revision)
        elif not one.current:
            db.execute(
                "UPDATE sparse_sets SET state=?,cursor=NULL,revision=? WHERE id=?",
                (BUILDING, revision, one.id),
            )
    return [one for one in sets(db, name).values() if one.state == BUILDING]


def clear(db, number):
    """Delete some rows of a set; return whether there were any."""
    for table, key in (
        ("sparse_postings", "set_id,block,dim"),
        ("sparse_documents", "set_id,number"),
        ("sparse_dims", "set_id,dim"),
    ):
        where = f"({key}) IN (SELECT {key} FROM {table} WHERE set_id=? LIMIT {CLEAR_ROWS})"
        if db.execute(f"DELETE FROM {table} WHERE {where}", (number,)).rowcount:
            return True
    return False


def advance(db, built, cursor, finished):
    """Note how far the walk over the documents got for sets that were built together."""
    for one in built:
        db.execute(
            "UPDATE sparse_sets SET cursor=?,state=CASE WHEN state=? THEN state ELSE ? END WHERE id=?",
            (None if finished else cursor, REFUSED, SERVING if finished else BUILDING, one.id),
        )


def clone(db, source, name):
    """Give a copy or branch the complete sets of its source; the others are left to a build."""
    if not enabled() or read_layout(db, name).encrypted or not _wanted(db, source):
        return
    if (revision := _revision(db, name)) is None:
        return
    for one in sets(db, source).values():
        if one.state == BUILDING or not one.current:
            continue
        number = _create(db, name, one.field, one.state, revision)
        db.execute(
            """UPDATE sparse_sets SET (dims,documents)=
            (SELECT dims,documents FROM sparse_sets WHERE id=?) WHERE id=?""",
            (one.id, number),
        )
        for table, columns in _COPIED.items():
            db.execute(
                f"INSERT INTO {table}(set_id,{columns}) SELECT ?,{columns} FROM {table} WHERE set_id=?",
                (number, one.id),
            )


def stage(db, snapshot, source, name):
    """Create the sets of a copy that is stored in steps; return {complete SparseSet of the source: ID}.

    The source is read from `snapshot`, a transaction of its own.
    """
    found = [one for one in sets(snapshot, source).values() if one.state != BUILDING and one.current]
    return {one: _create(db, name, one.field, BUILDING, 0) for one in found}


def rows(snapshot, staged):
    """(table, columns, rows with the ID of the new set) of all that the sets of stage() have."""
    for one, number in staged.items():
        for table, columns in _COPIED.items():
            sql = f"SELECT ?,{columns} FROM {table} WHERE set_id=?"
            yield table, columns, snapshot.execute(sql, (number, one.id))


def publish(db, snapshot, name, staged):
    """Let queries use the sets of stage(), whose rows are all stored, once the size is tracked."""
    for one, number in staged.items():
        counted = "SELECT dims,documents FROM sparse_sets WHERE id=?"
        db.execute(
            "UPDATE sparse_sets SET state=?,revision=?,dims=?,documents=? WHERE id=?",
            (one.state, _revision(db, name), *snapshot.execute(counted, (one.id,)).fetchone(), number),
        )


def _blocks(db, number):
    """The blocks of a set that have documents."""
    found, sql = [], "SELECT min(number) FROM sparse_documents WHERE set_id=? AND number>=?"
    start = 0
    while (first := db.execute(sql, (number, start)).fetchone()[0]) is not None:
        found.append(first // BLOCK)
        start = (found[-1] + 1) * BLOCK
    return found


def _scores(db, number, query):
    """(numbers, scores) of the documents of a set whose score is not zero."""
    known = _known(db, number, [name for name in query if _storable(name)])
    weights = {known[name]: weight for name, weight in query.items() if name in known}
    blocks = _blocks(db, number)
    postings = {dim: [] for dim in weights}
    for position, block in enumerate(checked(blocks, interval=1)):
        for some in batched(weights, WRITE_BATCH):
            for dim, entries in _read(db, number, block, some):
                postings[dim].append((position * BLOCK, entries))
    sums = CompensatedSums(len(blocks) * BLOCK)
    for dim, found in checked(postings.items(), interval=1):
        if not found:
            continue
        entries = np.frombuffer(b"".join(one for _, one in found), "<u4")
        starts = np.repeat([start for start, _ in found], [len(one) // _ENTRY_BYTES for _, one in found])
        values = (entries & 0xFFFF).astype("<u2").view("<f2").astype(np.float64)
        with np.errstate(over="ignore"):
            sums.add(starts + (entries >> 16), weights[dim] * values)
    totals = sums.totals(len(blocks) * BLOCK)
    places = np.flatnonzero(totals)
    documents = np.array(blocks, dtype=np.int64)[places // BLOCK] * BLOCK + places % BLOCK
    return documents, totals[places]


def _storable(name):
    try:
        name.encode()
    except UnicodeEncodeError:
        return False
    return True


def nonzero_scores(source, field, query):
    """(keys, scores) of the documents whose SparseKNN score is not zero, or None to read documents.

    The query has to be valid. Raises ValueError for a score that is not finite.
    """
    if "sparse-index" in index_settings.disabled:
        return None
    one = sets(source.db, source.name).get(field)
    if one is None or one.state != SERVING or not one.current:
        return None
    query = {name: float(weight) for name, weight in query.items()}
    documents, scores = _scores(source.db, one.id, query)
    if not np.isfinite(scores).all():
        raise ValueError("expected finite number")
    keys, numbers = [], []
    entries = "sparse_documents WHERE set_id=?"
    for page, found in bulk.pages(source.db, entries, (one.id,), ("key", "number")):
        keys += page
        numbers += found
    order = np.argsort(np.array(numbers, dtype=np.int64))
    places = order[np.searchsorted(np.array(numbers, dtype=np.int64), documents, sorter=order)]
    return [keys[place] for place in places.tolist()], scores


class _TooMany(Exception):
    """Reading every document costs less than testing those with the best scores one by one."""


def _ranked_keys(db, number, documents, scores, identity):
    """The keys of documents in the order of ranking.rank: highest score first, then by ID."""
    order = np.argsort(-scores, kind="stable")
    documents, descending = documents[order], -scores[order]
    end = 0
    while end < len(order):
        start, end = end, min(end + WALKED, len(order))
        end = int(np.searchsorted(descending, descending[end - 1], side="right"))
        found = {}
        for group in batched(documents[start:end].tolist(), WRITE_BATCH):
            sql = (
                f"SELECT number,key FROM sparse_documents WHERE set_id=? AND number IN ({_marks(group)})"
            )
            found.update(map(tuple, checked(db.execute(sql, (number, *group)))))
        ranked = zip(descending[start:end].tolist(), documents[start:end].tolist(), strict=True)
        yield from (
            key
            for _, _, key in sorted((score, identity(found[one]), found[one]) for score, one in ranked)
        )


def _exact_matches(source, expr, schema):
    """The keys of precisely the documents that a filter matches, or None when the index cannot tell."""
    if (keys := source._exact_matches(expr, schema)) is not None:
        return keys
    if (selected := source._exact_predicate(expr, schema)) is None:
        return None
    rows, params = selected.members()
    return set(bulk.keys(source.db, f"({rows}) AS matching WHERE 1", params))


def _tested(source, keys, expr, schema, unread):
    """Those of the `keys` whose document matches a filter; raises _TooMany beyond a budget."""
    matches = compile_filter(expr, schema, allow_ref_new=False)
    left = attributes.candidate_cap(index_settings.filter_budget, source.count)
    for key in keys:
        if not left:
            raise _TooMany
        left -= 1
        row = source.fetch([key], unread).get(key)
        if row is None or matches(row):
            yield key


def select(source, part, schema, plan):
    """The documents on the page of a SparseKNN ranking and before it, or None to read documents.

    `plan` is the query.Plan of a valid part whose filter no document can make fail. It is accounted
    for as a scan, and refused where a few candidates of the filter are read and billed instead.
    A source that only plans finds no documents, so the filter is not tested on them.
    """
    from .source import unread_vectors

    if "sparse-index" in index_settings.disabled or not source.covered:
        return None
    if attributes.needs_corpus(part) or source._many_operands(part):
        return None
    field, _, query = part["rank_by"]
    one = sets(source.db, source.name).get(field)
    if one is None or one.state != SERVING or not one.current:
        return None
    expr = part.get("filters")
    if expr is not None and source._few_candidates(part, schema) is not None:
        return None
    documents, scores = _scores(source.db, one.id, query)
    if not np.isfinite(scores).all():
        if expr is None:
            raise ValueError("expected finite number")
        return None
    unread = unread_vectors(part, schema)
    identity = int if type_of(schema.get("id")) == "uint" else str
    keys = _ranked_keys(source.db, one.id, documents, scores, identity)
    source.account_scan()
    if expr is not None:
        if (matching := _exact_matches(source, expr, schema)) is not None:
            keys = (key for key in keys if key in matching)
        else:
            keys = _tested(source, keys, expr, schema, unread)
    try:
        page = _page_keys(source, part, schema, plan, keys)
    except _TooMany:
        return None
    if page is None:
        return None
    source._planned("sparse-index")
    return [*source.fetch(page, unread).values()]


def _page_keys(source, part, schema, plan, keys):
    """The first of the ranked `keys` up to the end of the page, or None if limit.per needs too many."""
    if plan.per is None:
        return [*islice(keys, max(1, plan.offset + plan.limit))]
    taken = []

    def leading(count):
        taken.extend(islice(keys, count - len(taken)))
        return source._stubs(taken, schema)

    found = source._deepened(part, schema, leading)
    return found and [str(row["id"]) for row in found[1]]


_NUMBERED = "SELECT number,{} FROM {} WHERE set_id=?"


def _weight(entry):
    return struct.unpack("<e", struct.pack("<H", entry & 0xFFFF))[0]


def verify(store, db, name):
    """Problems with the sets of a namespace compared with its documents; see index.verify."""
    found = [one for one in sets(db, name).values() if one.current and one.state != REFUSED]
    problems = []
    for one in found:
        if one.state == BUILDING and one.cursor is None:
            continue
        expected = set()
        for row in store.documents(db, name):
            key = str(row["id"])
            if one.cursor is None or key <= one.cursor:
                expected.update((key, *item) for item in (row.get(one.field) or {}).items())
        names = dict(map(tuple, db.execute(_NUMBERED.format("dim", "sparse_dims"), (one.id,))))
        keys = dict(map(tuple, db.execute(_NUMBERED.format("key", "sparse_documents"), (one.id,))))
        rows = [
            (keys.get(block * BLOCK + (entry >> 16)), names.get(dim), _weight(entry))
            for block, dim, entries in db.execute(
                "SELECT block,dim,entries FROM sparse_postings WHERE set_id=?", (one.id,)
            )
            for entry in np.frombuffer(entries, "<u4").tolist()
        ]
        actual = set(rows)
        if len(actual) != len(rows) or actual != expected:
            wrong = sorted(map(repr, actual ^ expected))[:3]
            problems.append(f"{name}: sparse postings of {one.field} differ, e.g. {wrong}")
        if sorted(keys.values()) != sorted({key for key, _, _ in expected}):
            problems.append(f"{name}: sparse documents of {one.field} differ from the stored ones")
    return problems
