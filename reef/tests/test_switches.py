"""plan.SWITCHES is the one list of the names that index_settings.disabled may hold."""

import re
from pathlib import Path

import pytest

from reef import plan
from reef.sampler import SHADOW_VARIABLE, Sampler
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


# sampler.py replaces the set for the shadow comparison; docstrings and comments of the others name it.
NAMING_THE_SET = {"sampler.py", "plan.py", "config.py", "bulk.py"}


def test_the_entries_and_the_tables_of_the_harness_are_consistent():
    for name, switch in plan.SWITCHES.items():
        assert switch.text and (switch.paths is None or switch.paths <= {*plan.PATHS}), name
    assert differential.CHANGES_PLAN | differential.DIFFERS_WHEN_ENABLED.keys() <= plan.SWITCHES.keys()


def test_an_unknown_name_in_the_shadow_list_stops_the_start(monkeypatch):
    monkeypatch.setenv(SHADOW_VARIABLE, "vector-cache, in-set")
    assert Sampler(None, None).shadowed == ["in-set", "vector-cache"]
    monkeypatch.setenv(SHADOW_VARIABLE, "vector-cash")
    with pytest.raises(ValueError, match="vector-cash"):
        Sampler(None, None)


@pytest.mark.parametrize(
    ("name", "looked_up", "paths", "expected"),
    [
        ("walk-predicate", {0}, ["ordered-walk"], True),
        ("walk-predicate", {0}, ["scan"], False),
        # The second part came to the switch, and the first is the one that has the path.
        ("walk-predicate", {1}, ["ordered-walk", "candidates"], False),
        ("in-set", {0}, ["scan"], True),
        ("in-set", set(), ["scan"], False),
        # Looked up after the plan of its part was recorded.
        ("vector-stubs", {1}, ["candidates"], True),
        ("walk-predicate", {1}, ["ordered-walk"], False),
    ],
)
def test_a_switch_answered_a_part_only_with_one_of_its_paths(name, looked_up, paths, expected):
    assert plan.answered_by(name, looked_up, paths) == expected
