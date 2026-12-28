"""The audit log: which key read or changed which namespace, in a file beside the database.

It is off unless REEF_AUDIT_LOG is set. Each request to a namespace route with a valid key gives one
line of JSON, also one that is refused with 403 because of the namespace or the permission. It names
the key by a hash, and holds no key, no path or query text, no body and no part of an answer. A
request without a valid key gives no line, as anyone could fill the log with those.

The line is written before the answer is sent, but not flushed to the disk. A line that cannot be
written is counted, and the next line that can be says how many are missing. The request is answered
all the same, unless REEF_AUDIT_LOG is `required`.
"""

import asyncio
import errno
import hashlib
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from starlette.routing import Match

from .config import env_choice, env_int, is_name

logger = logging.getLogger(__name__)

OFF, ON, REQUIRED = "0", "1", "required"
SUFFIX = ".audit.log"
DEFAULT_BYTES = 100_000_000
DEFAULT_FILES = 10
FILE_MODE = 0o600
HASH_DIGITS = 16
BEARER = "Bearer "
DATA_PATHS = ("/v1/namespaces", "/v2/namespaces")


def key_hash(authorization):
    """The start of the SHA-256 of the key in an authorization header, the same after every start."""
    return hashlib.sha256(authorization.removeprefix(BEARER).encode()).hexdigest()[:HASH_DIGITS]


def source_of(body):
    """The namespace that a write copies or branches from, or None."""
    for field in ("copy_from_namespace", "branch_from_namespace"):
        source = body.get(field)
        if isinstance(source, dict):
            source = source.get("source_namespace")
        if is_name(source):
            return source
    return None


def _line(**fields):
    now = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return json.dumps({"time": now, **fields}, separators=(",", ":")).encode() + b"\n"


class AuditLog:
    """Appends lines to a file, on a thread of its own, and renames the file when it is full.

    `files` older files are kept, as `PATH.1` (the newest) and so on. The file is opened for each
    line, so that another program may move or delete it at any time.
    """

    def __init__(self, path, most=DEFAULT_BYTES, files=DEFAULT_FILES, required=False):
        self.path = str(path)
        self.most = most
        self.files = files
        self.required = required
        self.lost = 0
        self._stuck = False
        self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="reef-audit")

    @classmethod
    def from_env(cls, database):
        """The log of a database as the settings ask for it, or None if it is off."""
        mode = env_choice("REEF_AUDIT_LOG", (OFF, ON, REQUIRED), OFF)
        most = env_int("REEF_AUDIT_LOG_BYTES", DEFAULT_BYTES, minimum=1)
        files = env_int("REEF_AUDIT_LOG_FILES", DEFAULT_FILES, minimum=1)
        return None if mode == OFF else cls(f"{database}{SUFFIX}", most, files, mode == REQUIRED)

    async def write(self, **fields):
        """Append a line with these fields; return whether that succeeded.

        The line is also written if the caller is cancelled meanwhile.
        """
        return await asyncio.shield(asyncio.wrap_future(self._thread.submit(self._write, fields)))

    async def ready(self):
        """Whether lines can be written; after a failure this tries it."""
        return not self.lost or await asyncio.wrap_future(self._thread.submit(self._recover))

    def _write(self, fields):
        try:
            if self._recover():
                self._append(_line(**fields))
                return True
        except OSError as error:
            logger.error("the audit log %s cannot be written: %s", self.path, error.strerror)
        self.lost += 1
        return False

    def _recover(self):
        """After a failure, write how many lines are missing; return whether the log works."""
        if not self.lost:
            return True
        try:
            self._append(_line(lost=self.lost))
        except OSError:
            return False
        logger.warning("the audit log is written again; it lacks %d lines", self.lost)
        self.lost = 0
        return True

    def _append(self, line):
        """Write a whole line, or none of it."""
        file = self._open()
        try:
            size = os.fstat(file).st_size
            if size and size + len(line) > self.most:
                os.close(file)
                file = None
                self._rotate()
                file = self._open()
                size = os.fstat(file).st_size
            if size and os.pread(file, 1, size - 1) != b"\n":
                line = b"\n" + line
            if os.write(file, line) < len(line):
                os.ftruncate(file, size)
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        finally:
            if file is not None:
                os.close(file)

    def _open(self):
        return os.open(self.path, os.O_CREAT | os.O_APPEND | os.O_RDWR | os.O_CLOEXEC, FILE_MODE)

    def _rotate(self):
        """Rename the full file; if that fails, say so once and leave it in use.

        It becomes `PATH.0` first, so that the older files move only if it can be renamed. A stop
        in between leaves that name, and the next call goes on from there.
        """
        aside = f"{self.path}.0"
        try:
            if not os.path.exists(aside):
                os.replace(self.path, aside)
            for number in range(self.files - 1, -1, -1):
                if os.path.exists(f"{self.path}.{number}"):
                    os.replace(f"{self.path}.{number}", f"{self.path}.{number + 1}")
        except OSError as error:
            if not self._stuck:
                logger.error("the full audit log %s cannot be renamed: %s", self.path, error.strerror)
            self._stuck = True
        else:
            self._stuck = False


def _routed(scope):
    """(route template, path parameters) of a request, also of one that was refused before the router."""
    if "route" in scope:
        return getattr(scope["route"], "path", None), scope.get("path_params", {})
    for route in scope["app"].routes:
        match, found = route.matches(scope)
        if match == Match.FULL:
            return route.path, found.get("path_params", {})
    return None, {}


class AuditMiddleware:
    """ASGI middleware that writes the line of a request before its answer goes out.

    `refusal` makes the response that takes the place of the answer when the log is required and
    cannot be written. Add it outside the one that checks the key, which leaves the header of a valid
    key as `authorization` in the state of the request. A route may leave `rows` and `source` there.
    A request that a stop of the server cuts off gets a line with status 500, as its write may go on.
    """

    def __init__(self, app, log, refusal):
        self.app = app
        self.log = log
        self.refusal = refusal

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(DATA_PATHS):
            await self.app(scope, receive, send)
            return
        if self.log.required and not await self.log.ready():
            await self.refusal()(scope, receive, send)
            return
        begun = withheld = False

        async def send_audited(message):
            nonlocal begun, withheld
            if message["type"] == "http.response.start":
                begun = True
                if not await self._record(scope, message["status"]) and self.log.required:
                    withheld = True
                    await self.refusal()(scope, receive, send)
            if not withheld:
                await send(message)

        try:
            await self.app(scope, receive, send_audited)
        except (Exception, asyncio.CancelledError):
            if not begun:
                await self._record(scope, 500)
            raise

    async def _record(self, scope, status):
        """Write the line of a request if it has a valid key and a route; return whether nothing failed."""
        state = scope.get("state", {})
        route, params = _routed(scope)
        if "authorization" not in state or route is None:
            return True
        name = params.get("name")
        fields = {
            "key": key_hash(state["authorization"]),
            "method": scope["method"],
            "route": route,
            "namespace": name if is_name(name) else None,
            "status": status,
            "rows": state.get("rows"),
        }
        if source := state.get("source"):
            fields["source"] = source
        return await self.log.write(**fields)
