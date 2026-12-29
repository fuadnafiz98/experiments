"""Full-text tokenization, normalization, and source positions.

An analyzed token is a tuple (word, start, end, position, whole). The position counts the words of
the text. The parts of a compound word have its position, come before it and are not `whole`.

RULES numbers the rules that make tokens. A change of them that `revised` tells apart needs a new
number, so that no index with tokens of other rules is queried; see builder.revise_texts.
"""

import unicodedata
from collections import defaultdict
from functools import lru_cache, partial
from itertools import pairwise

import regex

from .ascii_folding import FOLDED
from .cjk import CJK_TOKENIZERS, COMPOUND_TOKENIZERS, dictionary_tokens
from .config import index_settings
from .stopwords import STOPWORDS

RULES = 2

_WORD_BOUNDARY = regex.compile(r"\b", regex.WORD)
_WORD_LIKE = regex.compile(r"[\p{L}\p{N}\p{Extended_Pictographic}\p{Regional_Indicator}\u20e3\u05f4]")
_ALPHANUMERIC = regex.compile(r"[\p{Alphabetic}\p{N}]")
_IDEOGRAPHIC = regex.compile(r"\p{Ideographic}")
_EMOJI = regex.compile(r"[\p{Extended_Pictographic}\p{Regional_Indicator}\u20e3]")
_GRAPHEME = regex.compile(r"\X")
_NON_WHITESPACE = regex.compile(r"\P{White_Space}+")
_ENGLISH_STOPWORDS = frozenset(
    "a an and are as at be but by for if in into is it no not of on or such "
    "that the their then there these they this to was will with".split()
)
_STOPWORD_LANGUAGES = frozenset(STOPWORDS) | {"english"}
_FOLDING = str.maketrans(FOLDED) | str.maketrans(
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
    if language not in STOPWORDS:
        raise ValueError(f"unsupported stopword language: {language}")
    return frozenset(STOPWORDS[language].split())


def _stemmer(language):
    """A function that stems words with a Snowball stemmer of its own.

    It must not be shared between threads, as it keeps mutable state while it processes a token.
    Dutch words are stemmed twice, since the stem of a plural can be a word with a stem of its own:
    "fietsen" gives "fiets", and "fiets" gives "fiet".
    """
    import snowballstemmer

    if language not in snowballstemmer.algorithms():
        raise ValueError(f"unsupported stemming language: {language}")
    stem = snowballstemmer.stemmer(language).stemWord
    return (lambda word: stem(stem(word))) if language == "dutch" else stem


@lru_cache(maxsize=65_536)
def _stem(language, word):
    """The stem of one word, from a stemmer of its own."""
    return _stemmer(language)(word)


def _ascii_fold(word):
    parts = []
    for grapheme in _GRAPHEME.findall(word):
        folded = "".join(
            c
            for c in unicodedata.normalize("NFKD", grapheme.translate(_FOLDING))
            if not unicodedata.category(c).startswith("M")
        ).translate(_FOLDING)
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
    """The spans of the tokens in a part of a text.

    concurrent=False keeps the regex module from giving up the interpreter lock in every match,
    which would make tokenizing much slower beside a busy query.
    """
    if tokenizer == "whitespace":
        yield from (match.span() for match in _NON_WHITESPACE.finditer(part))
    elif tokenizer in {"word_v3", "word_v4"}:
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


def _word_spans(part, tokenizer):
    """The span of every word in a part of a text, also of words that analysis drops, by position."""
    if tokenizer in CJK_TOKENIZERS:
        return [(start, end) for _, start, end, _ in dictionary_tokens(part, tokenizer)]
    return list(_raw_spans(part, tokenizer))


def _analyze(part, config):
    tokenizer = config.get("tokenizer", "word_v4")
    max_length = config.get("max_token_length", 39)
    if tokenizer in CJK_TOKENIZERS:
        for position, (word, start, end, parts) in enumerate(dictionary_tokens(part, tokenizer)):
            for shorter, first, last in parts:
                if len(shorter.encode()) <= max_length:
                    yield shorter, first, last, position, False
            if word and len(word.encode()) <= max_length:
                yield word, start, end, position, True
        return
    language = config.get("language", "english")
    stopwords = _stopwords(language) if config.get("remove_stopwords") else ()
    stem = None
    if config.get("stemming"):
        stem = _stemmer(language)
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
        yield word, start, end, position, True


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
    return [token[0] for part in parts for token in _analyze(part, config)]


def tokenize_query(value, config=None, *, last_as_prefix=False):
    """Return the analyzed exact terms and optional final-token prefix.

    There is no prefix if analysis drops the last word, as a stopword or because it is too long,
    since the word before it has been typed to its end. The prefix of a compound word is the whole.
    """
    if value is None:
        raise ValueError("text query must be a string or an array of strings")
    exact = tokenize(value, config)
    if not last_as_prefix or not exact or not (tokens := _tokens_of_last_word(value, config)):
        return exact, None
    return exact[:-tokens], exact[-1]


def tokenize_phrase(value, config=None):
    """The words of a text in their order, without the parts of compound words."""
    config = config if isinstance(config, dict) else {}
    if config.get("tokenizer") not in COMPOUND_TOKENIZERS:
        return tokenize(value, config)
    parts = value if isinstance(value, (tuple, list)) else [value]
    return [word for part in parts for word, *_, whole in _analyze(part, config) if whole]


def _tokens_of_last_word(value, config):
    """How many tokens the last word of a text, or of the last string with a word, becomes.

    It is 0 if analysis drops the word, whatever becomes of its parts.
    """
    config = config if isinstance(config, dict) else {}
    tokenizer = config.get("tokenizer", "word_v4")
    if tokenizer == "pre_tokenized_array":
        return 1
    for part in reversed(value if isinstance(value, (tuple, list)) else [value]):
        if tokenizer in CJK_TOKENIZERS:
            words = [
                position
                for position, (_, start, end, _) in enumerate(dictionary_tokens(part, tokenizer))
                if any(map(str.isalnum, part[start:end]))
            ]
        else:
            words = [position for position, _ in enumerate(_raw_spans(part, tokenizer))]
        if words:
            last = [whole for *_, position, whole in _analyze(part, config) if position == words[-1]]
            return len(last) if last and last[-1] else 0
    return 0


def analyze(text, config=None):
    """The analyzed tokens of a string, with half-open offsets into it."""
    return list(_analyze(text, config if isinstance(config, dict) else {}))


def analyze_words(text, config=None):
    """[((start, end), analyzed tokens)] of every word of a string, in the context of the string.

    The offsets of the tokens count from the start of the word. A word that analysis drops has none.
    """
    config = config if isinstance(config, dict) else {}
    spans = _word_spans(text, config.get("tokenizer", "word_v4"))
    found = {span: [] for span in spans}
    for word, start, end, position, whole in _analyze(text, config):
        first = spans[position][0]
        found[spans[position]].append((word, start - first, end - first, position, whole))
    return list(found.items())


def phrase_spans(tokens, words):
    """The spans of the analyzed tokens at every place where they follow each other like `words`.

    A part of a compound word is followed by what begins where it ends, its last part by the next word.
    """
    begins, ends, places = {}, {}, defaultdict(dict)
    for word, start, end, position, _ in tokens:
        begins[position] = min(start, begins.get(position, start))
        ends[position] = max(end, ends.get(position, end))
        places[position, start][word] = end
    following = dict(pairwise(begins))
    spans = []
    for place in list(places) if words else ():
        found = []
        for word in words:
            position, start = place
            if (end := places.get(place, {}).get(word)) is None:
                break
            found.append((start, end))
            if end < ends[position]:
                place = position, end
            else:
                position = following.get(position)
                place = position, begins.get(position)
        else:
            spans += found
    return spans


def revised(config):
    """Whether full-text options give other tokens than they did before RULES had this number."""
    if not isinstance(config, dict):
        return False
    language = config.get("language", "english")
    return bool(
        config.get("tokenizer") in COMPOUND_TOKENIZERS
        or config.get("ascii_folding")
        or config.get("remove_stopwords")
        and language != "english"
        or config.get("stemming")
        and language == "dutch"
    )
