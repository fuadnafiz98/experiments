"""Deterministic seeded corpus, query and ground-truth generation."""

import math
from datetime import UTC, datetime, timedelta

import numpy as np

VOCABULARY = 20_000
CATEGORIES = 20
EPOCH = datetime(2024, 1, 1, tzinfo=UTC)
SCHEMA = {"text": {"type": "string", "full_text_search": True}, "ts": {"type": "datetime"}}


def _rng(seed, *stream):
    return np.random.default_rng(np.random.SeedSequence([seed, *stream]))


def vocabulary(seed, size=VOCABULARY):
    """Unique pronounceable synthetic words; the trailing x keeps them clear of stopword lists."""
    rng = _rng(seed, 1)
    syllables = np.array([c + v for c in "bdfgklmnprstvz" for v in "aeiou"])
    words = {}
    while len(words) < size:
        parts = syllables[rng.integers(0, len(syllables), (size, 4))]
        lengths = rng.integers(2, 5, size)
        for row, length in zip(parts, lengths):
            words.setdefault("".join(row[:length]) + "x", None)
    return np.array(list(words)[:size])


def zipf_weights(size, exponent=1.07):
    weights = 1.0 / np.arange(1, size + 1) ** exponent
    return weights / weights.sum()


class Corpus:
    """Mixture-of-Gaussians vectors plus text and filter attributes; rows are built lazily per batch."""

    def __init__(self, docs, dims, seed=0):
        self.docs, self.dims, self.seed = docs, dims, seed
        rng = _rng(seed, 0)
        self.clusters = max(1, round(math.sqrt(docs)))
        self.centres = rng.standard_normal((self.clusters, dims), dtype=np.float32)
        self.spread = np.float32(0.6)
        self.assignment = rng.integers(0, self.clusters, docs)
        self.vectors = np.empty((docs, dims), dtype=np.float32)
        for start in range(0, docs, 10_000):
            stop = min(start + 10_000, docs)
            noise = _rng(seed, 2, start).standard_normal((stop - start, dims), dtype=np.float32)
            self.vectors[start:stop] = self.centres[self.assignment[start:stop]] + self.spread * noise
        self.words = vocabulary(seed)
        self.weights = zipf_weights(len(self.words))
        self.tenants = max(1, docs // 100)
        self.cat = rng.integers(0, CATEGORIES, docs)
        self.tenant = rng.integers(0, self.tenants, docs)
        self.score = rng.random(docs)
        self.seconds = rng.integers(0, 365 * 86400, docs)

    def tenant_name(self, index):
        return f"t{index:05d}"

    def text(self, start, stop):
        rng = _rng(self.seed, 3, start)
        lengths = rng.integers(30, 61, stop - start)
        tokens = rng.choice(len(self.words), lengths.sum(), p=self.weights)
        bounds = np.concatenate([[0], np.cumsum(lengths)])
        return [" ".join(self.words[tokens[a:b]]) for a, b in zip(bounds[:-1], bounds[1:])]

    def rows(self, start, stop):
        texts = self.text(start, stop)
        return [
            {
                "id": i,
                "vector": self.vectors[i].tolist(),
                "text": texts[i - start],
                "cat": int(self.cat[i]),
                "tenant": self.tenant_name(int(self.tenant[i])),
                "score": float(self.score[i]),
                "ts": (EPOCH + timedelta(seconds=int(self.seconds[i]))).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            for i in range(start, stop)
        ]

    def batches(self, size=1000):
        for start in range(0, self.docs, size):
            yield self.rows(start, min(start + size, self.docs))

    def fresh_vectors(self, count, *stream):
        rng = _rng(self.seed, 4, *stream)
        centres = self.centres[rng.integers(0, self.clusters, count)]
        return centres + self.spread * rng.standard_normal((count, self.dims), dtype=np.float32)

    def query_vectors(self, count, stream=0):
        """Half perturbed corpus points (near-duplicate lookups), half fresh draws from the mixture."""
        rng = _rng(self.seed, 5, stream)
        near = count // 2
        picks = rng.integers(0, self.docs, near)
        noise = 0.1 * self.spread * rng.standard_normal((near, self.dims), dtype=np.float32)
        return np.concatenate([self.vectors[picks] + noise, self.fresh_vectors(count - near, 6, stream)])

    def text_queries(self, count, stream=0):
        rng = _rng(self.seed, 7, stream)
        return [
            " ".join(self.words[rng.choice(len(self.words), rng.integers(2, 4), p=self.weights)])
            for _ in range(count)
        ]

    def mask(self, expr):
        """Boolean row mask for the simple filters the harness issues."""
        if expr is None:
            return np.ones(self.docs, dtype=bool)
        field, op, value = expr
        column = {
            "cat": self.cat,
            "tenant": self.tenant,
            "score": self.score,
        }[field]
        if field == "tenant":
            value = int(value[1:])
        return {"Eq": column == value, "Lt": column < value}[op]


def ground_truth(vectors, queries, k, masks=None, chunk=20_000):
    """Exact top-k ids by float64 cosine distance, ties by ascending id, one optional mask per query."""
    queries = np.asarray(queries, dtype=np.float64)
    queries /= np.linalg.norm(queries, axis=1, keepdims=True)
    distances = np.empty((len(queries), len(vectors)))
    for start in range(0, len(vectors), chunk):
        block = vectors[start : start + chunk].astype(np.float64)
        block /= np.linalg.norm(block, axis=1, keepdims=True)
        distances[:, start : start + chunk] = 1.0 - queries @ block.T
    ids = np.arange(len(vectors))
    result = []
    for row, mask in zip(distances, masks or [None] * len(distances)):
        if mask is not None:
            row[~mask] = np.inf
        order = np.lexsort((ids, row))[:k]
        result.append([int(i) for i in order if np.isfinite(row[i])])
    return result
