"""The one place where the oracle touches Reef: its analyzer, taken as an input.

The oracle checks scoring and matching on the tokens, not stemming, stopwords and folding.
"""

from reef.text import tokenize


def reef_tokens(value, config):
    return tokenize(value, config)
