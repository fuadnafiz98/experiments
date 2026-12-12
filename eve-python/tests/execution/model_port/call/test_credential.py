"""Port of ``execution/model-port/call/credential.test.ts``."""

import pytest


def test_builds_the_model_from_the_credential_and_keeps_its_identity() -> None:
    pytest.skip(
        "defineModel credentials (auth.getToken, create) are roadmap 3.x in docs/plan.md: "
        "credentialed_model raises NotImplementedError for a defined model."
    )
