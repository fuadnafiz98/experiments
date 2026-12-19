"""Deterministic seeded corpus, query and ground-truth generation."""

import math
from collections import Counter
from datetime import UTC, datetime, timedelta

import numpy as np

VOCABULARY = 20_000
CATEGORIES = 20
EPOCH = datetime(2024, 1, 1, tzinfo=UTC)
CORPORA = ("clustered", "gaussian")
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
    """Seeded vectors plus text and filter attributes; rows are built lazily per batch.

    ``kind="clustered"`` (the original corpus) draws vectors from about sqrt(N) well separated
    isotropic Gaussian clusters, so every true neighbour lies in the query's planted cluster and
    any IVF index that finds the right cell scores about 1.0. ``kind="gaussian"`` draws every
    vector independently from a standard normal distribution: there is no cluster structure, which
    is the hard case for IVF probing. Text and attribute columns are identical for both kinds.
    """

    def __init__(self, docs, dims, seed=0, kind="clustered"):
        if kind not in CORPORA:
            raise ValueError(f"unknown corpus kind {kind!r}; expected one of {CORPORA}")
        self.docs, self.dims, self.seed, self.kind = docs, dims, seed, kind
        rng = _rng(seed, 0)
        # Drawn for both kinds so the attribute columns below come from the same random stream.
        self.centres = rng.standard_normal((max(1, round(math.sqrt(docs))), dims), dtype=np.float32)
        self.assignment = rng.integers(0, len(self.centres), docs)
        self.clusters = len(self.centres) if kind == "clustered" else None
        self.spread = np.float32(0.6 if kind == "clustered" else 1.0)
        self.vectors = np.empty((docs, dims), dtype=np.float32)
        for start in range(0, docs, 10_000):
            stop = min(start + 10_000, docs)
            noise = _rng(seed, 2, start).standard_normal((stop - start, dims), dtype=np.float32)
            if kind == "clustered":
                self.vectors[start:stop] = (
                    self.centres[self.assignment[start:stop]] + self.spread * noise
                )
            else:
                self.vectors[start:stop] = noise
        self.words = vocabulary(seed)
        self.weights = zipf_weights(len(self.words))
        self.tenants = max(1, docs // 100)
        self.cat = rng.integers(0, CATEGORIES, docs)
        self.tenant = rng.integers(0, self.tenants, docs)
        self.score = rng.random(docs)
        self.seconds = rng.integers(0, 365 * 86400, docs)
        self._tokens = {}

    def tenant_name(self, index):
        return f"t{index:05d}"

    def _token_ids(self, start, stop):
        """Vocabulary indexes and per-document lengths; the stream depends on the batch start."""
        rng = _rng(self.seed, 3, start)
        lengths = rng.integers(30, 61, stop - start)
        return rng.choice(len(self.words), lengths.sum(), p=self.weights), lengths

    def tokens(self, batch):
        """(flat token ids, per-document lengths) for the whole corpus as ingested in ``batch``-row batches."""
        if batch not in self._tokens:
            parts = [self._token_ids(a, min(a + batch, self.docs)) for a in range(0, self.docs, batch)]
            self._tokens[batch] = (
                np.concatenate([p[0] for p in parts]),
                np.concatenate([p[1] for p in parts]),
            )
        return self._tokens[batch]

    def text(self, start, stop):
        tokens, lengths = self._token_ids(start, stop)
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
        if self.kind == "gaussian":
            return rng.standard_normal((count, self.dims), dtype=np.float32)
        centres = self.centres[rng.integers(0, self.clusters, count)]
        return centres + self.spread * rng.standard_normal((count, self.dims), dtype=np.float32)

    def query_vectors(self, count, stream=0):
        """Half perturbed corpus points (near-duplicate lookups), half fresh draws from the corpus distribution."""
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


def bm25_truth(corpus, queries, k, batch, masks=None, k1=1.2, b=0.75, k3=8.0):
    """Exact BM25 top-k ids per query over the whole corpus, ties by ascending id.

    Mirrors the reference BM25 Reef documents: idf = ln(1 + (N - n + 0.5) / (n + 0.5)), query term
    weight qtf * (k3 + 1) / (qtf + k3), corpus statistics over every document even when a mask
    filters the result. The corpus words are lowercase and whitespace separated, so splitting on
    whitespace is the default tokenizer. Documents with a zero score are not returned.
    """
    tokens, lengths = corpus.tokens(batch)
    docs = corpus.docs
    owner = np.repeat(np.arange(docs), lengths)
    index = {word: i for i, word in enumerate(corpus.words.tolist())}
    normalizer = k1 * (1 - b + b * lengths / (lengths.sum() / docs))
    ids = np.arange(docs)
    result = []
    for query, mask in zip(queries, masks or [None] * len(queries)):
        scores = np.zeros(docs)
        for term, qtf in Counter(query.split()).items():
            tf = np.bincount(owner[tokens == index[term]], minlength=docs).astype(np.float64)
            df = np.count_nonzero(tf)
            weight = math.log1p((docs - df + 0.5) / (df + 0.5)) * (qtf * (k3 + 1) / (qtf + k3))
            scores += np.where(tf > 0, weight * tf * (k1 + 1) / (tf + normalizer), 0.0)
        keep = scores > 0
        if mask is not None:
            keep &= mask
        order = np.lexsort((ids[keep], -scores[keep]))[:k]
        result.append(ids[keep][order].tolist())
    return result


def rrf(lists, k, constant=60):
    """Reciprocal rank fusion of id lists, ties by ascending id."""
    scores = Counter()
    for ids in lists:
        for position, key in enumerate(ids, 1):
            scores[key] += 1 / (constant + position)
    return sorted(scores, key=lambda key: (-scores[key], key))[:k]
