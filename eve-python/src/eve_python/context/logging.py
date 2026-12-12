"""Loggers.

The parts of ``context/logging.ts`` (upstream-eve/packages/eve/src) ported modules use. eve's
structured logger is Python's ``logging``: ``create_logger("harness.tools")`` is the
``eve.harness.tools`` logger, and fields go into the record's ``extra``.
"""

from __future__ import annotations

import logging
from typing import Any


class Logger:
    def __init__(self, name: str) -> None:
        self._logger = logging.getLogger(f"eve.{name}")

    def _log(self, level: int, message: str, fields: dict[str, Any] | None) -> None:
        if self._logger.isEnabledFor(level):
            self._logger.log(level, "%s %s", message, fields or "", extra={"fields": fields})

    def debug(self, message: str, fields: dict[str, Any] | None = None) -> None:
        self._log(logging.DEBUG, message, fields)

    def info(self, message: str, fields: dict[str, Any] | None = None) -> None:
        self._log(logging.INFO, message, fields)

    def warn(self, message: str, fields: dict[str, Any] | None = None) -> None:
        self._log(logging.WARNING, message, fields)

    def error(self, message: str, fields: dict[str, Any] | None = None) -> None:
        self._log(logging.ERROR, message, fields)


def create_logger(name: str) -> Logger:
    return Logger(name)


def log_error(log: Logger, message: str, error: Any, fields: dict[str, Any] | None = None) -> None:
    log.error(message, {**(fields or {}), "error": error})


def create_error_id() -> str:
    """``createErrorId()``: a random UUID (appended by the execution/core port)."""
    import uuid

    return str(uuid.uuid4())
