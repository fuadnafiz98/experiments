"""Query projection, aggregation, pagination, and multi-query execution."""

import base64
import math
import re
import struct
from collections import Counter, defaultdict
from itertools import product

import numpy as np

from .filters import compile_filter
from .ranking import rank, tokenize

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
COMMON_FIELDS = {"consistency", "vector_encoding"}


def _integer(value, name, minimum, maximum):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")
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


def _parse_limit(body, schema, *, required):
    if "limit" in body and "top_k" in body:
        raise ValueError("Specify only one of limit and top_k")
    limit = body.get("limit", body.get("top_k"))
    offset = _integer(body.get("offset", 0), "offset", 0, MAX_LIMIT - 1)
    if limit is None:
        if required:
            raise ValueError("limit or top_k is required")
        return MAX_LIMIT - offset, offset, None
    per = None
    if isinstance(limit, dict):
        if set(limit) - {"total", "per"}:
            raise ValueError("Unknown limit option")
        per = limit.get("per")
        limit = limit.get("total")
    limit = _integer(limit, "limit", 1, MAX_LIMIT - offset)
    if per is not None:
        if not isinstance(per, dict) or set(per) != {"attributes", "limit"}:
            raise ValueError("limit.per requires attributes and limit")
        attributes = _attribute_list(per["attributes"], "limit.per.attributes")
        _known_attributes(attributes, schema)
        per = (attributes, _integer(per["limit"], "limit.per.limit", 1, MAX_LIMIT))
    return limit, offset, per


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
    arity = {"Count": 1, "Sum": 2, "Avg": 2, "Min": 2, "Max": 2, "ApproxPercentile": 3}
    for expr in aggregate.values():
        if (
            not isinstance(expr, list)
            or not expr
            or not isinstance(expr[0], str)
            or len(expr) != arity.get(expr[0], 0)
        ):
            raise ValueError("Invalid aggregate expression")
        if len(expr) > 1:
            if not isinstance(expr[1], str):
                raise ValueError("An aggregate attribute must be a string")
            _known_attributes([expr[1]], schema)
            field = schema.get(expr[1])
            kind = field.get("type") if isinstance(field, dict) else field
            if expr[0] in {"Sum", "Avg", "ApproxPercentile"} and kind not in {"int", "uint", "float"}:
                if expr[1] != "id" or kind is not None:
                    raise ValueError(f"{expr[0]} requires a numeric scalar attribute")
            if expr[0] in {"Min", "Max"} and isinstance(kind, str):
                if kind.startswith(("[", "sparse", "vector")) or kind == "bytes":
                    raise ValueError(f"{expr[0]} requires a non-bytes scalar attribute")
        if len(expr) == 3 and (type(expr[2]) not in (int, float) or not 0 <= expr[2] <= 1):
            raise ValueError("ApproxPercentile quantile must be a number from 0 to 1")
    return aggregate


def _aggregates(rows, spec):
    result = {}
    for label, expr in spec.items():
        operator = expr[0]
        if operator == "Count":
            result[label] = len(rows)
            continue
        values = [row[expr[1]] for row in rows if row.get(expr[1]) is not None]
        if operator in {"Sum", "Avg", "ApproxPercentile"} and any(
            type(value) not in (int, float) for value in values
        ):
            raise ValueError(f"{operator} requires a numeric scalar attribute")
        if operator == "Sum":
            result[label] = sum(values)
        elif not values:
            continue
        elif operator == "Avg":
            result[label] = sum(values) / len(values)
        elif operator == "Min":
            result[label] = min(values)
        elif operator == "Max":
            result[label] = max(values)
        elif operator == "ApproxPercentile":
            # Use the exact empirical quantile since the rows are available locally.
            position = max(0, math.ceil(len(values) * expr[2]) - 1)
            result[label] = float(sorted(values)[position])
    return result


def _group_fields(groups, schema):
    if not isinstance(groups, list) or not groups:
        raise ValueError("group_by must be a non-empty array")
    fields = []
    for group in groups:
        if isinstance(group, str):
            fields.append((group, group, False))
        elif isinstance(group, dict) and len(group) == 1:
            alias, expr = next(iter(group.items()))
            if (
                not isinstance(expr, list)
                or len(expr) != 2
                or expr[0] != "ForEachUnique"
                or not isinstance(expr[1], str)
            ):
                raise ValueError("Invalid group_by expression")
            fields.append((alias, expr[1], True))
        else:
            raise ValueError("Invalid group_by expression")
    _known_attributes([field for _, field, _ in fields], schema)
    if len({alias for alias, _, _ in fields}) != len(fields):
        raise ValueError("Group field names must be unique")
    return fields


def _group_aggregates(rows, spec, groups, offset, limit):
    grouped = defaultdict(list)
    originals = {}
    for row in rows:
        dimensions = []
        for _, name, expand in groups:
            value = row.get(name)
            if expand:
                if value is not None and not isinstance(value, list):
                    raise ValueError("ForEachUnique requires an array attribute")
                dimensions.append(
                    [None] if value is None else {_freeze(item): item for item in value}.values()
                )
            else:
                dimensions.append([value])
        for combination in product(*dimensions):
            key = tuple(_freeze(value) for value in combination)
            originals[key] = combination
            grouped[key].append(row)
    keys = sorted(grouped, key=lambda group: tuple((value is not None, value) for value in group))
    return [
        dict(zip((alias for alias, _, _ in groups), originals[key])) | _aggregates(grouped[key], spec)
        for key in keys[offset : offset + limit]
    ]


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
    _known_attributes(names, schema)
    return lambda attribute: attribute in names


def _attribute_type(name, schema):
    field = schema.get(name)
    return field.get("type") if isinstance(field, dict) else field


def _encode_vector(value, kind):
    if isinstance(value, list) and value and isinstance(value[0], list):
        return [_encode_vector(component, kind) for component in value]
    if isinstance(value, list) and all(type(component) in (int, float) for component in value):
        format_ = "b" if isinstance(kind, str) and kind.endswith("i8") else "f"
        return base64.b64encode(struct.pack(f"<{len(value)}{format_}", *value)).decode("ascii")
    return value


def _wire_value(value, kind, encoding):
    if kind == "{}f16":
        # The API serializes half-precision weights as shortest round-trip f32 decimals.
        return {key: float(str(np.float32(weight))) for key, weight in value.items()}
    if encoding == "base64" and isinstance(kind, str) and kind.endswith(("f32", "f16", "i8")):
        return _encode_vector(value, kind)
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
        if expr[0] == "Highlight":
            scores[name] = _highlight(candidates, expr, body["rank_by"], schema, metric)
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


def _single(rows, body, schema, metric, encoding):
    if not isinstance(body, dict):
        raise ValueError("Each query must be an object")
    if set(body) - QUERY_FIELDS:
        raise ValueError(f"Unsupported query option {min(set(body) - QUERY_FIELDS)!r}")
    metric = body.get("distance_metric", metric)
    if metric not in (None, "cosine_distance", "euclidean_squared"):
        raise ValueError("Invalid distance_metric")
    ranked = "rank_by" in body
    if ranked == ("aggregate_by" in body):
        raise ValueError("Specify exactly one of rank_by and aggregate_by")
    candidates = rows
    if body.get("filters") is not None:
        predicate = compile_filter(body["filters"], schema)
        candidates = [row for row in rows if predicate(row)]
    limit, offset, per = _parse_limit(body, schema, required=ranked)
    if not ranked:
        if per or set(body) & {"include_attributes", "exclude_attributes", "compute_attributes"}:
            raise ValueError("Aggregations do not accept projections or limit.per")
        spec = _aggregate_spec(body["aggregate_by"], schema)
        if "group_by" not in body:
            if offset:
                raise ValueError("Aggregation offset requires group_by")
            return {"aggregations": _aggregates(candidates, spec)}
        groups = _group_fields(body["group_by"], schema)
        if set(spec) & {alias for alias, _, _ in groups}:
            raise ValueError("Group fields and aggregation names must be distinct")
        return {"aggregation_groups": _group_aggregates(candidates, spec, groups, offset, limit)}
    if "group_by" in body:
        raise ValueError("group_by requires aggregate_by")
    select = _project_attributes(body, schema)
    output = []
    page = _page(rank(candidates, body["rank_by"], schema, metric, corpus=rows), limit, offset, per)
    computed = _computed_attributes(body, [row for row, _ in page], schema, metric, rows)
    for row, score in page:
        result = {"id": row["id"]}
        result.update(
            (name, _wire_value(value, _attribute_type(name, schema), encoding))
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


def _fragment_clauses(expr, attribute):
    if not isinstance(expr, list):
        return []
    if len(expr) >= 3 and expr[0] in (attribute, "$fragment") and isinstance(expr[2], str):
        return [expr]
    return [
        clause
        for child in expr
        if isinstance(child, list)
        for clause in _fragment_clauses(child, attribute)
    ]


def _text_offset(value, index, unit):
    if unit == "utf-16":
        return len(value[:index].encode("utf-16-le")) // 2
    if unit == "utf-8":
        return len(value[:index].encode("utf-8"))
    return index


def _highlight(candidates, expr, default_rank, schema, metric):
    if len(expr) not in (2, 3) or not isinstance(expr[1], str):
        raise ValueError("Highlight requires an attribute name and optional options")
    attribute = expr[1]
    options = expr[2] if len(expr) == 3 else {}
    if not isinstance(options, dict) or set(options) - {
        "fragment_by",
        "include_offsets",
        "fragment_limit",
        "rank_fragments_by",
    }:
        raise ValueError("Invalid Highlight options")
    _known_attributes([attribute], schema)
    field = schema[attribute]
    field = field if isinstance(field, dict) else {"type": field}
    if field.get("type") not in {"string", "[]string"}:
        raise ValueError("Highlight requires string or []string")
    config = field.get("full_text_search")
    if isinstance(config, dict) and config.get("tokenizer") == "pre_tokenized_array":
        raise ValueError("Highlight does not support pre_tokenized_array")
    fragment_by = options.get("fragment_by", "sentence")
    patterns = {
        "none": r"(?s).+",
        "word": r"[^\W_]+(?:['’][^\W_]+)*",
        "sentence": r"[^.!?\n]+(?:[.!?]+|(?=\n|$))",
        "paragraph": r"[^\n]+",
    }
    if fragment_by not in patterns:
        raise ValueError("Invalid Highlight fragment_by")
    unit = options.get("include_offsets")
    if unit not in (None, "codepoints", "utf-8", "utf-16"):
        raise ValueError("Invalid Highlight include_offsets")
    limit = _integer(options.get("fragment_limit", 3), "fragment_limit", 1, 1024)
    clauses = _fragment_clauses(options.get("rank_fragments_by", default_rank), attribute)
    if not clauses:
        raise ValueError("Highlight requires a text ranking expression for the highlighted attribute")
    output = {}
    for row in candidates:
        value = row.get(attribute)
        is_array = isinstance(value, list)
        strings = value if is_array else [value]
        fragments = []
        fragment_rows = []
        for element, string in enumerate(strings):
            if not isinstance(string, str):
                continue
            for match in re.finditer(patterns[fragment_by], string):
                fragment = match.group().strip()
                if not fragment:
                    continue
                start = match.start() + len(match.group()) - len(match.group().lstrip())
                id_ = len(fragment_rows)
                fragment_rows.append({"id": id_, "$fragment": fragment})
                fragments.append((element, string, start, fragment))
                if len(fragments) > MAX_LIMIT:
                    raise ValueError("Highlight candidate limit exceeded")
        fragment_scores = defaultdict(float)
        fragment_spans = defaultdict(set)
        for _, operator, term, *extra in clauses:
            rank_expr = ["$fragment", operator, term, *extra]
            ranked = rank(fragment_rows, rank_expr, {"$fragment": field}, metric)
            for hit, score in ranked:
                index = hit["id"]
                fragment_scores[index] += score or 0
                fragment_spans[index].update(
                    _highlight_spans(hit["$fragment"], operator, term, extra, config)
                )
        results = []
        for index in sorted(fragment_spans, key=lambda key: (-fragment_scores[key], key)):
            if not fragment_spans[index]:
                continue
            element, string, start, fragment = fragments[index]
            result = {"text": fragment}
            if is_array:
                result["array_index"] = element
            if unit:
                result["fragment_range"] = [
                    _text_offset(string, start, unit),
                    _text_offset(string, start + len(fragment), unit),
                ]
                result["match_ranges"] = [
                    [_text_offset(string, start + left, unit), _text_offset(string, start + right, unit)]
                    for left, right in sorted(fragment_spans[index])
                ]
            results.append(result)
            if len(results) >= limit:
                break
        output[row["id"]] = results
    return output


def _highlight_spans(text, operator, term, extra, config):
    options = extra[0] if extra and isinstance(extra[0], dict) else {}
    if operator == "Fuzzy":
        # Fuzzy spans produced by the same edit-distance predicate as filtering.
        predicate = compile_filter(
            ["fragment", "Fuzzy", term, *extra],
            {
                "fragment": {"type": "string", "fuzzy": True},
            },
        )
        if not predicate({"fragment": text}):
            return []
        words = list(re.finditer(r"[^\W_]+", text))
        width = max(1, len(term.split()))
        return [
            (first.start(), last.end())
            for first, last in zip(words, words[width - 1 :])
            if predicate({"fragment": text[first.start() : last.end()]})
        ]
    words = tokenize(term, config)
    prefix = words.pop() if words and options.get("last_as_prefix") else None
    pattern = (
        r"\S+"
        if isinstance(config, dict) and config.get("tokenizer") == "whitespace"
        else r"[^\W_]+(?:['’][^\W_]+)*"
    )
    spans = []
    for token in re.finditer(pattern, text):
        analyzed = tokenize(token.group(), config)
        if any(
            value in words or (prefix is not None and value.startswith(prefix)) for value in analyzed
        ):
            spans.append(token.span())
    return spans


def _fuse(results, specification, body, schema):
    if not isinstance(specification, list) or not (
        specification == ["RRF"]
        or len(specification) == 2
        and specification[0] == "RRF"
        and isinstance(specification[1], dict)
    ):
        raise ValueError("rerank_by supports reciprocal rank fusion via ['RRF']")
    if len(results) < 2 or any("rows" not in result for result in results):
        raise ValueError("RRF requires at least two ranked subqueries")
    options = specification[1] if len(specification) == 2 else {}
    if set(options) - {"rank_constant", "weights"}:
        raise ValueError("Unknown RRF option")
    constant = options.get("rank_constant", 60)
    if type(constant) is not int or constant < 1:
        raise ValueError("RRF rank_constant must be a positive integer")
    weights = options.get("weights", [1] * len(results))
    if (
        not isinstance(weights, list)
        or len(weights) != len(results)
        or any(
            type(weight) not in (int, float) or not math.isfinite(weight) or weight <= 0
            for weight in weights
        )
    ):
        raise ValueError("RRF weights require one positive number per subquery")
    scores = defaultdict(float)
    documents = {}
    for result, weight in zip(results, weights):
        for position, row in enumerate(result["rows"], 1):
            scores[row["id"]] += weight / (constant + position)
            documents.setdefault(row["id"], {}).update(row)
    limit, offset, per = _parse_limit(body, schema, required="offset" in body)
    if per:
        raise ValueError("RRF outer limit does not support limit.per")
    ordered = sorted(scores, key=lambda key: (-scores[key], type(key).__name__, key))
    return {
        "results": [
            {
                "rows": [
                    documents[key] | {"$dist": scores[key]} for key in ordered[offset : offset + limit]
                ]
            }
        ]
    }


def query(rows, body, schema, metric):
    """Evaluate one query or multiple subqueries over a single row snapshot."""
    if not isinstance(body, dict):
        raise ValueError("Query request must be an object")
    encoding = body.get("vector_encoding", "float")
    if encoding not in ("float", "base64"):
        raise ValueError("vector_encoding must be float or base64")
    consistency = body.get("consistency", {"level": "strong"})
    if not isinstance(consistency, dict) or consistency.get("level") not in {"strong", "eventual"}:
        raise ValueError("consistency.level must be strong or eventual")
    core = {name: value for name, value in body.items() if name not in COMMON_FIELDS}
    if "queries" not in core:
        return _single(rows, core, schema, metric, encoding)
    if set(core) - {"queries", "rerank_by", "limit", "top_k", "offset"}:
        raise ValueError("Multi-query options belong inside each subquery")
    queries = core["queries"]
    if not isinstance(queries, list) or not 1 <= len(queries) <= 16:
        raise ValueError("queries must contain one to sixteen subqueries")
    results = [_single(rows, item, schema, metric, encoding) for item in queries]
    if "rerank_by" in core:
        return _fuse(results, core["rerank_by"], core, schema)
    if set(core) & {"limit", "top_k", "offset"}:
        raise ValueError("An outer multi-query limit requires rerank_by")
    return {"results": results}
