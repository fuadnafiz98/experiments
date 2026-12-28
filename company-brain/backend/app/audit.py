"""Append-only audit log of every read the brain performs on someone's behalf."""

from __future__ import annotations

import json
import time
from collections import deque

from .settings import settings


class AuditLog:
    def __init__(self, keep: int = 500) -> None:
        self.recent: deque[dict] = deque(maxlen=keep)
        self._loaded = False

    @property
    def path(self):
        return settings.data_dir / "audit.jsonl"

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        if self.path.exists():
            for line in self.path.read_text().splitlines()[-self.recent.maxlen :]:
                try:
                    self.recent.append(json.loads(line))
                except json.JSONDecodeError:
                    continue

    def record(self, person: str, action: str, **details) -> dict:
        self._load()
        entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "person": person, "action": action, **details}
        self.recent.append(entry)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(entry, default=str) + "\n")
        return entry

    def list(self, person: str | None = None, limit: int = 200) -> list[dict]:
        self._load()
        items = [e for e in reversed(self.recent) if person in (None, e["person"])]
        return items[:limit]

    def clear(self) -> None:
        self.recent.clear()
        if self.path.exists():
            self.path.unlink()


audit = AuditLog()
