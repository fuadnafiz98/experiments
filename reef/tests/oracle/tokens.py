"""Which tokens a text attribute has. The analyzer is an input of the oracle."""

from contextlib import contextmanager


def whitespace(value, config):
    """Return the tokens of lowercase words separated by blanks, where every word analyzer agrees."""
    parts = [] if value is None else [value] if isinstance(value, str) else value
    if config.get("tokenizer") == "pre_tokenized_array":
        return list(parts)
    if config.get("stemming") or config.get("remove_stopwords"):
        raise NotImplementedError("the whitespace tokenizer neither stems nor removes words")
    return [word for part in parts for word in part.lower().split()]


_current = whitespace


@contextmanager
def analyzer(function):
    """Take the tokens from function(value, config) while the block runs."""
    global _current
    before, _current = _current, function
    try:
        yield
    finally:
        _current = before


def config_of(schema, name):
    entry = schema[name]
    config = entry.get("full_text_search") if isinstance(entry, dict) else None
    if not config:
        raise ValueError(f"{name} has no full_text_search")
    return config if isinstance(config, dict) else {}


def tokens(value, schema, name):
    return _current(value, config_of(schema, name))
