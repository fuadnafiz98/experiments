"""Offline lexical models, plus explicitly configured self-hosted HTTP model servers."""

import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from urllib import error, request

from .query import query

HASH = "local/hash-v1"
LEXICAL = "local/lexical-v1"


class ModelUnavailable(RuntimeError):
    pass


def model_dims(model):
    if model == HASH:
        return 512
    if (
        isinstance(model, str)
        and model
        and model == os.getenv("REEF_EMBED_MODEL")
        and os.getenv("REEF_EMBED_URL")
    ):
        return int(os.environ.get("REEF_EMBED_DIMS", "512"))
    raise ValueError(f"Unknown embedding model {model!r}")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _post(task, data):
    # The URL and authorization are server-side configuration, never request fields.
    url = os.environ[f"REEF_{task}_URL"]
    headers = {"Content-Type": "application/json"}
    if token := os.getenv(f"REEF_{task}_TOKEN"):
        headers["Authorization"] = "Bearer " + token
    req = request.Request(url, data=json.dumps(data).encode(), headers=headers)
    try:
        with request.build_opener(request.ProxyHandler({}), NoRedirect).open(req, timeout=15) as resp:
            raw = resp.read(32 * 1024 * 1024 + 1)
            if len(raw) > 32 * 1024 * 1024:
                raise ModelUnavailable("Model response too large")
            return json.loads(raw)
    except (error.URLError, OSError, ValueError) as exc:
        raise ModelUnavailable("Model request failed") from exc


def _ordered(items, count, field):
    if not isinstance(items, list) or len(items) != count:
        raise ModelUnavailable("Incorrect number of model outputs")
    outputs = [None] * count
    for item in items:
        i = item.get("index") if isinstance(item, dict) else None
        if type(i) is not int or not 0 <= i < count or outputs[i] is not None or item.get(field) is None:
            raise ModelUnavailable("Invalid model result index or value")
        outputs[i] = item[field]
    return outputs


def words(text):
    return re.findall(r"[^\W_]+", text.casefold())


def _hash(tokens, dims):
    vector = [0.0] * dims
    for word in tokens:
        index = int.from_bytes(hashlib.blake2b(word.encode(), digest_size=8).digest(), "little")
        vector[index % dims] += 1
    norm = math.sqrt(sum(x * x for x in vector)) or 1
    return [x / norm for x in vector]


def _finite(x):
    return type(x) in (float, int) and -1e38 < x < 1e38


def embed(texts, model, dims, stats):
    if any(not isinstance(t, str) or not t.strip() for t in texts):
        raise ValueError("Provide nonempty text or supply a vector")
    start = time.monotonic()
    size = model_dims(model)
    if model == HASH:
        tokens = [words(text) for text in texts]
        vectors = [_hash(t, dims) for t in tokens]
        count = sum(map(len, tokens))
    else:
        if dims != size:
            raise ValueError("Model dimensions do not match the column")
        result = _post("EMBED", {"model": model, "input": texts})
        if not isinstance(result, dict):
            raise ModelUnavailable("Invalid embedding response")
        vectors = _ordered(result.get("data"), len(texts), "embedding")
        if any(not isinstance(v, list) or len(v) != dims or not all(map(_finite, v)) for v in vectors):
            raise ModelUnavailable("Invalid vector from model")
        usage = result.get("usage")
        count = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        if type(count) is not int or count < 0:
            count = sum(len(words(t)) for t in texts)
    stats["embedding_tokens"] = stats.get("embedding_tokens", 0) + count
    stats["embedding_ms"] = stats.get("embedding_ms", 0) + round(1000 * (time.monotonic() - start))
    return vectors


def auto_embed(docs, schema, stats):
    sources = [(name, field["embed"]) for name, field in schema.items() if field.get("embed")]
    if not sources:
        return docs
    rows = [doc.copy() for doc in docs]
    for name, config in sources:
        target = config["attribute"]
        pending = [row for row in rows if row.get(target) is None]
        if len(pending) > 256:
            raise ValueError("At most 256 automatic embeddings per attribute per write")
        if pending:
            vectors = embed([r.get(name) for r in pending], config["model"], config["dims"], stats)
            for row, vector in zip(pending, vectors, strict=True):
                row[target] = vector
    return rows


def _resolve(expr, schema, stats):
    if not isinstance(expr, list):
        return expr
    if len(expr) == 3 and isinstance(expr[0], str) and expr[1] in ("ANN", "kNN", "VectorDist"):
        field, op, value = expr
        if isinstance(value, list) and value and value[0] == "Embed":
            if (
                len(value) not in (2, 3)
                or len(value) == 3
                and (not isinstance(value[2], dict) or value[2].keys() - {"model"})
            ):
                raise ValueError("Expected ['Embed', text, options?]")
            config = schema.get(field, {}).get("embed") or next(
                (
                    f["embed"]
                    for f in schema.values()
                    if (f.get("embed") or {}).get("attribute") == field
                ),
                {},
            )
            target = config.get("attribute", field)
            kind = schema.get(target, {}).get("type", "")
            match = re.fullmatch(r"\[(\d+)\]f(?:16|32)", kind)
            if not match:
                raise ValueError("Embedding requires a dense float vector")
            opts = value[2] if len(value) == 3 else {}
            model = opts.get("model", config.get("model"))
            return [target, op, embed([value[1]], model, int(match[1]), stats)[0]]
        return expr
    return [_resolve(x, schema, stats) for x in expr]


def _scores(model, text, passages):
    if model == LEXICAL:
        terms = Counter(words(text))
        scores = []
        for passage in passages:
            matches = Counter(words(passage)) & terms
            scores.append(matches.total() / max(1, terms.total()))
        return scores
    if (
        not isinstance(model, str)
        or not model
        or model != os.getenv("REEF_RERANK_MODEL")
        or not os.getenv("REEF_RERANK_URL")
    ):
        raise ValueError("Unknown reranking model")
    if not passages:
        return []
    result = _post("RERANK", {"model": model, "query": text, "documents": passages})
    if not isinstance(result, dict):
        raise ModelUnavailable("Invalid reranking response")
    scores = _ordered(result.get("results"), len(passages), "relevance_score")
    if not all(map(_finite, scores)):
        raise ModelUnavailable("Invalid relevance scores")
    return scores


def search(rows, body, schema, metric):
    stats = {}
    spec = body.copy()
    multi = "queries" in spec
    parts = spec.get("queries", [spec])
    if (
        not isinstance(parts, list)
        or not 1 <= len(parts) <= 16
        or not all(isinstance(p, dict) for p in parts)
    ):
        raise ValueError("Expected one to sixteen queries")
    if multi:
        parts = spec["queries"] = [p.copy() for p in parts]
    for part in parts:
        if "rank_by" in part:
            part["rank_by"] = _resolve(part["rank_by"], schema, stats)
        computed = part.get("compute_attributes")
        if isinstance(computed, dict):
            part["compute_attributes"] = {k: _resolve(v, schema, stats) for k, v in computed.items()}
    rerank = spec.get("rerank_by")
    if not isinstance(rerank, dict):
        return query(rows, spec, schema, metric), stats
    if set(rerank) != {"model", "query", "attribute"} or not all(
        isinstance(v, str) and v for v in rerank.values()
    ):
        raise ValueError("Expected rerank_by with model, query and attribute")
    field = rerank["attribute"]
    if schema.get(field, {}).get("type") != "string":
        raise ValueError("Reranking requires a string field")
    del spec["rerank_by"]
    offset = spec.pop("offset", 0)
    limit = spec.pop("limit", 10000) if multi else 10000
    if isinstance(limit, dict) and set(limit) == {"total"}:
        limit = limit["total"]
    if (
        type(offset) is not int
        or type(limit) is not int
        or not 0 <= offset < 10000
        or not 1 <= limit <= 10000
    ):
        raise ValueError("Invalid reranking page")
    result = query(rows, spec, schema, metric)
    candidates = {}
    for page in result.get("results", [result]):
        if "rows" not in page:
            raise ValueError("Reranking requires ranked candidates")
        for hit in page["rows"]:
            candidates.setdefault(hit["id"], {}).update(hit)
    passages = {r["id"]: r.get(field) or "" for r in rows if r["id"] in candidates}
    scores = _scores(rerank["model"], rerank["query"], [passages[i] for i in candidates])
    ranked = [hit | {"$dist": score} for hit, score in zip(candidates.values(), scores, strict=True)]
    ranked.sort(key=lambda hit: -hit["$dist"])
    page = {"rows": ranked[offset : offset + limit]}
    return ({"results": [page]} if multi else page), stats
