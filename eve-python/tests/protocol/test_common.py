"""Port of ``upstream-eve/packages/eve/src/protocol/session-events/common.test.ts``.

eve checks ``conforming<T>()`` at compile time (``@ts-expect-error``); the Python port checks
at import time and raises :class:`Drift`, so each drift is a ``pytest.raises``.
"""

from typing import Literal, NotRequired, TypedDict

import pytest

from eve_python.protocol.schema import Arr, Drift, Lit, Obj, Str, conforming


class Shape(TypedDict):
    id: str
    note: NotRequired[str]
    kind: Literal["a", "b"]
    tags: list[str]


BASE = {"id": Str(), "kind": Lit("a", "b"), "tags": Arr(Str())}


def test_accepts_a_schema_that_parses_to_exactly_the_type() -> None:
    schema = conforming(
        Shape,
        Obj({"id": Str(), "kind": Lit("a", "b"), "note": Str().optional(), "tags": Arr(Str())}),
    )
    assert schema.parse({"id": "x", "kind": "a", "tags": []}) == {
        "id": "x",
        "kind": "a",
        "tags": [],
    }


@pytest.mark.parametrize(
    "drifted",
    [
        pytest.param(Obj({**BASE, "extra": Str(), "note": Str().optional()}), id="extra-field"),
        pytest.param(Obj({**BASE, "note": Str()}), id="requires-optional"),
        pytest.param(Obj({**BASE, "kind": Lit("a"), "note": Str().optional()}), id="fewer-values"),
        pytest.param(Obj(BASE), id="missing-field"),
        pytest.param(
            Obj({**BASE, "id": Str().optional(), "note": Str().optional()}),
            id="optional-required",
        ),
    ],
)
def test_rejects_a_schema_that_drifted_from_the_type(drifted: Obj) -> None:
    with pytest.raises(Drift):
        conforming(Shape, drifted)
