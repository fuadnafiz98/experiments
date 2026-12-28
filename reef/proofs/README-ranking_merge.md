# Ranking, shard merge and rank fusion

[RankingMerge.lean](RankingMerge.lean) models how Reef picks the first rows of a ranking and how it fuses the rankings of several subqueries. [refine_ranking_merge.py](../scripts/refine_ranking_merge.py) runs the same cases through the model and through the real functions and fails on any difference.

## What is modelled

| Model | Code |
| --- | --- |
| `Score`: a fraction, compared and added exactly | a Python float; in `query._exact_order` a `Fraction` where floats are too close |
| `before`: highest score first, then ascending ID | the sort key of `ranking.rank` and `ranking.bm25_page`, and `query._exact_order` |
| `nearer`: smallest distance first, then ascending ID | the sort key of `ranking._dense` |
| `heapTopk`: a stream read into a heap of at most `k` documents whose root is the last of them; a document that precedes the root takes its place | `heapq.nsmallest` in `ranking.bm25_page` |
| `rank`, `bm25Page`: documents of score zero are no results | `ranking.rank`, `ranking.bm25_page` |
| `running`: the best `k` so far, renewed with each batch | `text_index._single_term_winners` |
| `fuse`, `page`: a table of summed contributions weight / (constant + rank), sorted, then cut | `query._fuse`, `query._page` |

## What the theorems say

| Theorem | Meaning |
| --- | --- |
| `heap_topk` | A heap of `k` documents gives exactly the first `k` of the full sort, for every total order without ties and every order of arrival |
| `bm25_page_rank` | The page of `bm25_page` is the start of what `rank` returns |
| `topk_best` | No document that was left out precedes one that was returned |
| `topk_length`, `topk_ascending` | A page has `k` rows, or all if there are fewer, and is in order |
| `topk_invariant` | A page does not depend on the order in which documents arrive |
| `merge_two`, `merge_shards` | If each shard sends only its own first `k`, the first `k` of what arrives are the first `k` of the union, for any number of shards |
| `running_topk`, `batches_rank` | Batches read one after the other, keeping `k` documents in between, give the same page |
| `topk_superset`, `formula_page` | The page of a formula may be taken from any set of documents that holds its best ones |
| `sort_filter`, `rank_filter` | Ranking first and dropping the rows that a filter refuses gives the same page as filtering first |
| `fuse_invariant` | Subqueries in another order, each with its weight, give the same rows, order and scores |
| `fuse_scores` | A row has exactly the sum of weight / (constant + rank) over the subqueries that returned it, and no returned document is missing |
| `fuse_once` | A document appears at most once in a fusion |
| `fuse_ascending`, `fuse_ties` | A fusion is in the documented order, and of two equal scores the smaller ID comes first |
| `fuse_table_order` | The order in which the table of scores is filled has no influence |
| `page_topk` | A page of a fusion needs only its first `offset + limit` rows |
| `before_linear`, `nearer_linear`, `before_tieless`, `nearer_tieless` | Both orders are total, and have no ties when IDs are distinct |

`Reef.lean` shows that a document of the global page is within the cut of its own shard (`global_hit_survives_local_cut`). `merge_shards` adds the other half: sorting what the shards send gives the global page itself. The other theorems are lemmas for these. The file uses no `sorry`, no `native_decide` and no axioms of its own.

## What the comparison runs

There are 1,500 random cases of each kind by default, 10,500 in all, in about ten seconds. IDs are integers up to 2^64 - 1 or strings, scores have many ties and zeros, and documents arrive in random order.

* **Formula pages** go through `query.query` with a sparse dot product, with limit and offset.
* **Vector pages** go through `query.query` with squared Euclidean distance in one dimension.
* **Heap pages** go through `ranking.bm25_page` and `ranking.rank`. The BM25 formula is replaced by given scores.
* **Batched pages** go through `text_index._single_term_winners`. The postings and the BM25 formula are replaced.
* **Combined pages** go through `text_index` with formulas of several weighted BM25 parts, for which the best documents of each part are not enough. The scores of the parts are replaced.
* **Exact fusions** go through `query.query` with two to six subqueries, in two orders. The weights make every contribution a whole number below 2^53, so floats are exact. Rows and scores must be equal.
* **Rounded fusions** use ordinary weights, and in some cases a rank constant so large that all scores of a subquery round to one float. The rows must be those of the model, in its order, and every score must be within a relative 2^-50 of the exact one. The subqueries in reverse must give the same rows and scores.

## Finding, fixed: rounding broke ties in a fusion

`fuse_ties` did not hold for the product. `query._fuse` sorted by the rounded score. Two documents whose equal exact scores come from different ranks or weights can differ in the last bit, and then the larger ID could come first. That happened in 4 of 1,500 rounded fusions. Scores that differ by less than a float can show were sorted by ID instead of by score.

`query._exact_order` now compares scores that are too close to tell apart as exact fractions. The score in the response is still the rounded one, so it can rise by a last bit from one row to the next. The comparison accepts no exception. `test_fusion_order.py` holds the smallest case found and random fusions.

## What is not covered

* Floating point: scores and distances of real requests are rounded. The theorems are about exact fractions. Only the order of a fusion is exact in the product.
* The values of scores: BM25, vector distances and the formulas of `rank_by` are inputs here.
* Python's `sorted` and CPython's `heapq`: the model has its own heap, a melding tree instead of an array. The comparison connects the two for the generated cases only.
* `heapq.nsmallest` has special paths for one element and for more elements than the stream has. The comparison runs them; the model does not have them.
* IDs are natural numbers in the model. The comparison maps integers and strings to them in order. Documents have distinct IDs, which the store guarantees, and the IDs of one namespace have one type. The type name in the sort key of `_exact_order` is not modelled.
* `limit.per` is in [ReadPaths.lean](ReadPaths.lean). Sorts by attributes, late interaction, reranking models, the approximate vector index, the parts of a formula that are a filter or a `Decay`, bounds of BM25 over several terms and the checks of request options are not covered.
* Reef has no shards today. `merge_shards` is about any division of the documents; only the batches of postings use it.

## Commands

Run from `reef/` with Lean 4.8.0 on the path.

```sh
lean -DwarningAsError=true proofs/RankingMerge.lean
python -m scripts.refine_ranking_merge
REEF_RANKING_SEED=7 REEF_RANKING_CASES=5000 python -m scripts.refine_ranking_merge
```

`REEF_RANKING_SEED` is 5701 by default. `LEAN` names another Lean executable.
