"""Query projection, aggregation, pagination, and multi-query execution.

`unknown_attributes` is one dict shared with the contexts copied from this one, those of pinned
readers. A malformed filter gets its own error before that about an unknown attribute.
"""

import base64
import math
import os
import struct
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable
from contextvars import ContextVar
from fractions import Fraction
from itertools import product
from statistics import mean
from sys import float_info
from typing import NamedTuple

import numpy as np

from . import config, sparse_index
from .aggregate_expr import INTEGER_RANGES, NUMERIC, compile_expression
from .deadline import checked, guard, query_deadline
from .filters import candidate_safe, compile_filter
from .highlight import highlight
from .ranking import _bm25_query, rank
from .schema import embedding_aliases, is_vector_type, type_of, untyped_attributes
from .source import IndexedSource, ListSource, mentioned

MAX_LIMIT = 10_000
QUERY_FIELDS = {
    "rank_by",
    "filters",
    "include_attributes",
    "exclude_attributes",
    "compute_attributes",
    "distance_metric",
    "aggregate_by",
    "group_by",
    "limit",
    "top_k",
    "offset",
}
MAX_DISTANCE = "max_distance"
COMMON_FIELDS = {"consistency", "vector_encoding"}
unknown_attributes = ContextVar("reef_unknown_attributes", default=None)


class DuplicateField(ValueError):
    """A query names its ranking twice, as rank_by and as order_by (HTTP 422)."""


def accept_order_by(body):
    """Rename `order_by` to `rank_by`, of which it is an alias, in a request and its subqueries."""
    queries = body.get("queries")
    for part in [body, *(queries if isinstance(queries, list) else [])]:
        if isinstance(part, dict) and "order_by" in part:
            if "rank_by" in part:
                raise DuplicateField("duplicate field rank_by")
            part["rank_by"] = part.pop("order_by")


def rank_by_id(body):
    """Order by `id` ascending each query of a request that has neither `rank_by` nor `aggregate_by`.

    Call it after accept_order_by.
    """
    queries = body.get("queries", [body])
    for part in queries if isinstance(queries, list) else []:
        if isinstance(part, dict) and not part.keys() & {"rank_by", "aggregate_by"}:
            part["rank_by"] = ["id", "asc"]


def _integer(value, name, minimum, maximum, hint=""):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}{hint}")
    return value


def _attribute_list(value, name, *, allow_empty=False):
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be an array of attribute names")
    if not allow_empty and not value:
        raise ValueError(f"{name} requires at least one attribute")
    return value


def _known_attributes(names, schema):
    unknown = set(names) - schema.keys() - {"id"}
    if unknown:
        raise ValueError(f"Unknown attribute {min(unknown)!r}")


VECTOR_OPERATORS = ("ANN", "kNN", "VectorDist")


def _check_ranked_attributes(rank_by, schema):
    """Reject ordering by, or vector search on, an attribute the namespace does not have."""
    if not isinstance(rank_by, list) or not rank_by:
        return
    first = rank_by[0]
    if isinstance(first, list):
        names = [
            pair[0] for pair in rank_by if isinstance(pair, list) and pair and isinstance(pair[0], str)
        ]
    elif isinstance(first, str) and (
        len(rank_by) == 2
        and rank_by[1] in ("asc", "desc")
        or len(rank_by) == 3
        and rank_by[1] in VECTOR_OPERATORS
    ):
        names = [first]
    else:
        return
    _known_attributes(names, schema)
    field = schema.get(first) if len(rank_by) == 3 and rank_by[1] == "ANN" else None
    if isinstance(field, dict) and field.get("ann") is False:
        raise ValueError(f"Attribute {first!r} has ann=false: search it with kNN instead of ANN")


OFFSET_HINT = "; to read further, filter on the ranking attribute and repeat"


def _is_zero(limit):
    return type(limit) is int and limit == 0


def _parse_limit(body, schema, *, required):
    if "limit" in body and "top_k" in body:
        raise ValueError("Specify only one of limit and top_k")
    limit = body.get("limit", body.get("top_k"))
    offset = _integer(body.get("offset", 0), "offset", 0, MAX_LIMIT - 2, OFFSET_HINT)
    maximum = MAX_LIMIT - offset - bool(offset)
    if not body.keys() & {"limit", "top_k"}:
        if required:
            raise ValueError("limit or top_k is required")
        return maximum, offset, None
    per = None
    if isinstance(limit, dict):
        if "top_k" in body or set(limit) - {"total", "per"}:
            raise ValueError("Unknown limit option")
        if "per" in limit:
            per = limit["per"]
            if not isinstance(per, dict) or set(per) != {"attributes", "limit"}:
                raise ValueError("limit.per requires attributes and limit")
        limit = limit.get("total")
    if not _is_zero(limit):
        limit = _integer(limit, "limit", 1, maximum)
    if per is not None:
        attributes = _attribute_list(per["attributes"], "limit.per.attributes")
        _known_attributes(attributes, schema)
        per = (attributes, _integer(per["limit"], "limit.per.limit", 1, MAX_LIMIT))
    return limit, offset, per


def _nonzero_limit(body):
    """`body` with a limit of 0 replaced by 2.

    The index paths choose documents for a page of at least one row, so a limit of 0 is planned as
    another one, and refuses the same requests. It is two rows because the billing for one row
    depends on a switchable path ("wide-vector").
    """
    limit = body.get("limit", body.get("top_k"))
    if isinstance(limit, dict):
        return body | {"limit": limit | {"total": 2}} if _is_zero(limit.get("total")) else body
    return body | {"limit" if "limit" in body else "top_k": 2} if _is_zero(limit) else body


def _freeze(value):
    """Make array and object attribute values usable as grouping keys."""
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, dict):
        return tuple((key, _freeze(item)) for key, item in sorted(value.items()))
    return value


def _page(ranked, limit, offset, per):
    if per is None:
        return ranked[offset : offset + limit]
    names, maximum = per
    counts = Counter()
    kept = []
    for row, score in ranked:
        key = tuple(_freeze(row.get(name)) for name in names)
        if counts[key] < maximum:
            counts[key] += 1
            kept.append((row, score))
            if len(kept) >= offset + limit:
                break
    return kept[offset : offset + limit]


def _aggregate_spec(aggregate, schema):
    if not isinstance(aggregate, dict) or not 1 <= len(aggregate) <= 8:
        raise ValueError("aggregate_by must contain one to eight aggregations")
    arity = {
        "Sum": 2,
        "Avg": 2,
        "Min": 2,
        "Max": 2,
        "Distinct": 2,
        "CountDistinct": 2,
        "ApproxPercentile": 3,
    }
    spec = {}
    for label, expr in aggregate.items():
        if (
            not isinstance(expr, list)
            or not expr
            or not isinstance(expr[0], str)
            or (len(expr) not in (1, 2) if expr[0] == "Count" else len(expr) != arity.get(expr[0], 0))
        ):
            raise ValueError("Invalid aggregate expression")
        op = expr[0]
        if len(expr) == 1:
            spec[label] = op, None, None, None
            continue
        kind, get = compile_expression(expr[1], schema)
        if op in {"Sum", "Avg", "ApproxPercentile"} and kind not in NUMERIC and kind is not None:
            raise ValueError(f"{op} requires a numeric scalar attribute")
        if op in {"Min", "Max", "Distinct", "CountDistinct"} and isinstance(kind, str):
            if kind.startswith("[]") or is_vector_type(kind) or kind == "bytes":
                raise ValueError(f"{op} requires a non-bytes scalar attribute")
        quantile = expr[2] if len(expr) == 3 else None
        if op == "ApproxPercentile" and (type(quantile) not in (int, float) or not 0 <= quantile <= 1):
            raise ValueError("ApproxPercentile quantile must be a number from 0 to 1")
        spec[label] = op, get, quantile, kind
    return spec


def _fits(value, kind):
    """Return whether an integer lies inside the 64-bit range of an int or uint kind."""
    low, high = INTEGER_RANGES[kind]
    return low <= value <= high


def _aggregates(rows, spec):
    result = {}
    for label, (operator, get, quantile, kind) in spec.items():
        if get is None:
            result[label] = len(rows)
            continue
        values = [value for row in checked(rows) if (value := get(row)) is not None]
        if operator in {"Sum", "Avg", "ApproxPercentile"} and any(
            type(value) not in (int, float) for value in values
        ):
            raise ValueError(f"{operator} requires a numeric scalar attribute")
        if operator == "Count":
            result[label] = len(values)
        elif operator == "CountDistinct":
            result[label] = len(set(values))
        elif operator == "Distinct":
            result[label] = sorted(set(values))
        elif operator == "Sum":
            total = sum(values)
            if isinstance(total, float) and not math.isfinite(total):
                raise ValueError("Sum exceeds the representable float range")
            if kind in INTEGER_RANGES and not _fits(total, kind):
                raise ValueError(f"Sum exceeds the 64-bit {kind} range")
            result[label] = total
        elif not values:
            continue
        elif operator == "Avg":
            result[label] = float(mean(values))
        elif operator == "Min":
            result[label] = min(values)
        elif operator == "Max":
            result[label] = max(values)
        elif operator == "ApproxPercentile":
            position = max(0, math.ceil(len(values) * quantile) - 1)
            result[label] = float(sorted(values)[position])
    return result


def _group_fields(groups, schema):
    if not isinstance(groups, list) or not groups:
        raise ValueError("group_by must be a non-empty array")
    fields = []
    for group in groups:
        if isinstance(group, str):
            kind, get = compile_expression(group, schema)
            fields.append((group, kind, False, get))
        elif isinstance(group, dict) and len(group) == 1:
            alias, expr = next(iter(group.items()))
            expand = isinstance(expr, list) and bool(expr) and expr[0] == "ForEachUnique"
            if expand:
                if len(expr) != 2 or not isinstance(expr[1], str):
                    raise ValueError("Invalid group_by expression")
                kind, get = compile_expression(expr[1], schema)
                if kind is None or not kind.startswith("[]"):
                    raise ValueError("ForEachUnique requires an array attribute")
                kind = kind.removeprefix("[]")
            else:
                kind, get = compile_expression(expr, schema)
            fields.append((alias, kind, expand, get))
        else:
            raise ValueError("Invalid group_by expression")
    if len({alias for alias, _, _, _ in fields}) != len(fields):
        raise ValueError("Group field names must be unique")
    return fields


MAX_GROUP_COMBINATIONS = 10_000
MAX_GROUP_MEMBERSHIPS = 10_000_000


def _grouped(rows, groups):
    """({group: its rows}, {group: its values before _freeze}) of validated groups."""
    grouped = defaultdict(list)
    originals = {}
    budget = MAX_GROUP_MEMBERSHIPS
    for row in checked(rows):
        dimensions = []
        for _, _, expand, get in groups:
            value = get(row)
            if expand:
                if value is not None and not isinstance(value, list):
                    raise ValueError("ForEachUnique requires an array attribute")
                dimensions.append(
                    [None] if value is None else {_freeze(item): item for item in value}.values()
                )
            else:
                dimensions.append([value])
        count = math.prod(len(dimension) for dimension in dimensions)
        budget -= max(count - 1, 0)
        if count > MAX_GROUP_COMBINATIONS or budget < 0:
            raise ValueError("group_by expands to too many groups")
        for combination in product(*dimensions):
            key = tuple(_freeze(value) for value in combination)
            originals[key] = combination
            grouped[key].append(row)
    return grouped, originals


def _group_page(aggregates, originals, plan, encoding):
    """The answer of a grouped query: its page of the groups in `originals`, in their order.

    `aggregates` returns the aggregations of a group. `originals` holds the values of each.
    """
    keys = sorted(originals, key=lambda group: tuple((value is not None, value) for value in group))
    return {
        "aggregation_groups": [
            {
                alias: _wire_value(value, kind, encoding)
                for (alias, kind, _, _), value in zip(plan.groups, originals[key], strict=True)
            }
            | aggregates(key)
            for key in keys[plan.offset : plan.offset + plan.limit]
        ]
    }


def _project_attributes(body, schema):
    if "include_attributes" in body and "exclude_attributes" in body:
        raise ValueError("include_attributes and exclude_attributes are mutually exclusive")
    if "exclude_attributes" in body:
        exclude = set(
            _attribute_list(body["exclude_attributes"], "exclude_attributes", allow_empty=True)
        )
        return lambda attribute: attribute not in exclude
    include = body.get("include_attributes", False)
    if isinstance(include, bool):
        return lambda attribute: include
    names = set(_attribute_list(include, "include_attributes", allow_empty=True))
    _known_attributes(names - untyped_attributes(schema), schema)
    return lambda attribute: attribute in names


def _encode_vector(value):
    return base64.b64encode(struct.pack(f"<{len(value)}f", *value)).decode("ascii")


def _wire_value(value, kind, encoding):
    """A value as the API returns it.

    Half-precision weights become shortest round-trip float32 decimals, as in the API.
    """
    if value is None:
        return None
    if kind == "{}f16":
        return {key: float(str(np.float32(weight))) for key, weight in value.items()}
    if encoding == "base64" and is_vector_type(kind):
        if kind.endswith("i8") and os.getenv("REEF_LEGACY_I8") == "1":
            return base64.b64encode(struct.pack(f"<{len(value)}b", *value)).decode("ascii")
        if kind.startswith("[]"):
            return [_encode_vector(component) for component in value]
        return _encode_vector(value)
    return value


def _computed_attributes(body, candidates, schema, metric, corpus):
    compute = body.get("compute_attributes", {})
    if not isinstance(compute, dict) or len(compute) > 256:
        raise ValueError("compute_attributes must be an object with up to 256 fields")
    scores = {}
    for name, expr in compute.items():
        if name in {"id", "$dist"}:
            raise ValueError(f"Reserved computed attribute {name!r}")
        if not isinstance(expr, list) or len(expr) < 2:
            raise ValueError("Invalid computed attribute expression")
        if expr[1] == "VectorDist":
            _check_ranked_attributes(expr, schema)
        if expr[0] == "Highlight":
            scores[name] = highlight(candidates, expr, body["rank_by"], schema, metric)
        else:
            score_expr = [expr[0], "ANN", *expr[2:]] if expr[1] == "VectorDist" else expr
            scores[name] = dict.fromkeys(
                (row["id"] for row in candidates), None if expr[1] == "VectorDist" else 0.0
            )
            scores[name].update(
                (row["id"], score)
                for row, score in rank(candidates, score_expr, schema, metric, corpus=corpus)
                if score is not None
            )
    return scores


class Plan(NamedTuple):
    """The page and output of one query part: a projection, or aggregations and optional groups."""

    limit: int
    offset: int
    per: tuple | None
    select: Callable | None = None
    spec: dict | None = None
    groups: list | None = None


def _plan(body, schema, ranked):
    """Validate the options of a query part that shape its output; reads no documents."""
    limit, offset, per = _parse_limit(body, schema, required=ranked)
    if ranked:
        if "group_by" in body:
            raise ValueError("group_by requires aggregate_by")
        return Plan(limit, offset, per, select=_project_attributes(body, schema))
    if per or set(body) & {"include_attributes", "exclude_attributes", "compute_attributes"}:
        raise ValueError("Aggregations do not accept projections or limit.per")
    spec = _aggregate_spec(body["aggregate_by"], schema)
    if "group_by" not in body:
        if "offset" in body:
            raise ValueError("Aggregation offset requires group_by")
        return Plan(limit, offset, per, spec=spec)
    groups = _group_fields(body["group_by"], schema)
    if set(spec) & {alias for alias, _, _, _ in groups}:
        raise ValueError("Group fields and aggregation names must be distinct")
    return Plan(limit, offset, per, spec=spec, groups=groups)


def _index_counts(source, body, schema, plan, encoding):
    """The answer to row counts and distinct counts, in total or per group, if the index holds it."""
    if all(get is None for _, get, _, _ in plan.spec.values()):
        if plan.groups is None:
            matches = source.count_matches(body, schema)
            return None if matches is None else {"aggregations": dict.fromkeys(plan.spec, matches)}
        if len(plan.groups) == 1 and body.get("filters") is None:
            (group,) = body["group_by"]
            field = group if isinstance(group, str) else next(iter(group.values()))
            counts = source.count_values(field, schema) if isinstance(field, str) else None
            if counts is not None:
                values = {(value,): (value,) for value in counts}
                return _group_page(
                    lambda key: dict.fromkeys(plan.spec, counts[key[0]]), values, plan, encoding
                )
    if (found := source.count_groups(body, schema)) is None:
        return None
    counted, rows = found
    if plan.groups is None:
        return {"aggregations": counted[()]}
    others, originals = _grouped(rows, plan.groups)
    return _group_page(
        lambda key: counted[key] if key in counted else _aggregates(others[key], plan.spec),
        originals | {key: key for key in counted},
        plan,
        encoding,
    )


def _filter_attributes(expr):
    """Every attribute that a filter tests, in the order of the filter, which need not be valid."""
    pending = [expr]
    while pending:
        node = pending.pop()
        if not isinstance(node, (list, tuple)):
            continue
        if len(node) > 2:
            if isinstance(node[0], str):
                yield node[0]
        elif len(node) == 2 and node[0] == "Not":
            pending.append(node[1])
        elif len(node) == 2 and isinstance(node[1], (list, tuple)):
            pending.extend(reversed(node[1]))


MAX_LISTED_ATTRIBUTES = 50


def _check_filter_attributes(expr, schema):
    """Reject a filter on an attribute that the namespace does not have."""
    known = schema.keys() | untyped_attributes(schema) | {"id"}
    accepted = known | embedding_aliases(schema).keys()
    unknown = next((name for name in _filter_attributes(expr) if name not in accepted), None)
    if unknown is not None:
        compile_filter(expr, allow_ref_new=False)
        listed = sorted(known)
        if len(listed) > MAX_LISTED_ATTRIBUTES:
            listed[MAX_LISTED_ATTRIBUTES:] = ["..."]
        raise ValueError(
            f"Unknown attribute {unknown!r} in filters; known attributes: {', '.join(listed)}"
        )


def _parse_max_distance(body):
    """The largest distance that a row of a vector search may have, or None without such a limit."""
    if MAX_DISTANCE not in body:
        return None
    rank_by = body.get("rank_by")
    if not isinstance(rank_by, list) or len(rank_by) != 3 or rank_by[1] not in ("ANN", "kNN"):
        raise ValueError(f"{MAX_DISTANCE} requires a rank_by with ANN or kNN")
    value = body[MAX_DISTANCE]
    if type(value) not in (int, float) or not -float_info.max <= value <= float_info.max:
        raise ValueError(f"{MAX_DISTANCE} must be a finite number")
    return value


def _note_unknown_attributes(expr, schema):
    """Add the attributes of a validated filter that the schema lacks to `unknown_attributes`."""
    noted = unknown_attributes.get()
    if noted is not None:
        known = schema.keys() | untyped_attributes(schema) | {"id"}
        noted.update(dict.fromkeys(name for name in _filter_attributes(expr) if name not in known))


class _Prepared(NamedTuple):
    """One query part after every check that needs no document."""

    body: dict
    metric: str | None
    max_distance: float | None
    predicate: Callable | None
    plan: Plan | None


FORMULAS = {"Sum", "Max", "Product", "Dist", "Saturate", "Decay", "Attribute"}


def _is_bm25(rank_by):
    """Whether a ranking with a string in front is one BM25 leaf."""
    return len(rank_by) in (3, 4) and rank_by[1] == "BM25" and rank_by[0] not in FORMULAS


def _is_sparse(rank_by):
    """Whether a ranking is one SparseKNN leaf."""
    return (
        isinstance(rank_by, list)
        and len(rank_by) == 3
        and isinstance(rank_by[0], str)
        and rank_by[1] == "SparseKNN"
        and rank_by[0] not in FORMULAS
    )


def _check_ranking(rank_by, schema, metric):
    """Raise the error that a sort, a vector search or one leaf gives whatever the documents.

    A score formula is left to the ranking, because an error that a document causes in one clause
    comes before the error of the next clause.
    """
    if not isinstance(rank_by, list) or not rank_by or not isinstance(rank_by[0], str):
        rank([], rank_by, schema, metric)
    elif rank_by[1:] in (["asc"], ["desc"]) or rank_by[1:2] in (["ANN"], ["kNN"]):
        rank([], rank_by, schema, metric)
    elif _is_sparse(rank_by):
        rank([], rank_by, schema, metric)
    elif _is_bm25(rank_by):
        field, _, query, *options = rank_by
        _bm25_query(field, query, schema, *options)


def _prepare(body, schema, metric):
    """The _Prepared form of a query part, or the error that comes before any a document causes.

    Errors come in this order: the filter's own, one that a document causes in the filter, those of
    the plan, then those of the ranking. If a document can make the filter fail, the later ones are
    left until the documents are read.
    """
    if not isinstance(body, dict):
        raise ValueError("Each query must be an object")
    fields = QUERY_FIELDS | {MAX_DISTANCE} if "max-distance" in config.extensions else QUERY_FIELDS
    if set(body) - fields:
        raise ValueError(f"Unsupported query option {min(set(body) - fields)!r}")
    metric = body.get("distance_metric", metric)
    if metric not in (None, "cosine_distance", "euclidean_squared"):
        raise ValueError("Invalid distance_metric")
    ranked = "rank_by" in body
    if ranked == ("aggregate_by" in body):
        raise ValueError("Specify exactly one of rank_by and aggregate_by")
    if ranked and body["rank_by"] is None:
        raise ValueError("rank_by must be an array")
    if ranked:
        _check_ranked_attributes(body["rank_by"], schema)
    max_distance = _parse_max_distance(body)
    predicate = plan = None
    filters = body.get("filters")
    if filters is not None:
        if "strict-filters" in config.extensions:
            _check_filter_attributes(filters, schema)
        predicate = compile_filter(filters, schema, allow_ref_new=False)
        _note_unknown_attributes(filters, schema)
    if filters is None or candidate_safe(filters, schema):
        plan = _plan(body, schema, ranked)
        if ranked:
            _check_ranking(body["rank_by"], schema, metric)
    return _Prepared(body, metric, max_distance, predicate, plan)


def _cannot_fail(prepared):
    """Whether no document can make a query part fail.

    This holds for sorts, for one BM25 leaf without parameters, as large ones overflow for some
    texts, and for plain counts.
    """
    body, plan = prepared.body, prepared.plan
    if plan is None or "compute_attributes" in body:
        return False
    if plan.spec is not None:
        plain = all(isinstance(group, str) for group in body.get("group_by", []))
        return plain and all(get is None for _, get, _, _ in plan.spec.values())
    first, *rest = body["rank_by"]
    if isinstance(first, list) or rest in (["asc"], ["desc"]):
        return True
    return isinstance(first, str) and len(rest) == 2 and _is_bm25(body["rank_by"])


def _single(source, prepared, schema, encoding):
    """The answer of a query part."""
    body, metric, max_distance, predicate, plan = prepared
    ranked = "rank_by" in body
    if plan is not None and plan.spec is not None and isinstance(source, IndexedSource):
        if (counted := _index_counts(source, body, schema, plan, encoding)) is not None:
            return counted
    rows = None
    if ranked and plan is not None and isinstance(source, IndexedSource) and _is_sparse(body["rank_by"]):
        rows = corpus = sparse_index.select(source, body, schema, plan)
    if rows is None:
        rows, corpus = source.select(_nonzero_limit(body) if ranked else body, schema, metric)
    if predicate is None:
        candidates = rows
    elif isinstance(source, IndexedSource):
        candidates = source.passing(rows, body["filters"], predicate)
    else:
        candidates = [row for row in rows if predicate(row)]
    plan = plan or _plan(body, schema, ranked)
    limit, offset, per, select, spec, groups = plan
    if spec is not None:
        if groups is None:
            return {"aggregations": _aggregates(candidates, spec)}
        grouped, originals = _grouped(candidates, groups)
        return _group_page(lambda key: _aggregates(grouped[key], spec), originals, plan, encoding)
    output = []
    ordered = rank(candidates, body["rank_by"], schema, metric, corpus=corpus)
    if max_distance is not None:
        del ordered[bisect_right(ordered, max_distance, key=lambda pair: pair[1]) :]
    page = _page(ordered, limit, offset, per)
    rows = [row for row, _ in page]
    if isinstance(source, IndexedSource):
        named = mentioned(body) if "compute_attributes" in body else ()
        if any(map(select, untyped_attributes(schema))):
            found = source.lookup([row["id"] for row in rows])
            rows = [found[row["id"]] for row in rows]
        else:
            rows = source.complete(rows, lambda name: name in named or select(name))
    computed = _computed_attributes(body, rows, schema, metric, corpus)
    for row, (_, score) in zip(rows, page, strict=True):
        result = {"id": row["id"]}
        result.update(
            (name, _wire_value(value, type_of(schema.get(name)), encoding))
            for name, value in row.items()
            if name != "id" and value is not None and select(name)
        )
        if score is not None:
            result["$dist"] = score
        result.update(
            (name, values[row["id"]]) for name, values in computed.items() if row["id"] in values
        )
        output.append(result)
    return {"rows": output}


def _fusion(specification, ranked):
    """(rank constant, weights) of a rank fusion; `ranked` tells of each subquery whether it has rows."""
    if not isinstance(specification, list) or not (
        specification == ["RRF"]
        or len(specification) == 2
        and specification[0] == "RRF"
        and isinstance(specification[1], dict)
    ):
        raise ValueError("rerank_by supports reciprocal rank fusion via ['RRF']")
    if len(ranked) < 2 or not all(ranked):
        raise ValueError("RRF requires at least two ranked subqueries")
    options = specification[1] if len(specification) == 2 else {}
    if set(options) - {"rank_constant", "weights"}:
        raise ValueError("Unknown RRF option")
    constant = options.get("rank_constant", 60)
    if type(constant) is not int or constant < 1:
        raise ValueError("RRF rank_constant must be a positive integer")
    weights = options.get("weights", [1] * len(ranked))
    if (
        not isinstance(weights, list)
        or len(weights) != len(ranked)
        or any(
            type(weight) not in (int, float) or not 0 < weight <= float_info.max for weight in weights
        )
    ):
        raise ValueError("RRF weights require one positive number per subquery")
    return constant, weights


def _exact_order(scores, parts):
    """Return the keys of `scores`, highest exact sum of `parts` first, then by ascending key.

    `parts` holds (numerator, denominator) pairs. Only neighbours whose rounded `scores` are too close
    to tell them apart are compared as fractions: each score is within a relative 2^-51 of the sum.
    """

    def exact(key):
        return -sum(Fraction(*part) for part in parts[key]), type(key).__name__, key

    exact = guard(exact)
    groups = []
    previous = math.inf
    for key in sorted(scores, key=scores.get, reverse=True):
        if not math.isclose(scores[key], previous, rel_tol=2**-50, abs_tol=2**-1060):
            groups.append([])
        groups[-1].append(key)
        previous = scores[key]
    return [key for group in groups for key in (sorted(group, key=exact) if group[1:] else group)]


def _fuse(source, results, constant, weights, body, schema):
    """Merge ranked results by reciprocal rank fusion.

    The parts of a score are rounded once, after adding all of them, so that the order of the
    subqueries changes no score. Documents are in the order of their exact scores, so the rounded
    score of a row can be a last bit above that of the row before it.
    """
    parts = defaultdict(list)
    documents = {}
    for result, weight in zip(results, weights):
        numerator, denominator = weight.as_integer_ratio()
        for position, row in enumerate(result["rows"], 1):
            parts[row["id"]].append((numerator, denominator * (constant + position)))
            documents.setdefault(row["id"], {}).update(row)
    try:
        scores = {key: math.fsum(a / b for a, b in pairs) for key, pairs in parts.items()}
        finite = all(map(math.isfinite, scores.values()))
    except OverflowError:
        finite = False
    if not finite:
        raise ValueError("RRF score exceeds the representable float range")
    limit, offset, per = _parse_limit(body, schema, required="offset" in body)
    ordered = _exact_order(scores, parts)
    originals = source.lookup(ordered)
    page = _page([(originals[key], scores[key]) for key in ordered], limit, offset, per)
    return {"results": [{"rows": [documents[row["id"]] | {"$dist": score} for row, score in page]}]}


def query(rows, body, schema, metric):
    """Evaluate one query or multiple subqueries over a single row snapshot.

    Runs under the REEF_QUERY_TIMEOUT_SECONDS deadline (or the caller's, if earlier).
    """
    with query_deadline():
        return _query(rows, body, schema, metric)


def _query(rows, body, schema, metric):
    """Validate and run a query request; see ``query``.

    The errors of a subquery come after those that a document causes in an earlier one, so parts are
    checked before reading only up to the first in which a document can fail.
    """
    source = ListSource(rows) if isinstance(rows, list) else rows
    if not isinstance(body, dict):
        raise ValueError("Query request must be an object")
    encoding = body.get("vector_encoding", "float")
    if encoding not in ("float", "base64"):
        raise ValueError("vector_encoding must be float or base64")
    consistency = body.get("consistency", {"level": "strong"})
    if not isinstance(consistency, dict) or consistency.get("level") not in ("strong", "eventual"):
        raise ValueError("consistency.level must be strong or eventual")
    options = {"level", "max_staleness_seconds"} if consistency["level"] == "eventual" else {"level"}
    if consistency.keys() - options:
        raise ValueError("Invalid consistency option")
    if "max_staleness_seconds" in consistency:
        _integer(consistency["max_staleness_seconds"], "consistency.max_staleness_seconds", 1, 3600)
    core = {name: value for name, value in body.items() if name not in COMMON_FIELDS}
    if "queries" not in core:
        return _single(source, _prepare(core, schema, metric), schema, encoding)
    if set(core) - {"queries", "rerank_by", "limit", "top_k", "offset"}:
        raise ValueError("Multi-query options belong inside each subquery")
    queries = core["queries"]
    if not isinstance(queries, list) or not 1 <= len(queries) <= 16:
        raise ValueError("queries must contain one to sixteen subqueries")
    prepared = []
    for item in queries:
        prepared.append(_prepare(item, schema, metric))
        if not _cannot_fail(prepared[-1]):
            break
    else:
        _outer(core, queries)
    results = [_single(source, part, schema, encoding) for part in prepared]
    for item in queries[len(prepared) :]:
        results.append(_single(source, _prepare(item, schema, metric), schema, encoding))
    if (fusion := _outer(core, queries)) is not None:
        return _fuse(source, results, *fusion, core, schema)
    return {"results": results}


def _outer(core, queries):
    """What _fusion returns for the options beside valid `queries`, or None without a fusion."""
    if "rerank_by" in core:
        return _fusion(core["rerank_by"], ["rank_by" in part for part in queries])
    if set(core) & {"limit", "top_k", "offset"}:
        raise ValueError("An outer multi-query limit requires rerank_by")
    return None


def _attribute_type(name, schema):
    spec = schema.get(name, {})
    return spec.get("type") if isinstance(spec, dict) else spec
