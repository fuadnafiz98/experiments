"""Evaluate a turbopuffer query body against plain documents with the reference semantics."""

from .aggregation import aggregate, group_aggregate
from .filters import matches
from .ranking import attribute_ranking, paginate, rrf, score_ranking, scores, vector_ranking

MAX_LIMIT = 10_000


def _limit(body):
    limit = body.get("limit", body.get("top_k", MAX_LIMIT))
    per = None
    if isinstance(limit, dict):
        if "per" in limit:
            per = (limit["per"]["attributes"], limit["per"]["limit"])
        limit = limit["total"]
    return limit, body.get("offset", 0), per


def single(docs, schema, metric, body):
    """Return {"ranked": full candidate ranking, "page": paginated slice, ...} or aggregations."""
    candidates = [
        doc for doc in docs if body.get("filters") is None or matches(doc, body["filters"], schema)
    ]
    limit, offset, per = _limit(body)
    if "aggregate_by" in body:
        if "group_by" in body:
            groups = group_aggregate(
                candidates, body["aggregate_by"], body["group_by"], schema, limit=limit, offset=offset
            )
            return {"aggregation_groups": groups}
        return {"aggregations": aggregate(candidates, body["aggregate_by"], schema)}
    rank_by = body["order_by"] if "order_by" in body else body["rank_by"]
    if isinstance(rank_by[0], list):
        ranked, order = attribute_ranking(candidates, schema, rank_by), "attribute"
    elif len(rank_by) == 2 and rank_by[1] in ("asc", "desc"):
        ranked, order = attribute_ranking(candidates, schema, [rank_by]), "attribute"
    elif len(rank_by) == 3 and rank_by[1] in ("ANN", "kNN"):
        ranked = vector_ranking(
            candidates, schema, rank_by[0], rank_by[2], body.get("distance_metric", metric)
        )
        order = "ascending"
    else:
        ranked, order = score_ranking(rank_by, candidates, docs, schema), "descending"
    by_id = {doc["id"]: doc for doc in candidates}
    page = paginate(ranked, by_id, schema, limit, offset, per)
    result = {
        "ranked": ranked,
        "page": page,
        "limit": limit,
        "offset": offset,
        "per": per,
        "order": order,
    }
    if "compute_attributes" in body:
        result["computed"] = {
            name: _computed(expr, candidates, docs, schema, metric)
            for name, expr in body["compute_attributes"].items()
        }
    return result


def _computed(expr, candidates, docs, schema, metric):
    """Return {id: value} of a computed attribute; without a vector the distance is None."""
    if expr[1] == "VectorDist":
        ranked = vector_ranking(candidates, schema, expr[0], expr[2], metric)
        return dict.fromkeys((doc["id"] for doc in candidates), None) | {e[0]: e[1] for e in ranked}
    return {key: score for key, (score, _) in scores(expr, candidates, docs, schema).items()}


def run(docs, schema, metric, body):
    if "queries" not in body:
        return single(docs, schema, metric, body)
    legs = [single(docs, schema, metric, leg) for leg in body["queries"]]
    if "rerank_by" not in body:
        return {"results": legs}
    return {
        "results": [fuse([[e[0] for e in leg["page"]] for leg in legs], docs, schema, body)],
        "legs": legs,
    }


def fuse(pages, docs, schema, body):
    """Return the reciprocal rank fusion of the ids that each subquery returned, in their order."""
    options = body["rerank_by"][1] if len(body["rerank_by"]) == 2 else {}
    ranked = rrf(
        pages,
        options.get("rank_constant", 60),
        options.get("weights"),
    )
    limit, offset, per = _limit(body)
    by_id = {doc["id"]: doc for doc in docs}
    page = paginate(ranked, by_id, schema, limit, offset, per)
    return {
        "ranked": ranked,
        "page": page,
        "limit": limit,
        "offset": offset,
        "per": per,
        "order": "descending",
    }
