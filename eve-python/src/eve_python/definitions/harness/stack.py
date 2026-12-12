"""The harness stack: the layers that resolve a step's model, tools, system and context.

Port of ``definitions/harness/stack.ts`` (upstream-eve/packages/eve/src).

eve-python runs eve's own layers only. Authored harness hooks (``defineHarness`` stages
``model``, ``tools``, ``instructions``, ``context``, ``on``) are roadmap 3.x in docs/plan.md:
``stack_of`` keeps eve's composition rules (``name``, ``use``, ``disable``, ``extends``) and
raises ``NotImplementedError`` for a definition with an authored resolver stage. The stage
runners (``run_stage``, ``run_call_stage``, ``run_intake_stage``) and the step-draft resolvers
are ported whole, so eve's internal layers (the default recovery, retry and answer policies, and
an embedder's base layers such as agent tools, instructions and model) run as in eve.

Shapes:

- ``HarnessLayer`` and ``HarnessStack`` are dataclasses. A layer's resolvers take
  ``(run: InternalLayerRun, below)`` where ``below()`` is an awaitable.
- A ``ToolTable`` is ``{"entries": {name: ToolEntry}, "connections", "skills", "catalog"?,
  "agentApproval"?}``; a ``ToolEntry`` is ``{"definition", "source"?, "route"?,
  "announcements"?}``.
- A ``Section`` is ``{"key", "text", "part", "order"}``; a model choice is
  ``{"reference", "model"?}``; an anchored context entry is ``{"turnId", "message"}``.
- ``ValueRun`` is ``{"abortSignal"?, "conversation"}``; ``CallInput`` is ``{"record",
  "currentInput", "historyState", "skillCatalog"?}``; a ``StepWhere`` is ``{"step"?, "call"?,
  "commit"?, "history"?, "signal"?}`` whose ``step`` is ``{"agentTools", "endsTurn",
  "finalReplyOnly", "session", "view"?}``; a layer run input is ``{"container", "mode",
  "where"}``.
"""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import weakref
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal, NotRequired, Protocol, TypedDict, cast

from eve_python.context.container import ContextContainer
from eve_python.context.key import ContextKey
from eve_python.context.keys import (
    AgentSessionRuntimeOverridesKey,
    AuthKey,
    DynamicSubagentAgentConfigKey,
    LiveCacheScopeKey,
    SessionIdKey,
)
from eve_python.context.logging import create_logger
from eve_python.context.read_only_state import run_in_read_only_state
from eve_python.definitions.memo_version import digest_of
from eve_python.definitions.messages import announce, place_anchored
from eve_python.runtime.sessions.session_agent_key import SessionAgentKey, compiled_bundle_of
from eve_python.shared.errors import to_error_message
from eve_python.shared.harness_definition import (
    Harness,
    HarnessDefinition,
    internal_stages_of,
)

log = create_logger("harness.step")

type ModelChoice = dict[str, Any]
"""``LiveDynamicModelSelection``: ``{"reference": RuntimeModelReference, "model"?}``."""

ChosenModelKey: ContextKey[dict[str, Any]] = ContextKey("eve.model")


def once[T](fn: Callable[[], T | Awaitable[T]]) -> Callable[[], Awaitable[T]]:
    """``once(fn)``: the first call starts ``fn``; every call awaits that one result."""
    made: list[asyncio.Future[T]] = []

    async def run() -> T:
        result = fn()
        if inspect.isawaitable(result):
            return cast(T, await result)
        return cast(T, result)

    def call() -> Awaitable[T]:
        if not made:
            made.append(asyncio.ensure_future(run()))
        return _shield(made[0])

    return call


async def _shield[T](future: asyncio.Future[T]) -> T:
    return await asyncio.shield(future)


class ToolEntry(TypedDict):
    definition: Any
    source: NotRequired[str]
    route: NotRequired[Any]
    announcements: NotRequired[Mapping[str, Any]]


class ToolTable(TypedDict):
    entries: Mapping[str, ToolEntry]
    connections: Sequence[Mapping[str, Any]]
    skills: Mapping[str, Any]
    agentApproval: NotRequired[Any]
    catalog: NotRequired[Any]


EMPTY_TOOLS: ToolTable = {"connections": [], "entries": {}, "skills": {}}


class Section(TypedDict):
    key: str
    text: str
    part: Literal["base", "own"]
    order: int | float


class AnchoredEntry(TypedDict):
    turnId: str
    message: dict[str, Any]


SECTION_ORDER: dict[str, int] = {
    "instructions": 10,
    "workspace": 20,
    "skills": 40,
    "dynamicInstructions": 100,
    "approvals": 300,
}


def section(
    key: str, text: str, *, order: int | float, part: Literal["base", "own"] = "base"
) -> Section:
    return {"key": key, "order": order, "part": part, "text": text}


def ordered_sections(sections: Sequence[Section]) -> list[Section]:
    ordered = [
        entry for _, entry in sorted(enumerate(sections), key=lambda p: (p[1]["order"], p[0]))
    ]
    return [
        *(entry for entry in ordered if entry["part"] == "base"),
        *(entry for entry in ordered if entry["part"] == "own"),
    ]


def render_system(sections: Sequence[Section]) -> str | list[str]:
    ordered = ordered_sections(sections)
    joined = "\n\n".join(
        entry["text"] for entry in ordered if entry["part"] == "base" and entry["text"] != ""
    )
    own = [entry["text"] for entry in ordered if entry["part"] == "own"]
    return joined if len(own) == 0 else [joined, *own]


class StepSource(Protocol):
    """What resolves a step's values: ``config`` (``abort_signal``, ``tools``), ``ctx``,
    ``final_reply_only``, ``ends_turn``, ``session`` and optionally ``view()``."""

    @property
    def config(self) -> Any: ...
    @property
    def ctx(self) -> Any: ...
    @property
    def final_reply_only(self) -> bool: ...
    @property
    def session(self) -> Mapping[str, Any]: ...


class ValueRun(TypedDict):
    conversation: Sequence[Mapping[str, Any]]
    abortSignal: NotRequired[Any]


class CallInput(TypedDict):
    record: Sequence[dict[str, Any]]
    currentInput: Sequence[dict[str, Any]]
    historyState: Mapping[str, Any]
    skillCatalog: NotRequired[Mapping[str, Any]]


class StepInfo(TypedDict):
    agentTools: Mapping[str, Any]
    endsTurn: bool
    finalReplyOnly: bool
    session: Mapping[str, Any]
    view: NotRequired[Callable[[], Any]]


class StepWhere(TypedDict, total=False):
    step: StepInfo
    call: CallInput
    commit: Any
    history: Sequence[Mapping[str, Any]]
    signal: Any


class RunInput(TypedDict):
    container: Any
    mode: Literal["evaluate", "read"]
    where: StepWhere


@dataclasses.dataclass(frozen=True)
class HarnessStepDraft:
    system: Callable[[], Awaitable[list[Section]]]
    tools: Callable[[], Awaitable[ToolTable]]
    context: Callable[[], Awaitable[list[AnchoredEntry]]]
    announcements: Callable[[], Awaitable[dict[str, Any]]]


class DefinitionFailedError(Exception):
    def __init__(self, definition: str, error: BaseException | Any) -> None:
        super().__init__(to_error_message(error))
        self.name = "DefinitionFailedError"
        self.definition = definition
        self.cause = error
        if isinstance(error, BaseException):
            self.__cause__ = error


DYNAMIC_MODEL_ERROR_CODE = "EVE_DYNAMIC_MODEL_SELECTION_FAILED"


class DynamicModelSelectionError(Exception):
    code = DYNAMIC_MODEL_ERROR_CODE

    def __init__(self, error: BaseException | Any) -> None:
        super().__init__(to_error_message(error))
        self.name = "DynamicModelSelectionError"
        self.cause = error
        if isinstance(error, BaseException):
            self.__cause__ = error


def is_dynamic_model_selection_error(error: object) -> bool:
    return isinstance(error, DynamicModelSelectionError) or (
        getattr(error, "code", None) == DYNAMIC_MODEL_ERROR_CODE
        or (isinstance(error, Mapping) and error.get("code") == DYNAMIC_MODEL_ERROR_CODE)
    )


@dataclasses.dataclass(frozen=True)
class InternalLayerRun:
    container: Any
    mode: Literal["evaluate", "read"]
    where: StepWhere
    tools: Callable[[], Awaitable[ToolTable]]
    system: Callable[[], Awaitable[list[Section]]]


type Resolver[T] = Callable[[InternalLayerRun, Callable[[], Awaitable[T]]], T | Awaitable[T]]


@dataclasses.dataclass(frozen=True, eq=False)
class HarnessLayer:
    label: str
    id: str | None = None
    definition: HarnessDefinition | None = None
    slot_ids: Sequence[str] | None = None
    install: Callable[[ContextContainer], Awaitable[None]] | None = None
    resolve_model: Resolver[ModelChoice | None] | None = None
    resolve_tools: Resolver[ToolTable] | None = None
    resolve_system: Resolver[list[Section]] | None = None
    resolve_context: Resolver[list[AnchoredEntry]] | None = None
    resolve_announcements: Resolver[dict[str, Any]] | None = None
    resolve_effects: Callable[..., Sequence[Any]] | None = None


@dataclasses.dataclass(frozen=True, eq=False)
class HarnessStack:
    layers: Sequence[HarnessLayer]
    naked: bool = False


EMPTY_STACK = HarnessStack(layers=(), naked=False)

_ContextCacheKey: ContextKey[dict[str, Any]] = ContextKey("eve.harness.context")
_ModelCacheKey: ContextKey[dict[str, Any]] = ContextKey("eve.harness.model")
_StackShapeKey: ContextKey[dict[str, Any]] = ContextKey("eve.harness.stackShape")
_stack_shapes: weakref.WeakKeyDictionary[HarnessStack, str] = weakref.WeakKeyDictionary()
_live_models: dict[str, dict[str, ModelChoice]] = {}


def invalidate_harness_caches(
    ctx: ContextContainer, stack: HarnessStack, revision: str | None = None
) -> bool:
    shape = _stack_shapes.get(stack)
    if shape is None:
        shape = digest_of(
            [
                stack.naked,
                [
                    [
                        layer.id,
                        layer.label,
                        list(layer.slot_ids or []),
                        None
                        if layer.definition is None
                        else sorted(key for key in layer.definition if isinstance(key, str)),
                    ]
                    for layer in stack.layers
                ],
            ]
        )
        _stack_shapes[stack] = shape
    previous = ctx.get(_StackShapeKey)
    next_revision = revision if revision is not None else (previous or {}).get("revision")
    if (
        previous is not None
        and previous.get("shape") == shape
        and previous.get("revision") == next_revision
    ):
        return False
    stored: dict[str, Any] = {"shape": shape}
    if next_revision is not None:
        stored["revision"] = next_revision
    ctx.set(_StackShapeKey, stored)
    ctx.delete(_ContextCacheKey)
    ctx.delete(_ModelCacheKey)
    ctx.delete(ChosenModelKey)
    session_id = ctx.get(SessionIdKey)
    if session_id is not None:
        forget_harness_live(session_id)
    return True


def live_session_key_of(ctx: Any, session_id: str) -> str:
    scope = ctx.get(LiveCacheScopeKey) or ""
    auth = ctx.get(AuthKey)
    principal = (
        ""
        if auth is None
        else f"{auth.get('authenticator')}:{auth.get('principalType')}:{auth.get('principalId')}"
    )
    return f"{scope}\0{session_id}\0{principal}"


def delete_live_session_keys[T](entries: dict[str, T], session_id: str) -> None:
    entries.pop(session_id, None)
    needle = f"\0{session_id}\0"
    for key in [key for key in entries if needle in key]:
        del entries[key]


def touch_live_session[T](entries: dict[str, T], session_id: str, value: T) -> None:
    entries.pop(session_id, None)
    entries[session_id] = value
    if len(entries) > 1_024:
        del entries[next(iter(entries))]


def forget_harness_live(session_id: str) -> None:
    delete_live_session_keys(_live_models, session_id)


_AUTHORED_RESOLVER_STAGES = ("tools", "instructions", "context", "model")


def _public_layer(definition: HarnessDefinition, label: str, index: int) -> HarnessLayer:
    for stage in _AUTHORED_RESOLVER_STAGES:
        if stage in definition:
            raise NotImplementedError(
                f'The harness "{stage}" stage is roadmap 3.x (harness hooks) in docs/plan.md'
            )
    name = definition.get("name")
    return HarnessLayer(
        definition=definition,
        id=name if name is not None else f"harness:{label}:{index}",
        label=label,
    )


_ACTIVE_STAGES = (
    "model",
    "tools",
    "instructions",
    "context",
    "request",
    "compact",
    "next",
    "on",
)


def _has_active_stage(definition: HarnessDefinition) -> bool:
    stages = internal_stages_of(definition)
    return (
        any(definition.get(stage) is not None for stage in _ACTIVE_STAGES)
        or stages.get("call") is not None
        or stages.get("intake") is not None
    )


@dataclasses.dataclass(eq=False)
class _Entry:
    definition: HarnessDefinition
    label: str
    children: list[_Entry]
    moved: bool = False


def stack_of(entries: Sequence[Mapping[str, Any]]) -> HarnessStack:
    """``stackOf([{harness, label}, ...])``: eve's layer composition (names replace deeper layers
    of the same name, ``disable`` removes layers, ``extends: False`` drops everything below)."""

    def tree(harness: Harness, label: str) -> list[_Entry]:
        return [
            _Entry(
                definition=definition,
                label=label,
                children=[
                    node for child in definition.get("use") or [] for node in tree(child, label)
                ],
            )
            for definition in harness.layers
        ]

    pending: list[_Entry] = [
        node for entry in entries for node in tree(entry["harness"], entry["label"])
    ]
    known_names: set[str] = set()

    def find_names(nodes: Sequence[_Entry]) -> None:
        for node in nodes:
            if node.definition.get("name") is not None:
                known_names.add(node.definition["name"])
            find_names(node.children)

    find_names(pending)

    def matching_slots(
        forests: Sequence[list[_Entry]], name: str
    ) -> list[tuple[list[_Entry], _Entry]]:
        matches: list[tuple[list[_Entry], _Entry]] = []

        def find(siblings: list[_Entry]) -> bool:
            for entry in siblings:
                if entry.definition.get("name") == name and not entry.moved:
                    matches.append((siblings, entry))
                elif find(entry.children):
                    return True
                if entry.definition.get("extends") is False:
                    return True
            return False

        for forest in forests:
            if find(forest):
                break
        return matches

    def relocated(nodes: Sequence[_Entry]) -> list[_Entry]:
        return [
            moved
            for entry in nodes
            for moved in ([entry] if entry.moved else relocated(entry.children))
        ]

    def splice(siblings: list[_Entry], entry: _Entry, replacement: list[_Entry]) -> None:
        index = next(i for i, sibling in enumerate(siblings) if sibling is entry)
        siblings[index : index + 1] = replacement

    resolved: list[_Entry] = []
    naked = False
    while len(pending) > 0:
        entry = pending.pop(0)
        definition = entry.definition
        lower = (
            [entry.children] if definition.get("extends") is False else [entry.children, pending]
        )
        for name in [] if entry.moved else (definition.get("disable") or []):
            if name not in known_names:
                valid = ", ".join(sorted(known_names)) or "(none)"
                raise ValueError(
                    f'Unknown harness layer "{name}" in disable. Valid layer names: {valid}.'
                )
            for siblings, slot in matching_slots(lower, name):
                splice(siblings, slot, relocated(slot.children))
        replacements = (
            []
            if entry.moved or definition.get("name") is None or definition.get("extends") is False
            else matching_slots([pending], definition["name"])
        )
        if len(replacements) > 0:
            deepest = replacements[-1]
            for siblings, slot in replacements:
                moved = (
                    [dataclasses.replace(entry, moved=True)]
                    if (siblings, slot) is deepest or slot is deepest[1]
                    else []
                )
                splice(siblings, slot, [*relocated(slot.children), *moved])
            continue
        if definition.get("name") is not None or _has_active_stage(definition):
            resolved.append(entry)
        pending[0:0] = entry.children
        if definition.get("extends") is False:
            naked = True
            del pending[len(entry.children) :]
    return HarnessStack(
        layers=tuple(
            _public_layer(entry.definition, entry.label, len(resolved) - 1 - i)
            for i, entry in enumerate(resolved)
        ),
        naked=naked,
    )


async def session_harness(ctx: Any) -> HarnessStack:
    agent = None if ctx is None else ctx.get(SessionAgentKey)
    if agent is None:
        return EMPTY_STACK
    stack = await agent.harness()
    return EMPTY_STACK if stack is None else cast(HarnessStack, stack)


async def run_harness_observers(
    ctx: ContextContainer,
    events: Sequence[Mapping[str, Any]],
    history: Sequence[Mapping[str, Any]] = (),
) -> None:
    if len(events) == 0:
        return
    stack = await session_harness(ctx)
    observer_context: list[dict[str, Any]] = []

    async def run() -> None:
        from eve_python.definitions.harness.context import harness_context

        for layer in reversed(stack.layers):
            handlers = None if layer.definition is None else layer.definition.get("on")
            if handlers is None:
                continue
            for event in events:
                handler = handlers.get(event["type"])
                if not callable(handler):
                    continue
                try:
                    if not observer_context:
                        frame = harness_context(
                            ctx,
                            history=history,
                            system=_empty_sections,
                            tools=_empty_tools,
                        )
                        frame.pop("harness", None)
                        observer_context.append(frame)
                    result = handler(event, observer_context[0])
                    if inspect.isawaitable(result):
                        await result
                except Exception as error:
                    log.warn(
                        "Harness event observer failed.",
                        {
                            "error": to_error_message(error),
                            "event": event["type"],
                            "layer": layer.label,
                        },
                    )

    await run_in_read_only_state(run)


async def _empty_sections() -> list[Section]:
    return []


async def _empty_tools() -> ToolTable:
    return EMPTY_TOOLS


def has_stage(stack: HarnessStack, stage: str) -> bool:
    return any(
        layer.definition is not None and callable(layer.definition.get(stage))
        for layer in stack.layers
    )


async def _call[T](fn: Callable[..., T | Awaitable[T]], *args: Any) -> T:
    result = fn(*args)
    if inspect.isawaitable(result):
        return cast(T, await result)
    return cast(T, result)


_UNSET: Any = object()


def _onion[L, S, R](
    layers: Sequence[L],
    invoke: Callable[[L, S, Callable[..., Awaitable[R]], int], R | Awaitable[R]],
    bottom: Callable[[S], R | Awaitable[R]],
    memoize: bool = True,
) -> Callable[[int, S], Awaitable[R]]:
    cache: dict[int, asyncio.Future[R]] | None = {} if memoize else None

    def run_at(i: int, state: S) -> Awaitable[R]:
        if cache is not None and i in cache:
            return _shield(cache[i])

        def below(next: Any = _UNSET) -> Awaitable[R]:
            return run_at(i + 1, state if next is _UNSET or next is None else next)

        async def go() -> R:
            if i >= len(layers):
                return await _call(bottom, state)
            return await _call(invoke, layers[i], state, below, i)

        future = asyncio.ensure_future(go())
        if cache is not None:
            cache[i] = future
            return _shield(future)
        return future

    return run_at


async def run_onion[L, S, R](
    layers: Sequence[L],
    initial: S,
    invoke: Callable[[L, S, Callable[..., Awaitable[R]], int], R | Awaitable[R]],
    bottom: Callable[[S], R | Awaitable[R]],
    memoize: bool = True,
) -> R:
    """``runOnion``: calls the outermost layer first; each layer's ``below(next=None)`` runs the
    next layer (or ``bottom``) with ``next`` as the state, or the current state. With ``memoize``
    each layer runs once per onion."""
    return await _onion(layers, invoke, bottom, memoize)(0, initial)


async def run_intake_stage(
    stack: HarnessStack,
    base_ctx: Mapping[str, Any],
    bottom: Callable[[Mapping[str, Any]], Awaitable[Any]],
) -> Any:
    intakes = [
        stages["intake"]
        for layer in stack.layers
        if layer.definition is not None
        for stages in [internal_stages_of(layer.definition)]
        if stages.get("intake") is not None
    ]

    def invoke(intake: Any, ctx: Mapping[str, Any], below: Any, _index: int) -> Any:
        return intake(
            ctx,
            lambda override=None: below(ctx if override is None else {**ctx, **override}),
        )

    return await run_onion(intakes, base_ctx, invoke, bottom, False)


_blocking_failures: weakref.WeakKeyDictionary[Any, Any] = weakref.WeakKeyDictionary()
_NO_ERROR: Any = object()


def record_blocking_failure(ctx: Any, error: Any) -> None:
    if ctx not in _blocking_failures:
        _blocking_failures[ctx] = _NO_ERROR if error is None else error


def take_blocking_failure(ctx: Any) -> Any:
    if ctx not in _blocking_failures:
        return None
    error = _blocking_failures.pop(ctx)
    return RuntimeError("A blocking effect failed.") if error is _NO_ERROR else error


async def run_stage[C, R](
    stack: HarnessStack,
    stage: str,
    make_ctx: Callable[[], C],
    bottom: Callable[[], Awaitable[R]],
) -> R:
    made: list[C] = []
    fns = [
        layer.definition[stage]
        for layer in stack.layers
        if layer.definition is not None and layer.definition.get(stage) is not None
    ]

    def ctx_of() -> C:
        if not made:
            made.append(make_ctx())
        return made[0]

    def invoke(fn: Any, _state: Any, below: Any, _index: int) -> Any:
        return fn(ctx_of(), lambda: below())

    return cast(R, await run_onion(fns, None, invoke, lambda _state: bottom()))


async def run_call_stage[R](
    stack: HarnessStack,
    base_ctx: Any,
    bottom: Callable[[Mapping[str, Any]], Awaitable[R]],
) -> R:
    """``base_ctx`` is an ``InternalHarnessCallContext``; layers get the public
    ``HarnessCallContext`` with the current request."""
    from eve_python.execution.model_port.call.recovery import (
        RecoverySpan,
        RecoveryState,
        recover_call,
        recovery_rule_of,
    )
    from eve_python.shared.harness_definition import HarnessCallContext

    layers: list[Any] = []
    for layer in stack.layers:
        if layer.definition is None:
            continue
        rule = recovery_rule_of(layer.definition)
        if rule is not None:
            last = layers[-1] if layers else None
            if isinstance(last, RecoverySpan):
                last.rules.append(rule)
            else:
                layers.append(RecoverySpan(rules=[rule]))
        else:
            call = internal_stages_of(layer.definition).get("call")
            if call is not None:
                layers.append(call)
    state = RecoveryState()
    phase = ["ready"]
    public_fields = {field.name for field in dataclasses.fields(HarnessCallContext)}

    def public_ctx(request: Mapping[str, Any]) -> Any:
        values = {name: getattr(base_ctx, name) for name in public_fields if name != "request"}
        return HarnessCallContext(**values, request=request)  # type: ignore[arg-type]

    def invoke(call: Any, request: Mapping[str, Any], below: Any, _index: int) -> Any:
        if isinstance(call, RecoverySpan):
            return recover_call(call, state, base_ctx, request, below)  # type: ignore[arg-type]
        return call(
            public_ctx(request),
            lambda override=None: below(request if override is None else {**request, **override}),
        )

    async def run_bottom(request: Mapping[str, Any]) -> R:
        if phase[0] != "ready":
            raise RuntimeError(
                'Harness "call" cannot invoke below() during or after a successful model attempt.'
            )
        phase[0] = "running"
        try:
            result = await bottom(request)
        except BaseException:
            phase[0] = "ready"
            raise
        phase[0] = "succeeded"
        return result

    return await run_onion(layers, base_ctx.request, invoke, run_bottom, False)


def _make_where(
    step: Any, call: CallInput | None = None, run: Mapping[str, Any] | None = None
) -> StepWhere:
    view = getattr(step, "view", None)
    session = step.session
    history = (
        run["conversation"]
        if run is not None
        else (call["record"] if call is not None else session.get("history"))
    )
    signal = (
        run.get("abortSignal")
        if run is not None and run.get("abortSignal") is not None
        else getattr(step.config, "abort_signal", None)
    )
    info: StepInfo = {
        "agentTools": step.config.tools,
        "endsTurn": getattr(step, "ends_turn", None) or False,
        "finalReplyOnly": step.final_reply_only,
        "session": session,
    }
    if view is not None:
        info["view"] = view
    where: StepWhere = {"step": info, "signal": signal}
    if history is not None:
        where["history"] = history
    if call is not None:
        where["call"] = call
    return where


def harness_step_draft(stack: HarnessStack, input: RunInput) -> HarnessStepDraft:
    container = input["container"]
    mode = input["mode"]
    where = input["where"]
    if isinstance(container, ContextContainer):
        invalidate_harness_caches(container, stack)

    def chain[T](empty: T, key: str) -> Callable[[int], Awaitable[T]]:
        def invoke(layer: HarnessLayer, _state: Any, below: Any, i: int) -> Any:
            fn = getattr(layer, key)
            if fn is None:
                return below()
            run = InternalLayerRun(
                container=container,
                mode=mode,
                where=where,
                system=lambda: system_at(i + 1),
                tools=lambda: tools_at(i + 1),
            )
            return fn(run, lambda: below())

        run_at = _onion(stack.layers, invoke, lambda _state: empty)
        return lambda i: run_at(i, None)

    tools_at: Callable[[int], Awaitable[ToolTable]] = chain(EMPTY_TOOLS, "resolve_tools")
    system_at: Callable[[int], Awaitable[list[Section]]] = chain([], "resolve_system")
    context_at: Callable[[int], Awaitable[list[AnchoredEntry]]] = chain([], "resolve_context")
    announce_at: Callable[[int], Awaitable[dict[str, Any]]] = chain({}, "resolve_announcements")
    return HarnessStepDraft(
        announcements=lambda: announce_at(0),
        context=lambda: context_at(0),
        system=lambda: system_at(0),
        tools=lambda: tools_at(0),
    )


async def choose_model(stack: HarnessStack, ctx: Any, input: RunInput) -> ModelChoice | None:
    container = input["container"]
    mode = input["mode"]
    where = input["where"]
    if isinstance(ctx, ContextContainer):
        invalidate_harness_caches(ctx, stack)
    resolvers = [layer.resolve_model for layer in stack.layers if layer.resolve_model is not None]

    def invoke(resolve: Any, _state: Any, below: Any, _index: int) -> Any:
        run = InternalLayerRun(
            container=container,
            mode=mode,
            where=where,
            system=_empty_sections,
            tools=_empty_tools,
        )
        return resolve(run, lambda: below())

    choice = await run_onion(resolvers, None, invoke, lambda _state: None)
    if choice is not None:
        ctx.set(ChosenModelKey, {"reference": choice["reference"]})
    return cast("ModelChoice | None", choice)


def given_model(ctx: Any) -> Any:
    overrides = ctx.get(AgentSessionRuntimeOverridesKey)
    if overrides is not None and overrides.get("model") is not None:
        return overrides["model"]
    config = ctx.get(DynamicSubagentAgentConfigKey)
    return None if config is None else config.get("model")


def current_model(ctx: Any) -> Any:
    chosen = ctx.get(ChosenModelKey)
    if chosen is not None and chosen.get("reference") is not None:
        return chosen["reference"]
    given = given_model(ctx)
    if given is not None:
        return given
    bundle = compiled_bundle_of(ctx)
    return None if bundle is None else bundle.turn_agent.model


def effective_model_id(ctx: Any) -> str | None:
    model = current_model(ctx)
    return None if model is None else cast(str | None, model.get("id"))


async def step_draft(step: Any, call: CallInput | None = None) -> HarnessStepDraft:
    return harness_step_draft(
        await session_harness(step.ctx),
        {"container": step.ctx, "mode": "read", "where": _make_where(step, call=call)},
    )


async def evaluate_step_values(
    step: Any, run: Mapping[str, Any], *, keep_model: bool = False
) -> None:
    container = step.ctx
    stack = await session_harness(container)
    input: RunInput = {
        "container": container,
        "mode": "evaluate",
        "where": _make_where(step, run=run),
    }
    if not keep_model:
        await choose_model(stack, container, input)
    draft = harness_step_draft(stack, input)
    await draft.tools()
    results = await asyncio.gather(
        draft.system(), draft.context(), draft.announcements(), return_exceptions=True
    )
    for result in results:
        if isinstance(result, BaseException):
            raise result


async def _run_step_model(
    step: Any, mode: Literal["evaluate", "read"], run: Mapping[str, Any] | None = None
) -> ModelChoice | None:
    return await choose_model(
        await session_harness(step.ctx),
        step.ctx,
        {"container": step.ctx, "mode": mode, "where": _make_where(step, run=run)},
    )


async def evaluate_step_model(step: Any, run: Mapping[str, Any]) -> ModelChoice | None:
    return await _run_step_model(step, "evaluate", run)


async def step_model(step: Any) -> ModelChoice | None:
    return await _run_step_model(step, "read")


@dataclasses.dataclass(frozen=True)
class _ValuesStep:
    ctx: Any
    session: Mapping[str, Any]
    config: Any
    final_reply_only: bool = False


@dataclasses.dataclass(frozen=True)
class _NoToolsConfig:
    tools: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    abort_signal: Any = None


async def evaluate_values(ctx: ContextContainer, run: Mapping[str, Any]) -> None:
    await evaluate_step_values(
        _ValuesStep(
            ctx=ctx,
            session={"rootSessionId": ctx.get(SessionIdKey) or ""},
            config=_NoToolsConfig(),
        ),
        run,
    )


class CoreStepCatalog:
    """``StepCatalog`` (``shared/step-catalog.ts``) as eve's core host builds it: every entry
    is callable; ``deferred`` entries are callable but not advertised."""

    def __init__(self, entries: Mapping[str, Any]) -> None:
        self.entries: dict[str, Any] = dict(entries)
        self.deferred: dict[str, Any] = {}
        self.advertised: dict[str, Any] = {}
        for name, definition in self.entries.items():
            (self.deferred if getattr(definition, "deferred", None) is True else self.advertised)[
                name
            ] = definition
        self.agent_approval: Any = None
        self.channels: list[Any] = []
        self.connections: list[Any] = []
        self.registry: Any = None
        self.skills: dict[str, Any] = {}
        self.subagent = False
        self.callable = self

    def get(self, name: str) -> Any:
        return self.entries.get(name)

    def describe(self, definition: Any) -> str:
        return cast(str, definition.description)

    def narrow(self, excluded: Any) -> CoreStepCatalog:
        return build_core_step_catalog(
            {name: d for name, d in self.entries.items() if name not in excluded}
        )

    def resolve(self, call: Mapping[str, Any]) -> dict[str, Any] | None:
        definition = self.entries.get(call["toolName"])
        if definition is None:
            return None
        return {"call": call, "definition": definition, "input": call.get("input")}


StepCatalog = CoreStepCatalog


def build_core_step_catalog(entries: Mapping[str, Any]) -> CoreStepCatalog:
    return CoreStepCatalog(entries)


async def step_catalog(step: Any) -> Any:
    table = await (await step_draft(step)).tools()
    if table.get("catalog") is not None:
        return table["catalog"]
    subagent = step.session.get("rootSessionId") is not None

    def allowed(definition: Any) -> bool:
        behavior = getattr(definition, "behavior", None) or {}
        availability = behavior.get("availability") or []
        return not subagent or (
            getattr(definition, "root_only", None) is not True
            and getattr(definition, "available_in_subagents", None) is not False
            and "root-session" not in availability
        )

    return build_core_step_catalog(
        {
            name: entry["definition"]
            for name, entry in table["entries"].items()
            if allowed(entry["definition"])
        }
    )


async def step_system(step: Any, draft: HarnessStepDraft | None = None) -> str | list[str]:
    return render_system(await (draft if draft is not None else await step_draft(step)).system())


async def step_messages(
    draft: HarnessStepDraft,
    *,
    call: CallInput,
    project: Callable[[Sequence[dict[str, Any]]], list[dict[str, Any]]],
) -> dict[str, Any]:
    """Returns ``{"record", "historyState", "view"}``."""
    announcements = dict(await draft.announcements())
    for entry in (await draft.tools())["entries"].values():
        for key, value in (entry.get("announcements") or {}).items():
            announcements.setdefault(key, value)
    record = announce(
        {"historyState": call["historyState"], "record": call["record"]},
        call["currentInput"],
        announcements,
    )
    return {**record, "view": place_anchored(project(record["record"]), await draft.context())}


__all__ = [
    "EMPTY_STACK",
    "EMPTY_TOOLS",
    "SECTION_ORDER",
    "AnchoredEntry",
    "CallInput",
    "ChosenModelKey",
    "CoreStepCatalog",
    "DefinitionFailedError",
    "DynamicModelSelectionError",
    "HarnessLayer",
    "HarnessStack",
    "HarnessStepDraft",
    "InternalLayerRun",
    "ModelChoice",
    "RunInput",
    "Section",
    "StepCatalog",
    "StepInfo",
    "StepSource",
    "StepWhere",
    "ToolEntry",
    "ToolTable",
    "ValueRun",
    "build_core_step_catalog",
    "choose_model",
    "current_model",
    "delete_live_session_keys",
    "effective_model_id",
    "evaluate_step_model",
    "evaluate_step_values",
    "evaluate_values",
    "forget_harness_live",
    "given_model",
    "harness_step_draft",
    "has_stage",
    "invalidate_harness_caches",
    "is_dynamic_model_selection_error",
    "live_session_key_of",
    "once",
    "ordered_sections",
    "record_blocking_failure",
    "render_system",
    "run_call_stage",
    "run_harness_observers",
    "run_intake_stage",
    "run_onion",
    "run_stage",
    "section",
    "session_harness",
    "stack_of",
    "step_catalog",
    "step_draft",
    "step_messages",
    "step_model",
    "step_system",
    "take_blocking_failure",
    "touch_live_session",
]
