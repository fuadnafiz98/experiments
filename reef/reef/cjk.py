"""Dictionary-based analyzers for Chinese, Japanese, and Korean fields."""

import unicodedata
from functools import lru_cache
from threading import local

import regex

CJK_TOKENIZERS = frozenset({"smartcn", "kuromoji", "nori"})
_GRAPHEME = regex.compile(r"\X")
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
    # Map each normalized code point to the original grapheme for highlighting.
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


def _chinese(text):
    import rjieba
    import snowballstemmer

    stemmer = snowballstemmer.stemmer("english")
    for word, start, end in rjieba.tokenize(text):
        if word.isspace():
            continue
        if word.isascii() and word.isalpha():
            word = stemmer.stemWord(word.lower())
        yield (word if any(character.isalnum() for character in word) else None), start, end


@lru_cache(maxsize=1)
def _japanese_tokenizer():
    from janome.tokenizer import Tokenizer

    return Tokenizer()


def _japanese(text):
    offset = 0
    for token in _japanese_tokenizer().tokenize(text):
        start = text.index(token.surface, offset)
        offset = start + len(token.surface)
        if not any(character.isalnum() for character in token.surface):
            continue
        word = token.base_form if token.base_form != "*" else token.surface
        if token.part_of_speech.split(",", 1)[0] in _JAPANESE_STOP_TAGS or word in _JAPANESE_STOPWORDS:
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
    if tokenizer == "nori":
        yield from _korean(text)
        return
    normalized, offsets = _normalize_width(text)
    analyze = _chinese if tokenizer == "smartcn" else _japanese
    for word, start, end in analyze(normalized):
        yield word, offsets[start][0], offsets[end - 1][1]
