"""The generated requests of tests/differential.py under conditions that its profiles leave out.

REEF_DIFF_MODES names the modes (differential.MODES, separated by commas, or "all") that run with
REEF_DIFF_QUERIES requests per family and profile. The others run with a few, to see that they work.
"""

import base64
import json
import os
from collections import Counter

import pytest

from reef import plan
from tests import differential
from tests.differential import FAMILIES, MODES, PROFILES, Harness

SEED = int(os.getenv("REEF_DIFF_SEED", "1"))
QUERIES = int(os.getenv("REEF_DIFF_QUERIES", "300"))
CHOSEN = {name.strip() for name in os.getenv("REEF_DIFF_MODES", "").split(",")} - {""}
CHOSEN = set(MODES) if CHOSEN == {"all"} else CHOSEN
assert CHOSEN <= {*MODES}, f"REEF_DIFF_MODES knows {', '.join(MODES)}"
# Requests per family and world, and worlds, of a short run.
FEW, WORLDS = 3, 2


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


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("mode", [mode for mode in MODES if mode != "interleaved"])
def test_paths_agree(make_harness, mode, profile):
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
            # Vectors are only trained, and so probed, under the small thresholds.
            assert harness.single.keys() == plan.SWITCHES.keys() - ELSEWHERE


# Switches that no request of these modes looks up, and where they are tested.
ELSEWHERE = {
    "pinned-index",  # Only for pinned namespaces: tests/test_pinned_index.py and the mode "pinned".
}


@pytest.mark.parametrize("profile", PROFILES)
def test_paths_agree_while_namespaces_are_written_and_indexed(make_harness, profile):
    harness = make_harness("interleaved")
    chosen = "interleaved" in CHOSEN
    harness.run(harness.interleaved(profile, QUERIES * len(FAMILIES) if chosen else 80))
    stages = Counter({name: harness.statuses[name] for name in ("building", "draining", "settled")})
    assert harness.statuses[200] >= stages.total() * 0.5, harness.statuses
    assert stages["building"] and stages["settled"], stages
    # Clusters are trained from 16 vectors on in the shrunk profile, and at 1000 in the other.
    assert stages["draining"] or profile == "default" or not chosen, stages
