"""Offline lexical models, plus explicitly configured HTTP model servers (see provider.py).

An entry of REEF_EMBED_MODELS under a name of HOSTED_DIMS that states no size takes its sizes from
there, the default last. A text longer than the context length of its model is cut at its end: at
`max_input_bytes` of the entry, or else at four bytes to a token of CONTEXT_TOKENS.
"""

import hashlib
import json
import logging
import math
import os
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from functools import cache
from typing import NamedTuple

from . import metrics
from .deadline import query_deadline
from .provider import CLIENTS, MEMORY, ModelUnavailable, cache_bytes
from .provider import ModelRateLimited as ModelRateLimited
from .query import MAX_LIMIT, _attribute_type, _page, _parse_limit, _project_attributes, query
from .schema import embedding_aliases
from .source import ListSource, mentioned

logger = logging.getLogger(__name__)

HASH = "local/hash-v1"
LEXICAL = "local/lexical-v1"


HOSTED_DIMS = {
    "baai/bge-m3": (1024,),
    "cohere/embed-v4.0": (256, 512, 1024, 1536),
    "google/embeddinggemma-2": (128, 256, 512, 768),
    "google/gemini-embedding-001": (768, 3072, 1536),
    "google/gemini-embedding-2": (768, 3072, 1536),
    "google/text-embedding-005": (256, 512, 768),
    "nvidia/nemotron-3-embed-1b": (512, 1024, 2048),
    "nvidia/nemotron-3-embed-8b": (512, 1024, 2048, 4096),
    "nvidia/nemotron-3.5-embed-1b": (512, 1024, 2048),
    "nvidia/nemotron-3.5-embed-8b": (512, 1024, 2048, 4096),
    "openai/text-embedding-3-large": (256, 512, 1024, 1536, 3072),
    "openai/text-embedding-3-small": (256, 512, 768, 1024, 1536),
    "openai/text-embedding-ada-002": (1536,),
    "qwen/qwen3-embedding-0p6b": (256, 384, 512, 768, 1024),
    "qwen/qwen3-embedding-4b": (512, 1536, 2048, 2560, 1024),
    "qwen/qwen3-embedding-8b": (512, 1536, 2048, 3072, 4096, 1024),
    "voyage/voyage-3-large": (256, 512, 2048, 1024),
    "voyage/voyage-3.5": (256, 512, 2048, 1024),
    "voyage/voyage-3.5-lite": (256, 512, 2048, 1024),
    "voyage/voyage-4": (256, 512, 2048, 1024),
    "voyage/voyage-4-large": (256, 512, 2048, 1024),
    "voyage/voyage-4-lite": (256, 512, 2048, 1024),
    "voyage/voyage-4-nano": (256, 512, 2048, 1024),
    "voyage/voyage-code-3": (256, 512, 2048, 1024),
    "voyage/voyage-code-4": (256, 512, 2048, 1024),
    "zeroentropy/zembed-1": (40, 80, 160, 320, 640, 2560, 1280),
}

# https://turbopuffer.com/docs/embedding#models
CONTEXT_TOKENS = {
    "baai/bge-m3": 8192,
    "cohere/embed-v4.0": 128000,
    "google/embeddinggemma-2": 8192,
    "google/gemini-embedding-001": 2048,
    "google/gemini-embedding-2": 8192,
    "google/text-embedding-005": 2048,
    "nvidia/nemotron-3-embed-1b": 32768,
    "nvidia/nemotron-3-embed-8b": 32768,
    "nvidia/nemotron-3.5-embed-1b": 32768,
    "nvidia/nemotron-3.5-embed-8b": 32768,
    "openai/text-embedding-3-large": 8191,
    "openai/text-embedding-3-small": 8191,
    "openai/text-embedding-ada-002": 8191,
    "qwen/qwen3-embedding-0p6b": 32768,
    "qwen/qwen3-embedding-4b": 32768,
    "qwen/qwen3-embedding-8b": 32768,
    "voyage/voyage-3-large": 32768,
    "voyage/voyage-3.5": 32768,
    "voyage/voyage-3.5-lite": 32768,
    "voyage/voyage-4": 32000,
    "voyage/voyage-4-large": 32000,
    "voyage/voyage-4-lite": 32000,
    "voyage/voyage-4-nano": 32000,
    "voyage/voyage-code-3": 32000,
    "voyage/voyage-code-4": 32000,
    "zeroentropy/zembed-1": 32768,
}
DEFAULT_CONTEXT_TOKENS = 32768
BYTES_PER_TOKEN = 4


@cache
def _log_hosted(model, alias):
    """Log once per process which upstream model answers under a hosted model's name."""
    logger.info("embedding model %s is answered by %s at REEF_EMBED_URL", model, alias)


def _with_hosted_shape(model, config):
    """The configuration of a named model, completed from HOSTED_DIMS when it states no size."""
    sizes = HOSTED_DIMS.get(model)
    if sizes is None or "dims" in config or "default_dims" in config:
        return config
    _log_hosted(model, str(config.get("alias", model)))
    return {"dims": sizes, "default_dims": sizes[-1], "dtypes": ("f16", "f32")} | config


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
            return _with_hosted_shape(model, config)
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


def _post(task, data):
    return CLIENTS[task].post(data)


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
    return (len(text.encode()) + BYTES_PER_TOKEN - 1) // BYTES_PER_TOKEN


def _cut(text, size):
    """The longest beginning of a text that has at most `size` bytes and ends with a whole character."""
    return text.encode()[:size].decode(errors="ignore")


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
    context_bytes = BYTES_PER_TOKEN * CONTEXT_TOKENS.get(model, DEFAULT_CONTEXT_TOKENS)
    input_bytes = _positive_integer(config.get("max_input_bytes", context_bytes), "max_input_bytes")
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
    inputs = [_cut(prefix + text, input_bytes) for text in texts]
    upstream = config.get("alias", model)
    remembered = cache_bytes()

    def request_batch(batch):
        """Embed one batch and return {input: vector} and the tokens without the prefixes.

        Vectors are kept batch by batch, so that a write repeated after a failure sends only what is
        missing.
        """
        result = _post(
            "EMBED",
            {
                "model": upstream,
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
        metrics.inc("reef_embedding_tokens_sent_total", count)
        vectors = dict(zip(batch, vectors, strict=True))
        if remembered:
            MEMORY.keep({keys[text]: vector for text, vector in vectors.items()}, remembered)
        return vectors, max(0, count - prefix_tokens * len(batch))

    def send(texts):
        """Embed texts in batches side by side.

        Each batch runs in a copy of the context, which holds the query deadline.
        """
        batches = list(_embedding_batches(texts, max_inputs, max_tokens))
        if len(batches) > 1 and concurrency > 1:
            contexts = [copy_context() for _ in batches]
            with ThreadPoolExecutor(max_workers=min(len(batches), concurrency)) as pool:
                results = list(
                    pool.map(lambda context, batch: context.run(request_batch, batch), contexts, batches)
                )
        else:
            results = list(map(request_batch, batches))
        vectors = {text: vector for part, _ in results for text, vector in part.items()}
        return vectors, sum(count for _, count in results)

    if remembered:
        keys = {text: _memory_key(upstream, dims, dtype, text) for text in inputs}
        vectors, count = _remembered(keys, send)
    else:
        vectors, count = send(dict.fromkeys(inputs))
    return [list(vectors[text]) for text in inputs], count


def _memory_key(upstream, dims, dtype, text):
    """Identify a vector by all that decides it: the endpoint, the model, its shape and the text sent.

    The text includes the prompt prefix of the query or document template. The authorization is part
    of the key, so that the provider checks a changed token.
    """
    endpoint = os.environ.get("REEF_EMBED_URL"), os.environ.get("REEF_EMBED_TOKEN")
    return hashlib.sha256(repr((*endpoint, upstream, dims, dtype, text)).encode()).digest()


def _remembered(keys, send):
    """Vectors for the texts in `keys` ({text: key}) and the tokens of those that had to be sent.

    A text that another request is waiting for is not sent again. This request sends its own texts
    before it waits for others, so two requests never wait for each other.
    """
    client = CLIENTS["EMBED"]
    limit = client.time_limit()
    vectors, count = {}, 0
    while missing := {key: text for text, key in keys.items() if text not in vectors}:
        known, claimed, others = MEMORY.claim(missing)
        vectors |= {missing[key]: vector for key, vector in known.items()}
        if claimed:
            try:
                sent, tokens = send([missing[key] for key in claimed])
            finally:
                MEMORY.release(claimed)
            vectors |= sent
            count += tokens
        for key, future in others.items():
            try:
                vector = future.result(max(0, limit - time.monotonic()))
            except TimeoutError as exc:
                raise client.timed_out() from exc
            if vector is not None:
                vectors[missing[key]] = vector.tolist()
    return vectors, count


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


def _undeclared_targets(schema):
    """{attribute: embedding} of the target attributes that a requested schema names but does not declare."""
    if not isinstance(schema, dict):
        return {}
    targets = {}
    for name, entry in schema.items():
        config = entry.get("embed") if isinstance(entry, dict) else None
        target = config.get("attribute") if isinstance(config, dict) else None
        if (
            isinstance(target, str)
            and target not in schema
            and target not in ("id", name)
            and isinstance(config.get("model"), str)
        ):
            targets.setdefault(target, config)
    return targets


def declare_embedding_targets(store, name, body):
    """The write request with a type for each vector attribute that an embedding is to create.

    Only a new namespace can get vector attributes, so a request to an existing one is left as it is.
    """
    targets = _undeclared_targets(body.get("schema"))
    if not targets:
        return body
    with store.transaction() as db:
        if store.info(db, name, optional=True) is not None:
            return body
    declared = {}
    for target, config in targets.items():
        model = config["model"]
        dims = config["dims"] if "dims" in config else model_dims(model)
        dtype = config["dtype"] if "dtype" in config else model_dtype(model)
        validate_model_shape(model, dims, dtype)
        declared[target] = f"[{dims}]{dtype}"
    return body | {"schema": body["schema"] | declared}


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
            wanted = EmbedRequest(model, dims, dtype, text)
            requests.setdefault(wanted, None)
            return [target, op, wanted]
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


def _check_embeddings(requests):
    """Raise ValueError if a query needs too many texts embedded by an external model."""
    remote = sum(wanted.model != HASH for wanted in requests)
    if remote > MAX_PROVIDER_EMBEDDINGS_PER_QUERY:
        raise ValueError(
            f"A query can embed at most {MAX_PROVIDER_EMBEDDINGS_PER_QUERY} distinct texts "
            "with an external model"
        )


def _embed_requests(requests, stats):
    """Embed the requested texts with one call per model, size and precision, side by side.

    Each group runs in a copy of the context, which holds the query deadline.
    """
    groups = {}
    for wanted in requests:
        groups.setdefault((wanted.model, wanted.dims, wanted.dtype), []).append(wanted)

    def embedded(shape, stats):
        model, dims, dtype = shape
        return embed([wanted.text for wanted in groups[shape]], model, dims, stats, dtype=dtype)

    if len(groups) < 2:
        results = [embedded(shape, stats) for shape in groups]
    else:
        started = time.monotonic()
        parts = [{} for _ in groups]
        contexts = [copy_context() for _ in groups]
        with ThreadPoolExecutor(max_workers=len(groups)) as pool:
            results = list(
                pool.map(
                    lambda context, shape, part: context.run(embedded, shape, part),
                    contexts,
                    groups,
                    parts,
                )
            )
        tokens = sum(part["embedding_tokens"] for part in parts)
        stats["embedding_tokens"] = stats.get("embedding_tokens", 0) + tokens
        spent = round(1000 * (time.monotonic() - started))
        stats["embedding_ms"] = stats.get("embedding_ms", 0) + spent
    return {
        wanted: vector
        for group, vectors in zip(groups.values(), results, strict=True)
        for wanted, vector in zip(group, vectors, strict=True)
    }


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
    """The relevance of each passage to the text, and the tokens used.

    The query counts once per candidate, as in hosted reranking.
    """
    if model == LEXICAL:
        terms = Counter(words(text))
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


class Resolved:
    """What a query got from an embedding provider before it took its slot; see `resolve`."""

    def __init__(self):
        self.vectors = {}
        self.stats = {}


class Reranking(NamedTuple):
    """A query whose rows await the scores of a reranking model. It holds the rows, not their source."""

    model: str
    query: str
    passages: list
    rows: list
    shown: dict
    page: tuple
    multi: bool

    def finish(self, stats):
        """Call the model, add its fields to `stats` and return the result of the query."""
        started = time.monotonic()
        texts = [text for text in self.passages if text is not None]
        scored, count = _scores(self.model, self.query, texts)
        stats["reranking_ms"] = round(1000 * (time.monotonic() - started))
        stats["reranking_tokens"] = count
        scores = iter(scored)
        ranked = [
            (row, 0.0 if text is None else next(scores))
            for row, text in zip(self.rows, self.passages, strict=True)
        ]
        ranked.sort(key=lambda pair: -pair[1])
        page = {
            "rows": [
                self.shown[row["id"]] | {"$dist": score} for row, score in _page(ranked, *self.page)
            ]
        }
        return {"results": [page]} if self.multi else page


def calls_provider(body):
    """Whether a query may have to call a provider: it embeds text or names an external reranker."""
    rerank = body.get("rerank_by")
    return "Embed" in mentioned(body) or isinstance(rerank, dict) and rerank.get("model") != LEXICAL


def unresolved(body, schema, metric, resolved):
    """The texts of a query that a provider has to embed and that `resolved` has no vector for.

    None of them for an invalid query: running it raises its error before it needs any vector.
    """
    if "Embed" not in mentioned(body):
        return []
    try:
        prepared = _prepare(body, schema)
        missing = [
            wanted
            for wanted in prepared.requests
            if wanted.model != HASH and wanted not in resolved.vectors
        ]
        if missing:
            _validate(prepared, schema, metric)
    except ValueError:
        return []
    return missing


def resolve(requests, resolved):
    """Call the providers for `requests`, a result of `unresolved`, and keep the vectors in `resolved`."""
    with query_deadline():
        resolved.vectors |= _embed_requests(requests, resolved.stats)


def search(rows, body, schema, metric, resolved=None):
    """Run a public query and return (result, model fields of `performance`), under the query deadline.

    Embeddings that `resolved` lacks are computed here. With `resolved`, a query that is reranked by
    an external model returns a Reranking as its result, which the caller has to finish.
    """
    with query_deadline():
        result, stats = _search(rows, body, schema, metric, resolved or Resolved())
        if isinstance(result, Reranking) and (resolved is None or result.model == LEXICAL):
            result = result.finish(stats)
        return result, stats


class _Prepared(NamedTuple):
    """A query without model expressions and legacy aliases."""

    spec: dict
    multi: bool
    projections: list
    requests: dict
    reranked: tuple | None

    def with_vectors(self, vectors):
        """The query with a vector in place of each EmbedRequest."""
        return _with_vectors(self.spec, self.multi, vectors)


def _prepare(body, schema):
    """Check and take out what the query engine does not know: models, aliases and reranking."""
    if not isinstance(body, dict):
        raise ValueError("Query request must be an object")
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
    reranked = None
    if isinstance(rerank, dict):
        attribute = _rerank_options(rerank, parts, schema)
        del spec["rerank_by"]
        if multi:
            page_spec = {name: spec.pop(name) for name in ("limit", "top_k", "offset") if name in spec}
            limit, offset, per = _parse_limit(page_spec, schema, required=False)
        else:
            _, offset, _ = _parse_limit(spec, schema, required=True)
            spec.pop("offset", None)
            limit, per = MAX_LIMIT, None
        reranked = attribute, (limit, offset, per)
    for part in parts:
        if "rank_by" in part:
            part["rank_by"] = _resolve(part["rank_by"], schema, aliases, requests)
        computed = part.get("compute_attributes")
        if isinstance(computed, dict):
            part["compute_attributes"] = {
                name: _resolve(expr, schema, aliases, requests) for name, expr in computed.items()
            }
    return _Prepared(spec, multi, projections, requests, reranked)


def _validate(prepared, schema, metric):
    """Raise the error of an invalid query, on no rows, so that it never reaches a provider."""
    placeholders = {wanted: [1.0] * wanted.dims for wanted in prepared.requests}
    query(ListSource([]), prepared.with_vectors(placeholders), schema, metric)
    _check_embeddings(prepared.requests)


def _search(rows, body, schema, metric, resolved):
    """Embed what `resolved` lacks, run the query and collect what a model has to rerank."""
    source = ListSource(rows) if isinstance(rows, list) else rows
    stats = dict(resolved.stats)
    prepared = _prepare(body, schema)
    if prepared.requests:
        _validate(prepared, schema, metric)
        missing = [wanted for wanted in prepared.requests if wanted not in resolved.vectors]
        vectors = resolved.vectors | _embed_requests(missing, stats)
        result = query(source, prepared.with_vectors(vectors), schema, metric)
    else:
        result = query(source, prepared.spec, schema, metric)
    projections, rerank = prepared.projections, body.get("rerank_by")
    if any(projections):
        if isinstance(rerank, list):
            requested = {
                alias: value for projection in projections for alias, value in projection.items()
            }
            _restore_projections(result, [requested])
        else:
            _restore_projections(result, projections)
    if prepared.reranked is None:
        return result, stats
    attribute, page = prepared.reranked
    shown = {}
    for part in result.get("results", [result]):
        for hit in part["rows"]:
            shown.setdefault(hit["id"], {}).update(hit)
    originals = source.lookup(shown)
    candidates = [originals[row_id] for row_id in shown]
    passages = [row.get(attribute) for row in candidates]
    model, text = rerank["model"], rerank["query"]
    return Reranking(model, text, passages, candidates, shown, page, prepared.multi), stats
