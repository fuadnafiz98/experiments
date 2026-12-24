"""Full-text tokenization, normalization, and source positions."""

import unicodedata
from functools import lru_cache, partial

import regex

from .cjk import CJK_TOKENIZERS, dictionary_tokens
from .config import index_settings

_WORD_BOUNDARY = regex.compile(r"\b", regex.WORD)
_WORD_LIKE = regex.compile(r"[\p{L}\p{N}\p{Extended_Pictographic}\p{Regional_Indicator}\u20e3\u05f4]")
_ALPHANUMERIC = regex.compile(r"[\p{Alphabetic}\p{N}]")
_IDEOGRAPHIC = regex.compile(r"\p{Ideographic}")
_EMOJI = regex.compile(r"[\p{Extended_Pictographic}\p{Regional_Indicator}\u20e3]")
_GRAPHEME = regex.compile(r"\X")
_NON_WHITESPACE = regex.compile(r"\P{White_Space}+")
_STOPWORD_LANGUAGES = {
    "danish": "da",
    "dutch": "nl",
    "english": "en",
    "finnish": "fi",
    "french": "fr",
    "german": "de",
    "hungarian": "hu",
    "italian": "it",
    "norwegian": "no",
    "portuguese": "pt",
    "russian": "ru",
    "spanish": "es",
    "swedish": "sv",
}
_ENGLISH_STOPWORDS = frozenset(
    "a an and are as at be but by for if in into is it no not of on or such "
    "that the their then there these they this to was will with".split()
)
_FOLDING = str.maketrans(
    {
        "Æ": "AE",
        "æ": "ae",
        "Œ": "OE",
        "œ": "oe",
        "ß": "ss",
        "ẞ": "SS",
        "Ø": "O",
        "ø": "o",
        "Đ": "D",
        "đ": "d",
        "Ð": "D",
        "ð": "d",
        "Ł": "L",
        "ł": "l",
        "Þ": "TH",
        "þ": "th",
        "ı": "i",
        "Ŧ": "T",
        "ŧ": "t",
        "‘": "'",
        "’": "'",
    }
)


@lru_cache(maxsize=32)
def _stopwords(language):
    if language == "english":
        return _ENGLISH_STOPWORDS
    if language not in _STOPWORD_LANGUAGES:
        raise ValueError(f"unsupported stopword language: {language}")
    import stopwordsiso

    return stopwordsiso.stopwords(_STOPWORD_LANGUAGES[language])


def _stemmer(language):
    import snowballstemmer

    if language not in snowballstemmer.algorithms():
        raise ValueError(f"unsupported stemming language: {language}")
    # Snowball stemmers maintain mutable state while processing a token.
    return snowballstemmer.stemmer(language)


@lru_cache(maxsize=65_536)
def _stem(language, word):
    # A new stemmer each time: it takes a hundredth of the time stemming does.
    return _stemmer(language).stemWord(word)


def _ascii_fold(word):
    parts = []
    for grapheme in _GRAPHEME.findall(word):
        folded = "".join(
            c
            for c in unicodedata.normalize("NFKD", grapheme.translate(_FOLDING))
            if not unicodedata.category(c).startswith("M")
        )
        parts.append(folded if folded and folded.isascii() else grapheme)
    return "".join(parts)


def _legacy_spans(part, tokenizer):
    start = None
    for grapheme in _GRAPHEME.finditer(part):
        first = grapheme.group()[0]
        ideographic = tokenizer == "word_v2" and _IDEOGRAPHIC.fullmatch(first)
        if _ALPHANUMERIC.fullmatch(first) and not ideographic:
            if start is None:
                start = grapheme.start()
            continue
        if start is not None:
            yield start, grapheme.start()
            start = None
        if ideographic or (tokenizer != "word_v0" and _EMOJI.search(grapheme.group())):
            yield grapheme.span()
    if start is not None:
        yield start, len(part)


def _raw_spans(part, tokenizer):
    if tokenizer == "whitespace":
        yield from (match.span() for match in _NON_WHITESPACE.finditer(part))
    elif tokenizer in {"word_v3", "word_v4"}:
        # The regex module gives up the interpreter lock in every match unless told not to. Beside a busy
        # query that made tokenizing ten times slower.
        start = 0
        for boundary in _WORD_BOUNDARY.finditer(part, concurrent=False):
            end = boundary.start()
            if _WORD_LIKE.search(part, start, end, concurrent=False):
                yield start, end
            start = end
        if _WORD_LIKE.search(part, start, concurrent=False):
            yield start, len(part)
    elif tokenizer in {"word_v0", "word_v1", "word_v2"}:
        yield from _legacy_spans(part, tokenizer)
    else:
        raise ValueError(f"unsupported tokenizer: {tokenizer}")


def _analyze(part, config):
    tokenizer = config.get("tokenizer", "word_v4")
    max_length = config.get("max_token_length", 39)
    if tokenizer in CJK_TOKENIZERS:
        for position, (word, start, end) in enumerate(dictionary_tokens(part, tokenizer)):
            if word and len(word.encode()) <= max_length:
                yield word, start, end, position
        return
    language = config.get("language", "english")
    stopwords = _stopwords(language) if config.get("remove_stopwords") else ()
    stem = None
    if config.get("stemming"):
        stem = _stemmer(language).stemWord
        if "stem-cache" not in index_settings.disabled:
            stem = partial(_stem, language)
    for position, (start, end) in enumerate(_raw_spans(part, tokenizer)):
        word = part[start:end]
        if len(word.encode()) > max_length:
            continue
        if not config.get("case_sensitive"):
            word = word.lower()
        if word in stopwords:
            continue
        if stem is not None:
            word = stem(word)
        if config.get("ascii_folding") and not word.isascii():
            word = _ascii_fold(word)
            if not config.get("case_sensitive"):
                word = word.lower()
        yield word, start, end, position


def tokenize(value, config=None):
    """Analyze a string or a string array with an attribute's full-text configuration."""
    config = config if isinstance(config, dict) else {}
    if value is None:
        return []
    parts = value if isinstance(value, (tuple, list)) else [value]
    if not all(isinstance(part, str) for part in parts):
        raise ValueError("text must be a string or an array of strings")
    if config.get("tokenizer") == "pre_tokenized_array":
        if isinstance(value, str):
            raise ValueError("pre-tokenized text requires an array of strings")
        return list(parts)
    return [word for part in parts for word, _, _, _ in _analyze(part, config)]


def tokenize_query(value, config=None, *, last_as_prefix=False):
    """Return the analyzed exact terms and optional final-token prefix.

    There is no prefix if analysis drops the last word, as a stopword or because it is too long: the
    word before it has been typed to its end.
    """
    if value is None:
        raise ValueError("text query must be a string or an array of strings")
    exact = tokenize(value, config)
    if not last_as_prefix or not exact or not _keeps_last_word(value, config):
        return exact, None
    return exact[:-1], exact[-1]


def _keeps_last_word(value, config):
    """Whether the last word of a text, or of the last string with a word, becomes a token."""
    config = config if isinstance(config, dict) else {}
    tokenizer = config.get("tokenizer", "word_v4")
    if tokenizer == "pre_tokenized_array":
        return True
    for part in reversed(value if isinstance(value, (tuple, list)) else [value]):
        if tokenizer in CJK_TOKENIZERS:
            # These name punctuation too, which is not a word.
            words = [
                position
                for position, (_, start, end) in enumerate(dictionary_tokens(part, tokenizer))
                if any(map(str.isalnum, part[start:end]))
            ]
        else:
            words = [position for position, _ in enumerate(_raw_spans(part, tokenizer))]
        if words:
            return words[-1] in {position for *_, position in _analyze(part, config)}
    return False


def tokenize_positions(value, config=None):
    """Preserve positions within a scalar string or a pre-tokenized array."""
    config = config if isinstance(config, dict) else {}
    if config.get("tokenizer") == "pre_tokenized_array":
        return [(word, position) for position, word in enumerate(tokenize(value, config))]
    if not isinstance(value, str):
        raise ValueError("phrase text must be a string")
    return [(word, position) for word, _, _, position in _analyze(value, config)]


def tokenize_spans(value, config=None):
    """Return normalized tokens and half-open offsets into a scalar source string."""
    config = config if isinstance(config, dict) else {}
    return [(word, start, end) for word, start, end, _ in _analyze(value, config)]
