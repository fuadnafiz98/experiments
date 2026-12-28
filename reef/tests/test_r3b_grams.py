"""Regex, Glob, IGlob and Fuzzy from the trigram index equal the scan."""

import json
import random
import re

import pytest
import re2
from conftest import add_doubled_postings, settle, verified, write
from test_r2b_attribute_indexes import compare

from reef import attributes, builder, grams, index
from reef.config import index_settings
from reef.filters import _case_variants, _fuzzy_test, _glob_regex, compile_filter
from reef.index_meta import DOUBLED_FORMAT
from reef.source import IndexedSource
from reef.store import Store

WORDS = [
    "kelp",
    "Kelp",
    "KELP",
    "\u212aelp",
    "coral",
    "Coral reef",
    "turbo",
    "TURBOPUFFER",
    "turbopufer",
]
WORDS += [
    "Straße",
    "STRASSE",
    "straẞe",
    "Σίσυφος",
    "ΣΊΣΥΦΟΣ",
    "İstanbul",
    "istanbul",
    "ſea",
    "SEA",
    "naïve",
]
WORDS += ["", " ", "a", "ab", "abc", "ab\0c", "a.b", "a*b", "[x]", "x\ny", "𝄞𝄞𝄞", "𝄞𝄞𝄞𝄞", "report.pdf"]
OPTED = {"regex": True, "glob": True, "fuzzy": True}
SCHEMA = {
    "s": {"type": "string", "filterable": True, **OPTED},
    "t": {"type": "string", "full_text_search": True, **OPTED},
    "many": {"type": "[]string", "glob": True, "fuzzy": True},
    "plain": "string",
    "full": "int",
}
REGEXES = [
    "kelp",
    "(?i)kelp",
    "hel+o",
    "(coral|turbo)",
    "(coral|t.)",
    "tu(rbo|na)p",
    "a\\.b",
    "\\Qa.b\\E",
    "^abc$",
]
REGEXES += [
    "\\w+fer",
    "[a-z]+",
    "",
    "ab",
    "x\\ny",
    "ab\\x00c",
    "𝄞{3}",
    "(?i)stra(ß|ss)e",
    "(?i)ſea",
    "(kelp)+",
    "k?elp",
]
REGEXES += [
    "(reef)?",
    "\\bree[f]",
    "rep(ort)?\\.pdf",
    "co(ra|xx){1,2}l",
    "a{2}bc",
    "(?i:sea)|(?-i:kelp)",
]
GLOBS = [
    "*elp*",
    "*kelp",
    "kelp",
    "*.pdf",
    "*",
    "",
    "?elp*",
    "*{ora,urb}*",
    "*[[]x]*",
    "**/x",
    "*a\\*b*",
    "*straße*",
]
GLOBS += [
    "*σίσ*",
    "*συφος",
    "*istan*",
    "*ab\0c*",
    "*b\0*",
    "*𝄞𝄞𝄞",
    "*x\ny*",
    "*ab*",
    "*reef",
    "t*ffer",
    "*{a,bcd}*",
]
QUERIES = [
    "turbopuffer",
    "turbopufer",
    "kelp",
    "KELP",
    "strasse",
    "straße",
    "coral reef",
    "corl ref",
    "istanbul",
]
QUERIES += ["ab", "ab\0cde", "𝄞𝄞𝄞𝄞𝄞𝄞", "report.pfd"]


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "x.db")


def text(rng):
    return rng.choice(["", " ", "/", "-"]).join(rng.choices(WORDS, k=rng.choice([1, 1, 2, 4])))


def document(rng, key):
    row = {"s": text(rng), "t": text(rng), "plain": text(rng), "full": rng.randrange(20)}
    row["many"] = [text(rng) for _ in range(rng.randrange(4))]
    row = {name: None if rng.random() < 0.05 else value for name, value in row.items()}
    return {"id": key} | {name: value for name, value in row.items() if rng.random() > 0.05}


def seed(store, rng, count=250, schema=SCHEMA):
    write(store, "ns", {"schema": schema, "upsert_rows": [document(rng, i) for i in range(count)]})
    changed = rng.sample(range(count), 60)
    write(store, "ns", {"upsert_rows": [document(rng, i) for i in changed[:20]]})
    write(store, "ns", {"patch_rows": [{"id": i, "s": text(rng), "many": None} for i in changed[20:40]]})
    write(
        store,
        "ns",
        {"patch_rows": [{"id": i, "full": 3} for i in changed[:10]], "deletes": changed[40:]},
    )


def fuzzy(rng, name):
    steps = [{"min_query_chars": 3 * (d + 1) + rng.randrange(3), "distance": d} for d in range(3)]
    steps = steps[: rng.choice([1, 2, 3])]
    if any(low["min_query_chars"] >= high["min_query_chars"] for low, high in zip(steps, steps[1:])):
        steps = steps[-1:]
    options = {"max_edit_distance": steps} | rng.choice([{}, {"case_sensitive": False}])
    return [name, "Fuzzy", rng.choice(QUERIES), options]


def pattern(rng):
    name = rng.choice(["s", "s", "t", "many"])
    if name != "many" and rng.random() < 0.4:
        return [name, "Regex", rng.choice(REGEXES)]
    return [name, rng.choice(["Glob", "IGlob", "IGlob", "NotGlob", "NotIGlob"]), rng.choice(GLOBS)]


LEAVES = {
    "pattern-grams": pattern,
    "fuzzy-grams": lambda rng: fuzzy(rng, rng.choice(["s", "t", "many"])),
}


def make_filter(rng, leaf, depth=0):
    roll = rng.random()
    if depth < 3 and roll < 0.4:
        children = [make_filter(rng, leaf, depth + 1) for _ in range(rng.choice([1, 2, 2, 3]))]
        return [rng.choice(["And", "Or", "Or"]), children]
    if depth < 3 and roll < 0.45:
        return ["Not", make_filter(rng, leaf, depth + 1)]
    if roll < 0.55:
        return rng.choice(
            [["full", "Lt", 9], ["plain", "Eq", "kelp"], ["t", "ContainsAnyToken", "coral kelp"]]
        )
    return (rng.choice([*LEAVES.values()]) if roll < 0.6 else leaf)(rng)


def request(rng, expr):
    body = rng.choice(
        [
            {"rank_by": ["full", "asc"], "limit": rng.choice([3, 500])},
            {"rank_by": ["id", "desc"], "limit": 500, "include_attributes": True},
            {"rank_by": ["t", "BM25", "coral turbo"], "limit": 9},
            {"aggregate_by": {"n": ["Count"]}},
            {"aggregate_by": {"n": ["Count"]}, "group_by": ["full"], "limit": 50},
        ]
    )
    return body | {"filters": expr}


@pytest.mark.parametrize("item", LEAVES)
@pytest.mark.parametrize("common", [1, 2, 8])
def test_random_filters_answer_as_the_scan_does(store, monkeypatch, item, common):
    monkeypatch.setattr(grams, "COMMON", common)
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", rng_fraction := 1 if common < 8 else 4)
    rng = random.Random(f"{item}/{common}/{rng_fraction}")
    seed(store, rng)
    assert verified(store, "ns") == []
    bodies = [request(rng, make_filter(rng, LEAVES[item])) for _ in range(400)]
    indexed = compare(store, bodies)
    monkeypatch.setattr(index_settings, "disabled", frozenset({item}))
    assert indexed["scan"] < compare(store, bodies)["scan"]


def test_every_pattern_alone_answers_as_the_scan_does(store, monkeypatch):
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    rng = random.Random(5)
    seed(store, rng)
    leaves = [[name, "Regex", regex] for name in "st" for regex in REGEXES]
    leaves += [
        [name, op, glob] for name in ("s", "t", "many") for op in ("Glob", "IGlob") for glob in GLOBS
    ]
    leaves += [fuzzy(rng, name) for name in ("s", "t", "many") for _ in range(60)]
    shapes = {"rank_by": ["id", "asc"], "limit": 500}, {"aggregate_by": {"n": ["Count"]}}
    paths = compare(store, [shape | {"filters": leaf} for leaf in leaves for shape in shapes])
    assert paths["candidates"] > paths["scan"]


ATOMS = [
    "a",
    "ab",
    "abc",
    "Kelp",
    "ß",
    "é",
    "\\.",
    "\\d",
    "\\w",
    ".",
    "[a-c]",
    "[^a]",
    "[]a]",
    "[[:alpha:]b]",
]
ATOMS += [
    "[a\\]b]",
    "[a-z&&[^s]]",
    "\\Qa.b\\E",
    "\\Qab",
    "\\x41",
    "\\x{e9}",
    "\\n",
    "^",
    "$",
    "\\b",
    "\\B",
    "\\A",
]
ATOMS += [
    "\\z",
    "(?i)",
    "(?s-i)",
    "{",
    "}",
    "]",
    "-",
    "{,3}",
    "{a",
    "\\pL",
    "\\p{Lu}",
    "\\PN",
    "(?:)",
    "\\-",
    "ſ",
    " ",
]
REPETITIONS = [*[""] * 8, *"*+?", "*?", "+?", "??", "{2}", "{0}", "{1,}", "{0,2}", "{2,3}?", "{1}"]
GROUPS = ["(", "(?:", "(?P<n{}>", "(?i:", "(?s:"]
NOISE = "aAbBcCkKelpsSſßé.0 \nσς]{},3-\u212a"


def random_regex(rng, depth=0):
    found = ""
    for _ in range(rng.randrange(1, 5)):
        atom = rng.choice(ATOMS)
        if depth < 4 and rng.random() < 0.25:
            branches = [random_regex(rng, depth + 1) for _ in range(rng.randrange(1, 4))]
            atom = rng.choice(GROUPS).format(rng.randrange(10**9)) + "|".join(branches) + ")"
        found += atom + rng.choice(REPETITIONS)
    return found


def text_like(rng, regex):
    """Return parts of the literal characters of an expression, so that it often matches."""
    literal = re.sub(r"[()?:*+|\\\[\]]", "", regex)
    found = ""
    for _ in range(rng.randrange(4)):
        start = rng.randrange(len(literal) + 1)
        found += literal[start : start + rng.randrange(1, 7)] + "".join(
            rng.choices(NOISE, k=rng.randrange(3))
        )
    return found


def held(need, found):
    return all(gram in found for gram in need.grams) and all(
        any(held(one, found) for one in choice) for choice in need.choices
    )


def test_what_a_random_regex_needs_is_in_every_match():
    rng = random.Random(1)
    options = re2.Options()
    options.log_errors = False
    matched = 0
    for _ in range(15_000):
        regex = random_regex(rng)
        try:
            compiled = re2.compile(regex, options)
        except re2.error:
            continue
        need = grams.pattern_need(regex)
        for _ in range(0 if need == grams.EVERYTHING else 30):
            candidate = text_like(rng, regex)
            if compiled.search(candidate):
                matched += 1
                assert held(need, set(grams.grams(candidate.casefold()))), (regex, candidate, need)
    assert matched > 1000


def test_characters_that_a_pattern_takes_for_the_same_fold_the_same():
    """Check every character: the folds of RE2 and IGlob are within str.casefold, and that is stable."""
    for group in _case_variants().values():
        assert len({char.casefold() for char in group}) == 1, group
    every = "".join(chr(code) for code in range(1, 0x20000) if not 0xD800 <= code < 0xE000)
    assert every.casefold().casefold() == every.casefold()
    for char in every:
        if len({char, char.lower(), char.upper(), char.casefold()}) > 1:
            for found in re2.compile("(?i)" + re2.escape(char)).finditer(every):
                assert found[0].casefold() == char.casefold(), (char, found[0])


def test_what_a_fuzzy_needs_is_in_every_match():
    rng = random.Random(2)
    matched = 0
    for _ in range(20_000):
        distance = rng.randrange(3)
        query = "".join(rng.choices("abAB ßſsé\0i\u0130", k=rng.randrange(1, 16)))
        steps = [{"min_query_chars": 3 * (distance + 1), "distance": distance}]
        options = {"case_sensitive": rng.random() < 0.5, "max_edit_distance": steps}
        edited = list(query)
        for _ in range(rng.randrange(distance + 2)):
            place = rng.randrange(len(edited) + 1)
            edited[place : place + rng.randrange(2)] = rng.choices("abß ", k=rng.randrange(2))
        candidate = "".join(rng.choices("ab\0", k=2) + edited)
        if _fuzzy_test(query, options)(candidate):
            matched += 1
            need = grams.fuzzy_need(query, options)
            assert held(need, set(grams.grams(candidate.casefold()))), (query, candidate, options)
    assert matched > 3000


@pytest.mark.parametrize(
    ("regex", "found"),
    [
        ("hel+o", (("hel",), ())),
        ("wal(rus|nut)$", (("wal",), ({("rus",), ("nut",)},))),
        ("ab|abcd", ((), ())),
        ("[a-z]+", ((), ())),
        ("a.b.c", ((), ())),
        ("(?i)ÉLAN", (("éla", "lan"), ())),
    ],
)
def test_the_trigrams_of_a_pattern(regex, found):
    need = grams.pattern_need(regex)
    assert (need.grams, tuple({one.grams for one in choice} for choice in need.choices)) == found


def test_a_deeply_nested_pattern_is_left_to_the_scan():
    nested = "(xyz|" * 60 + "abc" + ")" * 60
    assert grams.pattern_need(nested) == grams.EVERYTHING
    assert grams.pattern_need("(" * 900 + "abc" + ")" * 900) == grams.EVERYTHING
    assert grams.pattern_need("|".join(["abc"] * 500)) == grams.EVERYTHING
    globs = ["s", "Glob", "{xyz," * 9 + "abc" + "}" * 9]
    assert compile_filter(globs, SCHEMA)({"s": "abc"})


PLANNED = {
    "pattern-grams": [
        ["s", "Regex", "bo-0*1[5]"],
        ["s", "Glob", "*bo-??15"],
        ["s", "IGlob", "*BO-??15"],
        ["Or", [["s", "Regex", "bo-0015$"], ["tags", "Glob", "*g-15"]]],
    ],
    "fuzzy-grams": [
        ["s", "Fuzzy", "turo-0015", {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]}],
        ["tags", "Fuzzy", "tag", {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]}],
    ],
}


@pytest.mark.parametrize("item", LEAVES)
def test_the_plan_header_shows_the_index(client, monkeypatch, item):
    """Check attributes that are not filterable otherwise, and that one without the options is scanned."""
    rows = [
        {"id": i, "s": f"{'turbo' if i % 5 == 0 else 'reef'}-{i:04}", "tags": [f"tag-{i % 99}"], "n": i}
        for i in range(2000)
    ]
    schema = {
        "s": {"type": "string", **OPTED},
        "tags": {"type": "[]string", "glob": True, "fuzzy": True},
    }
    url = "/v2/namespaces/ns"
    assert client.post(url, json={"schema": schema | {"n": "int"}, "upsert_rows": rows}).is_success
    settle(client)

    def ask(body):
        answer = client.post(f"{url}/query", json=body)
        assert answer.status_code == 200, answer.text
        found = answer.json()
        return answer.headers["x-reef-plan"], found.get("rows") or found.get("aggregations")

    for expr in PLANNED[item]:
        for body in ({"rank_by": ["n", "desc"], "limit": 500}, {"aggregate_by": {"n": ["Count"]}}):
            body = body | {"filters": expr}
            plan, found = ask(body)
            assert plan == "candidates", body
            explained = client.post(f"{url}/explain_query", json=body).json()["plan_text"]
            assert explained.startswith("candidates ")
            with monkeypatch.context() as patch:
                patch.setattr(index_settings, "disabled", frozenset({item}))
                assert ask(body) == ("scan", found)
            with monkeypatch.context() as patch:
                patch.setenv("REEF_INDEX", "0")
                assert ask(body) == ("scan", found)
    body = {"rank_by": ["n", "desc"], "limit": 5, "filters": ["s", "Regex", "[0-9]5$"]}
    assert ask(body)[0] == "scan"


def rows_of(store, table):
    with store.transaction() as db:
        return db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_only_attributes_that_ask_for_it_have_trigrams(store):
    row = {"id": 1, "s": "kelp forest", "many": ["kelp", "forest"], "plain": "kelp", "t": "a", "full": 1}
    schema = {
        name: {"type": spec["type"]} if isinstance(spec, dict) else spec for name, spec in SCHEMA.items()
    }
    write(store, "ns", {"schema": schema, "upsert_rows": [row]})
    assert rows_of(store, "grams") == rows_of(store, "gram_texts") == 0
    write(store, "opted", {"schema": SCHEMA, "upsert_rows": [row]})
    with store.transaction() as db:
        found = db.execute("SELECT field,count(*) FROM grams GROUP BY field").fetchall()
    assert [tuple(one) for one in found] == [("many", 6), ("s", 9)]
    write(store, "opted", {"upsert_rows": [{"id": 1, "s": "ab"}]})
    assert rows_of(store, "grams") == rows_of(store, "gram_texts") == 0


def in_steps(monkeypatch, act):
    """Let each step of a build do little and call `act` after it."""
    monkeypatch.setattr(index_settings, "drain_pause", 0)
    for name, value in (("FIRST_WORK_MS", 0), ("GROUP_ROWS", 7), ("CLEAR_ROWS", 200)):
        monkeypatch.setattr(builder, name, value)
    steps = []

    def next_size(*args, **options):
        steps.append(None)
        act(len(steps))
        return 0

    monkeypatch.setattr(builder, "next_size", next_size)
    return steps


def follow(store, rng, bodies):
    def act(step):
        if step < 60 and rng.random() < 0.6:
            write(store, "ns", {"upsert_rows": [document(rng, rng.randrange(250)) for _ in range(3)]})
            key = rng.randrange(250)
            write(
                store,
                "ns",
                {"deletes": [key]} if step % 2 else {"patch_rows": [{"id": key, "s": "coral"}]},
            )
        assert verified(store, "ns") == []
        compare(store, rng.sample(bodies, 2))

    return act


def test_an_index_of_an_older_format_gets_its_trigrams_in_the_background(tmp_path, monkeypatch):
    monkeypatch.setattr(index, "rebuild", lambda *args: pytest.fail("rebuilt"))
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    store, rng = Store(tmp_path / "x.db"), random.Random(8)
    seed(store, rng)
    with store.transaction(write=True) as db:
        add_doubled_postings(store, db, "ns")
        signature = json.loads(db.execute("SELECT signature FROM index_meta").fetchone()[0])
        assert signature.pop("grams").keys() == {"s", "t", "many"}
        signature = json.dumps(signature, sort_keys=True, separators=(",", ":"))
        db.execute("UPDATE index_meta SET version=?,signature=?", (DOUBLED_FORMAT, signature))
        for table in grams.TABLES:
            db.execute(f"DROP TABLE {table}")
    store = Store(tmp_path / "x.db")
    bodies = [{"rank_by": ["id", "asc"], "limit": 500, "filters": pattern(rng)} for _ in range(60)]
    with store.transaction() as db:
        info = store.info(db, "ns")
        assert index.current(db, info) and index.status(db, info, 9, 99)["status"] == "updating"
    before = compare(store, bodies)["scan"]
    steps = in_steps(monkeypatch, follow(store, rng, bodies))
    index.backfill(store)
    builder.run_sets(store, "ns")
    assert len(steps) > 10
    assert verified(store, "ns") == []
    with store.transaction() as db:
        info = store.info(db, "ns")
        assert index.valid(db, info) and index.status(db, info, 9, 99) == {"status": "up-to-date"}
    assert rows_of(store, "grams") > 1000
    assert compare(store, bodies)["scan"] < before


def test_the_options_can_change_while_documents_are_written(store, monkeypatch):
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    rng = random.Random(9)
    seed(store, rng, schema=SCHEMA | {"s": {"type": "string"}})
    body = {"rank_by": ["id", "asc"], "limit": 500, "filters": ["s", "Glob", "*Coral*"]}
    assert compare(store, [body]) == {"scan": 1}
    bodies = [body | {"filters": [name, "IGlob", glob]} for name in ("s", "many") for glob in GLOBS]
    steps = in_steps(monkeypatch, follow(store, rng, bodies))
    write(store, "ns", {"schema": {"s": {"type": "string", "glob": True}}})
    assert len(steps) > 10
    assert verified(store, "ns") == []
    assert compare(store, [body]) == {"candidates": 1}
    write(store, "ns", {"schema": {"s": {"type": "string", "glob": True, "regex": True}}})
    assert compare(store, [body | {"filters": ["s", "Regex", "Coral"]}]) == {"candidates": 1}
    write(store, "copy", {"copy_from_namespace": "ns"})
    assert verified(store, "copy") == []
    write(store, "ns", {"schema": {"s": {"type": "string", "glob": False, "regex": False}}})
    assert verified(store, "ns") == []
    assert compare(store, [body]) == {"scan": 1}
    with store.transaction() as db:
        found = db.execute("SELECT DISTINCT name,field FROM grams ORDER BY name,field").fetchall()
    assert [tuple(one) for one in found] == [
        *(("copy", field) for field in ("many", "s", "t")),
        *(("ns", field) for field in ("many", "t")),
    ]


def test_an_aborted_write_leaves_the_trigrams_as_they_were(store):
    rng = random.Random(10)
    seed(store, rng, count=70)
    with pytest.raises(RuntimeError):
        with store.transaction(write=True) as db:
            store.write(db, "ns", {"deletes": [1, 2], "upsert_rows": [document(rng, 3)]})
            raise RuntimeError("abort")
    assert verified(store, "ns") == []


def test_a_missing_trigram_is_found_by_the_verification(store):
    seed(store, random.Random(11), count=70)
    with store.transaction(write=True) as db:
        db.execute(DELETE_ONE)
    assert [problem.split(", e.g.")[0] for problem in verified(store, "ns")] == [
        "ns: 1 grams entries missing"
    ]


DELETE_ONE = """DELETE FROM grams WHERE (field,gram,key) IN
    (SELECT field,gram,key FROM grams WHERE field='s' LIMIT 1)"""


def test_a_common_trigram_is_left_to_the_scan(store):
    rows = [{"id": i, "s": f"reef {i}"} for i in range(400)]
    write(store, "ns", {"schema": {"s": {"type": "string", **OPTED}}, "upsert_rows": rows})
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        assert grams.compiled(source, ["s", "Regex", "reef"], info["schema"], "docs.key") is None
        assert grams.keys(source, ["s", "Regex", "reef 7+$"], info["schema"], 400) >= {"7", "77"}
    assert _glob_regex("*reef*").fullmatch("a reef") is not None
