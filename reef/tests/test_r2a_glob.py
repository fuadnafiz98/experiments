"""Glob and IGlob follow the syntax that the filtering page refers to, and stay fast on any pattern."""

import time

import pytest

from reef.filters import compile_filter

MATCHES = [
    ("{a,b{c,d}}", {"a", "bc", "bd"}, {"b", "c", "ab", "a,bc"}),
    ("{{a,b},{c,d}}", {"a", "b", "c", "d"}, {"", "ab", "{a"}),
    ("x{a{b,c{d,e}},f}y", {"xaby", "xacdy", "xacey", "xfy"}, {"xay", "xacy", "xabfy"}),
    ("*.{tar.{gz,xz},zip}", {"a.tar.gz", ".tar.xz", "a.zip"}, {"a.tar", "a.gz"}),
    ("{a,{b?,[cd]*}}", {"a", "bx", "c", "dog"}, {"b", "bxx", "ad"}),
    ("{{a,},b}c", {"ac", "c", "bc"}, {"abc"}),
    ("{{{a}}}", {"a"}, {"{a}", ""}),
    ("a,{b,c},d", {"a,b,d", "a,c,d"}, {"a", "d", "a,b,c,d"}),
    ("{\\{a\\,b\\},c}", {"{a,b}", "c"}, {"a", "b"}),
    ("{[}],[,]}", {"}", ","}, {"[", "]"}),
    ("{**/src/**,foo}", {"src/a", "x/src/b/c", "foo"}, {"src", "xsrc/a", "x/foo"}),
    ("{foo,**/src}", {"foo", "src", "x/y/src"}, {"xsrc"}),
    ("{a,b/**/c}", {"a", "b/c", "b/x/y/c"}, {"b", "bc"}),
    ("[[:digit:]]", {"0", "7"}, {"d", "d]", "a", ":", "[", "]", "٣", ""}),
    ("[[:alpha:]]", {"a", "Z"}, {"5", "é", "_"}),
    ("[[:alnum:]]", {"a", "Z", "3"}, {"_", " ", "é"}),
    ("[[:blank:]]", {" ", "\t"}, {"\n", "a"}),
    ("[[:cntrl:]]", {"\x00", "\x1f", "\x7f", "\n"}, {" ", "a"}),
    ("[[:graph:]]", {"!", "~", "a"}, {" ", "\x7f", "é"}),
    ("[[:lower:]]", {"a", "z"}, {"A", "é", "1"}),
    ("[[:print:]]", {" ", "~", "a"}, {"\t", "\x7f"}),
    ("[[:punct:]]", {"!", "/", ":", "@", "[", "]", "^", "`", "{", "~", "-", "\\"}, {"a", "0", " "}),
    ("[[:space:]]", {" ", "\t", "\n", "\x0b", "\x0c", "\r"}, {"a", "\u00a0"}),
    ("[[:upper:]]", {"A", "Z"}, {"a", "É"}),
    ("[[:xdigit:]]", {"0", "f", "A"}, {"g", "G"}),
    ("[![:digit:]]", {"a", "]", "é"}, {"5", ""}),
    ("[^[:digit:][:space:]]", {"a"}, {"5", " "}),
    ("[[:digit:]a-f]", {"7", "c"}, {"g", ":"}),
    ("[_[:digit:]-]", {"_", "3", "-"}, {".", "a"}),
    ("[-[:digit:]]", {"-", "3"}, {"[", "a"}),
    ("[a-c-e]", {"a", "b", "d", "e"}, {"-", "f"}),
    ("[[:digit:]-z]", {"3", ":", "z"}, {"-", "{"}),
    ("v[[:digit:]][[:digit:]].*", {"v10.txt"}, {"v1.txt", "vd].txt"}),
    ("{[[:digit:]],x{y,[[:upper:]]}}", {"5", "xy", "xQ"}, {"x5", "y"}),
    ("[[:bogus:]]", {"["}, {"b", ":", "b]"}),
    ("[[:digit]", {"[", ":", "d", "t"}, {"5", "]"}),
    ("[:digit:]", {":", "d"}, {"5", "[", "]"}),
    ("[[a]", {"[", "a"}, {"]"}),
    ("[]a]", {"]", "a"}, {"[", "]a]"}),
    ("[!]a]", {"b", "["}, {"]", "a"}),
    ("[]-a]", {"]", "^", "a"}, {"[", "-"}),
    ("[a-]", {"a", "-"}, {"b"}),
    ("[--/]", {"-", ".", "/"}, {",", "0"}),
    ("[\\*]", {"\\", "*"}, {"a"}),
    ("[*]", {"*"}, {"a", ""}),
    ("\\[[:digit:]\\]", {"[:]", "[d]"}, {"[5]", "5"}),
    ("\\{a,b\\}", {"{a,b}"}, {"a", "b"}),
    ("a\\\\b", {"a\\b"}, {"ab", "a\\\\b"}),
]
IGNORING_CASE = [
    ("{A,b{C,d}}x", {"ax", "BCX", "bDx"}, {"bx"}),
    ("[[:upper:]]", {"a", "A"}, {"é", "1", "\u212a"}),
    ("[[:lower:]]", {"a", "A"}, {"É", "1"}),
    ("[^[:lower:]]", {"1", "é", "\u212a"}, {"a", "A"}),
    ("[[:digit:]É]", {"5", "é", "É"}, {"e", "a"}),
    ("[[:xdigit:]]", {"f", "F"}, {"g", "G"}),
]


def test_matches():
    for operator, table in (("Glob", MATCHES), ("IGlob", IGNORING_CASE)):
        for pattern, inside, outside in table:
            for negated in (False, True):
                name = f"Not{operator}" if negated else operator
                test = compile_filter(["s", name, pattern])
                found = {text for text in inside | outside if test({"s": text}) != negated}
                assert found == inside, (name, pattern)


@pytest.mark.parametrize("index", ["0", "1"])
def test_the_syntax_reaches_queries(client, monkeypatch, index):
    monkeypatch.setenv("REEF_INDEX", index)
    texts = ["7", "a", "bc", "bd", "d]", "B7"]
    rows = [{"id": key, "s": text, "l": [text, "zz"]} for key, text in enumerate(texts)]
    assert client.post("/v2/namespaces/n", json={"upsert_rows": rows}).status_code == 200
    for condition, expected in (
        (["s", "Glob", "{a,b{c,d}}"], [1, 2, 3]),
        (["l", "Glob", "[[:digit:]]"], [0]),
        (["s", "IGlob", "b[[:digit:]]"], [5]),
        (["s", "NotGlob", "*[[:alpha:]]*"], [0]),
    ):
        body = {"rank_by": ["id", "asc"], "limit": 10, "filters": condition}
        response = client.post("/v2/namespaces/n/query", json=body)
        assert [row["id"] for row in response.json()["rows"]] == expected
        body = {"aggregate_by": {"n": ["Count"]}, "filters": condition}
        response = client.post("/v2/namespaces/n/query", json=body)
        assert response.json()["aggregations"] == {"n": len(expected)}
    body = {"rank_by": ["id", "asc"], "limit": 10, "filters": ["s", "Glob", "[z-a]"]}
    assert client.post("/v2/namespaces/n/query", json=body).status_code == 400


@pytest.mark.parametrize("operator", ["Glob", "IGlob"])
@pytest.mark.parametrize(
    ("pattern", "message"),
    [
        ("{a,{b}", "Unterminated glob alternation"),
        ("a}", "Unexpected glob alternation close"),
        ("{a}}", "Unexpected glob alternation close"),
        ("[", "Unterminated glob character class"),
        ("[]", "Unterminated glob character class"),
        ("[!]", "Unterminated glob character class"),
        ("[[:digit:]", "Unterminated glob character class"),
        ("[z-a]", "Invalid glob character range"),
        ("a\\", "Unterminated glob escape"),
        ("{" * 101 + "a" + "}" * 101, "nested more than 100 levels"),
        ("a" * 1025, "complexity limit"),
    ],
)
def test_malformed_patterns_are_refused(operator, pattern, message):
    with pytest.raises(ValueError, match=message):
        compile_filter(["s", operator, pattern])


def test_a_hundred_levels_are_accepted():
    test = compile_filter(["s", "Glob", "{x," * 100 + "a" + "}" * 100])
    assert test({"s": "a"}) and test({"s": "x"}) and not test({"s": "xa"})


@pytest.mark.parametrize(
    "pattern",
    [
        "{a,a}" * 200 + "b",
        "{*a,{*a,{*a,*}}}" * 60 + "b",
        "{" * 100 + "*" + ",*a*}" * 100 + "*" * 200 + "b",
        "[[:alpha:]a-z]*" * 60 + "b",
    ],
)
def test_no_pattern_takes_exponential_time(pattern):
    test = compile_filter(["s", "Glob", pattern])
    started = time.perf_counter()
    for _ in range(3):
        assert not test({"s": "a" * 5000})
    assert time.perf_counter() - started < 5
