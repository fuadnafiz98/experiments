"""Port of ``models/definition.test.ts``.

``define_model`` takes keyword arguments (``auth_key`` for ``authKey``). The cases that run a
defined model through the agent definition, ``auto()`` and the runtime model selection are
skipped: those modules are not ported (model credentials are roadmap 3.x in docs/plan.md).
"""

import re
from typing import Any

import pytest

from eve_python.models.definition import define_model, is_defined_model, model_sign_in_name


def create(credential: Any) -> Any:
    return object()


async def get_token(*_: Any) -> dict[str, str]:
    return {"token": "t"}


connect_auth = {"getToken": get_token, "vercelConnect": {"connector": "anthropic/myagent"}}


def test_brands_the_definition_and_keys_its_sign_in_by_the_connector() -> None:
    model = define_model(auth=connect_auth, create=create, id="anthropic/test-model")
    assert is_defined_model(model) is True
    assert is_defined_model({**model}) is False
    assert model_sign_in_name(model) == "eve__model__anthropic_myagent"


def test_takes_only_its_own_result_as_a_turn_model() -> None:
    plain = {"auth": connect_auth, "create": create, "id": "anthropic/test-model"}
    agent = {"model": plain}
    assert is_defined_model(agent["model"]) is False
    assert is_defined_model(define_model(**plain)) is True


def test_keys_the_sign_in_by_auth_key_when_given() -> None:
    model = define_model(auth=connect_auth, auth_key="byo", create=create, id="a/b")
    assert model_sign_in_name(model) == "eve__model__byo"


REJECTIONS: list[tuple[str, dict[str, Any], str]] = [
    (
        "an empty id",
        {"auth": connect_auth, "create": create, "id": " "},
        r'"id" field must be a non-empty string',
    ),
    (
        "a create that is not a function",
        {"auth": connect_auth, "create": "x", "id": "a/b"},
        r'"create"',
    ),
    ("an auth without getToken", {"auth": {}, "create": create, "id": "a/b"}, r'"auth.getToken"'),
    (
        "a per-caller auth function",
        {"auth": lambda: connect_auth, "create": create, "id": "a/b"},
        r'"auth" field',
    ),
    (
        "an auth without connector or authKey",
        {"auth": {"getToken": get_token}, "create": create, "id": "a/b"},
        r"authKey",
    ),
    (
        "an authKey with other characters",
        {"auth": {"getToken": get_token}, "auth_key": "a/b", "create": create, "id": "a/b"},
        r'"authKey" field must contain only',
    ),
]


@pytest.mark.parametrize(
    ("name", "definition", "message"), REJECTIONS, ids=[case[0] for case in REJECTIONS]
)
def test_rejects(name: str, definition: dict[str, Any], message: str) -> None:
    with pytest.raises(Exception, match=re.compile(message)):
        define_model(**definition)


_NOT_PORTED = "normalizeAgentDefinition, auto() and resolveRuntimeModelSelection are not ported"


@pytest.mark.skip(reason=_NOT_PORTED)
def test_rejects_it_as_compaction_model() -> None:
    pass


@pytest.mark.skip(reason=_NOT_PORTED)
def test_rejects_it_as_autos_decision_model() -> None:
    pass


@pytest.mark.skip(reason=_NOT_PORTED)
def test_rejects_it_where_a_selection_must_be_serializable() -> None:
    pass


@pytest.mark.skip(reason=_NOT_PORTED)
def test_selects_it_live_with_the_catalogs_context_window_for_its_id() -> None:
    pass
