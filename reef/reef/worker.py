"""One background thread for index maintenance and space reclaiming, after the writes that need it.

A job is a kind and a namespace. Jobs work in short steps, each of which waits for the write lock
like any other writer. A long job makes way for due maintenance between two steps (Worker.make_way).
A store without a worker does the same maintenance itself, after the commit.
"""

import logging
import sqlite3
import threading
import time

from . import deadline, metrics

logger = logging.getLogger(__name__)

# Kinds of jobs: drain and train a namespace's vector index; return free pages to the file system.
MAINTAIN, RECLAIM = "maintain", "reclaim"
# The kind of the job that every worker has: check an approximate search again; see sampler.py.
SAMPLE = "sample"
# How long a job that found the database busy waits before it runs again.
RETRY_SECONDS = 1.0
# How long one step of a job aims to hold the write lock.
STEP_SECONDS = 0.025
# What a job returns that made way for others: it goes to the end of the queue and runs again.
AGAIN = "again"
# How long a job may keep due maintenance waiting before it makes way.
TURN_SECONDS = 0.25


def is_busy(exc):
    """Whether an exception means that other writers kept the write lock for too long."""
    code = getattr(exc, "sqlite_errorcode", None)
    # The low byte is the primary code of an extended one.
    return code is not None and code & 0xFF == sqlite3.SQLITE_BUSY


def next_size(kind, size, held, most, least=1, target=None):
    """Items for the step after one of `size` items that held the write lock for `held` seconds.

    `target` is how long a step aims to hold it, if not STEP_SECONDS.
    Never fewer than `least` (or `most`, if that is smaller), however long the step took: part of
    the time does not depend on the size. Also records `held` for /metrics.
    """
    metrics.REGISTRY.observe("reef_worker_step_seconds", held, kind=kind)
    # At most twice or half as many, so that one slow commit does not decide.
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
        # The sampler.Sampler that takes samples of answered queries, once the worker has started.
        self.sampler = None
        self._changed = threading.Condition()
        self._stop = threading.Event()
        # Waiting jobs, as (kind, namespace), and the time from which each may run.
        self._waiting = {}
        # Running jobs: one, and those of threads that a stop abandoned.
        self._running = []
        # When the current thread began its job.
        self._began = clock()
        self._thread = None
        # Held by start() and stop(), so that two callers at once do not start two threads.
        self._switching = threading.Lock()

    def start(self):
        """Start the thread unless it runs and take over the maintenance of the store."""
        from .sampler import Sampler

        with self._switching:
            if self._thread is not None:
                return
            self.sampler = Sampler(self.store, self.submit)
            self._jobs[SAMPLE] = self.sampler.run
            # An event of its own, so that a thread that stop() abandoned still ends.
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

    def make_way(self):
        """Whether the running job should return AGAIN: maintenance is due and it had its turn."""
        now = self._clock()
        if now - self._began < TURN_SECONDS:
            return False
        with self._changed:
            return any(kind == MAINTAIN and due <= now for (kind, _), due in self._waiting.items())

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

    def _run_job(self, job, stop):
        kind, name = job
        try:
            again = self._jobs[kind](name, stop) is AGAIN
            # Cut short by a stop after which the worker was started again: the backfill of that
            # start may have queued the job while this thread was still at it.
            if again or stop.is_set() and self._stop is not stop:
                self.submit(kind, name)
        except Exception as exc:
            if is_busy(exc):
                logger.info("background job %s %s found the database busy; will retry", kind, name)
                self.submit(kind, name, RETRY_SECONDS)
            else:
                logger.exception("background job %s %s failed", kind, name)
        finally:
            with self._changed:
                self._running.remove(job)
                self._changed.notify_all()
