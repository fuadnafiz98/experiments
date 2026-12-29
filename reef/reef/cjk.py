"""Dictionary-based analyzers for Chinese, Japanese, and Korean fields.

Chinese and Japanese words come with their parts, so that a search for a part finds a compound word.
"""

import unicodedata
from functools import lru_cache
from threading import local

import regex

CJK_TOKENIZERS = frozenset({"smartcn", "kuromoji", "nori"})
COMPOUND_TOKENIZERS = frozenset({"smartcn", "kuromoji"})
MAX_PART_LENGTH = 16
KANJI_LENGTH, KANJI_PENALTY = 2, 3000
OTHER_LENGTH, OTHER_PENALTY = 7, 1700
_GRAPHEME = regex.compile(r"\X")
_HAN = regex.compile(r"\p{Han}+")
_KATAKANA = regex.compile(r"[\u30a0-\u30ff]+")
_JAPANESE_STOP_TAGS = frozenset({"接続詞", "助詞", "助動詞", "記号", "フィラー", "非言語音"})
_JAPANESE_STOPWORDS = frozenset(
    "ある いる する こと なる できる いう これ この それ その もの ため".split()
)
_KOREAN_STOP_TAGS = frozenset(
    (
        "EP EF EC ETN ETM IC JKS JKC JKG JKO JKB JKV JKQ JX JC MAG MAJ MM "
        "SP SSC SSO SC SE XPN XSA XSN XSV UNA NA VSV"
    ).split()
)
_KOREAN = local()


def _normalize_width(text):
    normalized = []
    offsets = []
    for grapheme in _GRAPHEME.finditer(text):
        original = grapheme.group()
        if any("\uff00" <= character <= "\uffef" or character == "\u3000" for character in original):
            piece = unicodedata.normalize("NFKC", original)
        else:
            piece = original
        normalized.append(piece)
        offsets.extend([grapheme.span()] * len(piece))
    return "".join(normalized), offsets


@lru_cache(maxsize=65_536)
def _chinese_parts(word):
    """[(part, start, end)] of the shorter dictionary words of two or more characters in a word."""
    import rjieba

    return [
        (word[start:end], start, end)
        for start in range(len(word))
        for end in range(start + 2, min(len(word), start + MAX_PART_LENGTH) + 1)
        if end - start < len(word)
        and _HAN.fullmatch(word, start, end)
        and rjieba.has_word(word[start:end])
    ]


def _chinese(text):
    import rjieba
    import snowballstemmer

    stemmer = snowballstemmer.stemmer("english")
    for word, start, end in rjieba.tokenize(text):
        if word.isspace():
            continue
        parts = _chinese_parts(word) if len(word) > 2 and _HAN.search(word) else ()
        if word.isascii() and word.isalpha():
            word = stemmer.stemWord(word.lower())
        yield (word if any(character.isalnum() for character in word) else None), start, end, parts


@lru_cache(maxsize=1)
def _japanese_tokenizer():
    from janome.tokenizer import Tokenizer

    return Tokenizer()


def _length_penalty(word):
    """What a long word costs more in Kuromoji's search mode, which prefers the parts of compounds.

    See https://github.com/apache/lucene/blob/main/lucene/analysis/kuromoji/src/java/org/apache/lucene/analysis/ja/JapaneseTokenizer.java
    """
    if len(word) > KANJI_LENGTH and _HAN.fullmatch(word):
        return (len(word) - KANJI_LENGTH) * KANJI_PENALTY
    return max(0, len(word) - OTHER_LENGTH) * OTHER_PENALTY


class _ShortWordDictionary:
    """A dictionary of janome in which long words cost more."""

    def __init__(self, dictionary):
        self._dictionary = dictionary

    def __getattr__(self, name):
        return getattr(self._dictionary, name)

    def lookup(self, text, matcher):
        return [
            (number, word, left, right, cost + _length_penalty(word))
            for number, word, left, right, cost in self._dictionary.lookup(text, matcher)
        ]


@lru_cache(maxsize=1)
def _japanese_part_tokenizer():
    from janome.tokenizer import Tokenizer

    tokenizer = Tokenizer(max_unknown_length=OTHER_LENGTH - 1)
    tokenizer.sys_dic = _ShortWordDictionary(tokenizer.sys_dic)
    return tokenizer


@lru_cache(maxsize=8_192)
def _japanese_parts(word):
    """[(part, start, end)] of a word that Kuromoji's search mode splits, else an empty list.

    What the dictionary does not know is no part, as it is cut at any character.
    """
    from janome.lattice import NodeType

    tokens = list(_japanese_part_tokenizer().tokenize(word))
    if len(tokens) < 2:
        return []
    return [
        (part, start, end)
        for token, (part, start, end) in zip(tokens, _japanese_words(tokens, word), strict=True)
        if part and token.node_type is not NodeType.UNKNOWN
    ]


def _japanese(text):
    for word, start, end in _japanese_words(_japanese_tokenizer().tokenize(text), text):
        surface = text[start:end]
        long = not surface.isascii() and _length_penalty(surface)
        yield word, start, end, _japanese_parts(surface) if long else ()


def _japanese_words(tokens, text):
    """Yield (word, start, end) of janome's tokens of a text, with None for one that is not searched."""
    offset = 0
    for token in tokens:
        start = text.index(token.surface, offset)
        offset = start + len(token.surface)
        word = token.base_form if token.base_form != "*" else token.surface
        if not any(character.isalnum() for character in token.surface):
            word = None
        elif token.part_of_speech.split(",", 1)[0] in _JAPANESE_STOP_TAGS or word in _JAPANESE_STOPWORDS:
            word = None
        elif len(word) >= 4 and word.endswith("ー") and _KATAKANA.fullmatch(word):
            word = word[:-1]
        yield word.lower() if word else None, start, offset


def _korean(text):
    from mecab import MeCab

    if not hasattr(_KOREAN, "tokenizer"):
        _KOREAN.tokenizer = MeCab()
    for token in _KOREAN.tokenizer.parse(text):
        start, end = token.span.start, token.span.end
        feature = token.feature
        if not any(character.isalnum() for character in token.surface):
            continue
        if feature.expression:
            offset = start
            for morpheme in feature.expression.split("+"):
                word, _, tag = morpheme.partition("/")
                tag = tag.split("/", 1)[0]
                if feature.type == "Compound" and text.startswith(word, offset):
                    next_offset = offset + len(word)
                    yield word.lower() if tag not in _KOREAN_STOP_TAGS else None, offset, next_offset
                    offset = next_offset
                else:
                    yield word.lower() if tag not in _KOREAN_STOP_TAGS else None, start, end
        else:
            word = (feature.reading or token.surface).lower()
            yield word if feature.pos not in _KOREAN_STOP_TAGS else None, start, end


def dictionary_tokens(text, tokenizer):
    """Yield (word, start, end, [(part, start, end)]) with None for a word that is not searched."""
    if tokenizer == "nori":
        yield from ((*token, ()) for token in _korean(text))
        return
    normalized, offsets = _normalize_width(text)
    analyze = _chinese if tokenizer == "smartcn" else _japanese
    for word, start, end, parts in analyze(normalized):
        placed = [
            (part, offsets[start + first][0], offsets[start + last - 1][1])
            for part, first, last in parts
        ]
        yield word, offsets[start][0], offsets[end - 1][1], placed
