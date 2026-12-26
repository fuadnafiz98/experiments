"""The generated requests of tests/differential.py under conditions that its profiles leave out.

REEF_DIFF_MODES names the modes (differential.MODES, separated by commas, or "all") that run with
REEF_DIFF_QUERIES requests per family and profile. The others run with a few, to see that they work.
"""

import base64
import json
import os
from collections import Counter

import pytest

from reef import bodies, plan
from tests import differential
from tests.differential import FAMILIES, MODES, PROFILES, Difference, Harness

SEED = int(os.getenv("REEF_DIFF_SEED", "1"))
QUERIES = int(os.getenv("REEF_DIFF_QUERIES", "300"))
CHOSEN = {name.strip() for name in os.getenv("REEF_DIFF_MODES", "").split(",")} - {""}
CHOSEN = set(MODES) if CHOSEN == {"all"} else CHOSEN
assert CHOSEN <= {*MODES}, f"REEF_DIFF_MODES knows {', '.join(MODES)}"
FEW, WORLDS = 3, 2
BINARY_DOCUMENTS, MOST_WORLDS = 100, 30


@pytest.fixture
def make_harness(tmp_path):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    made = []

    def make(mode):
        made.append(Harness(tmp_path, SEED, mode))
        return made[-1]

    with differential.environment(REEF_KEYS_FILE=str(keys)):
        yield make
        for harness in made:
            harness.close()


def binary_documents(harness):
    """Return how many stored documents have format 2."""
    with harness.store.transaction() as db:
        return db.execute("SELECT count(size) FROM payloads").fetchone()[0]


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("mode", [mode for mode in MODES if mode != "interleaved"])
def test_paths_agree(make_harness, mode, profile):
    """Check every family of requests, for format 2 on more worlds if the first ones are small."""
    harness = make_harness(mode)
    for family in FAMILIES:
        if mode in CHOSEN:
            harness.run(harness.differential(profile, family, QUERIES))
        else:
            for world in range(WORLDS):
                first = world * differential.REQUESTS_PER_WORLD
                harness.run(harness.differential(profile, family, FEW, first))
    assert harness.statuses[200] >= harness.statuses.total() * 0.5, harness.statuses
    if mode == "switches":
        print(harness.single)
        assert harness.single.keys() <= plan.SWITCHES.keys()
        if mode in CHOSEN and QUERIES >= 300 and profile == "shrunk":
            assert harness.single.keys() == plan.SWITCHES.keys() - ELSEWHERE
    if mode == "format2":
        world = (QUERIES - 1) // differential.REQUESTS_PER_WORLD + 1 if mode in CHOSEN else WORLDS
        while binary_documents(harness) <= BINARY_DOCUMENTS and world < MOST_WORLDS:
            for family in FAMILIES:
                first = world * differential.REQUESTS_PER_WORLD
                harness.run(harness.differential(profile, family, FEW, first))
            world += 1
        assert binary_documents(harness) > BINARY_DOCUMENTS
        assert binary_documents(harness.format1) == 0


ELSEWHERE = {
    "pinned-index",
}


@pytest.mark.parametrize("profile", PROFILES)
def test_paths_agree_while_namespaces_are_written_and_indexed(make_harness, profile):
    harness = make_harness("interleaved")
    chosen = "interleaved" in CHOSEN
    harness.run(harness.interleaved(profile, QUERIES * len(FAMILIES) if chosen else 80))
    stages = Counter({name: harness.statuses[name] for name in ("building", "draining", "settled")})
    assert harness.statuses[200] >= stages.total() * 0.5, harness.statuses
    assert stages["building"] and stages["settled"], stages
    assert stages["draining"] or profile == "default" or not chosen, stages


def finds_a_difference_between_the_formats(harness, what):
    requests = harness.differential("default", "ordered", 20, differential.REQUESTS_PER_WORLD)
    with pytest.raises(Difference, match=rf"^{what} \(format 1 against format 2\)"):
        harness.run(requests)


def test_the_mode_format2_notices_wrong_sizes(make_harness, monkeypatch):
    """Check that the database in format 1 shows a wrong size, which scan and index bill alike."""
    read, size = bodies.read, bodies.size

    def wrong(data, openings=()):
        row, length = read(data, openings)
        return row, length + bodies.is_binary(data)

    monkeypatch.setattr(bodies, "read", wrong)
    monkeypatch.setattr(bodies, "size", lambda data: size(data) + bodies.is_binary(data))
    finds_a_difference_between_the_formats(make_harness("format2"), "billing")


def test_the_mode_format2_notices_wrong_vectors(make_harness, monkeypatch):
    """Check that the database in format 1 shows a wrong vector, which scan and index return alike."""
    read = bodies.read

    def wrong(data, openings=()):
        row, length = read(data, openings)
        if bodies.is_binary(data) and isinstance(row.get("c"), list):
            row["c"] = row["c"][::-1]
        return row, length

    harness = make_harness("format2")
    harness.run(harness.world("default", 1))
    monkeypatch.setattr(bodies, "read", wrong)
    finds_a_difference_between_the_formats(harness, "result")
