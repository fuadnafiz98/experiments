"""Environment settings shared by the modules that read them.

Integer settings go through `env_int`, so a malformed value fails with the variable's name
instead of surfacing later as a client error.
"""

import os

# Database path used when REEF_DB is not set (server, backup and index command line).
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


def db_path():
    """Database path from REEF_DB, or DEFAULT_DB_PATH."""
    return os.environ.get("REEF_DB", DEFAULT_DB_PATH)
