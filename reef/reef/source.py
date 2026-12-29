"""Row sources: the documents each query part is evaluated over.

WALKED_PER_READ is how many index entries are read in the time of one document read by key.
READ_COST and SCAN_COST are the costs of a document read by key and by a scan, in units of about 1
us. A sort whose filter is tested on documents gives up after one in TESTED_SHARE of them if more than
one in TESTED_MOST remain.
"""

import json
from collections import Counter
from functools import cached_property
from itertools import batched

from . import (
    ann,
    attributes,
    bodies,
    bulk,
    counts,
    grams,
    index,
    ordered,
    plan,
    predicate,
    text_index,
    walk,
)
from .bodies import without_members
from .config import env_int, index_settings
from .deadline import QueryTimeout, check, checked, scanning
from .filters import candidate_safe, compile_filter
from .index_meta import NUMERIC_FORMAT, logical_totals, read_meta
from .layout import Codec, read_layout
from .schema import _DENSE, is_vector_type, type_of, untyped_attributes

PROJECTIONS = {"include_attributes", "exclude_attributes"}


def payload_totals(db, name):
    """(documents, their logical bytes) of a namespace."""
    return logical_totals(db, name)


AFTER_STRING = (",", ":", "]", "}")


def _separable(name, kind):
    """Whether without_members can cut the attribute: one flat array of numbers, unambiguous name."""
    dense = _DENSE.fullmatch(kind) if isinstance(kind, str) else None
    return dense is not None and not dense["multi"] and not name.startswith(AFTER_STRING)


def mentioned(part):
    """Every string inside a query or query part, dictionary keys included, except in its projections."""
    pending = [value for option, value in part.items() if option not in PROJECTIONS]
    found = set()
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            found.add(item)
        elif isinstance(item, dict):
            found.update(item)
            pending.extend(item.values())
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
    return found


def unread_vectors(part, schema):
    """Dense vector attributes that evaluating `part` cannot read, mapped to their text in a body.

    A part reaches an attribute only through its name in the request, so an attribute whose name
    occurs nowhere in the part is not read. Projections are the one exception: they need the
    attribute only for the hits returned, see IndexedSource.complete.
    """
    dense = [name for name, spec in schema.items() if _separable(name, type_of(spec))]
    if not dense:
        return {}
    named = mentioned(part)
    return {
        name: b"," + json.dumps(name, ensure_ascii=False).encode() + b":["
        for name in dense
        if name not in named
    }


MEMORY_VARIABLE = "REEF_QUERY_MEMORY_BYTES"
SIZE_BATCH = 1000
WALKED_PER_READ = 16
READ_COST = 8
SCAN_COST = 4
PER_DEPTH = 4
PER_GROWTH = 4
MIN_TESTED = 32
TESTED_SHARE = 8
TESTED_MOST = 2


def _unites(expr):
    """Whether an Or is among the And and Or that a normalised filter begins with."""
    return len(expr) == 2 and (expr[0] == "Or" or expr[0] == "And" and any(map(_unites, expr[1])))


def _rows_needed(part, schema):
    """How many leading rows the page of a ranked part ends at; None if it depends on their content.

    Also None for an invalid limit, which the query engine rejects once the rows are read.
    """
    from .query import _parse_limit

    try:
        limit, offset, per = _parse_limit(part, schema, required=True)
    except ValueError:
        return None
    return limit + offset if per is None else None


def _limits_groups(part):
    """Whether a query part has a limit.per."""
    return isinstance(limit := part.get("limit"), dict) and "per" in limit


def _without_per(part, count):
    """A query part for its first `count` rows, whatever its own limit is."""
    kept = {name: value for name, value in part.items() if name not in ("top_k", "offset")}
    return kept | {"limit": count}


class ListSource:
    """Every decoded row of a namespace snapshot."""

    def __init__(self, rows, size=0):
        self.rows = rows
        self.size = size

    def select(self, part, schema, metric):
        """(candidate rows, rows) for a query part: every row."""
        return self.rows, self.rows

    @cached_property
    def _by_id(self):
        return {row["id"]: row for row in self.rows}

    def lookup(self, ids):
        """Rows by id for the ids that exist."""
        return {key: self._by_id[key] for key in ids if key in self._by_id}

    def all(self):
        """Every row."""
        return self.rows

    @property
    def count(self):
        """Number of documents in the namespace."""
        return len(self.rows)

    @property
    def examined(self):
        """Number of documents read to answer the query."""
        return len(self.rows)


class QueryTooLarge(QueryTimeout):
    """A query decoded more bytes of documents than REEF_QUERY_MEMORY_BYTES allows (HTTP 503).

    Like a query that takes too long, it is stopped before its end.
    """

    def __init__(self):
        super().__init__(
            f"Query exceeded the {MEMORY_VARIABLE} limit; "
            "see explain_query for whether the query reads every document"
        )


class RowsNeeded(Exception):
    """Validation reached the point where evaluating the query needs documents."""


class UnloadedSource:
    """A source without documents, for the checks a query makes before it reads any."""

    def select(self, part, schema, metric):
        """Stop the query: everything before this call depended only on the request and schema."""
        raise RowsNeeded


class IndexedSource:
    """Use persistent index candidates when available and scan on fallback."""

    def __init__(self, store, db, info):
        self.store, self.db, self.info = store, db, info
        self.name = info["name"]
        self.codec = Codec(read_layout(db, self.name), store.keys)
        self.indexed = index.indexed(db, info)
        self.current = self.indexed and index.current(db, info)
        self.examined = self.size = self.vectors = 0
        self.fetched = {}
        self.light = {}
        self.billed = set()
        self.scanned = None
        self.partial = None
        self.matched = None
        self.filtered = {}
        self.omitted = set()
        self.accounted = False
        self.plans = []
        self.declined_reason = None
        self.exact_search = False
        self.memory = env_int(MEMORY_VARIABLE, 0) or None

    def _planned(self, path):
        """Record that the current part is answered by `path`, one of plan.PATHS but a scan."""
        self.plans.append(plan.Record(path))

    def _declined(self, reason):
        """Record that the current part reads every document, because of `reason`."""
        scanning(reason)
        self.plans.append(plan.Record(plan.SCAN, reason))

    def _unusable(self):
        """Why no part of any query can use the index of the namespace, or None."""
        if self.indexed:
            return None
        if self.codec.cipher is not None:
            return plan.ENCRYPTED
        return plan.NOT_BUILT if index.enabled() else plan.NOT_IN_USE

    def count_all(self):
        """Account for the same rows and bytes as a full unencrypted scan.

        One SQL statement, so the query deadline is checked before it starts and after it returns.
        """
        check()
        self.examined, self.size = payload_totals(self.db, self.name)
        check()
        return self.examined

    def _body(self, key):
        """(encoded document stored under `key`, its logical bytes), or None."""
        found = self.db.execute(
            "SELECT body,logical FROM docs JOIN payloads USING(pid) WHERE name=? AND key=?",
            (self.name, key),
        ).fetchone()
        if not found:
            return None
        data, logical = self.codec.open(key, found[0]), found[1]
        return data, bodies.size(data) if logical is None else logical

    def _spend(self, size):
        """Count `size` bytes of documents about to be decoded, and stop a query beyond its limit."""
        if self.memory is not None:
            self.memory -= size
            if self.memory < 0:
                raise QueryTooLarge

    def _decode(self, data, openings=()):
        """The document encoded as `data`, without the vectors that start with one of `openings`."""
        if bodies.is_binary(data):
            row, size = bodies.read(data, openings)
            self._spend(size)
            return row
        data = without_members(data, openings)
        self._spend(len(data))
        return json.loads(data)

    def bill_stored(self, keys):
        """Account for reading the documents stored under `keys`, without reading them."""
        if self.accounted:
            return
        fresh = [key for key in dict.fromkeys(keys) if key not in self.billed]
        self.billed.update(fresh)
        for batch in batched(fresh, SIZE_BATCH):
            check()
            count, size = self.db.execute(
                f"""SELECT count(*),coalesce(sum({bodies.LOGICAL}),0) FROM docs
                WHERE name=? AND key IN ({",".join("?" * len(batch))})""",
                (self.name, *batch),
            ).fetchone()
            self.examined += count
            self.size += size

    def bill(self, key, size):
        """Account for reading the document stored under `key` once, however often it is used."""
        if not self.accounted and key not in self.billed:
            self.billed.add(key)
            self.examined += 1
            self.size += size

    def fetch(self, keys, unread=None):
        """Documents by stored key, with point lookups.

        They may lack the `unread` vectors (see unread_vectors): parsing those is most of the work.
        """
        if self.scanned is not None:
            return {key: self.by_key[key] for key in keys if key in self.by_key}
        rows, openings = self.fetched, ()
        if unread:
            rows, openings = self.light.setdefault(frozenset(unread), {}), tuple(unread.values())
            self.omitted |= unread.keys()
        for key in checked(keys):
            if key not in rows:
                row = self.fetched.get(key)
                if row is None and (found := self._body(key)) is not None:
                    row = self._decode(found[0], openings)
                    self.bill(key, found[1])
                rows[key] = row
        return {key: rows[key] for key in keys if rows[key] is not None}

    def select(self, part, schema, metric):
        """(candidate rows, rows) for a query part: index candidates when exact, else every row."""
        self.declined_reason = None
        selected = self._indexed_rows(part, schema, metric) if self.indexed else None
        if selected is None:
            rows = self.scan(part, schema)
            return rows, rows
        if "compute_attributes" in part:
            self.account_scan()
        return selected

    def _indexed_rows(self, part, schema, metric):
        """What select() returns, from the index, or None when only a scan can tell."""
        if (keys := self._few_candidates(part, schema)) is not None:
            self._planned("candidates")
            rows = self._ranked_few(part, schema, metric, sorted(keys))
            return rows, rows
        many = self._many_operands(part)
        if (
            not many
            and _limits_groups(part)
            and (selected := self._first_per_group(part, schema, metric))
        ):
            return selected
        recorded = len(self.plans)
        selected = text_index.select(
            self, part, schema, metric, index_settings.posting_budget, index_settings.attribute_cap
        )
        if selected is not None:
            if len(self.plans) == recorded:
                self._planned(plan.text_path(part))
            return selected
        if many:
            return None
        try:
            rows = self._nearest(part, schema, metric)
        except ann.Fallback as declined:
            self.declined_reason = declined.reason or self.declined_reason
            return None
        self._planned("vector-exact" if self.exact_search else "vector-probe")
        return rows, rows

    def _ranked_few(self, part, schema, metric, keys):
        """The documents under a few keys, or those of them on the page of a vector search."""
        rows = ann.rank_few(self, part, schema, metric, keys)
        return list(self.fetch(keys).values()) if rows is None else rows

    def _many_operands(self, part):
        """Whether a scan is less work than planning with the long lists in the filter of a part."""
        expr = part.get("filters")
        return expr is not None and attributes.many_operands(expr, self.count)

    def _nearest(self, part, schema, metric):
        """The rows that contain the page of a vector search, or ann.Fallback.

        `exact_search` tells whether every vector was compared that can be on the page.
        """
        return ann.select(self, part, schema, metric)

    def _once(self, what, expr, compute):
        """Return compute(), which depends only on a filter, once for all parts that have the filter.

        All parts read one snapshot. `what` names the computation. The filter is kept with its
        result, so that its identity cannot pass to another object.
        """
        shared = "filter-memo" not in index_settings.disabled
        key = what, json.dumps(expr) if shared else id(expr)
        if key not in self.filtered:
            self.filtered[key] = expr, compute()
        return self.filtered[key][1]

    def _few_candidates(self, part, schema):
        """Candidate keys few enough to read and bill only those documents, or None.

        Remembered, because an aggregation asks before select() does.
        """
        if (expr := part.get("filters")) is None:
            return None
        if attributes.needs_corpus(part) or attributes._uses_corpus(part.get("rank_by")):
            return None

        def compute():
            cap = attributes.candidate_cap(index_settings.attribute_cap, self.count)
            return attributes.candidates(self, part, schema, cap)

        return self._once("few", expr, compute)

    def _predicate(self, expr, schema):
        """The predicate.Predicate of a filter, or None."""
        if attributes.many_operands(expr, self.count):
            return None

        def compute():
            if (found := predicate.compile(self, expr, schema)) is None:
                return None
            return predicate.from_keys(self, found, expr, schema)

        return self._once("predicate", expr, compute)

    def _exact_predicate(self, expr, schema):
        """The Predicate that selects precisely the documents a filter matches, or None."""
        found = self._predicate(expr, schema)
        return found if found is not None and found.residual is None else None

    def _with_known_keys(self, selected, expr):
        """The exact Predicate of a filter, its keys read once instead of by each statement.

        This is only for a selective filter, as statements for others test entries and do not start
        from keys.
        """
        if "filter-memo" in index_settings.disabled or not bulk.AVAILABLE:
            return selected
        if not walk.selective(selected, self.count):
            return selected

        def compute():
            rows, params = selected.members()
            keys = bulk.keys(self.db, f"({rows}) AS matching WHERE 1", params)
            return self._from_known(selected, keys)

        return self._once("keys", expr, compute)

    @staticmethod
    def _from_known(selected, keys):
        """The exact Predicate of a filter with the keys it selects as its members."""
        encoded = json.dumps(list(keys))
        if "\\u0000" in encoded:
            # Upstream fix: older SQLite releases end a text of a JSON array at U+0000.
            return selected
        return selected._replace(
            members=lambda: ("SELECT value AS key FROM json_each(?)", [encoded]), estimate=len(keys)
        )

    def _overlaps(self, expr, schema):
        """Whether the conditions of an Or match the same documents so often that a scan is faster."""
        if not self.covered or not _unites(planned := attributes.normalised(expr)):
            return False
        return self._once(
            "overlaps",
            expr,
            lambda: counts.scan_is_less_work(self, planned, schema, WALKED_PER_READ),
        )

    def count_matches(self, part, schema):
        """How many documents the filter of a scan-shaped part matches, or None to read documents.

        Accounted for as a scan. Refused where select() would bill a few candidates instead.
        """
        if not self.covered:
            return None
        if (expr := part.get("filters")) is None:
            matches = self.count
        elif self._few_candidates(part, schema) is not None:
            return None
        elif (found := self.ranges.single(expr)) is not None:
            matches = self.ranges.count(found)
        elif (matches := self._count_filtered(expr, schema)) is None:
            return None
        self._planned("count-index")
        self.account_scan()
        return matches

    def _count_filtered(self, expr, schema):
        """How many documents a filter matches, or None when the index cannot tell in less time."""
        selected = None
        if "count-predicate" not in index_settings.disabled:
            selected = self._exact_predicate(expr, schema)
        if selected is None or self._tests_every_document(selected, expr):
            if self._overlaps(expr, schema):
                return None
            if (keys := self._exact_matches(expr, schema)) is not None:
                return len(keys)
        if selected is None:
            return None
        return self._once("count", expr, lambda: counts.matching(self, selected))

    def _evaluated_once(self, selected, expr, schema):
        """The exact Predicate of a filter whose statements do not evaluate it more than once."""
        if "filter-memo" not in index_settings.disabled and bulk.AVAILABLE:
            if self._tests_every_document(selected, expr):
                if (keys := self._exact_matches(expr, schema)) is not None:
                    return self._once("united", expr, lambda: self._from_known(selected, keys))
        return self._with_known_keys(selected, expr)

    def _tests_every_document(self, selected, expr):
        """Whether a predicate starts from no lookup because of an Or.

        Reading the keys of every part of the Or is then faster.
        """
        many = selected.estimate > index_settings.filter_budget
        return many and _unites(attributes.normalised(expr))

    def _exact_matches(self, expr, schema):
        """The keys of precisely the documents a filter matches, or None when the index cannot tell."""
        if attributes.many_operands(expr, self.count):
            return None
        return self._once(
            "matches", expr, lambda: attributes.matching_keys(self, expr, schema, self.ranges)
        )

    def count_values(self, field, schema):
        """{value: documents} of one scalar attribute over all documents, or None to read them.

        Accounted for as a scan. Documents with a string too long to be posted are read if they are
        few, and in an index of an older format those with null too.
        """
        if not self.covered:
            return None
        kind = attributes.fields(schema).get(field, "[]")
        if kind.startswith("[]"):
            return None
        if (posted := attributes.postings(self, field, kind)) is None:
            return None
        found = Counter(attributes.value_counts(self, posted))
        missing, keys = self.count - found.total(), []
        if missing and posted.partial:
            cap = attributes.candidate_cap(index_settings.filter_budget, self.count)
            if posted.table == "ordered":
                keys = counts.cut_keys(self, posted, cap)
            else:
                keys = attributes.unposted_keys(self, posted) if missing <= cap else None
            if keys is None:
                return None
        self._planned("group-index")
        if missing > len(keys):
            found[None] = missing - len(keys)
        if keys:
            unread = unread_vectors({"group_by": [field]}, schema)
            found.update(row.get(field) for row in self._read_scanned(sorted(keys), unread))
        self.account_scan()
        return found

    def count_groups(self, part, schema):
        """({group: {label: count}}, the documents of every other group), or None to read documents.

        For the counts and distinct counts of a valid part, by attributes or array elements. The one
        group of a part without groups is (). Accounted for and refused as in count_matches.
        """
        if not self.covered or "group-predicate" in index_settings.disabled:
            return None
        selected = None
        if (expr := part.get("filters")) is not None:
            if self._few_candidates(part, schema) is not None:
                return None
            if (selected := self._exact_predicate(expr, schema)) is None:
                return None
            if self._tests_every_document(selected, expr) and self._overlaps(expr, schema):
                return None
            selected = self._evaluated_once(selected, expr, schema)
        if (found := counts.grouped(self, part, schema, selected)) is None:
            return None
        counted, others = found
        self._planned("group-index" if "group_by" in part else "count-index")
        rows = self._read_scanned(sorted(others), unread_vectors(part, schema))
        if "group_by" not in part:
            counts.add_unposted(self, counted[()], part, schema, rows)
        return counted, rows

    def scan(self, part, schema):
        """The rows a scan-shaped query part needs, accounted for as a scan of every document.

        They are every row, or for a filtered part at least every row its filter matches, in the
        order of a full scan. They may lack dense vectors that evaluating the part cannot read;
        complete() adds those to the hits. There is at most one partial scan, so that subqueries
        reading different vectors do not repeat it.
        """
        if self.scanned is not None:
            self._declined(plan.ALREADY_READ)
            return self.scanned
        unread = unread_vectors(part, schema)
        if self.partial is not None and self.partial[0] <= unread.keys():
            self._declined(plan.ALREADY_READ)
            return self.partial[1]
        rows = self._first_ordered(part, schema, unread)
        if rows is None:
            rows = self._aggregate_rows(part, schema)
        if rows is None:
            rows = self._matching(part, schema, unread)
        if rows is None and _limits_groups(part):
            rows = self._first_ordered_per_group(part, schema, unread)
        if rows is None:
            reason = self._unusable() or self.declined_reason
            if reason is None and self._many_operands(part):
                reason = plan.MANY_OPERANDS
            self._declined(reason or plan.declined(part, schema))
            self.matched = None
            rows = self._scan_partial(unread) if unread and self.partial is None else self.all()
        return rows

    def _matching(self, part, schema, unread):
        """Every row the part's filter can match, or None when the postings cannot bound them.

        The keys are a superset of the matches, and the engine still applies the whole filter to
        them. Filters that a skipped row can make fail, and parts whose result depends on other
        rows, are refused. Keys sort as in a scan, so that float sums agree. Only one result is
        kept, as rows take most of the memory.
        """
        if not self.indexed or part.get("filters") is None:
            return None
        cap = attributes.candidate_cap(index_settings.filter_budget, self.count)
        keys = attributes.candidates(self, part, schema, cap, self.ranges)
        if keys is None or plan.unanswered(attributes.normalised(part["filters"]), schema) is not None:
            keys = self._selected_keys(part, schema, cap if keys is None else len(keys), keys)
        if keys is None:
            return None
        self._planned("candidates")
        shared = json.dumps([part["filters"], sorted(unread)])
        if self.matched is None or self.matched[0] != shared or "filter-memo" in index_settings.disabled:
            self.matched = None
            self.matched = shared, self._read_scanned(sorted(keys), unread)
        return self.matched[1]

    def passing(self, rows, expr, matches):
        """Those of the `rows` from select() that a filter matches; `matches` is the filter compiled."""
        every = {"scanned": self.scanned, "partial": self.partial and self.partial[1]}
        shared = next((name for name, one in every.items() if rows is one), None)
        if shared is None:
            return list(filter(matches, rows))
        return self._once(shared, expr, lambda: list(filter(matches, rows)))

    def _selected_keys(self, part, schema, cap, otherwise):
        """At most `cap` keys that a predicate selects, which are all that can match, or `otherwise`."""
        if "matching-predicate" in index_settings.disabled or not self.covered:
            return otherwise
        if attributes.needs_corpus(part) or attributes._uses_corpus(part.get("rank_by")):
            return otherwise
        selected = self._predicate(part["filters"], schema)
        if selected is None or selected.estimate > cap and selected.residual is None:
            return otherwise
        rows, params = selected.members()
        keys = bulk.keys(self.db, f"({rows}) AS matching WHERE 1", params, limit=cap + 1)
        return keys if len(keys) <= cap else otherwise

    @property
    def covered(self):
        """Whether the index can stand in for documents: it exists, and is up to date."""
        return self.current and self.codec.cipher is None

    @cached_property
    def ranges(self):
        """The ordered index of this namespace, or None while it is not in the current format."""
        if not self.current:
            return None
        complete = read_meta(self.db, self.name).version != NUMERIC_FORMAT
        return ordered.Reader(self.db, self.name, self.info["schema"], self.count, complete)

    @cached_property
    def gram_counts(self):
        """The grams.Counts that all conditions of a request share."""
        return grams.Counts(self.db, self.name, self.count)

    def account_scan(self):
        """Bill the whole namespace, as a scan does, for a query answered without one."""
        if not self.accounted:
            self.count_all()
            self.accounted = True

    def _read_scanned(self, keys, unread):
        """The documents under `keys` without the `unread` vectors, accounted for as a scan."""
        self.account_scan()
        self.omitted |= unread.keys()
        openings = tuple(unread.values())
        rows = []
        for key in checked(keys):
            if (row := self.fetched.get(key)) is None and (found := self._body(key)) is not None:
                row = self._decode(found[0], openings)
            if row is not None:
                rows.append(row)
        return rows

    def _first_ordered(self, part, schema, unread):
        """The documents on the page of a sort by attributes, or None when the index cannot tell.

        They are the first offset + limit documents of the order that rank() gives to all matches,
        and rank() orders any subset the same way, so the page is the same.
        """
        if not self.covered:
            return None
        needed = _rows_needed(part, schema)
        if needed is None or needed > attributes.candidate_cap(index_settings.filter_budget, self.count):
            return None
        if (page := self._first_sorted(part, needed, schema)) is None:
            return None
        return self._read_scanned(page, unread)

    def _first_sorted(self, part, needed, schema):
        """Keys of the first `needed` matches of a part that sorts by attributes, in order, or None."""
        if not self.covered or attributes.needs_corpus(part):
            return None
        order, sorts = self.ranges.order(part.get("rank_by")), None
        if order is None and "walk-two-keys" not in index_settings.disabled:
            sorts = walk.two_sorts(self.ranges, part.get("rank_by"))
        if order is None and sorts is None:
            return None
        keys = self._first_keys if order else self._first_by_two
        return keys(order or sorts, needed, part.get("filters"), schema)

    def _first_keys(self, order, needed, expr, schema):
        """Keys of the first `needed` documents that match a filter, or None; see _first_ordered."""
        walked, allowed = ordered.Span(order.field, missing=True), None
        if expr is not None:
            found = self.ranges.single(expr)
            if found is not None and found.field == order.field:
                walked = found
            elif "walk-predicate" not in index_settings.disabled and (
                selected := self._exact_predicate(expr, schema)
            ):
                self._planned("ordered-walk")
                walked = self._walked(order, expr)
                return walk.FilteredReader(self, selected).first_keys(order, needed, walked)
            elif (allowed := self._exact_matches(expr, schema)) is None:
                return self._first_tested_keys(order, needed, expr, schema)
            elif needed * self.count > WALKED_PER_READ * len(allowed) ** 2:
                return None
        self._planned("ordered-walk")
        return self.ranges.first_keys(order, needed, walked, allowed)

    def _walked(self, order, expr):
        """The Span over the attribute of an Order in which all matches of a filter are."""
        spans, _ = self.ranges.spans(predicate.conjuncts(expr))
        whole = ordered.Span(order.field, missing=True)
        return next((one for one in spans if one.field == order.field), whole)

    def _first_tested_keys(self, order, needed, expr, schema):
        """What _first_keys() returns for a filter that only documents can answer."""
        if not self._testable(expr, schema):
            return None
        selected, walked = self._predicate(expr, schema), self._walked(order, expr)
        if selected is not None and walk.selective(selected, self.count):
            return None
        reader = walk.FilteredReader(self, selected) if selected else self.ranges
        return self._first_tested(
            lambda count: reader.first_keys(order, count, walked), needed, expr, schema, selected
        )

    def _first_by_two(self, sorts, needed, expr, schema):
        """Keys of the first `needed` matches of a sort by two attributes (see walk.two_sorts), or None."""
        uint_ids = type_of(schema.get("id")) == "uint"
        selected = None if expr is None else self._exact_predicate(expr, schema)
        if expr is not None and selected is None:
            if not self._testable(expr, schema):
                return None
            found = self._predicate(expr, schema)
            return self._first_tested(
                lambda count: walk.first_by_two(self, sorts, count, uint_ids, found),
                needed,
                expr,
                schema,
                found,
            )
        self._planned("ordered-walk")
        return walk.first_by_two(self, sorts, needed, uint_ids, selected)

    @staticmethod
    def _testable(expr, schema):
        """Whether a filter with a phrase may be tested on the documents in the order of a sort."""
        if "walk-documents" in index_settings.disabled or "walk-predicate" in index_settings.disabled:
            return False
        return attributes.has_phrase(expr) and candidate_safe(expr, schema)

    def _first_tested(self, leading, needed, expr, schema, selected):
        """The first `needed` keys whose documents match a filter, or None if a scan is less work.

        `leading` returns the first keys of the order, at least all that match among them, and
        `selected` is the Predicate that they satisfy, or None. The documents are not kept, so they
        do not count towards the memory of the query beyond one batch.
        """
        matches = compile_filter(expr, schema, allow_ref_new=False)
        openings = tuple(unread_vectors({"filters": expr}, schema).values())
        passed, tested, count, memory = [], 0, max(needed, MIN_TESTED), self.memory
        most = self.count // TESTED_SHARE
        while len(keys := leading(count)) > tested:
            for batch in batched(keys[tested:], SIZE_BATCH):
                passed += self._matching_documents(batch, matches, openings)
                self.memory = memory
                if len(passed) >= needed:
                    break
            tested = len(keys)
            if len(passed) >= needed or tested < count:
                break
            if tested >= most:
                left = counts.matching(self, selected) if selected else self.count
                if left * TESTED_MOST > self.count:
                    return None
                most = count = self.count
            count *= PER_GROWTH
        self._planned("ordered-walk")
        return passed[:needed]

    def _matching_documents(self, keys, matches, openings):
        """Those of at most SIZE_BATCH keys whose document passes a compiled filter, in their order."""
        sql = f"""SELECT key,body FROM docs JOIN payloads USING(pid)
            WHERE name=? AND key IN ({",".join("?" * len(keys))})"""
        passed = {
            key
            for key, body in self.db.execute(sql, (self.name, *keys))
            if matches(self._decode(self.codec.open(key, body), openings))
        }
        return [key for key in keys if key in passed]

    def _first_per_group(self, part, schema, metric):
        """What select() returns for BM25 or vector ranking with limit.per, or None to read documents.

        It is accounted for as a scan, and a vector search compares all vectors even if ANN would
        not. The planners need a number of rows, so they are asked for ever longer pages without
        limit.per until one holds the wanted page.
        """
        from .query import rank

        if (expr := part.get("filters")) is not None:
            matches = compile_filter(expr, schema, allow_ref_new=False)
        nearest = isinstance(rank_by := part.get("rank_by"), list) and rank_by[1:2] in (["ANN"], ["kNN"])
        if nearest and len(rank_by) == 3:
            part = part | {"rank_by": [rank_by[0], "kNN", rank_by[2]]}
        corpus = None

        def leading(count):
            nonlocal corpus
            plain = _without_per(part, count)
            try:
                if nearest:
                    rows = self._nearest(plain, schema, metric)
                else:
                    rows, corpus = self._best_matches(plain, schema, metric, unread)
            except (ann.Fallback, text_index._Fallback, ValueError):
                return None
            if expr is not None:
                rows = [row for row in rows if matches(row)]
            return [row for row, _ in rank(rows, part["rank_by"], schema, metric, corpus=corpus)]

        unread = unread_vectors(part, schema)
        if (found := self._deepened(part, schema, leading)) is None:
            return None
        rows, _ = found
        if nearest:
            self._planned("vector-exact")
        else:
            self._planned(plan.text_path(part))
        self.account_scan()
        return rows, rows if corpus is None else corpus

    def _best_matches(self, part, schema, metric, unread):
        """(rows, BM25Corpus) of the page of a BM25 ranking, or text_index._Fallback.

        They are what text_index.select() returns, but it reads every document where this declines.
        """
        if attributes.needs_corpus(part):
            raise text_index._Fallback
        keys, corpus = text_index._select_keys(
            self, part, schema, metric, index_settings.posting_budget, index_settings.attribute_cap
        )
        if text_index.ranks_by_id(part):
            return self._stubs(keys, schema), corpus
        return list(self.fetch(keys, unread).values()), corpus

    def _first_ordered_per_group(self, part, schema, unread):
        """The documents on the page of a sort by attributes with limit.per, or None."""
        recorded = len(self.plans)

        def leading(count):
            del self.plans[recorded:]
            keys = self._first_sorted(_without_per(part, count), count, schema)
            return None if keys is None else self._stubs(keys, schema)

        if (found := self._deepened(part, schema, leading)) is None:
            del self.plans[recorded:]
            return None
        _, page = found
        return self._read_scanned([str(row["id"]) for row in page], unread)

    def _deepened(self, part, schema, leading):
        """(first rows of a ranking, those of them on the page or before it), or None if too many.

        For a part with limit.per. `leading` returns the first rows of the ranking without it, at
        least as many as asked for if there are that many, or None.
        """
        from .query import MAX_LIMIT, _page, _parse_limit

        if "per-deepen" in index_settings.disabled or not self.covered or "rank_by" not in part:
            return None
        try:
            limit, offset, per = _parse_limit(part, schema, required=True)
        except ValueError:
            return None
        needed, most = limit + offset, min(MAX_LIMIT, index_settings.filter_budget)
        if per is None or needed > most:
            return None
        if any(is_vector_type(type_of(schema.get(name))) for name in per[0]):
            return None
        count = min(needed * PER_DEPTH, most)
        while (rows := leading(count)) is not None:
            every = len(rows) < count
            rows = self._with_attributes(rows[:count], per[0], schema)
            page = [row for row, _ in _page([(row, None) for row in rows], needed, 0, per)]
            if every or len(page) == needed:
                return rows, page
            if count == most:
                return None
            count = min(count * PER_GROWTH, most)
        return None

    def _stubs(self, keys, schema):
        """Rows that have only the ID of the documents under `keys`."""
        identity = int if type_of(schema.get("id")) == "uint" else str
        return [ann.Stub(id=identity(key)) for key in keys]

    def _with_attributes(self, rows, names, schema):
        """`rows` with the attributes `names` added to each ann.Stub among them."""
        stubs = {str(row["id"]): row for row in rows if isinstance(row, ann.Stub)}
        if not stubs:
            return rows
        added = {name: self._values_of(name, [*stubs], schema) for name in names if name != "id"}
        filled = {
            key: ann.Stub(row | {name: values.get(key) for name, values in added.items()})
            for key, row in stubs.items()
        }
        return [filled.get(str(row["id"]), row) for row in rows]

    def _values_of(self, name, keys, schema):
        """{key: value} of an attribute of the documents under `keys`, from the index if it can tell."""
        column = counts._column(self, schema, name)
        if column is None or column.kind == "float":
            read = self.fetch(keys, unread_vectors({}, schema))
            return {key: row.get(name) for key, row in read.items()}
        found = {}
        for batch in batched(keys, SIZE_BATCH):
            sql = f"""SELECT key,value FROM {column.table} INDEXED BY {column.table}_keys
                WHERE name=? AND field=? AND key IN ({",".join("?" * len(batch))}){column.whole()}"""
            values = (self.name, name, *batch)
            among, entries = bulk.columns(self.db, sql, values, ["key", "value"])
            found.update(zip(among, column.decode(entries), strict=True))
        if column.partial:
            found |= self._read_missing(name, [key for key in keys if key not in found])
        return found

    def _aggregate_rows(self, part, schema):
        """Rows for an aggregation holding only the attributes it reads, or None to read documents.

        An aggregation reaches an attribute only through its name in the request, so if the index
        holds every value of the named ones, the engine computes the same from these rows. It has no
        empty arrays of attributes without a type. The rows are in the key order of a scan. This
        visits the attributes of every document, but not its text.
        """
        if not self.covered or "aggregate_by" not in part:
            return None
        posted, named = attributes.fields(schema), mentioned(part)
        if named & untyped_attributes(schema):
            return None
        names = named & schema.keys() - {"id"}
        kinds = [self.ranges.kind(name) or posted.get(name, "[]") for name in names]
        if any(kind.startswith("[]") for kind in kinds):
            return None
        keys, expr = None, part.get("filters")
        if expr is not None and not self._overlaps(expr, schema):
            most = attributes.MATCHING_KEY_BUDGET
            keys = attributes.candidates(self, part, schema, most, self.ranges)
        if keys is None:
            keys = bulk.keys(self.db, "docs WHERE name=?", (self.name,))
        if not self._columns_pay_off(len(keys), len(names)):
            return None
        keys = sorted(keys)
        columns = {}
        for name in names:
            if (column := self._column(name, keys, posted)) is None:
                return None
            columns[name] = column
        self._planned("group-index" if "group_by" in part else "count-index")
        identity = int if type_of(schema.get("id")) == "uint" else str
        rows = [{"id": identity(key)} for key in checked(keys)]
        for name, column in columns.items():
            for key, row in zip(keys, rows, strict=True):
                row[name] = column.get(key)
        self.account_scan()
        return rows

    def _columns_pay_off(self, matches, columns):
        """Whether reading whole index columns costs less than the documents a query would read."""
        few = matches <= attributes.candidate_cap(index_settings.filter_budget, self.count)
        reading = matches * READ_COST if few else self.count * SCAN_COST
        return matches + columns * self.count <= reading

    def _column(self, name, keys, posted):
        """{key: value} of an indexed scalar, or None if too many of `keys` have an unposted value."""
        if kind := self.ranges.kind(name):
            return dict(checked(counts.values(self, name, kind)))
        if (found := attributes.postings(self, name, posted[name])) is None:
            return None
        column = dict(checked(attributes.values(self, found)))
        if attributes.may_be_unposted(posted[name]):
            cap = attributes.candidate_cap(index_settings.filter_budget, self.count)
            if found.table == "ordered":
                if (cut := counts.cut_keys(self, found, cap)) is None:
                    return None
                missing = set(keys).intersection(cut)
            else:
                missing = [key for key in keys if key not in column]
            if len(missing) > cap:
                return None
            column |= self._read_missing(name, missing)
        return column

    def _read_missing(self, name, keys):
        """{key: value} of an attribute, from the documents."""
        openings = tuple(unread_vectors({}, self.info["schema"]).values())
        return {key: self._decode(self._body(key)[0], openings).get(name) for key in checked(keys)}

    def _scan_partial(self, unread):
        """Read every document, decoding all but the `unread` vectors.

        Most of a document with vectors is their text, and parsing it is most of a scan.
        """
        openings = tuple(unread.values())
        rows = []
        size = 0
        sql = "SELECT key,body,logical FROM docs JOIN payloads USING(pid) WHERE name=?"
        for key, body, logical in checked(self.db.execute(sql, (self.name,))):
            data = self.codec.open(key, body)
            size += bodies.size(data) if logical is None else logical
            rows.append(self._decode(data, openings))
        self.partial = frozenset(unread), rows
        self.omitted |= unread.keys()
        self.examined, self.size, self.accounted = len(rows), size, True
        return rows

    def complete(self, rows, wanted):
        """`rows` with every attribute that `wanted(name)` selects.

        Rows are read again if they may lack such a vector (`omitted`) or if one is a stub, which
        has only its ID (text_index.select) or besides it what ranking needed (ann.Stub). A document
        without other attributes looks like a stub too; reading it again returns the same row and is
        not billed twice.
        """
        if not any(map(wanted, self.info["schema"].keys() - {"id"})):
            return rows
        whole = all(len(row) > 1 and not isinstance(row, ann.Stub) for row in rows)
        if whole and not any(map(wanted, self.omitted)):
            return rows
        vectors = unread_vectors({}, self.info["schema"])
        unwanted = {name: opening for name, opening in vectors.items() if not wanted(name)}
        keys = [str(row["id"]) for row in rows]
        read = self.fetch(keys, unwanted)
        return [read[key] for key in keys]

    def lookup(self, ids):
        """Rows by id for the ids that exist, without a scan unless one already happened."""
        if self.scanned is not None:
            by_id = {row["id"]: row for row in self.scanned}
            return {key: by_id[key] for key in ids if key in by_id}
        rows = self.fetch([str(key) for key in ids])
        return {key: rows[str(key)] for key in ids if rows.get(str(key), {}).get("id") == key}

    def all(self):
        """Every row, scanned once and cached."""
        if self.scanned is None:
            self.scanned = []
            self.fetched.clear()
            self.partial = None
            self.accounted = True
            self.examined = self.size = 0
            for row, size in self.store.scan(self.db, self.name, None, self._spend):
                self.scanned.append(row)
                self.examined += 1
                self.size += size
            self.by_key = {str(row["id"]): row for row in self.scanned}
        return self.scanned

    @property
    def count(self):
        """Number of documents: from index_meta when indexed, else by scanning."""
        if self.indexed:
            return self.db.execute("SELECT docs FROM index_meta WHERE name=?", (self.name,)).fetchone()[
                0
            ]
        if self.partial is not None:
            return len(self.partial[1])
        return len(self.all())


class PlannedSource(IndexedSource):
    """Plans a query as an IndexedSource does, but finds no documents: its `plans` explain a query.

    It stays in the state that reading the documents would leave, on which the plan of a later part
    can depend. A vector search with a filter, or a page with limit.per, may still turn out to need
    every document, which only the documents can tell.
    """

    def __init__(self, store, db, info, pinned=False):
        """Plan for a namespace; a `pinned` one is served from memory whether it has an index or not."""
        super().__init__(store, db, info)
        self.pinned = pinned
        if pinned:
            self.indexed = self.current = False

    def _unusable(self):
        return plan.PINNED if self.pinned else super()._unusable()

    def select(self, part, schema, metric):
        """No rows, and the BM25 statistics if there are any."""
        return [], super().select(part, schema, metric)[1]

    def fetch(self, keys, unread=None):
        """No documents."""
        return {}

    def _ranked_few(self, part, schema, metric, keys):
        return []

    def _nearest(self, part, schema, metric):
        planned, _ = ann.prepare(part, schema, metric)
        self.exact_search = ann.answered_exactly(self, part, schema, planned)
        return []

    def _read_scanned(self, keys, unread):
        return []

    def _read_missing(self, name, keys):
        return {}

    def _matching_documents(self, keys, matches, openings):
        """All of the keys, because only the documents can tell."""
        return keys

    def _values_of(self, name, keys, schema):
        """A value for each key; where only the document can tell it, one that no other document has."""
        return dict(zip(keys, keys)) | super()._values_of(name, keys, schema)

    def _scan_partial(self, unread):
        self.partial = frozenset(unread), []
        return []

    def all(self):
        """No documents, and later parts are planned as if all had been read."""
        self.scanned, self.partial = [], None
        return []
