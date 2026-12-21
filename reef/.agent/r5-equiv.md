# r5-equiv: differential review of CANDIDATE c3fd98b vs BASE 80231e2

Scratch: /tmp/claude-0/s/917863154995/scratchpad/r5-equiv
Python venv: /home/user/experiments/reef/.venv (shared). requirements-dev.txt identical in BASE and CANDIDATE (diff empty) - nothing installed.
Import check: from /home/user/wt/perf/reef -> /home/user/wt/perf/reef/reef/__init__.py; from /home/user/experiments/reef -> /home/user/experiments/reef/reef/__init__.py.
Git state: both checkouts clean, no changes made.

## Code reading notes
- Count fast path (query._query): core.keys()=={"aggregate_by"} with core = body minus COMMON_FIELDS={"consistency","vector_encoding"}; only those two extra fields still take the fast path. filters/group_by/limit/top_k/offset/include_*/rank_by/queries all leave it.
  Validation run before fast path: vector_encoding, consistency (same as BASE, done before). Then _aggregate_spec (same function BASE calls). In BASE, _single between those steps only runs checks that are trivially satisfied for a body of only aggregate_by (QUERY_FIELDS, distance_metric default, rank/aggregate xor, _parse_limit with no limit). So error messages should be identical by construction - verified empirically below.
- Fast path only reachable via api.search_admitted indexed branch (IndexedSource, not pinned, index valid). Pinned / REEF_INDEX=0 / legacy v1 (store.snapshot -> list rows -> ListSource) cannot take it.
- payloads.body is BLOB, only written via Store.insert(codec.seal(encode(...))) so sum(length(body)) == sum(len(bytes)) for unencrypted namespaces (cipher None required).
- bm25_page: used only when field-terms <= MAX_STREAM_TERMS, single BM25 leaf expr, no filters, postings within budget (index_settings.posting_budget=20000). Tie order (-score, key) where key is int for schema id uint else str - same key as BASE rank() used on [{"id": key}].
- dict vs Counter: grep of CANDIDATE for .documents / words[ / .total(): only reader of BM25Field.documents is ranking._bm25 (now words.get) and text_index._stream (its own Counters). models.py .total() is on its own Counters (rerank). No remaining words[term] on a stats dict found.
