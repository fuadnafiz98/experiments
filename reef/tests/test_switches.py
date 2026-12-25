"""plan.SWITCHES is the one list of the names that index_settings.disabled may hold."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from reef import plan
from tests import differential

SOURCES = Path(plan.__file__).parent
LOOKED_UP = re.compile(r'"([a-z0-9-]+)"\s+(?:not\s+)?in\s+(?:\w+\.)*(?:index_)?settings\.disabled')
# text_index.py looks these up by a variable.
BY_VARIABLE = {"bm25-filter", "bm25-filter-composite", "bm25-prefix"}


def test_the_code_looks_up_exactly_the_registered_names():
    code = {path.name: path.read_text() for path in SOURCES.glob("*.py")}
    found = {name for text in code.values() for name in LOOKED_UP.findall(text)}
    assert found | BY_VARIABLE == plan.SWITCHES.keys()
    assert all(f'"{name}"' in code["text_index.py"] for name in BY_VARIABLE)
    # No other look-up than those: one more by a variable has to be added above.
    others = [
        name
        for name, text in code.items()
        for _ in range(len(re.findall(r"settings\.disabled", text)) - len(LOOKED_UP.findall(text)))
    ]
    assert "text_index.py" in others and {*others} <= {"text_index.py", *NAMING_THE_SET}, others


# plan.py adds the names of REEF_DISABLE_PATHS; docstrings and comments of the others name the set.
NAMING_THE_SET = {"plan.py", "config.py", "bulk.py"}


def test_the_entries_and_the_tables_of_the_harness_are_consistent():
    for name, switch in plan.SWITCHES.items():
        assert switch.text and (switch.paths is None or switch.paths <= {*plan.PATHS}), name
    assert differential.CHANGES_PLAN | differential.DIFFERS_WHEN_ENABLED.keys() <= plan.SWITCHES.keys()


# Answers QUERIES in a new process, as the names are read once at the start.
SERVER = """
import json, sys
from fastapi.testclient import TestClient
from reef.api import create_app

path, (body, queries) = sys.argv[1], json.load(sys.stdin)
with TestClient(create_app(path, "k"), headers={"Authorization": "Bearer k"}) as client:
    assert client.post("/v2/namespaces/ns", json=body).status_code == 200
    assert client.app.state.startup.worker.wait_idle(30)
    answers = {}
    for name, query in queries.items():
        answer = client.post("/v2/namespaces/ns/query", json=query)
        assert answer.status_code == 200, answer.text
        result = {key: answer.json().get(key) for key in ("rows", "aggregations", "aggregation_groups")}
        answers[name] = [answer.headers["x-reef-plan"], result]
print(json.dumps(answers))
"""
WORDS = ("amber", "birch", "cedar", "delta")
BODY = {
    "schema": {
        "id": "uint",
        "text": {"type": "string", "full_text_search": True},
        **dict.fromkeys(("n", "group"), "uint"),
    },
    "distance_metric": "euclidean_squared",
    "upsert_rows": [
        {
            "id": i,
            "n": i * 7 % 101,
            "group": i % 5,
            "text": " ".join(WORDS[: i % 4 + 1]),
            "vector": [i % 13, i % 17],
        }
        for i in range(3000)
    ],
}
# By the switch that each query depends on, and one that depends on none of them.
QUERIES = {
    "walk-predicate": {"rank_by": ["n", "asc"], "filters": ["group", "NotEq", 1], "limit": 5},
    "walk-two-keys": {"rank_by": [["n", "asc"], ["group", "desc"]], "limit": 5},
    "bm25-prefix": {
        "rank_by": ["text", "BM25", "delta ce", {"last_as_prefix": True}],
        "limit": 5,
    },
    "per-deepen": {
        "rank_by": ["n", "desc"],
        "limit": {"total": 6, "per": {"attributes": ["group"], "limit": 1}},
    },
    "none": {"rank_by": ["vector", "kNN", [3, 4]], "limit": 5},
}


def served(path, disabled):
    """The process of a server started with REEF_DISABLE_PATHS; prints {name: [plan, answer]}."""
    return subprocess.run(
        [sys.executable, "-c", SERVER, str(path)],
        input=json.dumps([BODY, QUERIES]),
        cwd=SOURCES.parent,
        env=os.environ | {"REEF_DISABLE_PATHS": disabled},
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_disabled_paths_are_not_taken_and_the_answers_stay(tmp_path):
    names = QUERIES.keys() - {"none"}
    runs = served(tmp_path / "a.db", ""), served(tmp_path / "b.db", " , ".join(sorted(names)))
    assert [run.returncode for run in runs] == [0, 0], runs
    usual, other = (json.loads(run.stdout) for run in runs)
    for name in names:
        assert usual[name][0] in plan.SWITCHES[name].paths, name
        assert other[name][0] not in plan.SWITCHES[name].paths, name
    assert usual["none"][0] == other["none"][0] == "vector-exact"
    assert {name: answer for name, (_, answer) in usual.items()} == {
        name: answer for name, (_, answer) in other.items()
    }


def test_an_unknown_name_stops_the_start(tmp_path):
    run = served(tmp_path / "a.db", "vector-cache,vector-cash")
    assert run.returncode != 0
    last = run.stderr.strip().splitlines()[-1]
    assert last.startswith(
        "ValueError: REEF_DISABLE_PATHS has unknown name 'vector-cash'; known names: "
    )
    assert "walk-predicate" in last
