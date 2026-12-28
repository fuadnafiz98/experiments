"""The answers that benchmarks.read_perf compares with are those that Reef gives today."""

import hashlib
import json

import pytest

from benchmarks.read_perf import run

NAME = "/v2/namespaces/catalog-00"


@pytest.mark.parametrize(
    ("status", "path", "headers"),
    [
        (401, f"{NAME}/metadata", {"Authorization": ""}),
        (404, "/v2/namespaces/missing-catalog-00/metadata", {}),
    ],
)
def test_the_locked_answers_hold_the_present_error(client, status, path, headers):
    answer = client.get(path, headers=headers)
    locked = {digest for code, _, _, digest in json.loads(run.LOCK.read_text()) if code == status}
    assert answer.status_code == status
    assert hashlib.sha256(answer.text.encode()).hexdigest() in locked
    assert status != 401 or len(locked) == 1
