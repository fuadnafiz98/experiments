"""Plan a write against a snapshot. Persistence applies the plan atomically."""

from contextlib import suppress
from copy import deepcopy
from itertools import chain
from typing import NamedTuple

from .filters import compile_filter
from .models import auto_embed
from .schema import (
    _DENSE,
    MAX_DIMENSIONS,
    _vector_values,
    embedding_aliases,
    is_vector_type,
    normalize_id,
    type_of,
    validate_row,
    value_size,
    without_misplaced_arrays,
)

FILTER_LIMITS = {"delete_by_filter": 5_000_000, "patch_by_filter": 50_000}
BOOLEAN_FIELDS = (
    "return_affected_ids",
    "patch_by_filter_allow_partial",
    "delete_by_filter_allow_partial",
    "disable_backpressure",
)
CONDITIONS = ("upsert_condition", "patch_condition", "delete_condition")
UPSERT_FIELDS = {"upsert_rows", "upsert_columns"}
PATCH_FIELDS = {"patch_rows", "patch_columns"}
FILTER_FIELDS = {"patch_by_filter", "delete_by_filter"}


class Selection(NamedTuple):
    """What the filter operations of a write found in a snapshot read before the write lock.

    `ids` holds the matches of each operation; those of the patch include documents that the same
    request deletes.
    """

    ids: dict
    rows_remaining: bool
    queried: int


class Applied(NamedTuple):
    """The outcome of one request: what to store, what to answer, and the schema it leads to."""

    upserts: list
    deletes: list
    response: dict
    schema: dict
    selected: dict


def logical_size(row, schema, *, discounted=False):
    """The logical bytes of a row, or with `discounted` those that its write is billed for.

    A write is billed 4 bytes per dimension for a dense vector of any type, and half for other
    attributes that are not filterable.
    """
    size = discount = 0
    for name, value in row.items():
        entry = schema.get(name)
        kind = type_of(entry)
        if discounted and kind is not None and _DENSE.fullmatch(kind):
            kind = kind[: kind.rindex("]") + 1] + "f32"
        count = value_size(value, kind)
        size += count
        if (
            discounted
            and isinstance(entry, dict)
            and entry.get("filterable") is False
            and not is_vector_type(kind)
        ):
            discount += count
    return size - discount // 2


def _is_packed(column):
    """Whether a column holds its vectors as one base64 string or one flat list of numbers."""
    return isinstance(column, str) or (
        isinstance(column, list) and any(type(item) in (int, float) for item in column)
    )


def _with_unpacked_vectors(columns, size, schema):
    """The columns with one vector per ID in those that hold `size` vectors in packed form.

    Only a column of dense single vectors can be packed: the schema has to say so, except for the
    attribute `vector` of a namespace that does not have it yet.
    """
    aliases = embedding_aliases(schema)
    unpacked = {}
    for name, column in columns.items():
        kind = type_of(schema.get(aliases.get(name, name)))
        declared = _DENSE.fullmatch(kind) if kind is not None else None
        if not (declared and not declared["multi"] or kind is None and name == "vector"):
            continue
        if not _is_packed(column):
            continue
        values = _vector_values(column)
        if not size or not values or len(values) % size:
            raise ValueError(f"Packed vector column {name!r} must have one equal-length vector per ID")
        dims = len(values) // size
        if dims > MAX_DIMENSIONS or declared and dims != int(declared["dims"]):
            raise ValueError(f"Packed vector column {name!r} has {dims} dimensions per ID")
        unpacked[name] = [values[start : start + dims] for start in range(0, len(values), dims)]
    return {**columns, **unpacked}


def _documents(body, action, schema):
    row_key = f"{action}_rows"
    column_key = f"{action}_columns"
    rows = body.get(row_key, [])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{row_key} must be an array of objects")
    if column_key not in body:
        return rows
    columns = body[column_key]
    if not isinstance(columns, dict) or not isinstance(columns.get("id"), list):
        raise ValueError(f"{column_key} requires an id array")
    size = len(columns["id"])
    if action == "upsert":
        columns = _with_unpacked_vectors(columns, size, schema)
    if any(not isinstance(values, list) or len(values) != size for values in columns.values()):
        raise ValueError(f"all {column_key} arrays must have the same length")
    return chain(rows, (dict(zip(columns, values)) for values in zip(*columns.values())))


def _validate_patch(patch, schema):
    for name in patch:
        entry = schema.get(name)
        if name == "vector" or (type_of(entry) != "{}f16" and is_vector_type(type_of(entry))):
            raise ValueError(f"cannot patch vector attribute {name!r}")
        if isinstance(entry, dict) and entry.get("embed") is not None:
            raise ValueError(
                "patching embedded attributes is currently unsupported: "
                f"upsert the whole row so that embedding source {name!r} is embedded again"
            )


def apply(rows, body, schema, metric, *, embedded=None, selection=None):
    """Return the Applied outcome of one request; `rows` and `schema` are left as they are.

    `embedded` carries stats of vectors computed before the write lock; then rows that still need
    one raise Stale. With a Selection the filters are evaluated again, but only on the rows it
    names: a row that no longer matches is skipped, and one that began to match is left for the next
    request. A later row can establish the implicit vector column for the entire batch, but null and
    empty arrays establish no type. An empty array stays in its row without a type, unless this
    request gives the attribute a type other than an array.
    """
    for name in BOOLEAN_FIELDS:
        if name in body and not isinstance(body[name], bool):
            raise ValueError(f"{name} must be a boolean")
    if body.get("disable_backpressure") and (
        not body.keys() & (UPSERT_FIELDS | {"deletes"})
        or body.keys() & (PATCH_FIELDS | FILTER_FIELDS | set(CONDITIONS))
    ):
        raise ValueError("disable_backpressure requires unconditional upserts or deletes by ID")
    working_schema = deepcopy(schema)
    upsert_docs = _documents(body, "upsert", working_schema)
    patch_docs = _documents(body, "patch", working_schema)
    deletes = body.get("deletes", [])
    if not isinstance(deletes, list):
        raise ValueError("deletes must be an array")

    overlay = {}
    affected = {"upserted": {}, "patched": {}, "deleted": {}}
    read = {}
    selected = {}
    seen = set()
    response = {"status": "OK", "message": "documents committed successfully"}

    def claim(row_id):
        if row_id in seen:
            raise ValueError(f"duplicate document ID in write request: {row_id}")
        seen.add(row_id)
        return row_id

    def get(row_id):
        row = overlay[row_id] if row_id in overlay else rows.get(row_id)
        return row and without_misplaced_arrays(row, working_schema)

    def stage(row_id, row, action, patch=None):
        overlay[row_id] = row
        if patch is not None:
            affected[action].setdefault(row_id, {}).update(patch)
        else:
            affected[action][row_id] = row

    def filter_ids(operation, expr):
        if not isinstance(expr, list):
            raise ValueError(f"{operation} requires a filter expression")
        limit = FILTER_LIMITS[operation]
        predicate = compile_filter(expr, working_schema, allow_ref_new=False)
        found = []
        matching = selected[operation] = []
        if body.get(f"{operation}_allow_partial"):
            response.setdefault("rows_remaining", selection is not None and selection.rows_remaining)
        if selection is not None:
            candidates = rows.some(selection.ids[operation])
        else:
            candidates = rows.items() if isinstance(rows, dict) else rows.candidates(expr)
        for row_id, row in candidates:
            if row_id in overlay:
                with suppress(ValueError):
                    if predicate(row):
                        matching.append(row_id)
            elif predicate(row):
                if len(found) == limit:
                    if not body.get(f"{operation}_allow_partial"):
                        raise ValueError(f"{operation} can modify at most {limit} documents")
                    response["rows_remaining"] = True
                    break
                found.append(row_id)
                matching.append(row_id)
                read[row_id] = logical_size(row, schema)
        return found

    def note_read(row):
        if row["id"] not in read:
            read[row["id"]] = logical_size(row, schema)

    def condition_allows(op, current, new):
        if op not in conditions:
            return True
        note_read(current)
        return conditions[op](current, new=new)

    conditions = {}
    for name in CONDITIONS:
        expr = body.get(name)
        if expr is not None:
            if not isinstance(expr, list):
                raise ValueError(f"{name} requires a filter expression")
            conditions[name.removesuffix("_condition")] = compile_filter(expr, working_schema)

    if "delete_by_filter" in body:
        for row_id in filter_ids("delete_by_filter", body["delete_by_filter"]):
            stage(row_id, None, "deleted")

    if "patch_by_filter" in body:
        operation = body["patch_by_filter"]
        if not isinstance(operation, dict) or set(operation) != {"filters", "patch"}:
            raise ValueError("patch_by_filter requires filters and patch")
        patch = operation["patch"]
        if not isinstance(patch, dict) or "id" in patch:
            raise ValueError("patch_by_filter.patch must be an object without an id")
        _validate_patch(patch, working_schema)
        for row_id in filter_ids("patch_by_filter", operation["filters"]):
            updated = validate_row({**get(row_id), **patch}, working_schema, metric)
            stage(row_id, updated, "patched", {key: updated[key] for key in patch})

    stats = {} if embedded is None else dict(embedded)
    upsert_docs = auto_embed(upsert_docs, working_schema, stats, prepared=embedded is not None)
    if stats:
        response["performance"] = stats
    for document in upsert_docs:
        row_schema = working_schema.copy() if "upsert" in conditions else working_schema
        row = validate_row(document.copy(), row_schema, metric)
        for name, entry in row_schema.items():
            if isinstance(entry, dict) and entry.get("ann"):
                if row.get(name) is None:
                    raise ValueError(f"Upserts require indexed vector attribute {name!r}")
        row_id = claim(row["id"])
        current = get(row_id)
        if current is None or condition_allows("upsert", current, row):
            working_schema.update(row_schema)
            stage(row_id, row, "upserted")

    vector = working_schema.get("vector")
    if (
        isinstance(vector, dict)
        and vector.get("ann")
        and any(row.get("vector") is None for row in affected["upserted"].values())
    ):
        raise ValueError("Upserts require indexed vector attribute 'vector'")

    for document in patch_docs:
        row_id = claim(normalize_id(document.get("id"), working_schema))
        patch = {key: value for key, value in document.items() if key != "id"}
        _validate_patch(patch, working_schema)
        current = get(row_id)
        if current is None or row_id in affected["deleted"]:
            continue
        note_read(current)
        row_schema = working_schema.copy() if "patch" in conditions else working_schema
        row = validate_row({**current, **patch}, row_schema, metric)
        values = {key: row[key] for key in patch}
        new_values = {"id": row_id, **values}
        if condition_allows("patch", current, new_values):
            working_schema.update(row_schema)
            stage(row_id, row, "patched", values)

    for value in deletes:
        row_id = claim(normalize_id(value, working_schema))
        current = get(row_id)
        if current is not None and condition_allows("delete", current, {}):
            stage(row_id, None, "deleted")

    used = {
        "upserted": UPSERT_FIELDS,
        "patched": PATCH_FIELDS | {"patch_by_filter"},
        "deleted": {"deletes", "delete_by_filter"},
    }
    response["rows_affected"] = sum(map(len, affected.values()))
    for action, ids in affected.items():
        if used[action].intersection(body):
            response[f"rows_{action}"] = len(ids)
        if ids and body.get("return_affected_ids"):
            response[f"{action}_ids"] = list(ids)

    response["billing"] = {
        "billable_logical_bytes_written": sum(
            logical_size(values, working_schema, discounted=True)
            for action in ("upserted", "patched")
            for values in affected[action].values()
        )
        + sum(value_size(row_id, type_of(working_schema.get("id"))) for row_id in affected["deleted"])
    }
    if conditions or body.keys() & (PATCH_FIELDS | FILTER_FIELDS):
        if selection is not None:
            queried = selection.queried
        elif isinstance(rows, dict):
            queried = sum(logical_size(row, schema) for row in rows.values())
        else:
            queried = rows.queried(schema)
        response["billing"]["query"] = {
            "billable_logical_bytes_queried": queried,
            "billable_logical_bytes_returned": sum(read.values()),
        }

    final_upserts = [
        {name: value for name, value in row.items() if name in working_schema or value == []}
        for row in (row and without_misplaced_arrays(row, working_schema) for row in overlay.values())
        if row is not None
    ]
    physical_deletes = [row_id for row_id, row in overlay.items() if row is None]
    return Applied(final_upserts, physical_deletes, response, working_schema, selected)
