"""Keys and small integers read from SQLite as one value per column instead of row by row.

The sqlite3 module releases and takes back the interpreter lock for every row, also in fetchall().
When several queries read keys at once, handing over that lock costs far more than the reading. Here
SQLite collects each column of a statement into one JSON array, so any number of rows is one step.

Only TEXT and INTEGER columns may be read this way: JSON has no blobs, and SQLite writes floats into
it with 15 digits, which changes them. Older SQLite releases may end a text at a zero byte there;
AVAILABLE tells whether this one returns every text unchanged. If it does not, or with "bulk" in
`index_settings.disabled`, the same statements are read row by row.
"""

import json
import logging
import sqlite3
from contextlib import closing

from .config import index_settings
from .deadline import check, checked

logger = logging.getLogger(__name__)

# Most rows read by one statement. The deadline is checked between statements, and decoding this
# many keys keeps other threads waiting for a few milliseconds.
PAGE = 50_000
# Characters that JSON escapes or that a careless implementation cuts, splits or replaces.
_PROBES = ["", 'a\0b"c\\d\x01\x7f\n', "é\ud7ff\ue000\uffff", "\U0001f41a\U0010ffff", "[1]", "0"]


def _survives():
    """Whether texts and integers come back from a JSON array of this SQLite as they were stored."""
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE probes(number INTEGER, key TEXT)")
            db.executemany("INSERT INTO probes VALUES(?,?)", enumerate(_PROBES, 2**63 - len(_PROBES)))
            sql = "SELECT number,key FROM probes ORDER BY number"
            numbers, texts = _arrays(db, sql, (), ["number", "key"], ())[0]
    except (sqlite3.Error, ValueError):
        return False
    return texts == _PROBES and numbers == list(range(2**63 - len(_PROBES), 2**63))


def _arrays(db, sql, params, names, greatest):
    """(one list per column in `names`, the greatest value of each other column) as one row."""
    results = [f"json_group_array({name})" for name in names] + [f"max({name})" for name in greatest]
    row = db.execute(f"SELECT {','.join(results)} FROM ({sql})", params).fetchone()
    lists = [json.loads(text) for text in row[: len(names)]]
    assert len({len(column) for column in lists}) == 1, "the arrays of one statement differ in length"
    return lists, row[len(names) :]


def _rows(db, sql, params, names, greatest):
    """What _arrays returns, row by row. The rows must be sorted by the columns in `greatest`."""
    rows = list(checked(db.execute(sql, params)))
    if not rows:
        return [[] for _ in names], ()
    return [list(column) for column in zip(*rows)][: len(names)], rows[-1][len(names) :]


AVAILABLE = _survives()
if not AVAILABLE:
    logger.warning("SQLite %s changes texts in JSON arrays; reading row by row", sqlite3.sqlite_version)


def _read(db, sql, params, names, greatest=()):
    check()
    form = _arrays if AVAILABLE and "bulk" not in index_settings.disabled else _rows
    found = form(db, sql, params, names, greatest)
    check()
    return found


def columns(db, sql, params, names):
    """One list per column of a statement that selects exactly `names`, in the order of its rows.

    For statements that return few rows; see pages().
    """
    return _read(db, sql, params, names)[0]


def pages(db, source, params, names, *, order=("key",), rest="", rest_params=(), limit=None, size=None):
    """Yield one list per column in `names`, for at most `size` rows (PAGE if not given) at a time.

    The rows are those of `SELECT names FROM source rest`, the first `limit` of them if given, sorted
    by the columns in `order`, which must identify a row. `source` is a table with its conditions,
    `rest` further conditions on the columns in `order`. The start of a page is put before those,
    because SQLite seeks to the first of several lower bounds and filters by the others. Columns in
    `order` that are not in `names` may hold any type; the last one must be in `names`.
    """
    size = size or PAGE
    outside = [name for name in order if name not in names]
    selected, ordered = ",".join([*names, *outside]), ",".join(order)
    after, start = "", ()
    while limit is None or limit > 0:
        wanted = size if limit is None else min(size, limit)
        found, greatest = _read(
            db,
            f"SELECT {selected} FROM {source}{after}{rest} ORDER BY {ordered} LIMIT ?",
            (*params, *start, *rest_params, wanted),
            names,
            outside,
        )
        read = len(found[0])
        if read:
            yield found
        if read < wanted:
            return
        if limit is not None:
            limit -= read
        last = dict(zip([*names, *outside], [*(column[-1] for column in found), *greatest]))
        after = f" AND ({ordered})>({','.join('?' for _ in order)})"
        start = tuple(last[name] for name in order)


def keys(db, source, params, **options):
    """The column `key` of the rows that pages() reads, as one list."""
    return [key for (page,) in pages(db, source, params, ("key",), **options) for key in page]
