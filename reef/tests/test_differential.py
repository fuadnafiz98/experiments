"""The index paths, old and new, answer generated requests exactly as the scan does.

REEF_DIFF_QUERIES is the number of requests per family and profile, REEF_DIFF_SEED the seed.
FAULT_REQUESTS is large enough for the slowest seed to find a planted fault.
"""

import base64
import json
import os
import re
from heapq import nsmallest
from numbers import Real

import pytest

from reef import attributes, ordered
from reef.config import index_settings
from tests import differential
from tests.differential import FAMILIES, PROFILES, Difference, Harness

SEED = int(os.getenv("REEF_DIFF_SEED", "1"))
QUERIES = int(os.getenv("REEF_DIFF_QUERIES", "300"))


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    path = tmp_path_factory.mktemp("differential")
    keys = path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    with differential.environment(REEF_KEYS_FILE=str(keys)):
        shared = Harness(path, SEED)
        yield shared
        shared.close()


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("profile", PROFILES)
def test_paths_agree(harness, profile, family):
    harness.statuses.clear()
    harness.run(harness.differential(profile, family, QUERIES))
    assert harness.statuses[200] >= QUERIES * 0.5, harness.statuses


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("profile", PROFILES)
def test_a_deadline_gives_the_whole_answer_or_none(harness, profile, family):
    harness.statuses.clear()
    harness.run(harness.deadlines(profile, family, max(20, QUERIES // 10)))
    assert harness.statuses["late"] and harness.statuses["in time"], harness.statuses


@pytest.mark.parametrize("profile", PROFILES)
def test_filter_writes_at_their_limit(harness, profile):
    harness.run(harness.filter_writes(profile, max(50, QUERIES // 10)))


def test_every_threshold_is_shrunk():
    """Check that the shrunk profile lists every threshold, or no generated request would cross it."""
    assert (
        vars(index_settings).keys() == differential.SHRUNK_SETTINGS.keys() | differential.OTHER_SETTINGS
    )
    assert all(isinstance(getattr(index_settings, name), Real) for name in differential.SHRUNK_SETTINGS)


def keys_of_any_namespace(planner, found, value):
    """Plant a fault: a posting lookup that ignores the namespace name."""
    entries = f"SELECT key FROM {found.table} WHERE field=? AND value=?"
    rows = planner.db.execute(entries, (found.field, value))
    keys = {row[0] for row in rows}
    return keys if len(keys) <= planner.cap else None


def one_of_the_ties(count, keys, key):
    """Plant a fault: a sorted walk that keeps a single document of those with equal values."""
    return nsmallest(1, keys, key=key)


def superset_of_matches(source, expr, schema, ranges):
    """Plant a fault: the keys a filter may match, taken for the keys that it does match."""
    return attributes.filter_keys(source, expr, schema, attributes.MATCHING_KEY_BUDGET, ranges)


FAULTS = {
    "ignores the namespace name": (attributes._Planner, "lookup", keys_of_any_namespace, "count"),
    "drops ties": (ordered, "nsmallest", one_of_the_ties, "ordered"),
    "returns a superset": (attributes, "matching_keys", superset_of_matches, "count"),
}


FAULT_REQUESTS = 3000


@pytest.mark.parametrize("fault", FAULTS)
def test_a_planted_fault_is_found(harness, monkeypatch, fault):
    """Check that only the run that enables a faulty path differs."""
    owner, name, faulty, family = FAULTS[fault]
    today = getattr(owner, name)

    def path(*args, **options):
        return (today if fault in index_settings.disabled else faulty)(*args, **options)

    monkeypatch.setattr(owner, name, path)
    with pytest.raises(Difference) as failure:
        harness.run(harness.differential("default", family, FAULT_REQUESTS))
    print(failure.value)
    assert "(new paths disabled against enabled)" in str(failure.value).splitlines()[0]
    place = rf"seed={SEED} profile=default family={family} index=(\d+)"
    found = int(re.search(place, str(failure.value))[1])
    monkeypatch.undo()
    harness.run(harness.differential("default", family, found + 1))
