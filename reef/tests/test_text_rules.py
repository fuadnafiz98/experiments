"""The words that languages, dictionaries, stopword lists and folding give, and older databases."""

import gzip
import random
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from conftest import verified, write

from reef import builder, index, text
from reef.index_meta import TEXT_RULES, field_sets
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store
from reef.text import tokenize, tokenize_phrase, tokenize_query
from reef.worker import MAINTAIN, Worker

OLDER = Path(__file__).parent / "data" / "text-rules-1.db.gz"
CHINESE = {"tokenizer": "smartcn"}
JAPANESE = {"tokenizer": "kuromoji"}
KOREAN = {"tokenizer": "nori"}
SENTENCES = {
    "smartcn": ["南京市长江大桥", "上海浦东国际机场", "我在北京大学学习计算机科学。", "两台计算机网络",
                "中华人民共和国", "国际机场", "长江很长", "ＡＢＣ公司的卡拉OK", "机场，上海"],
    "kuromoji": ["関西国際空港に行きました", "寿司を食べました。", "日本経済新聞を読む", "国際空港",
                 "東京都庁の情報処理学会", "シニアソフトウェアエンジニアになる", "行き先は空港です"],
    "nori": ["서울대학교에서 공부했습니다", "한국어를 공부하는 학생", "가방에 들어가신다"],
}  # fmt: skip


def options(tokenizer):
    return {"type": "string", "full_text_search": {"tokenizer": tokenizer}}


def both(client, monkeypatch, body):
    """Return the rows of a query, the same from the index and from the scan."""
    found = []
    for enabled in "10":
        monkeypatch.setenv("REEF_INDEX", enabled)
        answer = client.post("/v2/namespaces/n/query", json={"limit": 50, **body})
        assert answer.status_code == 200, answer.text
        found.append(answer.json()["rows"])
    assert found[0] == found[1]
    return found[0]


def fill(client, texts, config):
    rows = [{"id": number, "t": value} for number, value in enumerate(texts)]
    body = {"schema": {"t": {"type": "string", "full_text_search": config}}, "upsert_rows": rows}
    assert client.post("/v2/namespaces/n", json=body).status_code == 200


def ids(client, monkeypatch, operator, query, *extra):
    condition = ["t", operator, query, *extra]
    if operator == "BM25":
        return sorted(row["id"] for row in both(client, monkeypatch, {"rank_by": condition}))
    body = {"rank_by": ["id", "asc"], "filters": condition}
    return [row["id"] for row in both(client, monkeypatch, body)]


@pytest.mark.parametrize(
    ("config", "sentence", "parts"),
    [
        (CHINESE, "南京市长江大桥", "长江 南京 大桥 南京市 长江大桥"),
        (CHINESE, "上海浦东国际机场", "机场 上海 浦东 国际 国际机场 上海浦东国际机场"),
        (CHINESE, "我在北京大学学习计算机科学", "计算机 科学 北京 大学 北京大学 计算机科学"),
        (CHINESE, "南京长江大桥", "长江大桥"),
        (JAPANESE, "関西国際空港に行きました", "関西 国際 空港 関西国際空港 行く"),
        (JAPANESE, "日本経済新聞を読む", "日本 経済 新聞 日本経済新聞"),
        (JAPANESE, "シニアソフトウェアエンジニア", "シニア ソフトウェア エンジニア"),
    ],
)
def test_a_part_of_a_compound_word_is_found(client, monkeypatch, config, sentence, parts):
    fill(client, [sentence, "寿司"], config)
    for part in parts.split():
        for operator in ("BM25", "ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"):
            assert ids(client, monkeypatch, operator, part) == [0], (part, operator)


@pytest.mark.parametrize(
    ("config", "sentence", "phrase", "found"),
    [
        (CHINESE, "南京市长江大桥", "南京市长江", True),
        (CHINESE, "南京市长江大桥", "南京市长江大桥", True),
        (CHINESE, "南京市长江大桥", "长江 大桥", True),
        (CHINESE, "南京市长江大桥", "大桥 长江", False),
        (CHINESE, "南京市长江大桥", "南京 长江", False),
        (CHINESE, "南京市长江大桥", "南京市 大桥", False),
        (CHINESE, "上海的国际机场", "上海国际机场", False),
        (CHINESE, "我在北京大学学习计算机科学", "大学学习计算机", True),
        (CHINESE, "我在北京大学学习计算机科学", "北京 学习", False),
        (JAPANESE, "関西国際空港に行きました", "国際空港に行く", True),
        (JAPANESE, "関西国際空港に行きました", "空港 行く", True),
        (JAPANESE, "関西国際空港に行きました", "国際 行く", False),
        (JAPANESE, "関西国際空港に行きました", "関西 空港", False),
    ],
)
def test_a_phrase_follows_the_text_through_compound_words(
    client, monkeypatch, config, sentence, phrase, found
):
    fill(client, [sentence, "寿司"], config)
    assert ids(client, monkeypatch, "ContainsTokenSequence", phrase) == [0] * found


def test_the_last_word_as_prefix_is_the_whole_compound():
    assert tokenize_query("上海计算机", CHINESE, last_as_prefix=True) == (["上海"], "计算机")
    assert tokenize_phrase("上海计算机", CHINESE) == ["上海", "计算机"]
    short = CHINESE | {"max_token_length": 6}
    assert tokenize_query("上海计算机", short, last_as_prefix=True)[1] is None


@pytest.mark.parametrize("tokenizer", SENTENCES)
def test_dictionary_texts_answer_alike_from_index_and_scan(client, monkeypatch, tokenizer):
    rng = random.Random(3)
    texts = ["".join(rng.choices(SENTENCES[tokenizer], k=rng.randint(1, 3))) for _ in range(40)]
    fill(client, texts, {"tokenizer": tokenizer})
    for _ in range(40):
        source = rng.choice(SENTENCES[tokenizer])
        start = rng.randrange(len(source))
        query = source[start : start + rng.randint(1, 8)]
        for operator in ("BM25", "ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"):
            ids(client, monkeypatch, operator, query)
        for operator in ("BM25", "ContainsAllTokens", "ContainsAnyToken"):
            ids(client, monkeypatch, operator, query, {"last_as_prefix": True})


def highlighted(client, monkeypatch, query, **extra):
    how = {"fragment_by": "word", "include_offsets": "codepoints", "fragment_limit": 100, **extra}
    rows = both(
        client,
        monkeypatch,
        {"rank_by": ["t", "BM25", query], "compute_attributes": {"h": ["Highlight", "t", how]}},
    )
    return {row["id"]: row["h"] for row in rows}


@pytest.mark.parametrize(
    ("config", "sentence", "query", "expected"),
    [
        (True, "raise max_tokens first", "max_tokens", ["max_tokens"]),
        (True, "call foo.bar now", "foo.bar", ["foo.bar"]),
        (True, "we ship 🚀 today", "🚀", ["🚀"]),
        (True, "a naïve one can't", "naïve can't", ["naïve", "can't"]),
        ({"tokenizer": "whitespace"}, "Hello, world", "Hello,", ["Hello,"]),
        ({"ascii_folding": True}, "one ħello", "hello", ["ħello"]),
        ({"stemming": True}, "she was running", "runs", ["running"]),
        ({"tokenizer": "word_v2"}, "南京市", "京", ["京"]),
        (CHINESE, "南京市长江大桥", "长江", ["长江大桥"]),
        (JAPANESE, "関西国際空港に行きました", "行く", ["行き"]),
    ],
)
def test_word_fragments_are_the_words_of_the_analyzer(
    client, monkeypatch, config, sentence, query, expected
):
    fill(client, [sentence], config)
    found = highlighted(client, monkeypatch, query)[0]
    assert sorted(hit["text"] for hit in found) == sorted(expected)
    for hit in found:
        start, end = hit["fragment_range"]
        assert sentence[start:end] == hit["text"] and hit["match_ranges"]


def test_a_match_range_covers_the_part_that_matched_or_the_whole_word(client, monkeypatch):
    fill(client, ["南京市长江大桥"], CHINESE)
    (hit,) = highlighted(client, monkeypatch, "长江")[0]
    assert (hit["fragment_range"], hit["match_ranges"]) == ([3, 7], [[3, 5]])
    (hit,) = highlighted(client, monkeypatch, "长江大桥", fragment_by="none")[0]
    assert hit["match_ranges"] == [[3, 7]]


@pytest.mark.parametrize("tokenizer", SENTENCES)
def test_every_document_that_ranks_has_a_word_fragment(client, monkeypatch, tokenizer):
    rng = random.Random(4)
    texts = ["".join(rng.choices(SENTENCES[tokenizer], k=rng.randint(1, 3))) for _ in range(30)]
    fill(client, texts, {"tokenizer": tokenizer})
    for value in texts:
        found = highlighted(client, monkeypatch, value)
        assert found and all(found.values()), value


def test_word_fragments_with_other_clauses_in_the_ranking(client):
    schema = {"t": options("kuromoji"), "title": {"type": "string", "full_text_search": True}}
    row = {"id": 1, "t": "関西国際空港に行きました", "title": "Kansai airport"}
    client.post("/v2/namespaces/n", json={"schema": schema, "upsert_rows": [row]})
    rank_by = ["Sum", [["title", "BM25", "airport"], ["t", "BM25", "空港"]]]
    body = {"rank_by": rank_by, "limit": 1}
    body["compute_attributes"] = {"h": ["Highlight", "t", {"fragment_by": "word"}]}
    answer = client.post("/v2/namespaces/n/query", json=body)
    assert answer.status_code == 200, answer.text
    assert [hit["text"] for hit in answer.json()["rows"][0]["h"]] == ["関西国際空港"]


def test_stopwords_are_those_of_the_snowball_lists(client, monkeypatch):
    german = {"language": "german", "remove_stopwords": True}
    fill(client, ["drei kleine Katzen", "aber die Katzen"], german)
    assert ids(client, monkeypatch, "BM25", "drei") == [0]
    assert ids(client, monkeypatch, "BM25", "kleine") == [0]
    assert ids(client, monkeypatch, "BM25", "aber die") == []
    counts = {language: len(text._stopwords(language)) for language in sorted(text.STOPWORDS)}
    assert counts == {
        "danish": 94, "dutch": 101, "finnish": 229, "french": 154, "german": 231, "hungarian": 198,
        "italian": 279, "norwegian": 172, "portuguese": 203, "russian": 159, "spanish": 308,
        "swedish": 114,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("word", "other"),
    [("fiets", "fietsen"), ("huis", "huizen"), ("kat", "katten"), ("boom", "bomen"), ("loop", "lopen")],
)
def test_dutch_word_forms_find_each_other(word, other):
    config = {"language": "dutch", "stemming": True}
    assert tokenize(word, config) == tokenize(other, config)


@pytest.mark.parametrize(
    ("word", "folded"),
    [
        ("ħello", "hello"), ("ƀar", "bar"), ("Ǿre", "ore"), ("Ŋa", "na"), ("ſtraße", "strasse"),
        ("ǥo", "go"), ("ça", "ca"), ("ñandú", "nandu"), ("Łódź", "lodz"), ("œuvre", "oeuvre"),
        ("ǧ", "g"), ("мир", "мир"), ("ώρα", "ώρα"), ("東京", "東京"),
    ],
)  # fmt: skip
def test_every_character_with_an_ascii_form_is_folded(word, folded):
    assert tokenize(word, {"ascii_folding": True, "tokenizer": "whitespace"}) == [folded]


@pytest.fixture
def older(tmp_path, monkeypatch):
    """A function that opens the older database; its worker queues builds but does not run them."""
    monkeypatch.setattr(builder, "GROUP_ROWS", 4)
    monkeypatch.setattr(builder, "CLEAR_ROWS", 7)
    path = tmp_path / "older.db"
    path.write_bytes(gzip.decompress(OLDER.read_bytes()))

    def opened():
        store = Store(path)
        store.worker = Worker(store, {builder.BUILD: None, MAINTAIN: None})
        return store

    return opened


QUERIES = {
    "zh": ["长江", "机场", "计算机", "北京大学"],
    "ja": ["空港", "食べる", "新聞"],
    "de": ["drei", "kleine katze", "die"],
    "nl": ["fiets", "huizen"],
    "folded": ["hello", "bar cafe"],
    "en": ["run cat"],
    "body": ["drei", "hello", "kleine hunde"],
}


def assert_like_the_scan(store, name):
    """Check every query against the documents and return the paths of the BM25 queries by attribute."""
    paths = {}
    with store.transaction() as db:
        info = store.info(db, name)
        assert index.current(db, info)
        assert index.verify(store, db, name) == []
        rows = list(store.documents(db, name))
        for field in info["schema"].keys() & QUERIES.keys():
            for query in QUERIES[field]:
                bodies = [{"rank_by": [field, "BM25", query], "limit": 9}]
                bodies += [
                    {"rank_by": ["id", "asc"], "limit": 90, "filters": [field, operator, query]}
                    for operator in ("ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence")
                ]
                for body in bodies:
                    source = IndexedSource(store, db, info)
                    found = search(source, body, info["schema"], info["metric"])[0]
                    expected = search(ListSource(rows), body, info["wanted_schema"], info["metric"])[0]
                    if info["schema"][field] == info["wanted_schema"][field] or name == "settled":
                        assert found == expected, body
                    if body is bodies[0]:
                        paths[field] = source.plans[0][0]
    return paths


def steps(store, name):
    """Run the build of a namespace; check its answers after every step."""
    done = False
    while not done:
        with store.transaction(write=True) as db:
            done = builder._step_sets(store, db, name, 0.0)
        assert_like_the_scan(store, name)


@pytest.mark.parametrize("name", ["settled", "starting", "changed", "leaving"])
def test_an_older_text_index_is_built_again_and_never_asked_for_new_words(older, name):
    store = older()
    first = assert_like_the_scan(store, name)
    with store.transaction() as db:
        identity = db.execute("SELECT identity FROM index_meta WHERE name=?", (name,)).fetchone()[0]
    write(store, name, {"upsert_rows": [{"id": 3, "vec": [1, 1], "zh": "长江", "de": "drei"}]})
    write(store, name, {"deletes": [4]})
    steps(store, name)
    last = assert_like_the_scan(store, name)
    if name == "settled":
        scanned = {field for field in first if first[field] != last[field]}
        assert scanned == {"zh", "ja", "de", "nl", "folded"}
    with store.transaction(write=True) as db:
        found = db.execute("SELECT identity FROM index_meta WHERE name=?", (name,)).fetchone()[0]
        assert found == identity
        assert not builder.unfinished_sets(db, name)
        info = store.info(db, name)
        assert "$" not in str(info["wanted_schema"])
    again = older_state(store, name)
    assert older_state(Store(store.path), name) == again


def older_state(store, name):
    with store.transaction() as db:
        signature = db.execute("SELECT signature FROM index_meta WHERE name=?", (name,)).fetchone()[0]
        return signature, field_sets(db, name)


@pytest.mark.parametrize("name", ["settled", "starting", "changed", "leaving"])
def test_an_older_release_distrusts_an_index_with_new_words_at_every_step(older, name):
    """Check the mark that an older release, which compares signatures, does not make."""
    store = older()
    with closing(sqlite3.connect(store.path)) as plain:
        read = "SELECT signature FROM index_meta WHERE name=?"
        done = False
        while not done:
            (signature,) = plain.execute(read, (name,)).fetchone()
            assert (f'"{TEXT_RULES}"' in signature) or name == "leaving"
            with store.transaction(write=True) as db:
                done = builder._step_sets(store, db, name, 0.0)


def test_an_index_without_affected_attributes_stays_as_it_is(tmp_path):
    store = Store(tmp_path / "x.db")
    schema = {"t": {"type": "string", "full_text_search": {"stemming": True, "remove_stopwords": True}}}
    write(store, "n", {"schema": schema, "upsert_rows": [{"id": 1, "t": "running"}]})
    signature, sets = older_state(store, "n")
    assert TEXT_RULES not in signature and sets == []
    assert older_state(Store(store.path), "n") == (signature, sets)


def test_the_backfill_of_a_start_builds_the_words_again(older):
    store = older()
    store.worker = None
    index.backfill(store)
    for name in ("settled", "starting", "changed", "leaving"):
        with store.transaction() as db:
            assert not builder.unfinished_sets(db, name)
        assert verified(store, name) == []
        assert_like_the_scan(store, name)
