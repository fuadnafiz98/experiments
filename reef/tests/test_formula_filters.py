"""An invalid filter inside a score formula gets the same error through the index as from a scan."""

import json
import random
from collections import Counter

import pytest
from conftest import settle
from differential import environment, replaced

from reef import text_index
from reef.config import index_settings

QUERY = "/v2/namespaces/ns/query"
SCHEMA = {
    "body": {"type": "string", "full_text_search": True},
    "words": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    "n": "uint",
    "hidden": {"type": "string", "filterable": False},
}
TESTS_WORDS = ["words", "ContainsAllTokens", ["o"]]
LEAF = ["body", "BM25", "o"]


@pytest.fixture
def indexed(client):
    rows = [{"id": i, "body": "o reef", "words": ["o", str(i)], "n": i, "hidden": "x"} for i in range(8)]
    assert client.post("/v2/namespaces/ns", json={"schema": SCHEMA, "upsert_rows": rows}).is_success
    settle(client)
    return client


def answer(client, body):
    response = client.post(QUERY, json=body)
    content = response.json()
    return response.status_code, content.get("rows"), content.get("error")


def answers(client, body):
    """The answers through the index, without the path for clauses, and with REEF_INDEX=0."""
    found = [answer(client, body)]
    with replaced((index_settings, "disabled", {"rank-clause-candidates"})):
        found.append(answer(client, body))
    with environment(REEF_INDEX="0"):
        found.append(answer(client, body))
    return found


@pytest.mark.parametrize(
    "clause",
    [
        ["words", "ContainsAllTokens"],
        ["And", [["words", "ContainsAllTokens", "o"], []]],
        ["And", [["words", "ContainsAllTokens", "o"], ["x"]]],
    ],
)
def test_the_reported_formulas_are_refused(indexed, clause):
    found = answers(indexed, {"rank_by": ["Sum", [LEAF, clause]], "top_k": 5})
    assert found[0][0] == 400 and found[0][2]
    assert found[0] == found[1] == found[2]


def test_a_valid_clause_still_uses_the_index(indexed, monkeypatch):
    used, original = [], text_index._matching_ids

    def matching(*args):
        used.append(original(*args))
        return used[-1]

    monkeypatch.setattr(text_index, "_matching_ids", matching)
    found = answers(indexed, {"rank_by": ["Sum", [LEAF, TESTS_WORDS]], "top_k": 5})
    assert found[0][0] == 200 and found[0] == found[1] == found[2]
    assert [len(ids) for ids in used] == [1, 0]


def malformed(rng):
    """A filter that mentions a word operator, broken in one place."""
    operator = rng.choice(["ContainsAllTokens", "ContainsAnyToken", "ContainsTokenSequence"])
    junk = rng.choice([None, 1, -1.5, True, "", "x", [], {}, [[]], ["x"], [None], ["And"], {"a": 1}])
    leaf = rng.choice(
        [
            ["words", operator],
            ["words", operator, junk],
            [junk, operator, "o"],
            ["nope", operator, "o"],
            ["n", operator, "o"],
            ["words", operator, "o", junk],
            ["body", operator, "o", {"last_as_prefix": junk}],
            ["body", operator, "o", {}, junk],
            ["body", operator, {"$ref_new": "body"}],
            ["body", [operator], "o"],
            [["body"], operator, "o"],
        ]
    )
    good = rng.choice([TESTS_WORDS, ["n", "Gt", 2]])
    wrong = rng.choice(
        [junk, ["n", "Near", 1], ["n", "Eq", -1], ["hidden", "Eq", "x"], ["n", "In", junk]]
    )
    return rng.choice(
        [
            leaf,
            ["Not", leaf],
            ["Not", leaf, junk],
            [rng.choice(["And", "Or"]), [good, leaf]],
            [rng.choice(["And", "Or"]), [TESTS_WORDS, wrong]],
            ["And", TESTS_WORDS],
            ["Nor", [TESTS_WORDS]],
            ["Or", [["Not", ["And", [wrong, TESTS_WORDS]]], good]],
        ]
    )


def formula(rng, clause):
    if rng.random() < 0.3:
        clause = ["Product", *rng.sample([2, clause], 2)]
    other = rng.choice([1, ["Attribute", "n"], ["Attribute", "hidden"], TESTS_WORDS])
    terms = rng.sample([LEAF, clause, other], 3) if rng.random() < 0.5 else rng.sample([LEAF, clause], 2)
    combined = [rng.choice(["Sum", "Max"]), terms]
    return ["Product", *rng.sample([0.5, combined], 2)] if rng.random() < 0.3 else combined


def test_malformed_filters_get_the_error_of_the_scan(indexed):
    rng, statuses, seen = random.Random(500), Counter(), set()
    while len(seen) < 400:
        body = {"rank_by": formula(rng, malformed(rng)), "top_k": 5}
        if rng.random() < 0.2:
            body["filters"] = ["n", "Lt", 6]
        if (text := json.dumps(body)) in seen:
            continue
        seen.add(text)
        found = answers(indexed, body)
        assert found[0] == found[1] == found[2], text
        statuses[found[0][0]] += 1
    # A few of the breaks give a valid filter, and an unknown operator is a 422.
    assert statuses.keys() <= {200, 400, 422} and statuses[400] >= 200, statuses
