"""Environment settings shared by the modules that read them.

Integer settings go through `env_int`, so a malformed value fails with the variable's name
instead of surfacing later as a client error.

`drain_pause` lets waiting writers take the lock after each chunk of a drain. The recall of
`probe_fraction` depends on how clustered the data is: 1.00 on the clustered benchmark corpus, 0.31
on independent Gaussian vectors at 100k x 384.
"""

import os
from types import SimpleNamespace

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


def db_path():
    """Database path from REEF_DB, or DEFAULT_DB_PATH."""
    return os.environ.get("REEF_DB", DEFAULT_DB_PATH)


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
