"""Port of ``upstream-eve/packages/eve/src/protocol/interaction-json.test.ts``."""

from eve_python.protocol.interaction_json import interaction_json


def test_projects_a_nested_interaction_without_its_private_sign_in_callback() -> None:
    sign_in = {
        "name": "calendar",
        "url": "https://calendar.example/authorize",
        "callbackUrl": "https://agent.example/internal/callback",
    }
    assert interaction_json(
        {
            "interactionId": "sign-in-1",
            "status": "open",
            "turnId": "turn_0",
            "stepIndex": 1,
            "request": {"kind": "sign-in", "prompt": "Connect the calendar", "signIn": sign_in},
        }
    ) == {
        "interactionId": "sign-in-1",
        "status": "open",
        "turnId": "turn_0",
        "stepIndex": 1,
        "request": {
            "kind": "sign-in",
            "prompt": "Connect the calendar",
            "signIn": {"name": "calendar", "url": "https://calendar.example/authorize"},
        },
    }
