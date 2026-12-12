"""Port of ``harness/session-machine/state.test.ts``."""

import pytest

from eve_python.harness.session_machine.state import read_turn_state, write_turn_state


def test_refuses_a_turn_state_that_a_pre_v20_checkpoint_left_unmigrated() -> None:
    with pytest.raises(Exception, match="pre-v20 turn shape"):
        read_turn_state({"eve.harness.turnState": {"remembered": {}, "suspended": []}})
    with pytest.raises(Exception, match="pre-v20 turn shape"):
        read_turn_state({"eve.harness.turnState": {"remembered": {}}})


def test_drops_the_turn_state_key_once_nothing_is_left_in_it() -> None:
    written = write_turn_state({"state": {"other": 1}}, {"batches": [], "remembered": {}})
    assert written["state"] == {"other": 1}
    assert read_turn_state(written["state"]) == {"batches": [], "remembered": {}}
