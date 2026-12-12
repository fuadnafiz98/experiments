"""The ``content`` family: parts of what the agent writes (text, reasoning, results, files).

Port of ``protocol/session-events/families/content.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``partId``:

- ``content.delta`` (progress, may be lost) previews a part as it streams. The first delta for a
  part announces it with ``kind`` and must carry ``scope.runId`` naming an open run. No delta
  may follow the part's ``content.completed``.
- ``content.completed`` introduces and ends the part at once (role ``complete``), with its whole
  ``value`` (or ``valueRef``) and ``phase``: ``reply`` answers the turn, anything else narrates.
  It names the ``runId`` that wrote it; a part its turn writes without a run leaves ``runId``
  out and carries ``scope.turnId`` instead. ``interrupted`` marks a part a cancel stopped; its
  value is what streamed. Every delta's text arrives again here.

Wire parts use ``kind``; ``type`` names the event.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import (
    conforming,
    envelope_of,
    id,
    json_value,
    value_reference,
)
from eve_python.protocol.events.envelope import Scope, ValueReference, envelope, put
from eve_python.protocol.events.json import JsonValue
from eve_python.protocol.schema import Lit, Obj, Str

ContentKind = str
"""Open: ``text``, ``reasoning``, ``result`` and ``file`` today."""

ContentPhase = str
"""Open: ``narration`` or ``reply``. An unknown phase reads as narration."""


class ContentDeltaData(TypedDict):
    partId: str
    kind: NotRequired[ContentKind]
    delta: str


class ContentCompletedData(TypedDict):
    partId: str
    runId: NotRequired[str]
    kind: ContentKind
    value: NotRequired[JsonValue]
    valueRef: NotRequired[ValueReference]
    phase: ContentPhase
    interrupted: NotRequired[Literal[True]]
    mediaType: NotRequired[str]
    fallbackText: NotRequired[str]


class ContentDelta(TypedDict):
    type: Literal["content.delta"]
    scope: NotRequired[Scope]
    data: ContentDeltaData


class ContentCompleted(TypedDict):
    type: Literal["content.completed"]
    scope: NotRequired[Scope]
    data: ContentCompletedData


type ContentFact = ContentCompleted
type ContentProgress = ContentDelta


def content_delta(
    *,
    part_id: str,
    delta: str,
    kind: ContentKind | None = None,
    scope: Scope | None = None,
) -> ContentDelta:
    """``content.delta`` (progress). Pass ``kind`` on the first delta of a part only."""
    data: dict[str, object] = {"delta": delta}
    put(data, "kind", kind)
    data["partId"] = part_id
    return envelope("content.delta", data, scope)  # type: ignore[return-value]


_UNSET: object = object()


def content_completed(
    *,
    part_id: str,
    kind: ContentKind,
    phase: ContentPhase,
    value: JsonValue | object = _UNSET,
    run_id: str | None = None,
    value_ref: ValueReference | None = None,
    interrupted: bool = False,
    media_type: str | None = None,
    fallback_text: str | None = None,
    scope: Scope | None = None,
) -> ContentCompleted:
    """``content.completed``. ``value`` may be any JSON value, ``None`` (null) included.

    Leave ``run_id`` out for a part the turn writes itself; then ``scope`` must name the turn.
    """
    data: dict[str, object] = {}
    put(data, "fallbackText", fallback_text)
    if interrupted:
        data["interrupted"] = True
    data["kind"] = kind
    put(data, "mediaType", media_type)
    data["partId"] = part_id
    data["phase"] = phase
    put(data, "runId", run_id)
    if value is not _UNSET:
        data["value"] = value
    put(data, "valueRef", value_ref)
    return envelope("content.completed", data, scope)  # type: ignore[return-value]


CONTENT_SCHEMAS = {
    "content.completed": envelope_of(
        "content.completed",
        conforming(
            ContentCompletedData,
            Obj(
                {
                    "fallbackText": Str().optional(),
                    "interrupted": Lit(True).optional(),
                    "kind": Str(),
                    "mediaType": Str().optional(),
                    "partId": id,
                    "phase": Str(),
                    "runId": id.optional(),
                    "value": json_value.optional(),
                    "valueRef": value_reference.optional(),
                }
            ),
        ),
    ),
}

CONTENT_PROGRESS_SCHEMAS = {
    "content.delta": envelope_of(
        "content.delta",
        conforming(
            ContentDeltaData,
            Obj({"delta": Str(), "kind": Str().optional(), "partId": id}),
        ),
    ),
}
