"""Environment settings shared by the modules that read them.

Integer settings go through `env_int`, so that a malformed value fails with the variable's name.
`drain_pause` lets waiting writers take the lock after each chunk of a drain. The recall of
`probe_fraction` depends on how clustered the data is.
"""

import asyncio
import logging
import os
import re
import signal
import threading
from contextlib import suppress
from types import SimpleNamespace

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = "data/reef.sqlite3"


def env_int(name, default, minimum=0):
    """Integer value of environment variable `name`, or `default` when unset or blank.

    Raises ValueError naming the variable when the value is not an integer or is below `minimum`.
    """
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer, not {raw!r}") from None
    if value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def env_names(name, known):
    """The set of names in environment variable `name`, a comma-separated list; empty when unset.

    Raises ValueError naming the variable when the list has a name that is not in `known`.
    """
    names = {item.strip() for item in os.environ.get(name, "").split(",")} - {""}
    if unknown := names - set(known):
        raise ValueError(f"{name} has unknown name {min(unknown)!r}; known names: {', '.join(known)}")
    return names


def env_choice(name, known, default):
    """The value of environment variable `name`, one of `known`, or `default` when unset or blank.

    Raises ValueError naming the variable for any other value.
    """
    value = os.environ.get(name, "").strip() or default
    if value not in known:
        raise ValueError(f"{name} must be one of {', '.join(known)}, not {value!r}")
    return value


def is_name(name):
    """Whether `name` is a valid namespace name."""
    return isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_.-]{1,128}", name) is not None


def db_path():
    """Database path from REEF_DB, or DEFAULT_DB_PATH."""
    return os.environ.get("REEF_DB", DEFAULT_DB_PATH)


RELOAD_SECONDS = 2.0


class FileReloader:
    """Applies the files of some settings again when they change, without a restart.

    `apply` maps the name of the variable that holds a path to a function that reads the file at
    that path and puts it to use. The files are looked at every RELOAD_SECONDS, and all of them are
    read when the process gets the signal SIGHUP. When a function fails, what it had put to use
    before stays, and the reason is logged once. Create the object before the first reading, so that
    a change in between is not missed.
    """

    def __init__(self, apply):
        self._files = {name: (path, load) for name, load in apply.items() if (path := os.getenv(name))}
        self._seen = {name: self._state(path) for name, (path, _) in self._files.items()}
        self._wake = threading.Event()
        self._stopped = False
        self._thread = None
        self._loop = None

    @staticmethod
    def _state(path):
        """What tells one version of a file from another, or None for a missing file."""
        try:
            found = os.stat(path)
        except OSError:
            return None
        return found.st_mtime_ns, found.st_size, found.st_ino

    def start(self):
        """Start to look at the files; call it from the event loop of the server."""
        if not self._files:
            return
        self._thread = threading.Thread(target=self._run, name="reef-settings", daemon=True)
        self._thread.start()
        with suppress(NotImplementedError, RuntimeError, ValueError):
            loop = asyncio.get_running_loop()
            loop.add_signal_handler(signal.SIGHUP, self._wake.set)
            self._loop = loop

    def stop(self):
        """Stop to look at the files and give the signal back; call it from the same event loop."""
        if self._loop is not None:
            self._loop.remove_signal_handler(signal.SIGHUP)
        self._stopped = True
        self._wake.set()
        if self._thread is not None:
            self._thread.join()

    def _run(self):
        while True:
            asked = self._wake.wait(RELOAD_SECONDS)
            if self._stopped:
                return
            if asked:
                self._wake.clear()
            self.check(asked)

    def check(self, every=False):
        """Apply the files that have changed, or `every` file."""
        for name, (path, load) in self._files.items():
            state = self._state(path)
            if state == self._seen[name] and not every:
                continue
            self._seen[name] = state
            try:
                load(path)
            except Exception as error:
                logger.error(
                    "%s was not read again and the former keys stay in use: %s", name, _reason(error)
                )
            else:
                logger.info("%s was read again", name)


def _reason(error):
    """The text of an error; the content of the file is left out, as it holds secrets."""
    return error.strerror if isinstance(error, OSError) else str(error)


extensions = env_names("REEF_EXTENSIONS", ("strict-filters", "max-distance"))

index_settings = SimpleNamespace(
    train_min=2000,
    growth=4,
    sample_per_centroid=64,
    max_sample=50_000,
    iterations=10,
    migrate=2000,
    drain_pause=env_int("REEF_INDEX_DRAIN_PAUSE_MS", 20) / 1000,
    probe_fraction=0.08,
    min_probes=32,
    filter_budget=20_000,
    attribute_cap=1024,
    posting_budget=20_000,
    disabled=set(),
)
