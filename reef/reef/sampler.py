"""Checks a small share of answered queries again on the background worker, while no query waits.

A sampled approximate vector search is compared with the exact answer. The shares of right answers of
each column are reported in /metrics, and decide how many clusters its searches probe: more while they
find too little, down to a scan of the whole column, and fewer while they find nearly everything.

A column that is scanned for this reason goes on trial after another training, a rebuild, or once
documents were stored and deleted that are ann.CHANGED_SHARE of its vectors: its queries are still answered by the scan,
and the worker looks how many of the rows probing would have found. If that is well above the floor,
the column is probed again, else the scan stays until the next such event. So however its recall
varies, a column changes to probing at most once per event, and the loop above does the rest.

For the read paths named in REEF_SHADOW_PATHS (plan.SWITCHES), a sampled query of any kind is
answered again without the path, and both answers have to be equal. Only queries that the path
answered count as compared, by the plan that they had (plan.answered_by).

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
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from hashlib import sha256
from typing import NamedTuple

from . import ann, metrics, plan
from .config import env_int, env_names
from .config import index_settings as settings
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
from .models import search
from .recall import exact_ids
from .source import IndexedSource
from .store import Missing, encode, now
from .worker import SAMPLE

logger = logging.getLogger(__name__)

SAMPLE_VARIABLE = "REEF_RECALL_SAMPLE"
# A check costs as much as a few searches. At 0.01, a server that searches without a break had a p99
# a third higher.
DEFAULT_SAMPLE = 0.001
FLOOR_VARIABLE = "REEF_RECALL_FLOOR"
DEFAULT_FLOOR = 0.9
SHADOW_VARIABLE = "REEF_SHADOW_PATHS"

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
# Above this mean of a full window, unless the floor asks for a higher one, fewer clusters will do.
AMPLE = 0.98
# Samples of a trial. It ends after MIN_SAMPLES if they found less than the floor.
TRIAL_SAMPLES = 50
# Changes of the number of probed clusters.
MORE, FEWER = 1.5, 0.9
# Columns that are remembered, and those of them that /metrics names.
MAX_COLUMNS = 1000
NAMED_COLUMNS = 100
OTHER = "<other>"
WARNING_SECONDS = 600.0
# Most characters of a request that a warning shows.
SHOWN_REQUEST = 10_000

SHARE_HELP = "Mean recall of the latest sampled searches of a vector column"
PROBES_HELP = "Clusters that a vector column probes instead of the default number"
EXACT_HELP = "1 if a vector column is scanned because probing its clusters found too little"
# The same without names, over all columns.
TOTAL_SHARE_HELP = "Mean recall of the latest sampled searches of all vector columns"
TOTAL_EXACT_HELP = "Vector columns scanned because probing their clusters found too little"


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
    tuned: ann.Tuning | None
    # Whether all vectors were compared, so that `found` is the exact answer.
    exact: bool


class _Query(NamedTuple):
    """A sampled query to answer again without some paths."""

    name: str
    stamp: tuple
    request: bytes
    # The schema it followed: that of an attribute whose index is being built changes without a write.
    schema: dict
    # A models.Resolved with the vectors of its texts, or None.
    resolved: object
    # sha256 of the encoded result, which may be too long to keep.
    digest: bytes
    # The path that answered each part.
    paths: list


class _Column:
    """The recall of the latest searches of a column that probed the same clusters."""

    def __init__(self, place):
        # (index identity, Tuning or None, clusters of the newest generation)
        self.place = place
        self.recalls = deque(maxlen=WINDOW)
        self.samples = 0
        self.warned = -math.inf

    @property
    def mean(self):
        return sum(self.recalls) / len(self.recalls)


class _Without:
    """A path that is switched off in the current context, and when a query came to its switch."""

    def __init__(self, path):
        self.path = path
        # The IndexedSource of the query, once there is one.
        self.source = None
        # How many plans the query had recorded each time.
        self.reached = set()


_without = ContextVar("reef_shadowed_path", default=None)


class Switches(set):
    """index_settings.disabled, with one more name in a context that answers a query without a path."""

    def __contains__(self, name):
        without = _without.get()
        if without is not None and name == without.path:
            without.reached.add(len(without.source.plans) if without.source else 0)
            return True
        return super().__contains__(name)


@contextmanager
def _switched_off(path):
    without = _Without(path)
    token = _without.set(without)
    try:
        yield without
    finally:
        _without.reset(token)


class Sampler:
    """Takes samples in the threads of queries; the worker calls run() for each of them."""

    def __init__(self, store, submit):
        self.store = store
        self._submit = submit
        self.rate = share(SAMPLE_VARIABLE, DEFAULT_SAMPLE)
        self.floor = share(FLOOR_VARIABLE, DEFAULT_FLOOR)
        self.shadowed = sorted(env_names(SHADOW_VARIABLE, plan.SWITCHES))
        if self.shadowed and not isinstance(settings.disabled, Switches):
            settings.disabled = Switches(settings.disabled)
        for path in self.shadowed:  # A path that no query reaches shows as 0.
            metrics.inc("reef_shadow_compared_total", 0, path=path)
            metrics.inc("reef_shadow_mismatch_total", 0, path=path)
        # Not the shared generator, which callers may have seeded.
        self._random = random.Random()
        self._lock = threading.Lock()
        self._waiting = deque()
        self._waiting_bytes = 0
        # When the worker may take the next sample.
        self._rested = -math.inf
        # {(namespace, column): _Column}, the least recently sampled first.
        self._columns = OrderedDict()
        # {(namespace, column): [state on trial, recalls]}, the least recently sampled first.
        self._trials = OrderedDict()

    # In the thread of a query.

    def searched(self, source, part, planned, page, tuned, exact=False):
        """Consider an approximate vector search that found the documents under `page`.

        One that compared all vectors (`exact`) is a sample only while its column is on trial.
        """
        if self._random.random() >= self.rate:
            return
        if exact and ann.trial(source.db, source.name, planned.column) is None:
            return
        if (stamp := state_stamp(source.db, source.name)) is None:
            return
        request = {
            "rank_by": [planned.column, "kNN", planned.query.tolist()],
            "filters": part.get("filters"),
            "limit": planned.needed,
        }
        place = source.name, stamp, planned.column
        self._offer(_Search(*place, encode(request), planned.needed, page, tuned, exact))

    def answered(self, source, body, resolved, result):
        """Consider a query for the shadow comparison, given what models.search got and returned.

        An approximate search depends on the state of its clusters, which change without a write, and
        a result that a model has yet to rerank is no answer.
        """
        if not self.shadowed or not isinstance(result, dict) or self._random.random() >= self.rate:
            return
        if any(record.path == "vector-probe" for record in source.plans):
            return
        if (stamp := state_stamp(source.db, source.name)) is not None:
            digest = sha256(encode(result)).digest()
            schema, paths = source.info["schema"], [record.path for record in source.plans]
            self._offer(_Query(source.name, stamp, encode(body), schema, resolved, digest, paths))

    def _offer(self, sample):
        size = len(sample.request)
        with self._lock:
            full = len(self._waiting) >= MAX_WAITING or self._waiting_bytes + size > MAX_WAITING_BYTES
            if not full:
                self._waiting.append(sample)
                self._waiting_bytes += size
        if full:
            self._count(sample, "dropped")
        else:
            self._submit(SAMPLE)

    @staticmethod
    def _count(sample, result):
        shadow = isinstance(sample, _Query)
        name = "reef_shadow_samples_total" if shadow else "reef_ann_recall_samples_total"
        metrics.inc(name, result=result)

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
        check = self._compare if isinstance(sample, _Query) else self._measure
        try:
            result = check(sample)
        except Missing:
            result = "stale"
        except QueryTimeout:
            result = "overrun"
        except QueryCancelled:
            return
        except Exception:
            self._count(sample, "failed")
            raise
        self._count(sample, result)

    @contextmanager
    def _snapshot(self, sample):
        """(connection, namespace info) of a snapshot with the sampled documents, or (None, None)."""
        with (
            until_client_leaves(),
            query_deadline(SAMPLE_SECONDS),
            interruptible(),
            self.store.transaction() as db,
            watch(db),
        ):
            info = self.store.info(db, sample.name)
            same = state_stamp(db, sample.name) == sample.stamp
            yield (db, info) if same else (None, None)

    def _measure(self, sample):
        """Compare a vector search with the exact answer; returns what became of the sample."""
        if sample.exact:
            return self._try(sample)
        with self._snapshot(sample) as (db, info):
            if db is None:
                return "stale"
            place = (
                sample.stamp[1],
                ann.tuning(db, sample.name, sample.column),
                ann.newest_clusters(db, sample.name, sample.column),
            )
            part = json.loads(sample.request)
            nearest = exact_ids(self.store, db, info, part)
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
        if place[1] == sample.tuned:
            self._record(sample, place, recall)
        return "measured"

    def _try(self, sample):
        """Compare the exact answer of a search with what probing finds, for a column on trial."""
        if not sample.found:
            return "empty"
        with self._snapshot(sample) as (db, info):
            if db is None or (tried := ann.trial(db, sample.name, sample.column)) is None:
                return "stale"
            part = json.loads(sample.request)
            part["rank_by"][1] = "ANN"
            token = ann.trying.set(tried)
            try:
                source = IndexedSource(self.store, db, info)
                rows = ann.select(source, part, info["schema"], info["metric"])
            except ann.Fallback:
                return "overrun"
            finally:
                ann.trying.reset(token)
        right = len({str(row["id"]) for row in rows}.intersection(sample.found))
        self._judge(sample, tried, min(1.0, right / min(sample.needed, len(sample.found))))
        return "tried"

    def _judge(self, sample, tried, recall):
        """Add a recall to those of a trial, and end the trial once they are enough."""
        key, state = (sample.name, sample.column), (sample.stamp[1], tried)
        with self._lock:
            if key not in self._trials or self._trials[key][0] != state:
                self._trials[key] = [state, []]
            self._trials.move_to_end(key)
            if len(self._trials) > MAX_COLUMNS:
                self._trials.popitem(last=False)
            recalls = self._trials[key][1]
            recalls.append(recall)
        mean = sum(recalls) / len(recalls)
        if len(recalls) < (MIN_SAMPLES if mean < self.floor else TRIAL_SAMPLES):
            return
        passed = mean >= (1 + self.floor) / 2
        with self.store.transaction(write=True) as db:
            # Unless the column was trained or rebuilt meanwhile.
            if ann.trial(db, *key) == tried:
                ann.decided(db, *key)
                if passed:
                    self._store_tuning(db, key, *tried)
            else:
                passed = False
        with self._lock:
            self._trials.pop(key, None)
        if passed:
            metrics.inc("reef_ann_tunings_total", direction="fewer")
        logger.info(
            "probing %d of %d clusters of column %r of namespace %s would find %.3f of the right "
            "answers; its searches %s",
            *tried,
            key[1],
            key[0],
            mean,
            "do so from now on" if passed else "go on comparing all vectors",
        )

    @staticmethod
    def _store_tuning(db, key, count, clusters):
        """Let searches of a column probe `count` of `clusters`; nothing if its namespace is gone."""
        db.execute(ann.TUNING_DDL)
        db.execute(
            """INSERT OR REPLACE INTO ann_tuning(name,col,probes,clusters,updated)
            SELECT name,?,?,?,? FROM namespaces WHERE name=?""",
            (key[1], count, clusters, now(), key[0]),
        )

    def _record(self, sample, place, recall):
        """Add a recall to those of its column, and act on them."""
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
        if len(column.recalls) < MIN_SAMPLES:
            return
        factor = None
        if column.mean < self.floor:
            self._warn(key, column)
            factor = MORE
        elif len(column.recalls) == WINDOW and column.mean > max(AMPLE, (1 + self.floor) / 2):
            factor = FEWER
        if factor is not None and "recall-loop" not in settings.disabled:
            if ann.probe_override() is None:
                self._tune(key, column, factor)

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

    def _tune(self, key, column, factor):
        """Probe `factor` times as many clusters of a column from now on."""
        _, tuned, k = column.place
        before = ann.probes(k, tuned)
        if factor > 1:
            count = min(k, math.ceil(before * factor))
        else:
            count = min(before, max(settings.min_probes, math.floor(before * factor)))
        if count == before:
            return
        with self.store.transaction(write=True) as db:
            self._store_tuning(db, key, count, k)
            ann.decided(db, *key)
        logger.info(
            "vector searches of column %r of namespace %s found %.3f of the right answers with %d of "
            "%d clusters; from now on they %s",
            key[1],
            key[0],
            column.mean,
            before,
            k,
            f"probe {count}" if count <= ann.EXACT_PROBE_FRACTION * k else "compare all vectors",
        )
        with self._lock:
            column.recalls.clear()
        metrics.inc("reef_ann_tunings_total", direction="more" if factor > 1 else "fewer")

    def _compare(self, sample):
        """Answer a query again without each shadowed path; returns what became of the sample."""
        compared = False
        for path in self.shadowed:
            with self._snapshot(sample) as (db, info), _switched_off(path) as without:
                if db is None or info["schema"] != sample.schema:
                    return "stale"
                source, body = IndexedSource(self.store, db, info), json.loads(sample.request)
                without.source = source
                try:
                    result, _ = search(source, body, sample.schema, info["metric"], sample.resolved)
                    digest = sha256(encode(result)).digest()
                except ValueError:
                    digest = None
            if not without.reached:
                continue
            if any(record.path == "vector-probe" for record in source.plans):
                return "stale"  # The clusters were trained in between.
            if digest == sample.digest and not plan.answered_by(path, without.reached, sample.paths):
                continue
            compared = True
            metrics.inc("reef_shadow_compared_total", path=path)
            if digest != sample.digest:
                metrics.inc("reef_shadow_mismatch_total", path=path)
                logger.warning(
                    "a query of namespace %s has another answer without the path %s: %s",
                    sample.name,
                    path,
                    sample.request.decode()[:SHOWN_REQUEST],
                )
        return "compared" if compared else "unaffected"

    # In the thread of a scrape.

    def gauges(self):
        """(name, help, value, *labels) of the state shown by /metrics.

        Without REEF_METRICS_NAMESPACES=1 no namespace or column is named: a key that may read the
        metrics need not have the permission to list namespaces.

        None while the database cannot be read: the other metrics are needed most then.
        """
        try:
            with self.store.transaction() as db:
                tuned = ann.tuned_columns(db)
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
            scanned = sum(bool(exact) for _, _, exact in tuned)
            found = [("reef_ann_exact_by_recall", TOTAL_EXACT_HELP, scanned)]
            if every := [recall for _, _, recalls in measured for recall in recalls]:
                share = sum(every) / len(every)
                found.append(("reef_ann_recall_rolling", TOTAL_SHARE_HELP, share))
            return found
        measured.sort(reverse=True)
        rows = [(key, recalls) for _, key, recalls in measured[:NAMED_COLUMNS]]
        if rest := [recall for _, _, recalls in measured[NAMED_COLUMNS:] for recall in recalls]:
            rows.append(((OTHER, OTHER), rest))
        found = [
            ("reef_ann_recall_rolling", SHARE_HELP, sum(recalls) / len(recalls), *_labels(*key))
            for key, recalls in rows
        ]
        for place, probes, exact in tuned[:NAMED_COLUMNS]:
            found.append(("reef_ann_probes", PROBES_HELP, probes, *_labels(*place)))
        for place, _, exact in tuned[:NAMED_COLUMNS]:
            found.append(("reef_ann_exact_by_recall", EXACT_HELP, int(exact), *_labels(*place)))
        return found


def _labels(name, column):
    return ("namespace", name), ("column", column)
