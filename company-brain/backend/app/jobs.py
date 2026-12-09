"""Background jobs with step-by-step progress the interface can poll."""

from __future__ import annotations

import asyncio
import time
import traceback
import uuid
from dataclasses import asdict, dataclass, field
from typing import Awaitable, Callable


@dataclass
class Step:
    key: str
    label: str
    status: str = "pending"  # pending, running, done, failed, skipped
    detail: str = ""
    started: float | None = None
    finished: float | None = None


@dataclass
class Job:
    id: str
    kind: str
    title: str
    status: str = "queued"  # queued, running, done, failed
    steps: list[Step] = field(default_factory=list)
    log: list[str] = field(default_factory=list)
    error: str = ""
    created: float = field(default_factory=time.time)
    finished: float | None = None

    def say(self, message: str) -> None:
        self.log.append(f"{time.strftime('%H:%M:%S')} {message}")
        del self.log[:-400]

    def step(self, key: str) -> Step:
        return next(s for s in self.steps if s.key == key)

    def start(self, key: str, detail: str = "") -> None:
        s = self.step(key)
        s.status, s.started, s.detail = "running", time.time(), detail or s.detail
        self.say(f"{s.label}…")

    def done(self, key: str, detail: str = "", status: str = "done") -> None:
        s = self.step(key)
        s.status, s.finished = status, time.time()
        if detail:
            s.detail = detail
            self.say(f"{s.label}: {detail}")

    def to_dict(self) -> dict:
        return asdict(self)


class JobRunner:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self._tasks: set[asyncio.Task] = set()
        self._serial = asyncio.Lock()

    def submit(self, kind: str, title: str, steps: list[tuple[str, str]], work: Callable[[Job], Awaitable[None]]) -> Job:
        job = Job(id=uuid.uuid4().hex[:10], kind=kind, title=title, steps=[Step(k, l) for k, l in steps])
        self.jobs[job.id] = job

        async def run() -> None:
            # cognee pipelines and Graphiti share local databases; one job at a time.
            async with self._serial:
                job.status = "running"
                try:
                    await work(job)
                    job.status = "done"
                except Exception as error:  # surface the failure in the interface
                    job.status = "failed"
                    job.error = f"{type(error).__name__}: {error}"
                    job.say(job.error)
                    job.say(traceback.format_exc(limit=6))
                    for s in job.steps:
                        if s.status == "running":
                            s.status = "failed"
                finally:
                    job.finished = time.time()

        task = asyncio.create_task(run())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return job

    def list(self) -> list[dict]:
        return [j.to_dict() for j in sorted(self.jobs.values(), key=lambda j: j.created, reverse=True)]

    def busy(self) -> bool:
        return any(j.status in {"queued", "running"} for j in self.jobs.values())


jobs = JobRunner()
