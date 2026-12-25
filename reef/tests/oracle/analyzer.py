"""The one place where the oracle touches Reef: its analyzer, taken as an input.

Stemming, stopwords and folding are not what the oracle checks. Scoring and matching on the tokens is.
"""

from reef.text import tokenize


def reef_tokens(value, config):
    return tokenize(value, config)
