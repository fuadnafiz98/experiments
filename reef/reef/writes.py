"""Plan a write against a snapshot. Persistence applies the plan atomically."""

from copy import deepcopy
from itertools import chain

from .filters import compile_filter
from .models import auto_embed
from .schema import is_vector_type, normalize_id, type_of, validate_row

FILTER_LIMITS = {"delete_by_filter": 5_000_000, "patch_by_filter": 50_000}
BOOLEAN_FIELDS = (
    "return_affected_ids",
    "patch_by_filter_allow_partial",
    "delete_by_filter_allow_partial",
    "disable_backpressure",
)


def _documents(body, action):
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
    if any(not isinstance(values, list) or len(values) != size for values in columns.values()):
        raise ValueError(f"all {column_key} arrays must have the same length")
    return chain(rows, (dict(zip(columns, values)) for values in zip(*columns.values())))


def _validate_patch(patch, schema):
    for name in patch:
        entry = schema.get(name)
        if name == "vector" or (
            entry is not None and is_vector_type(type_of(entry)) and type_of(entry) != "{}f16"
        ):
            raise ValueError(f"cannot patch vector attribute {name!r}")
        if isinstance(entry, dict) and entry.get("embed") is not None:
            raise ValueError(f"cannot patch embedding source {name!r}")


def apply(rows, body, schema, metric):
    """Return final upserts, physical deletes, and write response for one request."""
    for name in BOOLEAN_FIELDS:
        if name in body and not isinstance(body[name], bool):
            raise ValueError(f"{name} must be a boolean")
    if body.get("disable_backpressure") and any(
        name in body
        for name in (
            "patch_rows",
            "patch_columns",
            "patch_by_filter",
            "delete_by_filter",
            "upsert_condition",
            "patch_condition",
            "delete_condition",
        )
    ):
        raise ValueError("disable_backpressure requires unconditional upserts or deletes by ID")
    working_schema = deepcopy(schema)
    upsert_docs = _documents(body, "upsert")
    patch_docs = _documents(body, "patch")
    deletes = body.get("deletes", [])
    if not isinstance(deletes, list):
        raise ValueError("deletes must be an array")

    # The overlay allows operations to see earlier writes without copying rows
    # or changing the input snapshot. None represents a staged deletion.
    overlay = {}
    affected = {"upserted": {}, "patched": {}, "deleted": {}}
    response = {"status": "OK", "message": "documents committed successfully"}

    def get(row_id):
        return overlay.get(row_id, rows.get(row_id))

    def stage(row_id, row, action):
        overlay[row_id] = row
        affected[action][row_id] = None

    def filter_ids(operation, expr):
        if not isinstance(expr, list):
            raise ValueError(f"{operation} requires a filter expression")
        limit = FILTER_LIMITS[operation]
        predicate = compile_filter(expr, working_schema)
        selected = []
        if body.get(f"{operation}_allow_partial"):
            response.setdefault("rows_remaining", False)
        for row_id in rows:
            row = get(row_id)
            if row is not None and predicate(row):
                if len(selected) == limit:
                    if not body.get(f"{operation}_allow_partial"):
                        raise ValueError(f"{operation} can modify at most {limit} documents")
                    response["rows_remaining"] = True
                    break
                selected.append(row_id)
        return selected

    def condition_allows(op, current, new):
        return op not in conditions or conditions[op](current, new=new)

    conditions = {}
    for operation in ("upsert", "patch", "delete"):
        expr = body.get(f"{operation}_condition")
        if expr is not None:
            if not isinstance(expr, list):
                raise ValueError(f"{operation}_condition requires a filter expression")
            conditions[operation] = compile_filter(expr, working_schema)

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
            stage(row_id, updated, "patched")

    stats = {}
    upsert_docs = auto_embed(upsert_docs, working_schema, stats)
    if stats:
        response["performance"] = stats
    for document in upsert_docs:
        row = validate_row(document.copy(), working_schema, metric)
        for name, entry in working_schema.items():
            if isinstance(entry, dict) and entry.get("ann"):
                if row.get(name) is None:
                    raise ValueError(f"Upserts require indexed vector attribute {name!r}")
        row_id = row["id"]
        current = get(row_id)
        if current is None or condition_allows("upsert", current, row):
            stage(row_id, row, "upserted")

    for document in patch_docs:
        row_id = normalize_id(document.get("id"), working_schema)
        patch = {key: value for key, value in document.items() if key != "id"}
        _validate_patch(patch, working_schema)
        current = get(row_id)
        if current is None or row_id in affected["deleted"]:
            continue
        row = validate_row({**current, **patch}, working_schema, metric)
        new_values = {"id": row_id, **{key: row.get(key) for key in patch}}
        if condition_allows("patch", current, new_values):
            stage(row_id, row, "patched")

    for value in deletes:
        row_id = normalize_id(value, working_schema)
        current = get(row_id)
        if current is not None and condition_allows("delete", current, {}):
            stage(row_id, None, "deleted")

    used = {
        "upserted": {"upsert_rows", "upsert_columns"},
        "patched": {"patch_rows", "patch_columns", "patch_by_filter"},
        "deleted": {"deletes", "delete_by_filter"},
    }
    response["rows_affected"] = sum(map(len, affected.values()))
    for action, ids in affected.items():
        if used[action].intersection(body):
            response[f"rows_{action}"] = len(ids)
        if ids and body.get("return_affected_ids"):
            response[f"{action}_ids"] = list(ids)

    schema.update(working_schema)
    final_upserts = [row for row in overlay.values() if row is not None]
    physical_deletes = [row_id for row_id, row in overlay.items() if row is None and row_id in rows]
    return final_upserts, physical_deletes, response
