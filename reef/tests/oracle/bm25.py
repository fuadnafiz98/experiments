"""Okapi BM25 with query-term saturation over pre-tokenized documents."""

import math
from collections import Counter

DEFAULTS = {"k1": 1.2, "b": 0.75, "k3": 8.0}


def bm25(corpus, query, *, k1=1.2, b=0.75, k3=8.0, last_as_prefix=False):
    """Score every corpus document; returns {id: (score, tie_key)}.

    corpus maps id -> token list and must be the whole namespace: N, df and the mean
    length never depend on filters, and a document without the text counts as one of length 0. With last_as_prefix the final query token is not an
    exact term; any document token starting with it adds a flat 1.0.
    """
    terms = list(query)
    prefix = terms.pop() if last_as_prefix and terms else None
    wanted = Counter(terms)
    population = len(corpus)
    # A corpus without any token has no hit whose length could be normalized.
    mean_length = sum(len(tokens) for tokens in corpus.values()) / population or 1.0
    frequency = {term: sum(term in tokens for tokens in corpus.values()) for term in wanted}
    result = {}
    for key, tokens in corpus.items():
        counts = Counter(tokens)
        score = 0.0
        for term, repeats in wanted.items():
            tf = counts[term]
            if not tf:
                continue
            df = frequency[term]
            idf = math.log(1 + (population - df + 0.5) / (df + 0.5))
            query_weight = repeats * (k3 + 1) / (repeats + k3)
            length_norm = k1 * (1 - b + b * len(tokens) / mean_length)
            score += idf * query_weight * tf * (k1 + 1) / (tf + length_norm)
        hit = prefix is not None and any(token.startswith(prefix) for token in tokens)
        score += 1.0 if hit else 0.0
        frequencies = tuple(counts[t] for t in wanted)
        result[key] = (score, (frequencies, len(tokens) if any(frequencies) else None, hit))
    return result
