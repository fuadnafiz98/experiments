"""Checks a small share of approximate vector searches again on the background worker.

A sampled search is compared with the exact answer while no query waits. The shares of right answers
of each column are reported in /metrics, and a column whose searches find too little is named in a
warning. Nothing else follows from them: how many clusters a search probes does not change.

Taking a sample copies references and returns, so it cannot change an answer.
"""

import json
import logging
import math
import os
import random
import sqlite3
import threading
import time
from collections import OrderedDict, deque
from contextvars import copy_context
from typing import NamedTuple

from . import ann, metrics
from .config import env_int
from .deadline import (
    QueryCancelled,
    QueryTimeout,
    client_event,
    interruptible,
    query_deadline,
    until_client_leaves,
    watch,
)
from .index_meta import state_stamp
from .recall import exact_ids
from .store import Missing, encode
from .worker import SAMPLE

logger = logging.getLogger(__name__)

SAMPLE_VARIABLE = "REEF_RECALL_SAMPLE"
# A check costs as much as a few searches. At 0.01, a server that searches without a break had a p99
# a third higher.
DEFAULT_SAMPLE = 0.001
FLOOR_VARIABLE = "REEF_RECALL_FLOOR"
DEFAULT_FLOOR = 0.9

# Samples that wait for the worker, and the bytes of their requests.
MAX_WAITING = 256
MAX_WAITING_BYTES = 16 * 1024 * 1024
# How long one sample may take. The worker then rests for as long as the sample took, so that samples
# leave at least half of its time to other jobs, and of a processor core to queries.
SAMPLE_SECONDS = 10.0
# How soon a sample that makes way for waiting queries is tried again.
YIELD_SECONDS = 0.05

# Samples that a mean is taken over, and the fewest that say anything about a column.
WINDOW = 200
MIN_SAMPLES = 20
# Columns that are remembered, and those of them that /metrics names.
MAX_COLUMNS = 1000
NAMED_COLUMNS = 100
OTHER = "<other>"
WARNING_SECONDS = 600.0

SHARE_HELP = "Mean recall of the latest sampled searches of a vector column"
# The same without a name, over all columns.
TOTAL_SHARE_HELP = "Mean recall of the latest sampled searches of all vector columns"


def share(variable, default):
    """A number from 0 to 1 from the environment."""
    raw = os.environ.get(variable, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        value = math.nan
    if not 0 <= value <= 1:
        raise ValueError(f"{variable} must be a number from 0 to 1, got {raw!r}")
    return value


class _Search(NamedTuple):
    """A sampled approximate vector search."""

    name: str
    # The index_meta.state_stamp of the documents that it searched.
    stamp: tuple
    column: str
    # The request {rank_by, filters, limit} for the exact answer, encoded.
    request: bytes
    # How many rows it asked for, and the keys of those it found.
    needed: int
    found: list


class _Column:
    """The recall of the latest searches of a column that probed the same clusters."""

    def __init__(self, place):
        # (index identity, clusters of the newest generation)
        self.place = place
        self.recalls = deque(maxlen=WINDOW)
        self.samples = 0
        self.warned = -math.inf

    @property
    def mean(self):
        return sum(self.recalls) / len(self.recalls)


class Sampler:
    """Takes samples in the threads of queries; the worker calls run() for each of them."""

    def __init__(self, store, submit):
        self.store = store
        self._submit = submit
        self.rate = share(SAMPLE_VARIABLE, DEFAULT_SAMPLE)
        self.floor = share(FLOOR_VARIABLE, DEFAULT_FLOOR)
        # Not the shared generator, which callers may have seeded.
        self._random = random.Random()
        self._lock = threading.Lock()
        self._waiting = deque()
        self._waiting_bytes = 0
        # When the worker may take the next sample.
        self._rested = -math.inf
        # {(namespace, column): _Column}, the least recently sampled first.
        self._columns = OrderedDict()

    # In the thread of a query.

    def searched(self, source, part, planned, page):
        """Consider an approximate vector search that found the documents under `page`."""
        if self._random.random() >= self.rate:
            return
        if (stamp := state_stamp(source.db, source.name)) is None:
            return
        request = {
            "rank_by": [planned.column, "kNN", planned.query.tolist()],
            "filters": part.get("filters"),
            "limit": planned.needed,
        }
        place = source.name, stamp, planned.column
        self._offer(_Search(*place, encode(request), planned.needed, page))

    def _offer(self, sample):
        size = len(sample.request)
        with self._lock:
            full = len(self._waiting) >= MAX_WAITING or self._waiting_bytes + size > MAX_WAITING_BYTES
            if not full:
                self._waiting.append(sample)
                self._waiting_bytes += size
        if full:
            self._count("dropped")
        else:
            self._submit(SAMPLE)

    @staticmethod
    def _count(result):
        metrics.inc("reef_ann_recall_samples_total", result=result)

    # In the thread of the worker.

    def run(self, _, stop):
        """Check the sample that waited longest, if there is one and no query waits for a slot."""
        stats = self.store.query_limit.stats()
        pause = self._rested - time.monotonic()
        if stats["tickets"] > stats["executing"]:
            pause = max(pause, YIELD_SECONDS)
        if pause > 0:
            self._submit(SAMPLE, "", pause)
            return
        with self._lock:
            if not self._waiting:
                return
            sample = self._waiting.popleft()
            self._waiting_bytes -= len(sample.request)
            more = bool(self._waiting)
        started = time.monotonic()
        try:
            copy_context().run(self._check, sample, stop)
        finally:
            ended = time.monotonic()
            self._rested = 2 * ended - started
            if more:
                self._submit(SAMPLE)

    def _check(self, sample, stop):
        # A check stops like a query whose client has left, and is no sample itself.
        client_event.set(stop)
        ann.sampled.set(False)
        try:
            result = self._measure(sample)
        except Missing:
            result = "stale"
        except QueryTimeout:
            result = "overrun"
        except QueryCancelled:
            return
        except Exception:
            self._count("failed")
            raise
        self._count(result)

    def _measure(self, sample):
        """Compare a search with the exact answer; returns what became of the sample."""
        with (
            until_client_leaves(),
            query_deadline(SAMPLE_SECONDS),
            interruptible(),
            self.store.transaction() as db,
            watch(db),
        ):
            info = self.store.info(db, sample.name)
            if state_stamp(db, sample.name) != sample.stamp:
                return "stale"
            place = sample.stamp[1], ann.newest_clusters(db, sample.name, sample.column)
            nearest = exact_ids(self.store, db, info, json.loads(sample.request))
        if nearest is None:
            return "overrun"  # The filter needs more documents than the index reads for a search.
        if not nearest:
            return "empty"  # Whatever is probed, the answer is right.
        identity = ann.identity_type(info["schema"])
        right = len(set(nearest).intersection(map(identity, sample.found)))
        recall = min(1.0, right / min(sample.needed, len(nearest)))
        metrics.REGISTRY.observe("reef_ann_recall", recall)
        if recall < self.floor:
            metrics.inc("reef_ann_recall_low_total")
        self._record(sample, place, recall)
        return "measured"

    def _record(self, sample, place, recall):
        """Add a recall to those of its column, and warn if they are too low."""
        key = sample.name, sample.column
        with self._lock:
            column = self._columns.get(key)
            if column is None:
                column = self._columns[key] = _Column(place)
            elif column.place != place:
                column.place = place
                column.recalls.clear()
            column.recalls.append(recall)
            column.samples += 1
            self._columns.move_to_end(key)
            if len(self._columns) > MAX_COLUMNS:
                self._columns.popitem(last=False)
        if len(column.recalls) >= MIN_SAMPLES and column.mean < self.floor:
            self._warn(key, column)

    def _warn(self, key, column):
        current = time.monotonic()
        if current - column.warned >= WARNING_SECONDS:
            column.warned = current
            logger.warning(
                "vector searches of column %r of namespace %s found %.2f of the right answers in the "
                "last %d samples, less than %s=%s",
                key[1],
                key[0],
                column.mean,
                len(column.recalls),
                FLOOR_VARIABLE,
                self.floor,
            )

    # In the thread of a scrape.

    def gauges(self):
        """(name, help, value, *labels) of the state shown by /metrics.

        Without REEF_METRICS_NAMESPACES=1 no namespace or column is named: a key that may read the
        metrics need not have the permission to list namespaces.

        None while the database cannot be read: the other metrics are needed most then.
        """
        try:
            with self.store.transaction() as db:
                identities = dict(db.execute("SELECT name,identity FROM index_meta").fetchall())
        except sqlite3.Error:
            return []
        with self._lock:
            # Those of namespaces that were deleted or indexed anew say nothing any more.
            for key in [k for k, one in self._columns.items() if identities.get(k[0]) != one.place[0]]:
                del self._columns[key]
            measured = [
                (one.samples, key, list(one.recalls))
                for key, one in self._columns.items()
                if one.recalls
            ]
        if not env_int("REEF_METRICS_NAMESPACES", 0):
            every = [recall for _, _, recalls in measured for recall in recalls]
            if not every:
                return []
            return [("reef_ann_recall_rolling", TOTAL_SHARE_HELP, sum(every) / len(every))]
        measured.sort(reverse=True)
        rows = [(key, recalls) for _, key, recalls in measured[:NAMED_COLUMNS]]
        if rest := [recall for _, _, recalls in measured[NAMED_COLUMNS:] for recall in recalls]:
            rows.append(((OTHER, OTHER), rest))
        return [
            ("reef_ann_recall_rolling", SHARE_HELP, sum(recalls) / len(recalls), *_labels(*key))
            for key, recalls in rows
        ]


def _labels(name, column):
    return ("namespace", name), ("column", column)
