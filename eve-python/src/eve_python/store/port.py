"""The store port: everything the actor needs from durable storage.

Two backends implement it: Postgres (`store.postgres`) for production and
several workers, and SQLite (`store.sqlite`) for one process. Both pass the
same conformance suite (`tests/store/test_conformance.py`).

The rules every backend keeps (docs/design/storage.md, docs/design/actor-runtime.md):

- Every write by a driver names `(fence, owner)`; a commit also names
  `version`. A write whose fence, owner or version no longer matches writes
  nothing and returns `None`.
- Accepting a delivery and claiming the session are one transaction, so the
  durable intent to run and the claim can never be separated.
- Lines get gapless sequence numbers inside the commit that produced them.
- Lease times come from the database clock (Postgres) or the one process's
  clock (SQLite), never from a worker's own clock compared with another's.

eve source followed: `hosts/fenced/fenced-actor.ts` (deliver, acquire,
commit, release), `hosts/fenced/session-record.ts`.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Sequence
from typing import Any, Literal, Protocol

from eve_python.store.hub import Hub

JSON = dict[str, Any]

InboxKind = Literal[
    "message", "answers", "cancel", "clear", "compact", "end", "callback", "child_result", "wake"
]


class LeaseLost(Exception):
    """The driver's fence, owner or version no longer matches the row: stop driving."""


@dataclasses.dataclass(frozen=True, slots=True)
class Delivery:
    """One input to a session: a message, answers, or a control."""

    delivery_id: str
    kind: InboxKind
    payload: JSON
    turn_policy: Literal["steer", "queue"] | None = None
    auth: JSON | None = None


@dataclasses.dataclass(frozen=True, slots=True)
class NewSession:
    """What to create when a delivery names a session that does not exist yet."""

    agent: str
    state: JSON
    schema_version: int
    context: JSON = dataclasses.field(default_factory=dict)
    root_id: str | None = None
    parent_id: str | None = None
    parent_call_id: str | None = None
    kind: str = "session"


@dataclasses.dataclass(frozen=True, slots=True)
class AcceptResult:
    duplicate: bool
    created: bool
    #: True when this call claimed the session: the caller must drive it.
    acquired: bool
    fence: int
    version: int
    #: False when the session has ended; nothing was written.
    accepted: bool = True


@dataclasses.dataclass(frozen=True, slots=True)
class Claim:
    session_id: str
    fence: int
    version: int


@dataclasses.dataclass(slots=True)
class Checkpoint:
    """A session as the driver loads it after a claim."""

    session_id: str
    agent: str
    fence: int
    version: int
    schema_version: int
    state: JSON
    context: JSON
    history: list[JSON]
    history_epoch: int
    next_line: int
    lines_closed: bool
    cancel_requested: bool
    inbox_seq: int
    ended: bool


@dataclasses.dataclass(frozen=True, slots=True)
class InboxRow:
    seq: int
    delivery_id: str
    kind: InboxKind
    payload: JSON
    turn_policy: str | None
    auth: JSON | None


@dataclasses.dataclass(frozen=True, slots=True)
class OutboxSend:
    channel: str
    address: str
    dedupe_key: str
    op: str
    payload: JSON


@dataclasses.dataclass(slots=True)
class Commit:
    """One fenced write of a step, or of a checkpoint inside a step."""

    session_id: str
    fence: int
    owner: str
    version: int
    state: JSON
    context: JSON
    #: Encoded NDJSON lines (without the trailing newline), in order.
    lines: Sequence[str] = ()
    #: Model messages appended to the current history epoch.
    history_append: Sequence[JSON] = ()
    history_len: int = 0
    #: When set, history is replaced: a new epoch holding exactly these messages.
    history_new_epoch: Sequence[JSON] | None = None
    sends: Sequence[OutboxSend] = ()
    #: Inbox rows this commit consumed.
    consumed: Sequence[str] = ()
    #: Inbox rows this commit took into a running turn but did not finish yet.
    taken: Sequence[str] = ()
    runnable: bool = False
    wake_at_ms: int | None = None
    cancel_requested: bool = False
    #: False releases the lease in the same statement (park, settle, end, hand over).
    keep_lease: bool = True
    ended: bool = False
    lines_closed: bool = False
    commit_id: str = ""


@dataclasses.dataclass(frozen=True, slots=True)
class CommitResult:
    version: int
    #: Sequence number of the first line this commit wrote.
    first_line: int


@dataclasses.dataclass(frozen=True, slots=True)
class LeaseState:
    """What a heartbeat learns about one session it drives."""

    session_id: str
    fence: int
    inbox_seq: int
    cancel_requested: bool


@dataclasses.dataclass(frozen=True, slots=True)
class SessionInfo:
    session_id: str
    agent: str
    next_line: int
    lines_closed: bool
    ended: bool
    owner_id: str | None
    runnable: bool


@dataclasses.dataclass(frozen=True, slots=True)
class OutboxRow:
    id: int
    session_id: str
    channel: str
    address: str
    dedupe_key: str
    op: str
    payload: JSON
    attempts: int


class Store(Protocol):
    """The durable store. See the module docstring for the rules."""

    lease_s: float

    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def migrate(self) -> None: ...

    # -- workers and liveness -------------------------------------------------
    async def register_worker(self, worker_id: str, *, build: str, capacity: int) -> None:
        """Record the worker and take its liveness lock for the life of the process."""
        ...

    async def unregister_worker(self, worker_id: str) -> None: ...

    # -- the hot path -----------------------------------------------------------
    async def accept(
        self, session_id: str, delivery: Delivery, *, owner: str | None, create: NewSession | None
    ) -> AcceptResult:
        """Insert the delivery, mark the session runnable, and claim it for `owner`
        when no live owner holds the lease. One transaction."""
        ...

    async def create(self, session_id: str, new: NewSession) -> bool:
        """Create an idle session with no input (a prewarmed create). True if it
        was created, False if it already existed."""
        ...

    async def claim(
        self, session_id: str, owner: str, agents: Sequence[str] | None = None
    ) -> Claim | None:
        """Claim a session whose lease is free, expired, or held by a dead worker.
        With `agents`, only a session of one of those agents."""
        ...

    async def load(self, session_id: str, fence: int) -> Checkpoint | None: ...

    async def pending_inbox(self, session_id: str) -> tuple[int, list[InboxRow]]:
        """The session's `inbox_seq`, read first, then its pending and taken rows."""
        ...

    async def commit(self, c: Commit) -> CommitResult | None:
        """Fenced write. `None` means the lease is lost and nothing was written."""
        ...

    async def append_progress(
        self, session_id: str, fence: int, owner: str, lines: Sequence[str]
    ) -> int | None:
        """Append progress lines (`{"progress": ...}`) at the next positions.

        Fenced by `(fence, owner)` but not by version: state, history and the
        inbox are untouched, so a crash after it never exposes a half-made
        step. eve's client counts progress records as stream positions, so
        they must be stored lines for a reconnect to resume at the right
        place (docs/design/http-contract.md, section 6). Returns the first
        new position, or `None` if the lease is lost.
        """
        ...

    async def heartbeat(self, owner: str, session_ids: Sequence[str]) -> list[LeaseState]: ...

    async def release(
        self,
        session_id: str,
        fence: int,
        owner: str,
        *,
        seen_inbox_seq: int | None,
        wake_at_ms: int | None = None,
    ) -> bool | None:
        """Give up the lease without changing the checkpoint.

        `runnable` is set to whether input arrived after `seen_inbox_seq` (always
        true when it is `None`, for an error or a shutdown), so input accepted
        while the driver was finishing is never stranded. Returns that value, or
        `None` when the lease was already lost.
        """
        ...

    async def sweep(self, owner: str, limit: int, agents: Sequence[str] | None = None) -> list[str]:
        """Sessions that need a driver: runnable and free, timer due, or owner dead."""
        ...

    async def request_cancel(self, session_id: str) -> None: ...

    # -- reading ----------------------------------------------------------------
    async def info(self, session_id: str) -> SessionInfo | None: ...

    async def read_lines(
        self, session_id: str, start: int, limit: int
    ) -> list[tuple[int, str]]: ...

    # -- outbox -----------------------------------------------------------------
    async def claim_outbox(self, owner: str, limit: int) -> list[OutboxRow]: ...

    async def settle_outbox(
        self, row_id: int, *, ok: bool, provider_id: str | None = None, error: str | None = None
    ) -> None: ...

    # -- notifications ----------------------------------------------------------
    #: Channels: "wake" (a session may need a driver), "lines" (new lines),
    #: "steer" (a driven session got input). Values are session ids.
    hub: Hub
