"""Offline lexical models, plus explicitly configured self-hosted HTTP model servers."""

import hashlib
import json
import math
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from urllib import error, request

from .deadline import query_deadline
from .query import MAX_LIMIT, _attribute_type, _page, _parse_limit, _project_attributes, query
from .schema import embedding_aliases
from .source import ListSource

HASH = "local/hash-v1"
LEXICAL = "local/lexical-v1"


class ModelUnavailable(RuntimeError):
    pass


class ModelRateLimited(ModelUnavailable):
    def __init__(self, retry_after):
        super().__init__("Model provider rate limited the request, retry shortly")
        self.retry_after = retry_after


def _embedding_config(model):
    if not isinstance(model, str) or not model:
        raise ValueError(f"Unknown embedding model {model!r}")
    if os.getenv("REEF_EMBED_URL"):
        models = json.loads(os.getenv("REEF_EMBED_MODELS", "{}"))
        if not isinstance(models, dict):
            raise ValueError("REEF_EMBED_MODELS must be a JSON object")
        if model in models:
            config = models[model]
            if not isinstance(config, dict):
                raise ValueError(f"Invalid configuration for embedding model {model!r}")
            return config
        if model == os.getenv("REEF_EMBED_MODEL"):
            return {"default_dims": int(os.getenv("REEF_EMBED_DIMS", "512")), "default_dtype": "f32"}
    raise ValueError(f"Unknown embedding model {model!r}")


def model_dims(model):
    return 512 if model == HASH else _embedding_config(model).get("default_dims")


def model_dtype(model):
    return "f32" if model == HASH else _embedding_config(model).get("default_dtype", "f16")


def validate_model_shape(model, dims, dtype):
    minimum = 8 if model == HASH else 1
    if type(dims) is not int or not minimum <= dims <= 10752 or dtype not in ("f16", "f32"):
        raise ValueError(f"Embedding requires {minimum} to 10752 dimensions and f16 or f32 precision")
    if model == HASH:
        return
    config = _embedding_config(model)
    if dims not in config.get("dims", [config.get("default_dims")]):
        raise ValueError(f"Model {model} does not support {dims} dimensions")
    if dtype not in config.get("dtypes", [config.get("default_dtype", "f16")]):
        raise ValueError(f"Model {model} does not support {dtype} precision")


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
    except error.HTTPError as exc:
        if exc.code == 429:
            retry_after = exc.headers.get("Retry-After", "")
            if not (retry_after.isascii() and retry_after.isdecimal() and len(retry_after) <= 10):
                retry_after = None
            raise ModelRateLimited(retry_after) from exc
        raise ModelUnavailable("Model request failed") from exc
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


def _positive_integer(value, name):
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _estimated_tokens(text):
    return (len(text.encode()) + 3) // 4


def _embedding_batches(texts, max_inputs, max_tokens):
    batch = []
    tokens = 0
    for text in texts:
        cost = _estimated_tokens(text)
        if batch and (len(batch) == max_inputs or tokens + cost > max_tokens):
            yield batch
            batch, tokens = [], 0
        batch.append(text)
        tokens += cost
    if batch:
        yield batch


def _remote_embeddings(texts, model, dims, dtype, document):
    validate_model_shape(model, dims, dtype)
    config = _embedding_config(model)
    template = config.get("document_template" if document else "query_template", {})
    prefix = template.get("prefix", "")
    prefix_tokens = template.get("tokens", 0)
    if not isinstance(prefix, str) or type(prefix_tokens) is not int or prefix_tokens < 0:
        raise ValueError("Invalid embedding prompt template")
    input_bytes = _positive_integer(config.get("max_input_bytes", 131072), "max_input_bytes")
    if len(prefix.encode()) >= input_bytes:
        raise ValueError("Embedding prompt prefix must be smaller than max_input_bytes")
    max_inputs = min(
        2048, _positive_integer(int(os.getenv("REEF_EMBED_MAX_INPUTS", "2048")), "max inputs")
    )
    max_tokens = config.get("max_batch_tokens")
    max_tokens = math.inf if max_tokens is None else _positive_integer(max_tokens, "max_batch_tokens")
    concurrency = _positive_integer(
        int(os.getenv("REEF_EMBED_CONCURRENCY", "10")), "embedding concurrency"
    )
    inputs = [(prefix + text).encode()[:input_bytes].decode(errors="ignore") for text in texts]
    batches = list(_embedding_batches(inputs, max_inputs, max_tokens))

    def request_batch(batch):
        result = _post(
            "EMBED",
            {
                "model": config.get("alias", model),
                "input": batch,
                "dimensions": dims,
                "encoding_format": "float",
            },
        )
        if not isinstance(result, dict):
            raise ModelUnavailable("Invalid embedding response")
        vectors = _ordered(result.get("data"), len(batch), "embedding")
        if any(
            not isinstance(vector, list)
            or len(vector) != dims
            or any(not _finite(value) or dtype == "f16" and abs(value) > 65504 for value in vector)
            for vector in vectors
        ):
            raise ModelUnavailable("Invalid vector from model")
        usage = result.get("usage")
        count = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        if type(count) is not int or count < 0:
            count = sum(map(_estimated_tokens, batch))
        return vectors, max(0, count - prefix_tokens * len(batch))

    if len(batches) > 1 and concurrency > 1:
        with ThreadPoolExecutor(max_workers=min(len(batches), concurrency)) as pool:
            results = list(pool.map(request_batch, batches))
    else:
        results = list(map(request_batch, batches))
    return [vector for vectors, _ in results for vector in vectors], sum(count for _, count in results)


def _check_texts(texts):
    if any(not isinstance(text, str) or not text.strip() for text in texts):
        raise ValueError("Provide nonempty text or supply a vector")


def embed(texts, model, dims, stats, *, dtype="f32", document=False):
    _check_texts(texts)
    start = time.monotonic()
    if model == HASH:
        tokens = [words(text) for text in texts]
        vectors = [_hash(t, dims) for t in tokens]
        count = sum(map(len, tokens))
    else:
        vectors, count = _remote_embeddings(texts, model, dims, dtype, document)
    stats["embedding_tokens"] = stats.get("embedding_tokens", 0) + count
    stats["embedding_ms"] = stats.get("embedding_ms", 0) + round(1000 * (time.monotonic() - start))
    return vectors


class Stale(Exception):
    """A prepared write no longer matches the namespace's embedding sources."""


def embed_sources(schema):
    return [(name, field["embed"]) for name, field in schema.items() if field.get("embed")]


def auto_embed(docs, schema, stats, *, prepared=False):
    sources = embed_sources(schema)
    if not sources:
        return docs
    rows = [doc.copy() for doc in docs]
    max_rows = _positive_integer(int(os.getenv("REEF_EMBED_MAX_BATCH_SIZE", "256")), "max batch size")
    batches = []
    for name, config in sources:
        target = config["attribute"]
        if target == f"embed_{name}":
            alias = f"$embed_{name}"
            for row in rows:
                if alias in row:
                    if target in row:
                        raise ValueError(f"Specify only one of {target} and {alias}")
                    row[target] = row.pop(alias)
        pending = [row for row in rows if row.get(target) is None]
        if pending and prepared:
            raise Stale
        if len(pending) > max_rows:
            raise ValueError(f"At most {max_rows} automatic embeddings per attribute per write")
        if pending:
            texts = [row.get(name) for row in pending]
            _check_texts(texts)
            batches.append((target, config, pending, texts))
    for target, config, pending, texts in batches:
        vectors = embed(
            texts,
            config["model"],
            config["dims"],
            stats,
            dtype=config.get("dtype", "f32"),
            document=True,
        )
        for row, vector in zip(pending, vectors, strict=True):
            row[target] = vector
    return rows


# Distinct texts one query may send to an external embedding provider.
MAX_PROVIDER_EMBEDDINGS_PER_QUERY = 16


@dataclass(frozen=True)
class EmbedRequest:
    """A query-time ['Embed', text] expression, resolved to a vector after validation."""

    model: str
    dims: int
    dtype: str
    text: str


def _resolve(expr, schema, aliases, requests):
    """Map aliases and replace each Embed expression with an EmbedRequest, calling no model."""
    if not isinstance(expr, list):
        return expr
    if len(expr) == 3 and isinstance(expr[0], str) and expr[1] in ("ANN", "kNN", "VectorDist"):
        field, op, value = expr
        field = aliases.get(field, field)
        if isinstance(value, list) and value and value[0] == "Embed":
            if (
                len(value) not in (2, 3)
                or len(value) == 3
                and (not isinstance(value[2], dict) or value[2].keys() - {"model"})
            ):
                raise ValueError("Expected ['Embed', text, options?]")
            source = schema.get(field)
            config = (source.get("embed") or {}) if isinstance(source, dict) else {}
            target = config.get("attribute", field)
            kind = _attribute_type(target, schema)
            match = re.fullmatch(r"\[(\d+)\](f16|f32)", kind or "")
            if not match:
                raise ValueError("Embedding requires a dense float vector")
            opts = value[2] if len(value) == 3 else {}
            model = opts.get("model", config.get("model"))
            if not isinstance(model, str) or not model:
                raise ValueError("Embed requires a model when ranking a vector attribute directly")
            text = value[1]
            _check_texts([text])
            dims, dtype = int(match[1]), match[2]
            if model != HASH:
                validate_model_shape(model, dims, dtype)
            request = EmbedRequest(model, dims, dtype, text)
            requests.setdefault(request, None)
            return [target, op, request]
        return [field, op, value]
    return [_resolve(child, schema, aliases, requests) for child in expr]


def _substitute(expr, vectors):
    """Replace EmbedRequest placeholders in a resolved expression with vectors."""
    if isinstance(expr, EmbedRequest):
        return vectors[expr]
    if isinstance(expr, list):
        return [_substitute(child, vectors) for child in expr]
    return expr


def _with_vectors(spec, multi, vectors):
    """Return a copy of the query with every EmbedRequest replaced by its vector."""
    parts = spec["queries"] if multi else [spec]
    filled = []
    for part in parts:
        part = dict(part)
        if "rank_by" in part:
            part["rank_by"] = _substitute(part["rank_by"], vectors)
        if isinstance(part.get("compute_attributes"), dict):
            part["compute_attributes"] = {
                name: _substitute(expr, vectors) for name, expr in part["compute_attributes"].items()
            }
        filled.append(part)
    return spec | {"queries": filled} if multi else filled[0]


def _embed_requests(requests, stats):
    """Embed the requested texts with one model call per model, size and precision."""
    remote = sum(request.model != HASH for request in requests)
    if remote > MAX_PROVIDER_EMBEDDINGS_PER_QUERY:
        raise ValueError(
            f"A query can embed at most {MAX_PROVIDER_EMBEDDINGS_PER_QUERY} distinct texts "
            "with an external model"
        )
    groups = {}
    for request in requests:
        groups.setdefault((request.model, request.dims, request.dtype), []).append(request)
    vectors = {}
    for (model, dims, dtype), group in groups.items():
        embedded = embed([request.text for request in group], model, dims, stats, dtype=dtype)
        vectors.update(zip(group, embedded, strict=True))
    return vectors


def _check_rerank_model(model):
    """Raise ValueError unless the reranking model is local or the configured external one."""
    if model == LEXICAL:
        return
    if (
        not isinstance(model, str)
        or not model
        or model != os.getenv("REEF_RERANK_MODEL")
        or not os.getenv("REEF_RERANK_URL")
    ):
        raise ValueError("Unknown reranking model")


def _scores(model, text, passages):
    if model == LEXICAL:
        terms = Counter(words(text))
        # Like hosted reranking, count the query once per candidate plus each candidate.
        count = len(passages) * terms.total()
        scores = []
        for passage in passages:
            tokens = Counter(words(passage))
            count += tokens.total()
            matches = tokens & terms
            scores.append(matches.total() / max(1, terms.total()))
        return scores, count
    _check_rerank_model(model)
    if not passages:
        return [], 0
    result = _post("RERANK", {"model": model, "query": text, "documents": passages})
    if not isinstance(result, dict):
        raise ModelUnavailable("Invalid reranking response")
    scores = _ordered(result.get("results"), len(passages), "relevance_score")
    if not all(map(_finite, scores)):
        raise ModelUnavailable("Invalid relevance scores")
    usage = result.get("usage")
    reported = (
        (usage.get(field) for field in ("total_tokens", "input_tokens", "prompt_tokens"))
        if isinstance(usage, dict)
        else ()
    )
    count = next((value for value in reported if type(value) is int and value >= 0), None)
    if count is None:
        # Match the byte-based token estimate used when embedding providers omit usage.
        count = len(passages) * _estimated_tokens(text) + sum(map(_estimated_tokens, passages))
    return scores, count


def _legacy_projections(part, aliases):
    requested = {}
    include = part.get("include_attributes")
    if isinstance(include, list):
        requested = {
            name: (aliases[name], aliases[name] not in include)
            for name in include
            if isinstance(name, str) and name in aliases
        }
        part["include_attributes"] = [
            requested[name][0] if isinstance(name, str) and name in requested else name
            for name in include
        ]
    return requested


def _restore_projections(result, projections):
    for page, requested in zip(result.get("results", [result]), projections, strict=True):
        for hit in page.get("rows", []):
            for alias, (target, rename) in requested.items():
                if target in hit:
                    hit[alias] = hit.pop(target) if rename else hit[target]


def _rerank_options(rerank, parts, schema):
    if set(rerank) != {"model", "query", "attribute"} or not all(
        isinstance(value, str) and value.strip() for value in rerank.values()
    ):
        raise ValueError("Expected rerank_by with model, query and attribute")
    _check_rerank_model(rerank["model"])
    field = rerank["attribute"]
    if _attribute_type(field, schema) != "string":
        raise ValueError("Reranking requires a stored string field")
    definitions = {}
    for part in parts:
        if "aggregate_by" in part:
            raise ValueError("Reranking requires ranked candidates")
        if part.keys() & {"include_attributes", "exclude_attributes"} and not _project_attributes(
            part, schema
        )(field):
            raise ValueError("Reranking requires projecting the scoring attribute in every query")
        computed = part.get("compute_attributes")
        if isinstance(computed, dict):
            if field in computed:
                raise ValueError("Reranking requires a stored attribute as its input")
            for name, expr in computed.items():
                if name in definitions and definitions[name] != expr:
                    raise ValueError(
                        f"Computed attribute {name!r} must use the same definition in every subquery"
                    )
                definitions[name] = expr
    return field


def search(rows, body, schema, metric):
    """Run a public query, resolving embeddings and model reranking, under the query deadline."""
    with query_deadline():
        return _search(rows, body, schema, metric)


def _search(rows, body, schema, metric):
    """Resolve model expressions, run the query and apply model reranking; see ``search``."""
    if not isinstance(body, dict):
        raise ValueError("Query request must be an object")
    source = ListSource(rows) if isinstance(rows, list) else rows
    stats = {}
    requests = {}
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
    aliases = embedding_aliases(schema)
    projections = [_legacy_projections(part, aliases) for part in parts]
    rerank = spec.get("rerank_by")
    if isinstance(rerank, dict):
        field = _rerank_options(rerank, parts, schema)
        del spec["rerank_by"]
        if multi:
            page_spec = {name: spec.pop(name) for name in ("limit", "top_k", "offset") if name in spec}
            limit, offset, per = _parse_limit(page_spec, schema, required=False)
        else:
            _, offset, _ = _parse_limit(spec, schema, required=True)
            spec.pop("offset", None)
            limit, per = MAX_LIMIT, None
    for part in parts:
        if "rank_by" in part:
            part["rank_by"] = _resolve(part["rank_by"], schema, aliases, requests)
        computed = part.get("compute_attributes")
        if isinstance(computed, dict):
            part["compute_attributes"] = {
                name: _resolve(expr, schema, aliases, requests) for name, expr in computed.items()
            }
    if requests:
        # Validate the whole query on no rows before any model call, so a rejected
        # query never reaches an embedding provider.
        placeholders = {request: [1.0] * request.dims for request in requests}
        query(ListSource([]), _with_vectors(spec, multi, placeholders), schema, metric)
        spec = _with_vectors(spec, multi, _embed_requests(requests, stats))
    result = query(source, spec, schema, metric)
    if any(projections):
        if isinstance(rerank, list):
            requested = {
                alias: value for projection in projections for alias, value in projection.items()
            }
            _restore_projections(result, [requested])
        else:
            _restore_projections(result, projections)
    if not isinstance(rerank, dict):
        return result, stats
    candidates = {}
    for page in result.get("results", [result]):
        for hit in page["rows"]:
            candidates.setdefault(hit["id"], {}).update(hit)
    originals = source.lookup(candidates)
    passages = [originals[row_id].get(field) for row_id in candidates]
    started = time.monotonic()
    scored, count = _scores(
        rerank["model"], rerank["query"], [text for text in passages if text is not None]
    )
    stats["reranking_ms"] = round(1000 * (time.monotonic() - started))
    stats["reranking_tokens"] = count
    scores = iter(scored)
    ranked = [
        (originals[row_id], 0.0 if text is None else next(scores))
        for row_id, text in zip(candidates, passages, strict=True)
    ]
    ranked.sort(key=lambda pair: -pair[1])
    page = {
        "rows": [
            candidates[row["id"]] | {"$dist": score} for row, score in _page(ranked, limit, offset, per)
        ]
    }
    return ({"results": [page]} if multi else page), stats
