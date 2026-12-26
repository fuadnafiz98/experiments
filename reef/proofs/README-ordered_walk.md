# The model of the ordered walk

[OrderedWalk.lean](OrderedWalk.lean) models how Reef answers a sort by one or two attributes from the ordered index: `Reader.first_keys` and `span` in [ordered.py](../reef/ordered.py), and `FilteredReader` and `first_by_two` in [walk.py](../reef/walk.py). [refine_ordered_walk.py](../scripts/refine_ordered_walk.py) compares the model with the real code.

## Commands

Run them from `reef/`, with Lean 4.8.0 on the path or its program named in `LEAN`.

```sh
lean -DwarningAsError=true --run proofs/OrderedWalk.lean </dev/null
python -m scripts.refine_ordered_walk
REEF_ORDERED_WALK_SEED=2 REEF_ORDERED_WALK_QUERIES=10000 python -m scripts.refine_ordered_walk
```

The first command checks the theorems. The second checks them too and then compares 5,000 queries of seed 1, in about 15 seconds. It exits with 1 on any difference, and also if one of the paths listed below was never used in a run of 2,000 queries or more.

## What is modelled

A document has an ID and two attributes that may be missing. A value or an ID is a list of integers, compared element by element: a number is a list of one, a string is the list of its code points. `docLe` is the meaning of `rank_by`: compare by each attribute in turn, a missing value below every other, and at last by ascending ID.

`firstKeys` follows the code of `Reader.first_keys`: group neighbouring entries with equal values, take the smallest IDs of each group, stop when the page is full, and put the documents without a value first or last. `firstByTwo` follows the two statements of `first_by_two`. `Expr` is a filter of comparisons, equality with one or several values, `And`, `Or` and `Not`; `Expr.span` is what `Reader.spans` and `Reader.single` derive from it: an interval, a list of values, or both. Only equalities of floats and datetimes become part of it, as the postings answer the others. `cut` is `ordered._cut`, the form in which a long string is stored.

## What the theorems say

| Theorem | Meaning |
| --- | --- |
| `firstKeys_correct` | `first_keys` returns the first `n` matching documents of the sort. SQLite may return entries with equal values in any order. |
| `filtered_walk` | A walk under any filter, restricted to the interval of that filter, returns exactly the first `n` of the sorted matches. |
| `firstByTwo_correct`, `filtered_two_keys` | The two statements of `first_by_two` together return the first `n` documents of the sort by both attributes, with and without a filter. |
| `two_keys_lexicographic` | That sort is the lexicographic order: the first attribute decides, then the second, then the ID. |
| `page_of_first` | The query engine sorts the first `offset + limit` documents again and cuts the page out of them. That is the page of the whole sorted list. |
| `pages_concat` | Pages of size `k` from offset 0 on, joined, are the sorted list: no document is lost or repeated. |
| `span_superset` | No document that matches a filter is outside the interval derived from it. |
| `span_exact` | If a filter only compares one attribute, or looks a float or datetime up, the interval matches exactly the same documents, also those without a value. |
| `span_walk` | The entries inside an interval, sorted by value, are what `firstKeys_correct` asks for. |
| `recorded_walk` | If the check `walkOk` accepts the entries that SQLite returned in a real run, the result of that run is right. |
| `unique_ids` | Unique IDs are all that the theorems need to know about a namespace. |
| `sortable_order` | A uint sorts by value in the index, also from 2^63 on, where it is stored as 20 digits of text. |
| `cut_compares` | A string cut just beyond the limit compares like the whole one with every operand within the limit. |
| `prefix_range` | All strings that begin alike lie in one range, whatever character above the last one ends it. |
| `decimal_order` | Decimal IDs sorted by length and then as text are sorted by value. |
| `clamp_compares` | Bringing the operand of a datetime comparison into 64 bits changes no answer. |

## What the comparison does

It writes random namespaces of up to 112 documents to a real store, with upserts, patches, deletes and replacements, and sends queries through `IndexedSource` and `query.query`. IDs are uints, strings or UUIDs; attributes are ints, uints, floats, datetimes or strings, some longer than the limit, taken from a few values so that many tie, with the ends of each range among them. The generator keeps its own record of the documents, so the model never sees what Reef read.

For each query it compares:

- the page that Reef returns with the page of the model's sorted list;
- for some queries, all pages up to the end, joined, with the whole sorted list;
- every call of `first_keys` and `first_by_two` with the model's run, key by key. For `first_keys` it also passes the entries that SQLite returned to the model, which checks with `walkOk` that they are what the theorem assumes;
- where a walk has no other filter, `Reader.count` with the number of documents in the model's interval.

It also compares `ordered.sortable` for uints and long strings and the clamped operand of `ordered.span`. The thresholds of the product are shrunk at random, as in the differential test, so that small namespaces take every path. The report counts them: a walk of the whole namespace, of one range, with a set of allowed keys, with the filter tested in SQL, from the documents of a selective filter, by two attributes in three forms, and the scan.

## What is not covered

- SQLite and Python's `sorted`, `groupby` and `nsmallest` are assumed to do what they are documented to do. The comparison exercises them; no theorem covers them. In the model of `first_by_two`, `ORDER BY` with `LIMIT` is a sort that is cut off.
- That SQLite compares UTF-8 text in the order of code points, and floats exactly, is assumed and exercised. The model has each float as an exact fraction over a common denominator.
- That datetimes sort as their milliseconds, and the parsing of datetimes, are only exercised.
- How a filter becomes SQL (`predicate.py`, `attributes.py`) is only exercised, and only for the filters named above. [ReadPaths.lean](ReadPaths.lean) covers how candidates and exact keys are combined. No filter uses words, globs or arrays. That a glob pattern matches only strings with its literal beginning, and that conditions on different elements of an array are not joined, is tested in `tests/test_r2b_attribute_indexes.py`. That a match of a pattern has the trigrams that `grams.py` looks up is tested in `tests/test_r3b_grams.py`.
- That the choice between paths is a good one. The model says that each path gives the right page, not which is fast.
- The fallback for more than 100 conditions on one attribute, entries that cannot be sorted (`UNSORTABLE`), `limit.per`, multi-queries, `Reader.keys`, `Reader.values`, sharded and encrypted namespaces, format upgrades, deadlines and concurrent writes.
- Sorts by more than two attributes and by a uint ID are read by the scan. The model's order covers them, and the comparison checks their pages, but no walk is involved.
