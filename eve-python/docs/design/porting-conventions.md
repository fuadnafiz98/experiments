# Porting conventions: eve's TypeScript core to Python

These rules apply to every module ported from `upstream-eve/packages/eve/src`
(eve 1.11.0, `e73aa67`). Several ports run at the same time, so they must
agree on names and data shapes without talking to each other.

## Where a file goes

- `src/<dir>/<file-name>.ts` becomes `src/eve_python/<dir>/<file_name>.py`.
  Directory and file names change `-` to `_`. Example:
  `harness/session-machine/host-transitions.ts` becomes
  `eve_python/harness/session_machine/host_transitions.py`.
- Exceptions already in place:
  - `protocol/session-events/` is `eve_python/protocol/events/`
  - `protocol/session-projection/` is `eve_python/protocol/projection/`
  - `protocol/session-projection.ts` is `eve_python/protocol/projection/__init__.py`
  - `protocol/session-lines.ts` is `eve_python/protocol/lines.py`
  - `protocol/session-http.ts` is `eve_python/protocol/session_http.py`
- Each package directory has an `__init__.py`. Keep `__init__.py` files
  empty unless the TS has an `index.ts`.
- A test `foo.test.ts` next to `x/y/foo.ts` becomes `tests/x/y/test_foo.py`
  (same directory mapping). Test helpers from `src/testing/*.ts` go to
  `eve_python/testing/<name>.py`.

## Names

- Functions, methods, variables and parameters: `snake_case` of the TS name
  (`decideNext` is `decide_next`, `isSteeringDelivery` is
  `is_steering_delivery`).
- Types, interfaces and classes keep their TS name (`KernelSnapshot`).
- Constants keep their TS name if it is already `UPPER_SNAKE`; otherwise
  `UPPER_SNAKE` of it.
- Keyword arguments replace TS option objects when the function takes one
  object of named options. Keep positional parameters positional.
- Test names: `it("parks before a turn")` becomes
  `def test_parks_before_a_turn()`. Keep every test; if one cannot apply,
  keep it with `pytest.skip("reason")`.

## Data

- Everything that is JSON in eve stays JSON-shaped in Python: plain `dict`
  and `list` with eve's **camelCase keys**. This covers facts, publications,
  session state, views and projections, history messages, deliveries,
  answers and interaction requests. Persisted session state and the stream
  must be byte-compatible with eve. Use `TypedDict` for types.
- TS `undefined` is an absent key in a dict. TS `null` is `None`. When a
  function argument must tell "not given" from `None`, use
  `eve_python.shared.missing.MISSING`.
- Do not mutate inputs. eve's code is immutable in style; copy
  (`{**d, "k": v}`, `[*xs, x]`) where TS spreads.
- `readonly X[]` may be a `list` or `tuple`; return `list` unless TS
  returns a frozen value that is compared by identity.
- History messages are AI SDK `ModelMessage` JSON, exactly as eve stores
  them (`{"role": "user", "content": [...]}`, tool-call parts with
  `toolCallId`, `toolName`, `input`; tool-result parts with `output`). The
  model port converts them to and from ai-python messages at the provider
  boundary only.
- Sets keep insertion order where TS iterates a `Set`: use `dict.fromkeys`
  or a list.
- Numbers: eve uses JS numbers. Use `int` where the value is a count or a
  time in milliseconds; `float` only where TS computes fractions.

## Behaviour

- The kernel (`eve_python/kernel/`) stays pure and synchronous: no I/O, no
  `async`, no context reads (eve's AGENTS.md, "Lean, pure core").
- `AbortSignal` is `eve_python.shared.abort.AbortSignal` (a small class with
  `aborted`, `reason`, `add_listener`, `throw_if_aborted`, and
  `AbortController`). Async code waits on it with `await signal.wait()`.
- Errors: port eve's error classes as Python exceptions with the same name
  and message text. Messages are part of the contract.
- Error, reason and outcome strings are copied verbatim.

## What is not ported yet

These are later roadmap items. Port their types and interfaces when a
ported module needs them, make the "none configured" path work, and raise
`NotImplementedError("<feature> is roadmap <item> in docs/plan.md")` on any
path that would need the feature:

- harness hooks and `defineHarness` observers (3.x), compaction (3.x),
  continuations and workflow tools (3.x), OAuth sign-ins (3.x),
  subagents and child sessions (3.x), sandbox, connections, memory,
  instrumentation, attachments and uploads beyond plain file parts.

Every port ends with a short list of what it stubbed this way.

## Tests

- Port every test of the module. Same cases, same assertions. vitest
  `toEqual` is `==`; `toMatchObject` uses
  `eve_python.testing.matchers.match_object` (and `any_of` for `expect.any`); snapshots become inline
  expected values.
- Every test that produces a stream runs eve's stream checker
  (`eve_python.protocol.events.checker`).
- Run with `uv run pytest -q tests/<dir>`; `uv run ruff check` and
  `uv run mypy` on the new package must be clean.
