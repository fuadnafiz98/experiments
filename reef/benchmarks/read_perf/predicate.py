"""Cost of the two forms of reef/predicate.py for every kind of condition, on the chat corpus.

Run over a database seeded with ``python -m benchmarks.read_perf.shapes seed <db> --corpus chat``:

    python -m benchmarks.read_perf.predicate <db>

Prints one line per filter: how many documents it matches, the time to compile it, the time per key
of testing every document with ``probe``, the time to count ``members``, the time to read them as
one value, and the time to walk the newest entries until 21 pass, with each form.
"""

import argparse
import statistics
import time
from contextlib import closing

from benchmarks.read_perf.shapes import AUTHOR, CHAT, IN34, PHRASE
from reef import bulk, predicate
from reef.source import IndexedSource
from reef.store import Store

PERSON = ["participants", "Contains", "p1"]
COMMON, RARE = ["text", "ContainsAllTokens", "photos"], ["text", "ContainsAllTokens", "heliograph"]
SINCE = ["ts", "Gte", "2025-06-01T00:00:00Z"]
FILTERS = {
    "Eq": AUTHOR,
    "In 34": IN34,
    "NotIn 34": ["channel_id", "NotIn", IN34[2]],
    "Contains": PERSON,
    "ContainsAny": ["participants", "ContainsAny", ["p1", "p2", "p3"]],
    "NotContains": ["participants", "NotContains", "p1"],
    "Gte": SINCE,
    "Lt or missing": ["ts", "Lt", SINCE[2]],
    "common word": COMMON,
    "rare word": RARE,
    "two words": ["text", "ContainsAllTokens", "photos customer"],
    "any word": ["text", "ContainsAnyToken", "photos customer harbor"],
    "prefix": ["text", "ContainsAllTokens", "barome", {"last_as_prefix": True}],
    "phrase": PHRASE,
    "In 34, word": ["And", [IN34, COMMON]],
    "In 34, rare word": ["And", [IN34, RARE]],
    "In 34, not person": ["And", [IN34, ["Not", PERSON]]],
}
NEWEST = (
    "SELECT o.key FROM ordered o WHERE o.name=? AND o.field='ts' AND {} ORDER BY o.value DESC LIMIT 21"
)


def milliseconds(function, repeats):
    """Median time of a call."""
    times = []
    for _ in range(repeats):
        started = time.perf_counter()
        function()
        times.append(time.perf_counter() - started)
    return 1000 * statistics.median(times)


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("db", help="database seeded with the chat corpus")
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    print(
        "filter | matches | compile ms | probe us/key | count ms | keys ms | walk probe ms | walk set ms"
    )
    store = Store(args.db)
    with store.transaction() as db, closing(db.cursor()) as cursor:
        info = store.info(db, CHAT)
        source = IndexedSource(store, db, info)

        def run(sql, params):
            return lambda: cursor.execute(sql, params).fetchall()

        for name, expr in FILTERS.items():
            found = predicate.compile(source, expr, info["schema"])
            members, params = found.members()
            matches = len(bulk.keys(db, f"({members}) WHERE 1", params))
            test, tested = found.probe("docs.key")
            near, nearest = found.probe("o.key")
            statements = [
                (f"SELECT count(*) FROM docs WHERE name=? AND {test}", [CHAT, *tested]),
                (f"SELECT count(*) FROM ({members})", params),
                (f"SELECT json_group_array(key) FROM ({members})", params),
                (NEWEST.format(near), [CHAT, *nearest]),
                (NEWEST.format(f"o.key IN ({members})"), [CHAT, *params]),
            ]
            compiled = milliseconds(
                lambda expr=expr: predicate.compile(source, expr, info["schema"]), args.repeats
            )
            probed, *others = [milliseconds(run(*statement), args.repeats) for statement in statements]
            cells = [compiled, 1000 * probed / source.count, *others]
            print(" | ".join([name, str(matches), *(f"{cell:.2f}" for cell in cells)]), flush=True)


if __name__ == "__main__":
    main()
