"""Harness definitions: the types the model call stage reads.

Port of the parts of ``shared/harness-definition.ts`` (upstream-eve/packages/eve/src) that the
model step uses: the call request and context, ``defineHarness`` and ``defineInternalHarness``.
Authoring harness stages (``model``, ``tools``, ``instructions``, ``context``, ``request``,
``compact``, ``next``, ``on``) is roadmap 3.x in docs/plan.md: a definition may name a layer,
``use`` other harnesses and ``disable`` layers, and internal definitions may have a ``call``
stage; any other stage raises ``NotImplementedError``.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal, TypedDict

from eve_python.shared.abort import AbortSignal

_PUBLIC_STAGES = ("model", "tools", "instructions", "context", "request", "compact", "next", "on")
_INTERNAL_STAGES = (*_PUBLIC_STAGES, "call", "intake")
_SUPPORTED_KEYS = frozenset({"name", "disable", "use", "extends", "call"})


class HarnessCallRequest(TypedDict, total=False):
    disabledProviderTools: set[str] | frozenset[str]
    extraSystemNote: str
    maxOutputTokens: int | None
    messages: list[dict[str, Any]]
    reasoning: str
    retryReason: Literal["empty-response"]
    strippedImages: bool
    trailingUserNote: str


@dataclasses.dataclass(frozen=True, kw_only=True)
class HarnessCallContext:
    attempted_max_output_tokens: Callable[[], int | None]
    can_compact_overflow: Callable[[], bool]
    model_id: str
    purpose: Literal["turn", "compaction"]
    request: HarnessCallRequest
    session_id: str
    turn_id: str
    request_overflow_compaction: Callable[[], None]
    rewrite_history: Callable[[Callable[[list[dict[str, Any]]], list[dict[str, Any]]]], None]
    abort_signal: AbortSignal | None = None


@dataclasses.dataclass(frozen=True, kw_only=True)
class InternalHarnessCallContext(HarnessCallContext):
    retry_policies: Sequence[Callable[[Any], Any]] | None = None
    store: Any = None


type CallStage = Callable[
    [HarnessCallContext, Callable[[HarnessCallRequest | None], Awaitable[Any]]], Awaitable[Any]
]


class HarnessDefinition(dict[str, Any]):
    """A harness layer, eve's ``HarnessDefinition`` object (a dict with identity)."""

    __hash__ = object.__hash__  # type: ignore[assignment]

    def __eq__(self, other: object) -> bool:
        return self is other


@dataclasses.dataclass(frozen=True)
class Harness:
    layers: tuple[HarnessDefinition, ...]


_internal_layers: dict[int, HarnessDefinition] = {}


def define_harness(definition: Mapping[str, Any] | Harness | Sequence[Any]) -> Harness:
    return _compose(definition, internal=False)


def define_internal_harness(definition: Mapping[str, Any] | Harness | Sequence[Any]) -> Harness:
    return _compose(definition, internal=True)


def is_harness(value: object) -> bool:
    return isinstance(value, Harness)


def internal_stages_of(definition: Mapping[str, Any]) -> dict[str, Any]:
    if _internal_layers.get(id(definition)) is not definition:
        return {}
    return {key: definition[key] for key in ("call", "intake") if key in definition}


def _compose(definition: Any, *, internal: bool) -> Harness:
    entries = definition if isinstance(definition, (list, tuple)) else [definition]
    layers: list[HarnessDefinition] = []
    for entry in entries:
        if isinstance(entry, Harness):
            layers.extend(entry.layers)
            continue
        layer = _check(entry, _INTERNAL_STAGES if internal else _PUBLIC_STAGES)
        if internal:
            _internal_layers[id(layer)] = layer
        layers.append(layer)
    return Harness(tuple(layers))


def _check(entry: Mapping[str, Any], stages: Sequence[str]) -> HarnessDefinition:
    for key in entry:
        if key in _SUPPORTED_KEYS and (key != "call" or "call" in stages):
            continue
        if key in stages:
            raise NotImplementedError(
                f'The harness "{key}" stage is roadmap 3.x (harness hooks) in docs/plan.md'
            )
        raise ValueError(f'Unknown harness definition field "{key}".')
    layer = HarnessDefinition(entry)
    if "use" in layer:
        layer["use"] = [
            use if isinstance(use, Harness) else define_harness(use) for use in layer["use"]
        ]
    return layer


def define_internal_intake_harness(
    name: str | None, intake: Callable[..., Awaitable[Any]], *, extends: bool | None = None
) -> Harness:
    """An internal layer with an ``intake`` stage (eve's ``defineInternalHarness({ name,
    intake })``), used by the human-in-the-loop intake policies
    (``harness/hitl/default_intake.py``). Appended by the tool-execution port."""
    definition: dict[str, Any] = {"intake": intake}
    if name is not None:
        definition["name"] = name
    if extends is not None:
        definition["extends"] = extends
    layer = HarnessDefinition(definition)
    _internal_layers[id(layer)] = layer
    return Harness((layer,))
