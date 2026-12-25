"""Deterministic seeded corpus, query and ground-truth generation."""

import math
from collections import Counter
from datetime import UTC, datetime, timedelta
from zlib import crc32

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


CHAT_DOCS = {"full": 67_764, "small": 6_750}
CHAT_KINDS = ("distinct", "ties")
CHAT_DIMS = 512
CHAT_CHANNELS = [f"c{i:02d}" for i in range(40)]
# The channels of the permission filter: all but six of different sizes, which leaves most rows.
CHAT_READABLE = [name for i, name in enumerate(CHAT_CHANNELS) if i % 6 != 5]
CHAT_AUTHORS = 200
CHAT_MESSAGE_KINDS = ("message", "question", "answer", "decision", "file")
CHAT_EPOCH = datetime(2025, 1, 1, tzinfo=UTC)
# Stemming and stop words as in a search application; without them a scan is about five times faster.
CHAT_TEXT_SEARCH = {"stemming": True, "remove_stopwords": True}
CHAT_SCHEMA = {
    "id": "string",
    "text": {"type": "string", "full_text_search": CHAT_TEXT_SEARCH, "fuzzy": True},
    "ts": "datetime",
    "vector": {"type": f"[{CHAT_DIMS}]f32", "ann": True},
}
# Words at fixed frequency ranks (1 is the most frequent), so queries can name them. `photos` is in
# about an eighth of the texts, `password` in about one of 300. All other ranks are synthetic words.
_CHAT_RANKS = dict(
    enumerate("the to and a of is in we for on it that you this with at can not".split(), 1)
) | {
    19: "photos",
    20: "please",
    21: "was",
    22: "have",
    24: "customer",
    30: "today",
    45: "send",
    120: "harbor",
    150: "survey",
    300: "relay",
    500: "mast",
    650: "password",
    900: "barometer",
    2500: "barometric",
}
CHAT_RARE_WORD = "heliograph"  # In two texts of every chat corpus.
CHAT_PHRASE = ("relay", "mast")  # Side by side in one text of 700.
_CHAT_REPEATED_TEXTS = 50
_CHAT_BATCH = 1000


def text_vector(text, dims=CHAT_DIMS):
    """Unit vector of a text as the sum of one random direction per word: similar texts are near."""
    vector = np.sum([_word_direction(word, dims) for word in text.split()], axis=0)
    return vector / np.linalg.norm(vector)


def word_count_vector(text, dims=CHAT_DIMS):
    """Unit vector of signed word counts in hashed places; texts without a common word are orthogonal."""
    vector = np.zeros(dims, dtype=np.float32)
    for word in text.split():
        place, sign = _word_place(word, dims)
        vector[place] += sign
    if not vector.any():
        vector[0] = 1
    return vector / np.linalg.norm(vector)


def _word_direction(word, dims):
    return np.random.default_rng(crc32(word.encode())).standard_normal(dims, dtype=np.float32)


def _word_place(word, dims):
    value = crc32(word.encode())
    return value % dims, 1 if value >> 31 else -1


class ChatCorpus:
    """Seeded chat messages of one year in time order, with unequal channels, authors and threads.

    ``kind="distinct"`` gives every text its own dense vector (text_vector), as a neural model does.
    ``kind="ties"`` repeats one of 50 texts in a third of the messages and uses word_count_vector,
    so equal texts have equal vectors and a one-word query is equally far from most messages.
    ``extra`` messages follow the first ``docs`` ones without changing them, for write probes.
    """

    def __init__(self, docs, seed=0, kind="distinct", extra=0):
        if kind not in CHAT_KINDS:
            raise ValueError(f"unknown chat corpus kind {kind!r}; expected one of {CHAT_KINDS}")
        self.docs, self.seed, self.kind, self.extra = docs, seed, kind, extra
        self.words = np.append(vocabulary(seed), CHAT_RARE_WORD).astype(object)
        for position, word in _CHAT_RANKS.items():
            self.words[position - 1] = word
        self.weights = np.append(zipf_weights(len(self.words) - 1), 0.0)
        self.places = {word: i for i, word in enumerate(self.words)}
        self.repeated = [
            self._tokens(_rng(seed, 11, i), 1)[0] if kind == "ties" else None
            for i in range(_CHAT_REPEATED_TEXTS)
        ]
        self.rare = {docs // 3, 2 * docs // 3}
        self.threads = max(1, docs * 10 // 64)

    def _tokens(self, rng, count):
        lengths = rng.integers(5, 41, count)
        tokens = rng.choice(len(self.words), lengths.sum(), p=self.weights)
        return np.split(tokens, np.cumsum(lengths)[:-1])

    def _batch_tokens(self, start):
        """Word indexes of each text of one whole batch."""
        rng = _rng(self.seed, 12, start)
        texts = self._tokens(rng, _CHAT_BATCH)
        if self.kind == "ties":
            picks = rng.integers(0, 3 * _CHAT_REPEATED_TEXTS, _CHAT_BATCH)
            texts = [
                self.repeated[pick] if pick < _CHAT_REPEATED_TEXTS else text
                for text, pick in zip(texts, picks)
            ]
        for offset, text in enumerate(texts):
            position = start + offset
            if position % 700 == 350:
                texts[offset] = np.append(text, [self.places[word] for word in CHAT_PHRASE])
            elif position in self.rare:
                texts[offset] = np.append(text, self.places[CHAT_RARE_WORD])
        return texts

    def rows(self, start):
        """The batch of up to 1,000 messages beginning at a multiple of 1,000."""
        rng = _rng(self.seed, 13, start)
        count = _CHAT_BATCH
        channel = rng.choice(len(CHAT_CHANNELS), count, p=zipf_weights(len(CHAT_CHANNELS), 0.5))
        author = rng.choice(CHAT_AUTHORS, count, p=zipf_weights(CHAT_AUTHORS, 0.6))
        others = rng.integers(0, CHAT_AUTHORS, (count, 5))
        thread = rng.integers(0, self.threads, count)
        kind = rng.choice(len(CHAT_MESSAGE_KINDS), count, p=[0.7, 0.1, 0.1, 0.05, 0.05])
        within = rng.random(count)
        replies = rng.geometric(0.4, count) - 1
        vectorize = text_vector if self.kind == "distinct" else word_count_vector
        rows = []
        for i, tokens in enumerate(self._batch_tokens(start)[: self.docs + self.extra - start]):
            text = " ".join(self.words[tokens])
            seconds = int((start + i + within[i]) / self.docs * 365 * 86400)
            ts = CHAT_EPOCH + timedelta(seconds=seconds)
            people = dict.fromkeys([author[i], *others[i][: thread[i] % 6]])
            rows.append(
                {
                    "id": f"m{start + i:07d}",
                    "channel_id": CHAT_CHANNELS[channel[i]],
                    "author_id": f"p{author[i]}",
                    "thread_id": f"t{thread[i]}",
                    "participants": [f"p{person}" for person in people],
                    "kind": CHAT_MESSAGE_KINDS[kind[i]],
                    "month": ts.strftime("%Y-%m"),
                    "ts": ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "reply_count": int(replies[i]),
                    "text": text,
                    "vector": vectorize(text).tolist(),
                }
            )
        return rows

    def batches(self):
        for start in range(0, self.docs, _CHAT_BATCH):
            yield self.rows(start)[: self.docs - start]

    def later_rows(self):
        """The ``extra`` messages after the first ``docs``."""
        first = self.docs - self.docs % _CHAT_BATCH
        starts = range(first, self.docs + self.extra, _CHAT_BATCH)
        rows = [row for start in starts for row in self.rows(start)]
        return rows[self.docs - first :]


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
