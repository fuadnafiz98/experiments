"""Background startup work and offline space maintenance.

`Startup` runs pending-operation recovery and index backfill on one daemon thread after the
server starts listening. The command line reclaims space and prints storage statistics:

    python -m reef.maintenance stats [--db PATH]
    python -m reef.maintenance vacuum [--db PATH]
"""

import logging
import threading
import time

from . import index, operations

logger = logging.getLogger(__name__)

# Startup states reported by /healthz (x-reef-startup) and /metrics.
RUNNING = "running"
DONE = "done"


class Startup:
    """Recovery and backfill on a background thread, stoppable between namespaces and operations."""

    def __init__(self, store):
        self.store = store
        self._stop = threading.Event()
        self._done = threading.Event()
        self._thread = None

    @property
    def state(self):
        """RUNNING until the work has finished (or stopped), then DONE."""
        return DONE if self._done.is_set() else RUNNING

    def start(self):
        """Start the background thread (once)."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="reef-startup", daemon=True)
            self._thread.start()

    def _run(self):
        """Recover pending operations, then backfill indexes; failures are logged, never raised."""
        started = time.monotonic()
        try:
            operations.recover(self.store, self._stop)
            index.backfill(self.store, self._stop)
        except Exception:
            logger.exception("startup recovery or index backfill failed; queries fall back to scans")
        finally:
            self._done.set()
        logger.info("startup work finished in %.1f s", time.monotonic() - started)

    def wait(self, timeout=None):
        """Block until the startup work is done; return whether it is."""
        return self._done.wait(timeout)

    def stop(self, timeout):
        """Ask the work to stop after the current namespace and wait up to `timeout` seconds."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)
            if self._thread.is_alive():
                logger.warning("startup work still running after %.1f s; abandoning it", timeout)
