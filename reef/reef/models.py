"""Offline lexical models, plus explicitly configured HTTP model servers (see provider.py).

An entry of REEF_EMBED_MODELS under a name of HOSTED_DIMS that states no size takes its sizes from
there, the default last. A text longer than the context length of its model is cut at its end: at
`max_input_bytes` of the entry, or else at four bytes to a token of CONTEXT_TOKENS. One that the provider
still finds too long is cut further, after it was refused alone, so that the cut depends on nothing but
the text and the model. A vector longer than the column is refused, unless the entry has `truncate`:
then its first values are used.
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
from .provider import CLIENTS, MEMORY, Endpoint, ModelInputTooLong, ModelUnavailable, cache_bytes
from .provider import ModelRateLimited as ModelRateLimited
from .query import MAX_LIMIT, _attribute_type, _page, _parse_limit, _project_attributes, query
from .schema import embedding_aliases, validate_strings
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
MAX_CUTS = 10
CUT_MARGIN_PERCENT = 95


@cache
def _log_hosted(model, alias):
    """Log once per process which upstream model answers under a hosted model's name."""
    logger.info("embedding model %s is answered by %s at its endpoint", model, alias)


def _with_hosted_shape(model, config):
    """The configuration of a named model, completed from HOSTED_DIMS when it states no size."""
    sizes = HOSTED_DIMS.get(model)
    if sizes is None or "dims" in config or "default_dims" in config:
        return config
    _log_hosted(model, str(config.get("alias", model)))
    return {"dims": sizes, "default_dims": sizes[-1]} | config


def _registered(task, kind, model):
    """The entry of a model in REEF_<task>_MODELS, or None if it has none or no endpoint."""
    variable = f"REEF_{task}_MODELS"
    models = json.loads(os.getenv(variable, "{}"))
    if not isinstance(models, dict):
        raise ValueError(f"{variable} must be a JSON object")
    config = models.get(model)
    if model in models and not isinstance(config, dict):
        raise ValueError(f"Invalid configuration for {kind} model {model!r}")
    return config if config and config.get("url") or os.getenv(f"REEF_{task}_URL") else None


def _endpoint(task, config):
    """What `_post` needs besides the request: the model's own endpoint, or nothing for the common one.

    The common token is not sent to a model's own address. No error shows a value of the entry, since an
    operator may have written the token in the wrong place.
    """
    url, token, variable = (config.get(name) for name in ("url", "token", "token_env"))
    if not (url or token or variable):
        return ()
    if any(not isinstance(value, str | None) for value in (url, token, variable)):
        raise ValueError("url, token and token_env of a model must be strings")
    if token and variable:
        raise ValueError("A model takes either token or token_env")
    if variable and not (token := os.getenv(variable)):
        raise ValueError("The variable that token_env of a model names is not set")
    return (Endpoint(url or os.environ[f"REEF_{task}_URL"], token),)


def _embedding_config(model):
    if not isinstance(model, str) or not model:
        raise ValueError(f"Unknown embedding model {model!r}")
    config = _registered("EMBED", "embedding", model)
    if config is not None:
        return _with_hosted_shape(model, config)
    if os.getenv("REEF_EMBED_URL") and model == os.getenv("REEF_EMBED_MODEL"):
        dims = int(os.getenv("REEF_EMBED_DIMS", "512"))
        return {"default_dims": dims, "default_dtype": "f32", "dtypes": ("f32",)}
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
    if dtype not in config.get("dtypes", ("f16", "f32")):
        raise ValueError(f"Model {model} does not support {dtype} precision")


def _post(task, data, endpoint=None):
    return CLIENTS[task].post(data, endpoint)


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


def _fitted(vector, dims, dtype, truncate):
    """A provider's vector as it is stored, or a ModelUnavailable that says what is wrong with it.

    With `truncate`, a vector longer than `dims` is cut to its first values, scaled to unit length.
    The error asks clients not to repeat the request where the model would answer the same again.
    """
    if not isinstance(vector, list) or not all(map(_finite, vector)) or not any(vector):
        raise ModelUnavailable("Invalid vector from model")
    lasting = {"x-should-retry": "false"}
    if len(vector) > dims and truncate:
        vector = vector[:dims]
        length = math.hypot(*vector)
        if not length:
            raise ModelUnavailable("Invalid vector from model: its first values are all zero", lasting)
        vector = [value / length for value in vector]
    if len(vector) != dims:
        hint = "; set truncate for the model if its vectors may be cut" if len(vector) > dims else ""
        raise ModelUnavailable(
            f"Invalid vector from model: it returned {len(vector)} numbers for {dims} dimensions{hint}",
            lasting,
        )
    if dtype == "f16" and any(abs(value) > 65504 for value in vector):
        raise ModelUnavailable("Invalid vector from model", lasting)
    return vector


def _positive_integer(value, name):
    if type(value) is not int or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _estimated_tokens(text):
    return (len(text.encode()) + BYTES_PER_TOKEN - 1) // BYTES_PER_TOKEN


def _cut(text, size):
    """The longest beginning of a text that has at most `size` bytes and ends with a whole character."""
    return text.encode()[:size].decode(errors="ignore")


def _shorter(size, refusal):
    """How many of the `size` bytes of a refused input to send next, by the token counts if known."""
    if refusal.limit is None:
        return size // 2
    return size * refusal.limit * CUT_MARGIN_PERCENT // (refusal.tokens * 100)


def _divided(items, sizes, refusal):
    """Two parts of the `items` of a refused request, whose lengths in bytes are `sizes`.

    What has fewer bytes than the model reads tokens is not too long, so it goes on together.
    """
    fits = [refusal.limit is not None and size < refusal.limit for size in sizes]
    if len(set(fits)) == 2:
        pairs = list(zip(items, fits, strict=True))
        return [item for item, fit in pairs if fit], [item for item, fit in pairs if not fit]
    middle = len(items) // 2
    return items[:middle], items[middle:]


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
    truncate = config.get("truncate", False)
    if type(truncate) is not bool:
        raise ValueError("truncate must be true or false")
    endpoint = _endpoint("EMBED", config)
    remembered = cache_bytes()

    def request_batch(batch):
        """Embed one batch, divided and cut as far as the provider finds texts in it too long.

        Only a text that was refused alone is cut, so that no text is cut because of another one.
        """
        try:
            return request(batch, batch)
        except ModelInputTooLong as refused:
            refusal = refused
        if len(batch) > 1:
            parts = _divided(batch, [len(text.encode()) for text in batch], refusal)
            (vectors, count), (others, more) = map(request_batch, parts)
            return vectors | others, count + more
        cut = batch[0]
        for _ in range(MAX_CUTS):
            cut = _cut(cut, _shorter(len(cut.encode()), refusal))
            if not refusal.lasting or len(cut) <= len(prefix):
                break
            try:
                return request(batch, [cut])
            except ModelInputTooLong as refused:
                refusal = refused
        raise refusal

    def request(batch, sent):
        """Send a batch as the texts `sent`; return {input: vector} and the tokens without the prefixes.

        Vectors are kept batch by batch, so that a write repeated after a failure sends only what is
        missing.
        """
        result = _post(
            "EMBED",
            {
                "model": upstream,
                "input": sent,
                "dimensions": dims,
                "encoding_format": "float",
            },
            *endpoint,
        )
        if not isinstance(result, dict):
            raise ModelUnavailable("Invalid embedding response")
        vectors = _ordered(result.get("data"), len(batch), "embedding")
        vectors = [_fitted(vector, dims, dtype, truncate) for vector in vectors]
        usage = result.get("usage")
        count = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        if type(count) is not int or count < 0:
            count = sum(map(_estimated_tokens, sent))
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
        keys = {text: _memory_key(endpoint, upstream, dims, dtype, truncate, text) for text in inputs}
        vectors, count = _remembered(keys, send)
    else:
        vectors, count = send(dict.fromkeys(inputs))
    return [list(vectors[text]) for text in inputs], count


def _memory_key(endpoint, upstream, dims, dtype, truncate, text):
    """Identify a vector by all that decides it: the endpoint, the model, its shape and the text sent.

    The text includes the prompt prefix of the query or document template. The authorization is part
    of the key, so that the provider checks a changed token.
    """
    url, token = endpoint[0] if endpoint else CLIENTS["EMBED"].endpoint()
    return hashlib.sha256(repr((url, token, upstream, dims, dtype, truncate, text)).encode()).digest()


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
            validate_strings(name, texts, schema[name])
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


def _rerank_config(model):
    """The settings of an external reranking model, or a ValueError if there is no such model."""
    if isinstance(model, str) and model:
        config = _registered("RERANK", "reranking", model)
        if config is not None:
            return config
        if model == os.getenv("REEF_RERANK_MODEL") and os.getenv("REEF_RERANK_URL"):
            return {}
    raise ValueError("Unknown reranking model")


def _external_scores(model, text, passages):
    """The scores and tokens of an external model, which reads the query and a passage as one input.

    A pair over `max_input_bytes`, or one that the provider refuses alone as too long, loses the end of
    its passage. The query is cut only where it takes more than half of the pair, and then for every
    passage, so that all scores answer the same question. The refused pair is then sent alone until the
    query is short enough; from then on only passages are cut.
    """
    config = _rerank_config(model)
    default = BYTES_PER_TOKEN * DEFAULT_CONTEXT_TOKENS
    pair_bytes = _positive_integer(config.get("max_input_bytes", default), "max_input_bytes")
    endpoint = _endpoint("RERANK", config)

    def size(passage):
        return len(text.encode()) + len(passage.encode())

    def cut_query(pair_bytes, passage):
        return _cut(text, max(pair_bytes // 2, pair_bytes - len(passage.encode())))

    text = min((cut_query(pair_bytes, passage) for passage in passages), key=len)
    passages = [_cut(passage, pair_bytes - len(text.encode())) for passage in passages]
    scores, count, cuts = {}, 0, Counter()
    question_cut = settled = False
    waiting = [list(range(len(passages)))]
    while waiting:
        if not (part := waiting.pop()):
            continue
        sent = [passages[i] for i in part]
        try:
            found, tokens = _request_scores(config.get("alias", model), text, sent, endpoint)
        except ModelInputTooLong as refusal:
            if len(part) > 1:
                waiting += reversed(_divided(part, list(map(size, sent)), refusal))
                continue
            (i,) = part
            pair_bytes = _shorter(size(passages[i]), refusal)
            shorter = text if settled else cut_query(pair_bytes, passages[i])
            cuts[i] += 1
            if not refusal.lasting or cuts[i] > MAX_CUTS or not shorter:
                raise
            if shorter == text:
                room = pair_bytes - len(text.encode())
                if refusal.limit is None or room <= 0:
                    room = max(room, len(passages[i].encode()) // 2)
                passages[i] = _cut(passages[i], room)
                waiting.append(part)
            else:
                text, scores, question_cut = shorter, {}, True
                waiting = [[other for other in range(len(passages)) if other != i], part]
            continue
        settled = question_cut
        scores |= zip(part, found, strict=True)
        count += tokens
    return [scores[i] for i in range(len(passages))], count


def _request_scores(model, text, passages, endpoint):
    """Send one reranking request; return the score of each passage and the tokens used."""
    result = _post("RERANK", {"model": model, "query": text, "documents": passages}, *endpoint)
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
    return _external_scores(model, text, passages) if passages else ([], 0)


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
    if rerank["model"] != LEXICAL:
        _rerank_config(rerank["model"])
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
