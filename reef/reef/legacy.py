"""Translate older column-oriented HTTP requests to the same storage and query engine."""

import time

from fastapi import Depends, Response

from .layout import Codec, read_layout
from .models import declare_embedding_targets
from .query import query
from .readers import reject_invalid

BASE = "/v1/namespaces/{name}"
SCAN_WEIGHT = 1


def filters(value):
    if not isinstance(value, dict):
        return value
    clauses = []
    for field, conditions in value.items():
        if not isinstance(conditions, list):
            raise ValueError("Invalid legacy filter")
        for condition in conditions:
            if not isinstance(condition, list) or len(condition) != 2:
                raise ValueError("Invalid legacy filter condition")
            clauses.append([field, *condition])
    return ["And", clauses]


def translate(body):
    """An older request body in the current form.

    Older SDKs send null for omitted options and echo query distances in writes, so both are
    accepted.
    """
    body = {key: value for key, value in body.items() if value is not None and key != "distances"}
    if "delete_by_filter" in body:
        body["delete_by_filter"] = filters(body["delete_by_filter"])
    if "ids" in body:
        ids = body.pop("ids")
        vectors = body.pop("vectors", [])
        attributes = body.pop("attributes", {})
        if (
            not isinstance(attributes, dict)
            or not isinstance(ids, list)
            or not all(
                isinstance(col, list) and len(col) == len(ids) for col in [vectors, *attributes.values()]
            )
        ):
            raise ValueError("Expected columns of equal length")
        body["upserts"] = [
            {"id": key, "vector": vectors[i], "attributes": {k: col[i] for k, col in attributes.items()}}
            for i, key in enumerate(ids)
        ]
    if "upserts" in body:
        if not isinstance(body["upserts"], list):
            raise ValueError("upserts must be a list")
        rows, deletes = [], []
        for doc in body.pop("upserts"):
            if not isinstance(doc, dict) or "id" not in doc:
                raise ValueError("Invalid document")
            attributes = doc.get("attributes")
            if attributes is None:
                attributes = {}
            if not isinstance(attributes, dict):
                raise ValueError("Invalid document")
            if "vector" in doc and doc["vector"] is None:
                deletes.append(doc["id"])
            else:
                rows.append({**attributes, **{k: v for k, v in doc.items() if k != "attributes"}})
        if rows:
            body["upsert_rows"] = rows
        if deletes:
            body["deletes"] = deletes
    return body


def search_options(body):
    """(v2 query, include_vectors, include_attributes) of a legacy search request."""
    body = {key: value for key, value in body.items() if value is not None}
    attrs = body.get("include_attributes", False)
    include = body.get("include_vectors", False)
    if type(include) is not bool or not (
        type(attrs) is bool or (isinstance(attrs, list) and all(isinstance(a, str) for a in attrs))
    ):
        raise ValueError("Invalid legacy projection")
    rank_by = body.get("rank_by")
    if rank_by is None:
        rank_by = ["vector", "ANN", body["vector"]] if "vector" in body else ["id", "asc"]
    spec = {
        "rank_by": rank_by,
        "top_k": body.get("top_k", 10),
        "filters": filters(body.get("filters")),
        "include_attributes": True,
        "vector_encoding": body.get("vector_encoding_format", "float"),
    }
    for field in ("distance_metric", "consistency"):
        if field in body:
            spec[field] = body[field]
    return spec, include, attrs


def register(app, store, payload, run_query):
    @app.post(BASE)
    def write(name: str, body=Depends(payload)):
        start = time.monotonic()
        result = store.submit(name, declare_embedding_targets(store, name, translate(body)))
        result.setdefault("performance", {})["server_total_ms"] = round(
            (time.monotonic() - start) * 1000
        )
        return result

    @app.post(BASE + "/query")
    async def search(name: str, body=Depends(payload)):
        return await run_query(search_admitted, name, body, body)

    def search_admitted(name, body):
        with store.transaction() as db:
            info = store.info(db, name)
            Codec(read_layout(db, name), store.keys)
            spec, include, attrs = search_options(body)
            reject_invalid(store, db, info, spec, query)
            rows = list(store.documents(db, name))
        hits = query(rows, spec, info["schema"], info["metric"])["rows"]
        output = []
        for row in hits:
            item = {"id": row.pop("id")}
            if "$dist" in row:
                item["dist"] = row.pop("$dist")
            vector = row.pop("vector", None)
            if include:
                item["vector"] = vector
            if attrs:
                item["attributes"] = {
                    k: v for k, v in row.items() if v is not None and (attrs is True or k in attrs)
                }
            output.append(item)
        return output

    @app.get(BASE)
    async def export(name: str, cursor: int = 0, page_size: int = 1000):
        if not 1 <= page_size <= 10000 or cursor < 0:
            raise ValueError("Invalid page")
        return await run_query(export_admitted, name, {}, cursor, page_size, weight=SCAN_WEIGHT)

    def export_admitted(name, cursor, page_size):
        _, rows = store.snapshot(name)
        page = sorted(rows, key=lambda row: row["id"])[cursor : cursor + page_size]
        keys = {k for row in page for k in row} - {"id", "vector"}
        return {
            "ids": [r["id"] for r in page],
            "vectors": [r.get("vector") for r in page],
            "attributes": {k: [r.get(k) for r in page] for k in keys},
            "next_cursor": str(cursor + page_size) if cursor + page_size < len(rows) else None,
        }

    @app.head(BASE)
    async def head(name: str):
        return await run_query(head_admitted, name, {}, weight=SCAN_WEIGHT)

    def head_admitted(name):
        with store.transaction() as db:
            info = store.info(db, name)
            count = db.execute("SELECT count(*) FROM docs WHERE name=?", (name,)).fetchone()[0]
            first = next(store.documents(db, name), None)
        return Response(
            headers={
                "x-turbopuffer-created-at": info["created"],
                "x-turbopuffer-approx-num-vectors": str(count),
                "x-turbopuffer-dimensions": str(len(first.get("vector") or []) if first else 0),
            }
        )
