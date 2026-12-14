"""Evaluate a turbopuffer query body against plain documents with the reference semantics."""

from .aggregation import aggregate, group_aggregate
from .filters import matches
from .ranking import attribute_ranking, paginate, rrf, score_ranking, vector_ranking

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
    """Returns {"ranked": full candidate ranking, "page": paginated slice, ...} or aggregations."""
    candidates = [
        doc for doc in docs if body.get("filters") is None or matches(doc, body["filters"], schema)
    ]
    limit, offset, per = _limit(body)
    if "aggregate_by" in body:
        if "group_by" in body:
            groups = group_aggregate(
                candidates, body["aggregate_by"], body["group_by"], limit=limit, offset=offset
            )
            return {"aggregation_groups": groups}
        return {"aggregations": aggregate(candidates, body["aggregate_by"])}
    rank_by = body["rank_by"]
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
    page = paginate(ranked, by_id, limit, offset, per)
    return {"ranked": ranked, "page": page, "limit": limit, "offset": offset, "per": per, "order": order}


def run(docs, schema, metric, body):
    if "queries" not in body:
        return single(docs, schema, metric, body)
    legs = [single(docs, schema, metric, leg) for leg in body["queries"]]
    if "rerank_by" not in body:
        return {"results": legs}
    options = body["rerank_by"][1] if len(body["rerank_by"]) == 2 else {}
    ranked = rrf(
        [[entry[0] for entry in leg["page"]] for leg in legs],
        options.get("rank_constant", 60),
        options.get("weights"),
    )
    limit, offset, per = _limit(body)
    by_id = {doc["id"]: doc for doc in docs}
    page = paginate(ranked, by_id, limit, offset, per)
    fused = {
        "ranked": ranked,
        "page": page,
        "limit": limit,
        "offset": offset,
        "per": per,
        "order": "descending",
    }
    return {"results": [fused], "legs": legs}
