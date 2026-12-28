"""One background thread for index maintenance and space reclaiming, after the writes that need it.

A job is a kind and a namespace. Jobs work in short steps, each of which waits for the write lock
like any other writer. A long job makes way for due maintenance between two steps (Worker.make_way).
An index job that fails is tried again after pauses that double from RETRY_SECONDS. After ATTEMPTS
failures in a row it is given up until the next write or start queues it anew.
A store without a worker does the same maintenance itself, after the commit.
"""

import logging
import sqlite3
import threading
import time

from . import deadline, metrics

logger = logging.getLogger(__name__)

BUILD, DROP, MAINTAIN, RECLAIM = "build", "drop", "maintain", "reclaim"
SAMPLE = "sample"
RETRY_SECONDS = 1.0
ATTEMPTS = {BUILD: 8, DROP: 8, MAINTAIN: 5}
STEP_SECONDS = 0.025
AGAIN = "again"
TURN_SECONDS = 0.25


def is_busy(exc):
    """Whether an exception means that other writers kept the write lock for too long.

    The low byte of an extended error code is the primary one.
    """
    code = getattr(exc, "sqlite_errorcode", None)
    return code is not None and code & 0xFF == sqlite3.SQLITE_BUSY


def next_size(kind, size, held, most, least=1, target=None):
    """Items for the step after one of `size` items that held the write lock for `held` seconds.

    `target` is how long a step aims to hold it, if not STEP_SECONDS. The result is at least `least`
    (or `most`, if that is smaller), as part of the time does not depend on the size, and changes at
    most by a factor of two, so that one slow commit does not decide. `held` is also recorded for
    /metrics.
    """
    metrics.REGISTRY.observe("reef_worker_step_seconds", held, kind=kind)
    factor = min(2.0, max(0.5, (target or STEP_SECONDS) / max(held, 1e-6)))
    return min(most, max(least, round(size * factor)))


class Worker:
    """Runs jobs one at a time, in the order they were queued; an equal waiting job is queued once.

    `jobs` maps each kind to a function of the namespace and an Event that asks it to stop
    between two steps, which may return AGAIN. Work given up by a stop is found again by the
    backfill of the next start. `gauges` returns further gauges to show with those of the worker.
    """

    def __init__(self, store, jobs, gauges=None, clock=time.monotonic):
        self.store = store
        self._jobs = dict(jobs)
        self._more_gauges = gauges
        self._clock = clock
        self.sampler = None
        self._changed = threading.Condition()
        self._stop = threading.Event()
        self._waiting = {}
        self._running = []
        self._failures = {}
        self._began = clock()
        self._thread = None
        self._switching = threading.Lock()

    def start(self):
        """Start the thread unless it runs and take over the maintenance of the store."""
        from .sampler import Sampler

        with self._switching:
            if self._thread is not None:
                return
            self.sampler = Sampler(self.store, self.submit)
            self._jobs[SAMPLE] = self.sampler.run
            self._stop = threading.Event()
            self._thread = threading.Thread(
                target=self._run, args=(self._stop,), name="reef-worker", daemon=True
            )
            self._thread.start()
            self.store.worker = self

    def submit(self, kind, name="", delay=0.0):
        """Queue a job unless an equal one is waiting."""
        with self._changed:
            self._waiting.setdefault((kind, name), self._clock() + delay)
            self._changed.notify_all()

    def wait_idle(self, timeout=None):
        """Block until no job waits or runs; return whether that is so."""
        with self._changed:
            return self._changed.wait_for(lambda: not self._waiting and not self._running, timeout)

    def make_way(self, kinds=(MAINTAIN,)):
        """Whether the running job should return AGAIN: one of `kinds` is due and it had its turn."""
        now = self._clock()
        if now - self._began < TURN_SECONDS:
            return False
        with self._changed:
            return any(kind in kinds and due <= now for (kind, _), due in self._waiting.items())

    def cancel(self):
        """Ask the running job to stop after its current step, and start no other."""
        deadline.client_left(self._stop)
        with self._changed:
            self._changed.notify_all()

    def stop(self, timeout):
        """Cancel, wait up to `timeout` seconds and give the maintenance back to the store."""
        with self._switching:
            self.cancel()
            if self._thread is None:
                return
            self._thread.join(timeout)
            if self._thread.is_alive():
                logger.warning("background job still running after %.1f s; abandoning it", timeout)
            self._thread = None
            self.store.worker = None

    def gauges(self):
        """(name, help, value) of the state shown by /metrics."""
        with self._changed:
            waiting, running = len(self._waiting), len(self._running)
        return [
            ("reef_worker_jobs_waiting", "Background jobs waiting to run", waiting),
            ("reef_worker_jobs_running", "Background jobs running now", running),
            *(self._more_gauges() if self._more_gauges is not None else ()),
            *(self.sampler.gauges() if self.sampler is not None else ()),
        ]

    def _next(self, stop):
        """Wait for a job that may run and mark it as running; None once `stop` is set."""
        with self._changed:
            while not stop.is_set():
                now = self._clock()
                job = next((job for job, due in self._waiting.items() if due <= now), None)
                if job is not None:
                    del self._waiting[job]
                    self._running.append(job)
                    self._began = now
                    return job
                self._changed.wait(min(self._waiting.values()) - now if self._waiting else None)
        return None

    def _run(self, stop):
        while (job := self._next(stop)) is not None:
            self._run_job(job, stop)

    def _retry_failed(self, job):
        """Log the error being handled and queue its job again, unless that failed too often in a row."""
        kind, name = job
        failures = self._failures.pop(job, 0) + 1
        if failures < ATTEMPTS.get(kind, 1):
            self._failures[job] = failures
            pause = RETRY_SECONDS * 2 ** (failures - 1)
            logger.exception("background job %s %s failed; will retry in %g s", kind, name, pause)
            self.submit(kind, name, pause)
        else:
            logger.exception(
                "background job %s %s failed %d times in a row; giving up", kind, name, failures
            )

    def _run_job(self, job, stop):
        """Run one job and queue it again if it has more to do.

        A job that a stop cut short is queued again if the worker was started again meanwhile, as
        the backfill of that start may have queued it while this thread was still running it.
        """
        kind, name = job
        try:
            again = self._jobs[kind](name, stop) is AGAIN
            self._failures.pop(job, None)
            if again or stop.is_set() and self._stop is not stop:
                self.submit(kind, name)
        except Exception as exc:
            if is_busy(exc):
                logger.info("background job %s %s found the database busy; will retry", kind, name)
                self.submit(kind, name, RETRY_SECONDS)
            else:
                self._retry_failed(job)
        finally:
            with self._changed:
                self._running.remove(job)
                self._changed.notify_all()
