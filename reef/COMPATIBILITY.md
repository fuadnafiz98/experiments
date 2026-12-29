# Reef compatibility matrix

This file measures how much of the public turbopuffer HTTP API Reef covers. It replaces estimated completion percentages. Each row names a feature from the reference, the Reef code that handles it, the test or recorded fixture that exercises it, and a status. Where no test was found, the evidence column says `none`. The original probes describe a historical build. Updated entries cite current regression tests. For a comparison with the current turbopuffer documentation, including features this catalog has no row for, see [the feature gaps](docs/FEATURE-GAPS.md).

See [the Python reference review](docs/PYTHON-CONTRACT.md) for updated sources and migration criteria. Counts track coverage of the original catalog of 263 rows and one row added since. The catalog does not enumerate every feature added since the audit.

Original scope at commit `24d8221` (`reef/reef/*.py`, `reef/tests/*.py`). The persistent indexes (vectors, filterable attributes in lookup and in value order, full text; `reef/index.py`, `tests/test_index.py`) landed afterwards and are not itemized here. They change how queries are executed, not the API surface: `tests/differential.py` compares their answers with those of an exhaustive scan (`REEF_INDEX=0`). turbopuffer.com could not be reached when the catalog was made, so its reference is `docs/research/turbopuffer-api.md` in the pinned Blowfish checkout (`937ca88`). Its section numbers appear as §N. That document was researched on 2026-11-14 from the docs, the OpenAPI spec and Python SDK v3.1.0.

## Current coverage of the original catalog

The new [aggregation tests](tests/test_aggregate_expr.py) additionally cover sorted `Distinct`, `CountDistinct`, typed arithmetic, `Cast`, `Least`, `Greatest`, `DateTrunc` and `DatePart`. These features are outside the original denominator. [The migration corpus](docs/PYTHON-CONTRACT.md#replay-format-v1) tracks three formal models independently from the API table.


| Status | Rows | Meaning |
| --- | --- | --- |
| verified | 238 | At least one passing test or recorded fixture exercises the feature |
| implemented-untested | 0 | The code handles it and a probe confirmed the behavior, but no test was found |
| partial | 26 | Works with a documented difference from the reference, confirmed by a probe |
| missing | 2 | Not implemented, confirmed by a probe |
| **Total** | **266** | |

"verified" means that a test or fixture exercises the feature and passes. It does not mean the behavior matches the hosted service in every detail. The fixture harness drops `performance`, `billing` and timestamps before comparing results. For error responses it compares only the status code and a keyword category of the error message. It also replaces every `approx_*` count with 0. See "Known differences" in each row.

On 2026-12-26 the rows were corrected after a comparison with the current documentation, the [API map](docs/API-MAP.md). 22 rows moved from verified to partial, because a test covers the feature but a documented detail does not hold. [Round 1](docs/COMPAT-ROUNDS.md) of the work on these gaps has since moved five rows to verified, and round 3 two more: the schema option `glob`, and `Fuzzy`. The requests that show most of these gaps can be replayed with the [compatibility suite](compatibility/README.md).

### Evidence runs for this matrix (2026-12-14, against `git archive HEAD`)

* `python -m pytest -q tests`: 686 passed, 12 subtests passed.
* `python -m scripts.compat <blowfish checkout>` (Blowfish `937ca88`, Python SDK harness): **121/121 fixtures passed, plus models 7/7 (run twice) and sdk-retry 4/4**. **The 121-fixture suite runs with `REEF_LEGACY_I8=1`.** In that mode, base64 vector output for `i8` columns uses the older raw signed-byte convention. In the default mode Reef returns little-endian f32 base64 for every vector type, as §3 requires. The unit tests cover the default mode, and the 121 fixtures do not. Do not describe the result as "121 default-mode matches".
* Probes: `TestClient(create_app(tmp_db, key))` one-off scripts that were not kept in the repository. Quoted probe output appears in the "Known differences" column as `probe: <status> <message>`.

### Update and audit (2026-12-19, tree at 16b0e2a)

* Rows changed by 851e6fd and 16b0e2a were rewritten (health check, recall, body limits, grants, query admission and 429s, query timeout 503, ANN accuracy, BM25 statistics, signed `Max`, integer `Sum`, multi-query kNN, reranking tokens, legacy export and HEAD, query-time embeddings). Status counts are unchanged.
* `python -m pytest -q`: 895 passed, 12 subtests passed. The 121-fixture SDK suite was not re-run.
* Audit: 25 `verified` rows (every tenth verified row across areas 1-17, plus `explain_query`) were checked by opening the cited test or fixture and probing with `TestClient(create_app(tmp_db, key))`. All 25 held, so none was downgraded. Two citations are weak: the `k1`, `b` row cites a whole test file, and the fixed-vector-columns test covers only a namespace created without vectors (a probe covered adding a second vector column: `400 Vector attributes must be configured at namespace creation`).

### What changed for clients since the release

Every difference that a client or an operator can see between commit `08db7a8` and the current code, with the package of the [improvement plan](docs/IMPROVEMENT-PLAN.md) that made it. "Review" stands for the fixes after the review of the whole change. Rows of the matrix below describe the current state.

**Status codes and headers**

* **429 and retry headers (P11, P13).** 429 from query admission carries `Retry-After: 1`, `retry-after-ms` between 800 and 1,200 and `x-should-retry: true`. Query timeouts, a full disk (507) and a missing encryption key (503) carry `x-should-retry: false`; the 408 of `REEF_REFERENCE_STATUS=1` does not. Every 502, and 503 `Storage unavailable`, carries `Retry-After`.
* **A write that waited too long for other writes (P15)** gets 503 with a message that names the write queue, `Retry-After`, `retry-after-ms` and `x-should-retry: true`.
* **Model providers (P14).** A provider that does not answer in time gives 504 with `Retry-After` instead of 502, also when the time limit of the query ends first. Failures that may pass are repeated within the time limit first. A request that the provider refused with a 4xx status carries `x-should-retry: false`, and the message names the reason if `REEF_MODEL_ERROR_DETAIL=1`.
* **`x-reef-plan` (P21).** Every answered `/v2` query names in this header how each part was answered, such as `ordered-walk,scan`.
* **`x-reef-warnings` (P13).** A `/v2` query with a filter on an attribute that the namespace does not have still answers 200, with the attribute as null everywhere, and adds `x-reef-warnings: unknown-attribute=<name>`, percent-encoded.
* **499 (P11).** The status that the server gives a request whose client has left. Nobody receives it; the access log says `disconnected`.
* **`REEF_REFERENCE_STATUS=1` (P71)** answers 408 `Request timed out.` instead of 503 for a query over its time limit, and leaves out `x-should-retry: false`, so SDKs repeat it. Off by default. A body over the byte limit always gets 413.

**Requests that are accepted or refused differently**

* **Deleting a namespace that does not exist (round 1)** answers 404 `namespace '<name>' was not found` instead of 200, and changes nothing: a pending copy into that name goes on.
* **The same `sharding` again (round 1)** is accepted on later writes. It returned 400. Another value still does.
* **`embed.attribute` (round 1)** may name a vector attribute that the write creates together with the namespace. It returned 400.
* **Roles (P71).** A `write` key may delete a namespace, patch its metadata and send a warm hint. The first two needed `admin`, the third `read`. Dropping the index of a namespace, a Reef extension, still needs `admin`.
* **`order_by` (P71)** is an alias of `rank_by` in queries, subqueries, `explain_query` and recall. A query with both returns 422 `duplicate field rank_by`. `/v2` queries refused `order_by` with 400; `/v1` queries and `explain_query` ignored it, so such a request now gets the order it names, or an error.
* **A query without a ranking (owner's decision of 2026-12-29).** A `/v2` query or `explain_query` with neither `rank_by` nor `aggregate_by`, and each such subquery, is answered in ascending order of `id`, exactly as with `rank_by: ["id", "asc"]`. It returned 400, as the documentation says. `rank_by: null` still does.
* **Multi-queries in `explain_query`** return 400, as documented. They were explained part by part.
* **`ANN` on an attribute with `ann: false`** returns 400, as documented; `kNN` works.
* **A copy source that is not text** returns 400 instead of 403.
* **Recall** samples the vector column whatever its name (`vector` first, then the first with one vector per document), also one that Reef embeds, and accepts `["Embed", text]` in `rank_by`. An empty namespace gives an `avg_recall` of 1.0 and counts of 0. All of these returned 400.
* **`limit: 0` (P71)**, also `top_k: 0` and `{"total": 0}`, returns no rows instead of 400. `limit.per.limit` and the `top_k` of recall still start at 1.
* **The warm hint (P72)** always answers 202 at once and takes no query slot. It used to wait for its work and could get 429.
* **Order of checks (P43).** A query is validated, and one that needs more than 16 slots is refused with 400, before a model provider is called. Queries that call a provider hold no query slot meanwhile; a separate limit of the same size (8 and 16 waiting) can refuse them with 429.
* **Extensions (P52).** `REEF_EXTENSIONS` switches on `strict-filters` and `max-distance`. Off by default; see [below](#reef-extensions-opt-in).

**Answers**

* **Empty arrays (round 1).** `[]` for an attribute without a type is kept, returned and found by `["name","Eq",[]]`. It was stored as null, so `["name","Eq",null]` no longer finds these documents. Such arrays count towards the 1,024 attributes of a document and, like attributes with a type, towards those of the namespace, also after the documents are deleted; `drop` in the schema removes the name. Arrays that an earlier version dropped stay null.
* **Embedding of long texts (round 1).** For an external model a text is cut at the documented context length of the model, at 4 bytes per token, instead of at 131,072 bytes. `max_input_bytes` still sets another limit. A text that the endpoint still refuses for its length is cut further instead of failing the write, and so are candidates and queries of an external reranking model.
* **Filter writes are Read Committed (P15).** `patch_by_filter` and `delete_by_filter` find their documents on a snapshot, before they take the write lock, and check the filter again under the lock on exactly those documents. This is the isolation the reference documents. Without another write to the namespace in between, the result is the same as before. In a request with both filters, a document that matched both in the snapshot and no longer matches `delete_by_filter` under the lock is patched if it still matches `patch_by_filter`; it then counts towards the limit of the patch. `REEF_FILTER_WRITES=locked` keeps the serializable evaluation.
* **Filtered `ANN` above the exact threshold (P32, round 3).** A search that probes clusters (a column that does not fit the memory for vectors, or above `REEF_ANN_EXACT_BELOW` if that is set, or `REEF_ANN_PROBES` set) used to turn into an exact scan after testing 20,000 candidates. With a filter that the index can test it goes on probing, so its rows can differ. Since round 3 it probes until about 20 times the page passes the filter, and a filter with few matches is answered exactly, so filtered and long pages find more true neighbours. Some of them take longer (limit 1,000 under a filter that keeps 10 %: 425 instead of 261 ms). With `REEF_ANN_PROBES` set the number of clusters stays fixed. It is still billed as a scan, or, with few matches, by every match instead of only the nearest documents tested.
* **`IGlob` and `NotIGlob` ignore case character by character (review).** The pattern is read as it is written and matched without regard to case. Both sides used to be lowercased first, so valid ranges such as `[Z-a]` were refused with 400 or meant something else, and letters whose lower case has two characters or depends on the place in the word (`İ`, final sigma) were compared wrongly. Two characters are the same if they have the same lower case of one character, with final sigma as sigma; as in the reference's SDK fixture `m7_regex_glob`, `ſ` is not an `s`.
* **`**/` alone matches every text (review 3)**, as in globset 0.4.22. It used to match only the empty text and those that end in `/`.
* **`Dist` on a datetime cuts its origin to milliseconds (review)**, like stored values, filters and `Sub`. A document with the same date as the origin now has distance 0; it used to be up to 0.999 ms away. Distances are whole milliseconds, so other scores can change in their last digits.
* **`last_as_prefix` uses the last word of the query or no word (review).** If analysis drops the last word, because it is a stopword or longer than `max_token_length`, there is no prefix and the words before it match as whole words. The word before it used to become the prefix, so `reef the` found `reefers`. This holds for `ContainsAllTokens`, `ContainsAnyToken`, `BM25` and `Highlight`. The reference does not say what happens to a dropped last word.
* **Cosine distances of vectors with more than 8,192 dimensions (P12)** can change in their last digits, so that they no longer depend on how many candidates are compared at once.
* **Damaged documents (P22, P31, P32, P44).** More requests are answered from the index without reading documents: counts and groups by words, and pages that return only ids. If a stored document cannot be parsed, such a request now answers 200 where it reported the damage before. Requests that read the document still report it.
* **Invalid rankings over damaged documents (P44).** A sort, a vector search or a single BM25 ranking is checked before documents are read, unless a document could make the filter fail. A query vector of the wrong dimension, for example, now gets 400 `query vector dimension does not match schema` also if a stored document is damaged. It used to report the damage, in an encrypted namespace with 503 `Document authentication failed`.

* **Index of patterns and sparse vectors (round 3).** `Regex`, `Glob`, `IGlob` and `Fuzzy` use trigrams on attributes with `regex`, `glob` or `fuzzy`, and a `SparseKNN` ranking its own index. Rows, scores and billing are those of the scan. `x-reef-plan` names `candidates`, `count-index` or the new path `sparse-index` where it named `scan`. An invalid `SparseKNN` query gets the same 400, but before a document is read.

**Billing and timing fields**

* **BM25 with a list or with a single condition in `And` (P12)** is billed by the documents it read, as the same request with a plain `Eq` always was. An example with 400 documents: `billable_logical_bytes_queried` from 69,269 to 525, `exhaustive_search_count` from 400 to 3. All other requests keep the accounting they had, also where they no longer scan.
* **`performance.embedding_tokens` counts what was sent (P14).** A text that occurs twice in a request counts once, and a text whose vector Reef still remembers counts nothing, so the figure can be 0. It used to cover every text.
* **`performance.lock_wait_ms` (P15)** on writes is the wait for the write lock.
* **`cache_temperature` of a pinned namespace (P43)** is `cold` for the first query after a write and `hot` afterwards, although an indexed namespace keeps no decoded rows any more. The first query is much cheaper than before. Repeated queries that read many documents or whole columns cost more: with 20,000 documents, an order by two keys at offset 500 took 250 ms instead of 28 (reviewer of P43, shared machine).

**Time limit**

* **The limit of a `/v2` query starts when the request arrives (P43)** and covers the wait for a slot and calls to a model provider. It started after admission. For `/v1` queries, recall and `explain_query` it still does. The error of a query that lost at least a tenth of the limit waiting says so, and carries no `x-should-retry`.
* **Queries stop (P11)** when their client disconnects or their time is over, also inside a long SQLite statement. Waiting requests of a namespace are admitted in order of arrival.
* **`REEF_QUERY_MEMORY_BYTES` (P32)** ends a query that decodes more documents than that with 503 and `x-should-retry: false`. Off by default.

**Error texts**

* **Messages name the attribute or the rule (P13).** Each still begins with its earlier text. Only the advice at the end of the timeout message was replaced; if the query read every document, it now gives the reason (P21).
* **`help_url` (P71).** With `REEF_HELP_URL` set to the address where you publish `README.md`, errors about limits, access, disk space, encryption keys and model providers link to the section that explains them. Without it the body has only `status` and `error`.

**Metadata, schema and other routes**

* **`pinning.status`** has `updated_at`. `ready_replicas` and `replicas` are the configured number, also right after a write or a start, because the workers belong to the server's process and can answer at once. They were 0 until the first query and after each write. `ready_replicas` is 0 only while the encryption key of the namespace is missing or wrong. Whether the first query is slower is told by its `cache_temperature`, not by this status.
* **The last page of `GET /v1/namespaces`** has no `next_cursor`. It was `null`.
* **The result of an asynchronous copy** has the `performance` of a write.
* **`billable_logical_bytes_written`** counts `f16` and `i8` vectors with 4 bytes per dimension, as documented. `approx_logical_bytes` keeps their stored width.
* **Answers are not compressed for `Accept-Encoding: gzip;q=0`**, which refuses gzip.
* **Error texts.** A changed attribute type and a patch of an embedded attribute have the documented texts. A ranking or filter with a part left out, an invalid cursor, a changed `sharding` or `encryption`, and a recall `num` above 100 are named as such.
* **`sparse_knn` (round 1)** is part of the answers of `GET` and `POST /v1/namespaces/{ns}/schema`.
* **A change of text options answers at once (P42).** The new postings are built in the background, and queries follow the old options until they are complete. The schema shows the new options. Filters in writes follow the new options at once. An attribute that is indexed for the first time can be used immediately; its queries scan until the index is built.
* **`ann: {}` means `ann: true`.** Upserts must then contain the vector, also in a namespace that an older version created with `ann: {}`.
* **`index` in the metadata (P42, P72)** is `updating` with `unindexed_bytes` and `unindexed_rows` during such a build, as during a rebuild. `unindexed_rows` is new. Since round 3 this includes the builds of trigrams and of sparse vectors, so after an upgrade a namespace that has them reports `updating` until they are complete.
* **`PATCH .../metadata` (P71, review)** reports `encryption` in the v1 form, `{"sse": false}` or `{"cmek": {"key_name": ...}}`. Reef answers `false` where the hosted service answers `true`, because its default is not to encrypt. A key without `read` gets back only what it set, for example `{"read_only": true}`, instead of the whole metadata. The same holds for `POST /v1/namespaces/NAME/schema`, which showed the whole schema before.
* **`explain_query` (P21)** returns a line that begins with the path of the query, and for a scan the reason, such as `scan (400 documents; reads every one: the filter has a condition the index cannot answer: Glob) -> ...`. The text was `SQLite snapshot scan (400 rows) -> ...`. It reads no document.
* **A running copy (P72)** reports `progress_percent` when it is polled.

**For operators**

* **Operations after a storage error.** A storage error no longer finishes an asynchronous operation with 503; it stays `running` and is tried again.
* **Durability (P70).** A write is flushed to the disk before it is acknowledged. A new database file is readable by its owner only (0600).
* **Access log (P21, P22).** The lines of `/v2` queries end with ` plan=...`, for a timed-out scan with its reason.
* **`/metrics` (P11, P22, P24, P32, P72, P73, review)** has new series, listed in the [README](README.md#monitoring-and-graceful-shutdown). It names no namespaces or attributes unless `REEF_METRICS_NAMESPACES=1`.
* **Background work (P24, P41).** Training, vector maintenance and the return of free space run after the response. Index builds run in short steps beside other writes. `x-reef-startup: done` does not mean that this work is over; `reef_worker_jobs_waiting` and `reef_worker_jobs_running` show it. Large deletes now shrink the file without a deleted namespace.
* **Log of changed vectors (P32).** The database file has two new tables, `vector_changes` and `vector_change_floor`, which keep the vector cache up to date. They are emptied when the server starts, and for a namespace when its index is rebuilt or dropped. No answer depends on them.
* **New column in the table of documents (P51).** Opening an older database for writing adds a nullable column `payloads.size` and rewrites the triggers `size_insert`, `size_delete`, `build_insert` and `build_delete` to use it. This happens at the first start, before any write request and also with `REEF_BODY_FORMAT` unset; the column is then NULL everywhere. No answer changes. Release `08db7a8` and commit `a43544c` still read and wrote such a file in a review with small test databases. A read-only open leaves the file as it is.
* **`REEF_BODY_FORMAT=2` (P51)** stores dense vectors in binary inside the document, and `python -m reef.rewrite` converts stored documents in both directions. **It is the default for new databases**, those that `python -m reef.export load` and other commands open included. An existing database keeps the format that it has: one from before this default stays in format 1 until you convert it, and one that has documents of format 2 is now written in format 2 also when `REEF_BODY_FORMAT` is unset; before, unsetting it meant format 1. Set `REEF_BODY_FORMAT=1` before the first start of a new database if you may have to go back to an earlier release. **Do not point an earlier release at a database with documents of format 2.** It opens the file without a complaint. Of 500 queries to release `08db7a8` on a converted test database, 274 answered 400, 173 answered 500 and 53 answered 200 with the right rows; 3 of 4 writes answered 200, so it goes on writing into the file. Convert the documents back to format 1 first ([README](README.md#smaller-documents)).
* **New commands (P74).** `python -m reef.export` and `python -m reef.chunkstore`. After the review, a failed or interrupted `load` deletes the namespace that it created, or empties the one that existed, unless it holds more documents than the load sent, and refuses lines nested deeper than 96 levels; `prune` deletes only chunks and partial files, follows no symbolic links, and refuses a directory whose `chunks` or `manifests` is one.

Status counts: the `index` status row moved from partial to verified (P72), and P42 added the row on changing the options of a text attribute.

### Reef extensions (opt-in)

`REEF_EXTENSIONS` is a comma-separated list of additions that the reference does not have, read at startup. It is unset by default, and then every request is answered as the rows of this matrix say. The matrix, the SDK suite and the locked responses are checked with it unset.

| Name | What it changes | Implemented in | Evidence |
| --- | --- | --- | --- |
| `strict-filters` | A query filter on an attribute that is neither `id`, nor in the schema, nor an embedding alias returns 400 `Unknown attribute ... in filters` instead of 200 with a warning. Also for `explain_query`, recall and the `/v1` query. Write conditions, filter writes and filters inside `rank_by` are unchanged. | query.py:_check_filter_attributes | t:test_local_extensions.py::test_strict_filters_refuse_an_unknown_attribute, t:test_local_extensions.py::test_strict_filters_do_not_apply_to_writes |
| `max-distance` | `max_distance` on a query part that ranks by `ANN` or `kNN` returns only rows whose `$dist` is at most that value, cut before paging. 400 for any other part. | query.py:_parse_max_distance, _single | t:test_local_extensions.py::test_max_distance_cuts_the_order_before_the_page |

### Historical findings from 24d8221

Use the tables below for updated results. The list records the original discrepancies.

1. **`Dist` over a `datetime` attribute fails when any candidate lacks the value.** `["Decay", ["Dist", ["Attribute","when"], "2026-01-01T06:00:00Z"], {"midpoint":"6h"}]` returns `400 expected finite number` if any row has no `when`. It works once the query adds `["when","NotEq",null]` as a filter. A numeric `Dist` treats a missing value as distance 0, which gives that row the highest `Decay` score (§5.2). *Since fixed:* a missing date counts as 1970, so the query succeeds.
2. **`["Attribute", x]` on a signed type is accepted without a wrapper.** The reference rejects it unless it is wrapped in `Max` or `Saturate`. Reef accepts it and returns rows with negative scores, for example `$dist: -2.0` (§5.2). *Since fixed:* a signed `Attribute` now needs `Max` or `Saturate` protection. The permissive Max change in 16b0e2a was reverted in 81599ff.
3. **No cross-org or cross-region copy.** A `copy_from_namespace` that includes `source_api_key` or `source_region` returns `400 Only local namespaces can be copied` (§4.1, §4.3). *Since changed:* a key of the same server and the region set in `REEF_REGION` are accepted (rows in area 7). There is still no copy from another server.
4. **CMEK is a local keyring.** `encryption` accepts only `{"mode","key_name"}` with a key from `REEF_KEYS_FILE`. `encryption_context` is rejected, and no KMS is called (§4.1).
5. **Several query limits are not enforced.** Reef accepts more than 8 order-by keys, ordering by an array attribute, `kNN` without `filters`, full-text queries longer than 8,192 characters, `max_staleness_seconds: 0`, and `group_by` without `limit`. Each is an error or outside the documented range in the reference. A client that relies on these errors to validate its requests will not get them (§5.1, §5.2, §12). *Since fixed:* a ninth sort key, sorting by an array, a text query over 8,192 characters and `max_staleness_seconds: 0` return 400. `kNN` without `filters` (unless `REEF_REQUIRE_KNN_FILTERS=1`) and `group_by` without `limit` are still accepted.
6. **No per-namespace concurrency limit (16 queries, then 429) and no 409 "index building" state.** Forty concurrent aggregate queries all returned 200. Indexes are exact scans, so a query never waits for an index (§1, §12). *Since fixed:* a per-namespace 16-slot gate, which matches the documentation, and, since 851e6fd, a process-wide query cap return 429 (row in area 3). The cap is Reef's own guard and takes effect first: it runs 8 queries at once unless `REEF_MAX_CONCURRENT_QUERIES` says otherwise. There is still no 409 state.
7. **Eventual consistency reads the same committed snapshot as strong consistency.** The option is accepted but changes nothing (§5.1).
8. **Backpressure is a configurable bytes-per-second window (`REEF_WRITE_BYTES_PER_SECOND`), not the 2 GB unindexed-data threshold.** It is off by default (§1, §4.1).
9. **The deprecated `["Count", "attr"]` aggregate is rejected** with `400 Invalid aggregate expression` (§5.3, §13). *Since fixed:* it counts the values that are not null.
10. **`GET /v1/.../metadata` returns the stale doc field names** (`approx_num_rows`, `approx_size_bytes`, `"encryption": {"sse": false}`). `/v2` returns the spec names. The metadata `pinning` object has no `status` sub-object (§7.1). *Since fixed:* it has one (row in area 14).
11. **The model rerank response omits `reranking_tokens` and `reranking_ms`** (§5.6). *Since fixed:* both fields are reported; since 16b0e2a local token counts follow §5.6 (query counted once per candidate) (row in area 13).
12. **Hosted model names (`voyage/...`, `cohere/...`) are unknown** unless an operator configures a provider endpoint. Only `local/hash-v1`, `local/lexical-v1` and the models configured through `REEF_EMBED_*` and `REEF_RERANK_*` exist (§13).

### How to regenerate or extend this matrix

1. Export the committed tree so that work in progress is excluded: `git archive HEAD . | tar -x -C <dir>`.
2. From `<dir>`, run `python -m pytest -q -rA tests` and `python -m scripts.compat /path/to/blowfish` (Blowfish checkout at `937ca88`, ports 18787–18789 free). The compat runner sets `REEF_LEGACY_I8=1` itself.
3. To find evidence for a feature, search `tests/` for its keyword. Fixture names are the scenario names in `compat/src/compat/{cli,extra,m7,operations_legacy,models,sdk_retry}.py`, and each scenario has a recorded result in `compat/fixtures/<name>.json`.
4. For any row you mark `missing` or `partial`, write a probe with `fastapi.testclient.TestClient(create_app(tmp_path, key))` and quote its status and message in the row.
5. Recount the status column with `grep -oE '\| (verified|implemented-untested|partial|missing) \|' COMPATIBILITY.md | sort | uniq -c`, then subtract 1 from each count for the summary table's own row.

Abbreviations: `f:` = fixture in `compat/fixtures/` (Python SDK harness), `t:` = pytest test as `file::test_name`.

## 1. Endpoints and routing (§0, §7–§11)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `GET /v1/namespaces` with `prefix`, `cursor` and `page_size` (1..1000) | §0, §8 | api.py:namespaces | f:list_pagination; t:test_api.py::test_legacy_and_pagination | verified | `next_cursor` is left out when no further page exists. The cursor is url-safe base64 of the last name. |
| `POST /v2/namespaces/{ns}` write | §0, §4 | api.py:write → store.py:Store.submit/write, writes.py:apply | f:write_* (11 fixtures) | verified | |
| `POST /v2/namespaces/{ns}/query` | §0, §5 | api.py:search → models.py:search → query.py:query | f:filter_*, order_*, score_*, ann, knn and others | verified | |
| Multi-query (`queries`, `?stainless_overload=multiQuery`) | §0, §5.5 | query.py:query | f:multi_query, f:multi_rrf; t:test_query.py::test_multi_query_and_fusion_shapes | verified | |
| `POST /v2/namespaces/{ns}/explain_query` | §0, §5.8 | api.py:explain | f:explain_query; t:test_plan_record.py::test_explain_query_reports_the_plan_the_query_takes | partial | The plan text is Reef-specific: one line, and a second for a model reranking, such as `ordered-walk (n documents) -> Filter -> Exact ranking -> Project`. It begins with the path the query takes, which a query response names in the header `x-reef-plan`, and gives the reason when that is a `scan` of every document. A vector search with a filter may still read more documents than its line says, and the line says so. The request is admitted, timed out and validated like the query, but reads no document and calls no model, so errors that depend on stored values do not show. The fixture accepts either a 200 with a string `plan_text` or a 400; hosted turbopuffer returned 400 on the oracle account. A multi-query gives 400, as documented. |
| `DELETE /v2/namespaces/{ns}` returns `{"status":"OK"}` | §9 | api.py:delete | f:delete_namespace | verified | Branches keep their documents (§9). |
| `DELETE /v2/namespaces/{ns}` of a namespace that does not exist returns 404 | §9 | api.py:delete | Python SDK 3.5.1 and TypeScript SDK 2.16.0, 2026-12-25 ([report](docs/reports/r10/final/newest-sdks.md)); t:test_r1b_delete_missing.py | verified | The message is `namespace '<name>' was not found`, on `/v1` and `/v2`. Both SDKs turn a 404 into `NotFoundError`. The report linked here describes the earlier answer, 200. |
| `GET /v1` and `/v2/namespaces/{ns}/metadata` | §7.1 | api.py:get_metadata, api.py:metadata | f:metadata, f:m7_schema | verified | `/v1` returns `approx_num_rows`, `approx_size_bytes` and `encryption: {"sse": false}`; `/v2` returns the spec names. `index` is `up-to-date` or `updating`; see the row on it in area 14. |
| `PATCH /v1/namespaces/{ns}/metadata` (`read_only`, `pinning`) | §7.2 | api.py:update_metadata, readers.py:configure | f:metadata_read_only, f:metadata_pinning; t:test_api.py::test_pin_and_schema_changes; t:test_reference_parity.py::test_the_metadata_patch_answers_the_v1_encryption_form | verified | `encryption` has the v1 form. Without a key it is `{"sse": false}`, where the hosted service reports `true`. A key without `read` gets back only the settings it set. |
| `GET /v1/namespaces/{ns}/schema` | §7.3 | api.py:get_schema, schema.py:public_schema | f:schema; t:test_r1a_layout_and_schema.py | verified | The answer includes `sparse_knn`, so that a copied schema keeps it. The recording `f:m7_schema` of the hosted service leaves it out here and has it in the metadata, so the comparison sets `REEF_LEGACY_SCHEMA=1`, which leaves it out. |
| `POST /v1/namespaces/{ns}/schema` | §7.3 | api.py:update_schema | t:test_api.py::test_pin_and_schema_changes; t:test_r1a_layout_and_schema.py | verified | The answer includes `sparse_knn`. |
| `GET /v1/namespaces/{ns}/hint_cache_warm` returns 202 `ACCEPTED` | §10 | api.py:warm, warm.py | f:hint_cache_warm; t:test_warm_hint.py | verified | Answers at once and takes no query slot. A background thread then loads the vector columns that queries scan and reads the index of the namespace into the OS page cache; it reads no document. Hints for a namespace that is waiting, being warmed, or was warmed within 5 seconds start no other run. The message is the same in every case. |
| `POST /v1/namespaces/{ns}/_debug/recall` (and legacy `GET` with `num`/`top_k` query parameters) | §11 | api.py:evaluate_recall, evaluate_recall_legacy, recall.py:validate/evaluate | f:debug_recall; t:test_contract.py::test_async_recall_and_polling; t:test_request_limits.py::test_legacy_sdk_recall_uses_get_with_query_parameters; t:test_request_limits.py::test_recall_rejects_unknown_and_oversized_requests_before_storing | verified | Since 851e6fd: the GET form used by SDK 0.1.x exists (not re-run against a real 0.1.x client); unknown body keys, `top_k` over 10,000, `num * top_k` over `REEF_RECALL_MAX_ROWS` (10,000) and results over `REEF_RECALL_MAX_RESULT_BYTES` (4 MiB) return 400; at most `REEF_MAX_PENDING_RECALLS` (4) asynchronous recalls per namespace, then 429. Ground truth reads the vector index if the namespace has one, otherwise every document. |
| `POST /v2/namespaces/{ns}/async` (startCopyFrom) returns 202, `token` and `Location` | §0, §1 | api.py:start_copy, operations.py:enqueue/run | f:async_copy, f:async_copy_failure | verified | |
| `GET /v1/namespaces/{ns}/operations/{token}` poll | §0, §1 | api.py:poll, operations.py:unpack | f:async_copy; t:test_operation_fixes.py::test_poll_expires_old_results, t:test_warm_hint.py::test_a_running_copy_reports_its_percentage | verified | `progress_percent` is reported by a running copy, not by a queued one or by a recall. |
| `GET /healthz` (Reef-only) | n/a | api.py:health, HealthProbe | t:test_api.py::test_auth_compression_and_validation; t:test_request_limits.py::test_healthz_answers_when_request_thread_pool_is_exhausted, t:test_request_limits.py::test_healthz_reports_write_lock_and_caches | verified | Not part of the turbopuffer API. Since 851e6fd it runs off the request thread pool, caches its result for 1 s, returns 503 when a read fails and reports write-lock availability in the `x-reef-writable: true|false` header (status stays 200 when only writes are blocked). |
| Unknown route returns a JSON error | §1 | FastAPI default | f:raw_unknown_route | partial | Body is FastAPI's `{"detail":"Not Found"}`, not `{"status":"error",...}`. The fixture compares only the status. A wrong method and an unexpected error have the same other body. |

## 2. SDK wire quirks (§0.1)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| Unknown query parameters such as `?stainless_overload=x` are ignored | §0.1.1 | FastAPI routing | f:raw_unknown_params | verified | |
| Nested `branch_from_namespace: {"source_namespace"}` | §0.1.2 | store.py:Store.copy | f:m7_branch | verified | |
| Nested `copy_from_namespace: {source_namespace, dest_encryption}` | §0.1.2 | store.py:normalize_copy | f:copy_object; t:test_storage_edges.py::test_sdk_copy_configuration_accepts_nested_destination_encryption | verified | `source_api_key` is accepted if it is a key of this server, and `source_region` if it is the configured region; see area 7. |
| `Prefer: respond-async` on a copy returns 202, `Preference-Applied` and `Location` | §0.1.3, §1 | api.py:write | f:async_prefer_copy | verified | |
| `Prefer: respond-async` on an ordinary write is answered synchronously | §0.1.3 | api.py:write | f:async_prefer_write | verified | |
| Dense vectors as base64 little-endian f32 on write | §0.1.4, §3 | schema.py:_vector_values/_decode | f:m7_i8 (base64 write); every SDK fixture write (the SDK base64-encodes float vectors) | verified | |
| `upsert_columns.vector` as one concatenated base64 string | §3 (spec `Columns.vector`) | writes.py:_documents | t:test_local_extensions.py | verified | Packed little-endian float32 is a local interpretation of the SDK type. Hosted behavior unconfirmed. |
| Gzip request bodies (`Content-Encoding: gzip`) | §0.1.5, §1 | api.py:parse_body, body_limits | f:raw_gzip; t:test_api.py::test_auth_compression_and_validation; t:test_request_limits.py::test_query_route_rejects_amplified_gzip_bodies_before_parsing | verified | Decompressed size capped at 512 MB for writes (`REEF_MAX_WRITE_BODY_BYTES`). Since 851e6fd other routes allow 4 MiB (`REEF_MAX_QUERY_BODY_BYTES`) and 100,000 JSON arrays and objects (`REEF_MAX_QUERY_JSON_CONTAINERS`), checked before parsing. A body over a byte limit returns 400, or 413 as in the reference under `REEF_REFERENCE_STATUS=1`. |
| Gzip responses (`Accept-Encoding: gzip`) | §0.1.5, §1 | api.py:create_app (GZipMiddleware, minimum 1024 bytes) | t:test_compat_coverage.py::test_large_query_response_is_gzip_compressed_when_accepted | verified | probe: a 200-row query returned `content-encoding: gzip`. |
| Retry headers on 429 (`retry-after-ms`, `Retry-After`, `x-should-retry`) | §0.1.6 | api.py:backpressure | sdk-retry 4/4 (compat/src/compat/sdk_retry.py) | verified | |
| SDK telemetry and `X-Stainless-*` headers ignored | §0.1.7 | not read | every SDK fixture | verified | |

## 3. Authentication, errors and async operations (§1)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| Bearer authentication; 401 on a bad key | §1 | api.py:authorize, access.py:authenticate | t:test_api.py::test_auth_compression_and_validation | verified | Keys are static service keys (`REEF_API_KEY`, `REEF_READ_KEY`, `REEF_ACCESS_FILE`). There is no `tpuf_` format and no per-org storage. |
| Key roles admin / read / write / list; listing needs list or admin | §1, §8 | access.py:Grant.authorize, Grant.check_reads_in_write | t:test_contract.py::test_grants; t:test_reference_parity.py::test_roles_follow_the_reference_table; t:test_api.py::test_reader_key_cannot_mutate_including_reserved_names; t:test_review2_semantics.py::test_write_only_grant_cannot_inspect_documents_through_writes | verified | Grants can also be scoped to a namespace name prefix, which is a Reef extension. Since 16b0e2a a grant without `read` gets 403 for write conditions, filter writes (`delete_by_filter`, `patch_by_filter`) and `return_affected_ids`; the reference defines no write-only semantics, so this is Reef's rule. `rows_affected` still reveals whether given ids exist. |
| Error body `{"status":"error","error":...}` | §1 | api.py:error | t:test_contract.py::test_error_shape_and_performance; t:test_reference_parity.py::test_errors_link_to_the_published_documentation | verified | `help_url` is present only with `REEF_HELP_URL` set. Error message text differs from the hosted service. Fixtures compare only status and category. |
| 400 for invalid requests | §1 | api.py:invalid | f:error_dimensions, f:error_mixed_ids, f:error_limit | verified | |
| 404 for a missing namespace | §1 | store.py:Missing, api.py:invalid | f:error_missing | verified | |
| 422 for an unknown filter operator | §1 | filters.py:UnknownOperator | f:error_filter; t:test_reference_parity.py::test_a_query_with_rank_by_and_order_by_is_refused | verified | Also for a query with both `rank_by` and `order_by`. |
| 415 for a non-JSON content type | not in reference | api.py:authorize | f:raw_content_type | verified | |
| Invalid JSON returns 400 | §1 | api.py:parse_body | f:raw_invalid_json | verified | |
| 409 while an index is building | §1, §3 | none | none | missing | While an index for a schema change is built, Reef answers from the old index or by a scan instead of refusing. probe: enabling `regex` on an existing attribute followed by a `Regex` query returned 200 immediately. |
| 429 write backpressure | §1, §4.1, §12 | store.py:Store.window, Backpressure | sdk-retry 4/4; t:test_models.py::test_deterministic_write_window | partial | Triggered by a per-namespace bytes-per-second window (`REEF_WRITE_BYTES_PER_SECOND`, off by default), not by 2 GB of unindexed data. |
| 429 when the query budget is exhausted | [limits](https://turbopuffer.com/docs/limits.md) | admission.py:QueryGate, QueryLimit, slots; store.py:Store.admit_query | t:test_admission.py; t:test_request_limits.py::test_global_query_cap_across_namespaces_keeps_writes_and_health, t:test_request_limits.py::test_pinned_namespace_burst_is_bounded_and_gets_429, t:test_request_limits.py::test_legacy_full_namespace_reads_share_the_global_query_cap; t:test_review2_semantics.py::test_multi_query_enforces_combined_slot_limit | verified | Per namespace: 16 slots, kNN costs two, a multi-query costing more than 16 returns 400. Aggregates cost one slot. Waiting requests of a namespace are admitted in order of arrival. Per process (since 851e6fd): at most `REEF_MAX_CONCURRENT_QUERIES` (8) executing and `REEF_MAX_QUEUED_QUERIES` (16) waiting; when the queue is full the 429 is immediate, otherwise a query waits up to 0.8 s at its namespace's gate and up to 0.8 s for an executing slot. Pinned namespaces skip the per-namespace gate but not the process cap. Legacy `GET`/`HEAD` namespace reads are admitted with weight 1. `hint_cache_warm` is not admitted: it takes no slot and never gets this 429. A query that calls a model provider holds no slot while it waits; a second limit of the same size covers it. The 429 carries `Retry-After: 1`, `retry-after-ms` (800 to 1,200) and `x-should-retry: true`. |
| 507 for SQLite full disk, 503 when storage is unavailable or a query exceeds its time limit; 502 when a model provider fails, 504 when it does not answer in time | not in reference | api.py:unavailable, unavailable_model, QueryTimeout handler; deadline.py | t:test_write_path.py::test_http_embedding_errors; t:test_review2_semantics.py::test_query_timeout_returns_503, t:test_review2_semantics.py::test_query_deadline_stops_a_slow_filter_scan; t:test_cancellation.py; t:test_provider.py; t:test_query_validation.py::test_storage_failures_say_whether_to_retry; t:test_reference_parity.py::test_reference_status_codes_are_a_setting | verified | The reference answers a timed-out query with 408, as Reef does under `REEF_REFERENCE_STATUS=1`. Queries run under `REEF_QUERY_TIMEOUT_SECONDS` (default 30, 0 disables) and return 503 `{"status":"error",...}` when it passes. The time starts at arrival for `/v2` queries and after admission for `/v1` queries, recall and `explain_query`. 503 also ends a query over `REEF_QUERY_MEMORY_BYTES` (off by default). Row loops check it every 16 rows or calls, and a running SQLite statement of an indexed or on-demand query is interrupted; one numpy call is not. A query also stops when its client disconnects; the server then records 499, which nobody receives. Writes have no deadline; a write waits at most `REEF_WRITE_WAIT_SECONDS` (15) for other writes, then gets 503. Storage errors are logged with route and namespace since 851e6fd. |
| Async operation document (`status`, `start_time`, `finish_time`, exactly one of `success`/`error`) | §1 | operations.py | f:async_copy, f:async_copy_failure (harness checks the shape) | verified | |
| Async results retained 1 hour, then 404 | §1, §12 | api.py:poll, operations.py:cleanup | t:test_operation_fixes.py::test_poll_expires_old_results | verified | |
| `Prefer: respond-async` for recall | §1, §11 | api.py:evaluate_recall, operations.py:schedule_recall | t:test_contract.py::test_async_recall_and_polling | verified | |

## 4. IDs and attribute types (§3)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `uint` IDs | §3 | schema.py:normalize_id | f:write_upsert_rows and most fixtures | verified | |
| String IDs (max 64 bytes) | §3 | schema.py:normalize_id | f:type_string_id | verified | probe: a 65-byte ID returns `400 id must fit in 64 bytes`. |
| UUID IDs | §3 | schema.py:normalize_id | f:type_uuid_id; t:test_review_fixes.py::test_duplicate_uuid_spellings_are_rejected | verified | |
| Mixed ID types rejected | §3 | schema.py:normalize_id | f:error_mixed_ids | verified | |
| `string`, `int`, `uint`, `float`, `bool` | §3 | schema.py:_scalar/_inferred | f:types_roundtrip, f:type_scalars | verified | |
| `uuid` attribute | §3 | schema.py:_scalar | f:types_roundtrip | verified | |
| `datetime` (date-only and offset input, ms comparisons) | §3, §14 | schema.py:_scalar, filters.py:_datetime | f:types_roundtrip; t:test_filters.py::test_glob_and_datetime | verified | Output format is `2026-01-02T04:00:00.000000000Z` (UTC, nanosecond digits). The format matched the fixture. |
| `bytes` (base64 in JSON) | §3 | schema.py:_scalar | f:types_roundtrip; t:test_schema.py::test_typed_values_and_limits | verified | |
| Array types `[]string`, `[]int`, `[]uint`, `[]float`, `[]uuid`, `[]datetime`, `[]bool` | §3 | schema.py:_normalize_value | f:types_roundtrip | verified | |
| `[N]f32` dense vectors (`vector` inferred) | §3 | schema.py:_dense_vector | f:ann, f:knn | verified | |
| `[N]f16` dense vectors | §3 | schema.py:_precision | f:types_roundtrip (`half`); t:test_schema.py::test_vectors_decode_and_validate_precision_and_dimensions | verified | |
| `[N]i8` dense vectors | §3 | schema.py:_precision | f:m7_i8; t:test_search_properties.py::test_i8_query_can_reuse_base64_result_vector | verified | The fixture runs with `REEF_LEGACY_I8=1`, so its base64 output is signed bytes. Default output is f32 base64, covered by unit tests only. |
| `[][N]f32` late-interaction vector arrays | §3 | schema.py, ranking.py:_late_interaction | f:m7_multivector (Reef-side assertions; the oracle account was gated); t:test_search_properties.py::test_random_late_interaction_matches_minimum_per_query_token | verified | A private beta in turbopuffer, so no hosted results exist to compare against. |
| `{}f16` sparse vectors | §3 | schema.py, ranking.py:_score (SparseKNN) | f:m7_sparse; t:test_ranking.py::test_sparse_dot | verified | |
| New attribute reads as null for existing documents | §3 | query.py | f:write_upsert_rows (`after` rows) | verified | |
| Column vector JSON arrays or base64 strings for every dense vector attribute | §3 | schema.py:_vector_values | f:m7_i8; t:test_ranking.py::test_base64_and_shape | verified | |

## 5. Schema options and schema changes (§3)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `filterable` (default true; false when an FTS or pattern index is set) | §3 | schema.py:merge_schema | f:schema, f:m7_schema; t:test_schema.py::test_schema_updates_keep_type_and_filterability; t:test_schema_sent_back.py::test_the_schema_of_an_id_can_be_sent_back | verified | `id` is always filterable, also with a full-text or pattern index. |
| `regex` | §3 | schema.py, filters.py:_regex | f:m7_regex_glob; t:test_filters.py::test_regex | partial | Uses `google-re2`, not Rust `regex`. Builds a trigram index; patterns without three literal characters in a row test every document. |
| `glob` (and `Glob` on `filterable` for back-compat) | §3, §13 | filters.py:_glob_regex | f:m7_regex_glob (`scan` attribute) | verified | Builds a trigram index. Without the option, a pattern that begins with literal text reads that range of the attribute index, and others read every document. t:test_r3b_grams.py |
| `fuzzy` | §3 | filters.py:_fuzzy_test, grams.py | f:m7_fuzzy; t:test_r3b_grams.py | verified | Builds a trigram index, the same one as `regex` and `glob`. |
| `full_text_search: true` | §3 | schema.py:_full_text | f:bm25_single and the default setup of every fixture | verified | |
| Tokenizers `word_v4`, `word_v3` | §3 | text.py | f:bm25_* (default `word_v4`); t:test_schema_limits.py::test_tokenizer_options_round_trip_through_metadata | verified | Unicode segmentation comes from the Python `regex` module, so edge cases can differ (README). |
| Tokenizers `word_v2`, `word_v1`, `word_v0` | §3 | text.py | t:test_schema_limits.py::test_tokenizer_options_round_trip_through_metadata | verified | Only option round-trip is tested; tokenization differences between versions are not compared with hosted output. |
| Tokenizer `whitespace` | §3 | text.py | t:test_schema_limits.py::test_tokenizer_options_round_trip_through_metadata | verified | Only option round-trip is tested. |
| Tokenizers `smartcn`, `kuromoji`, `nori` | §3 | cjk.py:dictionary_tokens | t:test_text_rules.py::test_a_part_of_a_compound_word_is_found; t:test_text_rules.py::test_a_phrase_follows_the_text_through_compound_words | partial | Local dictionaries approximate the hosted analyzers (README), whose output was not compared. A Chinese or Japanese compound is indexed as a whole and by its parts: the shorter dictionary words in it, or what the length penalty of Kuromoji's search mode gives. Whole and parts count for the length of a document. A phrase may begin and end inside a compound but skips nothing in it. |
| Tokenizer `pre_tokenized_array` | §3 | text.py | t:test_ranking.py::test_pre_tokenized_and_ascii_folding; t:test_filter_properties.py::test_phrase_filter_supports_consecutive_custom_tokens | verified | |
| `case_sensitive` | §3 | text.py | t:test_schema_limits.py::test_pre_tokenized_array_metadata_requires_case_sensitive_array; t:test_filters.py::test_fuzzy | verified | |
| `language` (18 languages) | §3 | text.py:_stemmer (snowballstemmer) | t:test_compat_coverage.py::test_language_specific_stemming_and_switch | verified | English, French and Dutch stemming tested directly. No claim of identical analyzer output across all languages. Dutch uses the newer Snowball algorithm twice, so that `fiets` finds `fietsen`; the older algorithm of the vendor's published analyzer joins other forms, such as `verhelderd` and `verhelderde`, but not `huis` and `huizen`. |
| `stemming` | §3 | text.py | t:test_compat_coverage.py::test_language_specific_stemming_and_switch | verified | probe: with english stemming, BM25 `run fox` matched `Running foxes` (`$dist 1.22`). |
| `remove_stopwords`, rejected for unsupported languages | §3 | text.py, stopwords.py | t:test_compat_coverage.py::test_stopword_configuration_changes_matching; t:test_text_rules.py::test_stopwords_are_those_of_the_snowball_lists | verified | English matching with removal on and off. Unsupported Greek configuration covered by test_schema_limits.py. The 12 other languages use the Snowball lists. |
| `ascii_folding` | §3 | text.py, ascii_folding.py | t:test_ranking.py::test_pre_tokenized_and_ascii_folding; t:test_text_rules.py::test_every_character_with_an_ascii_form_is_folded | verified | Every character that Lucene's ASCIIFoldingFilter folds, and those whose Unicode compatibility form is ASCII. |
| `max_token_length` (1..254) | §3 | schema.py:_full_text | t:test_schema_properties.py::test_typed_rows_roundtrip_through_json_and_metadata | verified | |
| `k1`, `b` | §3 | schema.py:_full_text, ranking.py:_bm25 | t:test_schema.py::test_schema_updates_keep_type_and_filterability; t:test_oracle.py | verified | |
| `k3` | §3 | schema.py:_full_text, ranking.py:_bm25 | t:test_compat_coverage.py::test_bm25_repeated_term_weight_uses_configured_k3 | verified | Two coefficients checked against the independent BM25 oracle. |
| `ann: true` / `{"distance_metric"}` | §3 | schema.py:_canonical_ann | f:m7_schema; t:test_review_fixes.py::test_dict_ann_accepts_true_later; t:test_schema_sent_back.py::test_an_empty_ann_object_means_ann_true | verified | An empty object means `true`. |
| `ann.late_interaction` | §3 | schema.py | f:m7_multivector | partial | There is no index behind it. `ANN` is an exact scan whose time grows with the namespace. |
| `sparse_knn: {"distance_metric":"dot_product"}` | §3 | schema.py | f:m7_sparse, f:m7_schema | partial | A ranking that is one `SparseKNN` uses an index (sparse_index.py, t:test_r3a_sparse_index.py). So does a formula that contains one (t:test_formula_columns.py). |
| `embed` (string, object, null) | §3 | schema.py:_embedding_config | models 7/7; t:test_schema_properties.py::test_embedding_defaults_target_validation_and_removal; t:test_r1b_embedding_target.py | partial | Only local or operator-configured models, and `i8` embeddings are refused. `attribute` may name a new vector attribute in the write that creates the namespace; in an existing namespace it must exist (`400 Embedding target vec must be an existing vector attribute`). |
| `{"drop": true}` | §3 | schema.py:merge_schema | t:test_api.py::test_pin_and_schema_changes; t:test_schema.py::test_schema_updates_keep_type_and_filterability | verified | |
| Changing an attribute's type is an error | §3 | schema.py:merge_schema | t:test_schema.py::test_schema_updates_keep_type_and_filterability | verified | |
| Online enable of `filterable` / FTS / `regex` / `glob` / `fuzzy` | §3 | schema.py:merge_schema, builder.py:run_sets | t:test_schema.py::test_schema_updates_keep_type_and_filterability; t:test_text_rebuild.py | verified | Applies immediately, without a 409. The index entries of the attribute are built in the background, and queries that need them scan until then. |
| Change of the options of an existing FTS attribute | §3 | builder.py:run_sets, index_meta.py:effective | t:test_text_rebuild.py::test_the_old_options_keep_serving_until_the_switch; t:test_schema_sent_back.py::test_a_schema_sent_back_starts_no_index_build | verified | A setting that stands for the same options, such as the full form that Reef returned, starts no build. As documented, the old options serve queries until the new entries are built; the schema shows the new ones and `index.status` is `updating`. A namespace of up to 20 documents, an encrypted one and every one under `REEF_INDEX=0` switches at once. Filters of writes follow the new options at once. |
| Schema-only write on an existing namespace | §3 | store.py:Store.write | t:test_api.py::test_pin_and_schema_changes | verified | |
| Vector columns fixed at creation | §3 | schema.py | t:test_write_contract.py::test_vector_columns_are_fixed_and_initial_rows_require_vectors | verified | |
| Metadata echoes the full schema form | §3, §7.1 | schema.py:public_schema | f:metadata, f:m7_schema; t:test_schema.py::test_schema_metadata_rendering | verified | |

## 6. Write request fields and semantics (§4)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `upsert_rows` | §4.1 | writes.py:apply | f:write_upsert_rows | verified | |
| `upsert_columns` (null for a missing value) | §4.1 | writes.py:_documents | f:write_upsert_columns; t:test_writes.py::test_column_upsert_and_patch | verified | |
| `patch_rows` (missing IDs ignored) | §4.1 | writes.py:apply | f:write_patch_rows | verified | |
| `patch_columns` | §4.1 | writes.py:apply | f:write_patch_columns | verified | |
| Vectors cannot be patched | §4.1 | writes.py:_validate_patch | t:test_compat_coverage.py::test_dense_vector_patch_is_rejected_without_committing | verified | probe: `400 cannot patch vector attribute 'vector'`. |
| `deletes` | §4.1 | writes.py:apply | f:write_deletes | verified | |
| `upsert_condition` with `$ref_new` | §4.1 | writes.py:condition_allows | f:write_upsert_condition; t:test_api.py::test_concurrent_conditional_writes | verified | |
| `patch_condition` | §4.1 | writes.py | f:write_patch_condition | verified | |
| `delete_condition` | §4.1 | writes.py | f:write_delete_condition | verified | |
| `delete_by_filter` | §4.1 | writes.py:filter_ids | f:write_delete_by_filter | verified | |
| `delete_by_filter_allow_partial`, `rows_remaining`, limit of 5M | §4.1, §12 | writes.py:FILTER_LIMITS | t:test_writes.py::test_partial_filter_writes | verified | |
| `patch_by_filter` | §4.1 | writes.py, store.py:Store._evaluate_filters | f:write_patch_by_filter; t:test_filter_write_phases.py | verified | Read Committed, as the reference documents: documents are found on a snapshot and the filter is checked again on them under the write lock. A document that another write makes match in between is left for the next request. |
| `patch_by_filter_allow_partial`, limit of 50k | §4.1, §12 | writes.py:FILTER_LIMITS | t:test_writes.py::test_partial_filter_writes | verified | |
| `return_affected_ids` | §4.1, §4.2 | writes.py | t:test_writes.py::test_conditional_writes; t:test_review2_semantics.py::test_write_only_grant_cannot_inspect_documents_through_writes | verified | Requires `read` as well as `write` on a scoped grant (16b0e2a). |
| `distance_metric` (`cosine_distance`, `euclidean_squared`), required for vectors | §4.1 | store.py:Store.merged_schema | f:ann; t:test_ranking.py::test_exact_metrics_and_zero_distance | verified | |
| `schema` on any write | §4.1 | store.py:Store.write | f:type_scalars | verified | |
| `create_namespace` true / false | §4.1 | store.py:Store.write | t:test_storage_edges.py::test_copy_preserves_empty_destination_layout_unless_overridden | verified | probe: `true` without an `id` type returns 400; `false` on a missing namespace returns 404. |
| `sharding.num_shards` 1..256 | §4.1, §12 | layout.py | t:test_layout.py::test_shards_match_full_scan_and_copy; t:test_r1a_layout_and_schema.py | verified | Local hash partitions in one SQLite file. probe: 257 returns `400 num_shards must be between 1 and 256`. A later write may send the same value again; another one returns 400. |
| `encryption` customer-managed | §4.1 | layout.py | t:test_layout.py::test_ciphertext_integrity_branch_rekey_and_wrong_key | partial | AES-256-GCM with keys from `REEF_KEYS_FILE`, no KMS. `encryption_context` is rejected: only `{"mode","key_name"}` is accepted (layout.py). |
| `encryption: {"mode":"default"}` | §4.1 | layout.py | t:test_storage_edges.py::test_copy_preserves_empty_destination_layout_unless_overridden | partial | The mode is accepted, but the data is stored as plain text, where the documentation promises AES-256. A later write may send the same setting again; another one returns 400. |
| `disable_backpressure` | §4.1 | writes.py, store.py:Store.window | t:test_models.py::test_deterministic_write_window | verified | Bypasses Reef's bytes-per-second window. |
| Duplicate ID in one request returns 400 | §4.1 | writes.py:claim | t:test_review_fixes.py::test_duplicate_ids_in_one_write_are_rejected | verified | |
| Order: delete_by_filter, patch_by_filter, then the rest | §4.1, §14 | writes.py:apply | f:write_write_order; t:test_writes.py::test_filter_write_order | verified | |
| Atomic batch (all or nothing) | §4.1 | store.py (SQLite transaction) | t:test_api.py::test_database_full_reverts_the_entire_batch; t:test_simulation.py::test_sqlite_state_machine | verified | |
| Response `status`, `message`, `rows_affected`, `rows_upserted`/`patched`/`deleted` | §4.2 | writes.py | f:write_* | verified | |
| Response `billing` (`billable_logical_bytes_written`, `query`) | §4.2 | writes.py:logical_size | t:test_write_contract.py::test_patch_bills_changed_fields_and_unfiltered_values_get_discount | verified | Local byte estimates. Fixtures do not compare values. |
| Response `performance.server_total_ms`, `embedding_tokens`, `embedding_ms` | §4.2 | api.py:write, models.py:embed | models 7/7 (`embedding_tokens > 0`); t:test_provider.py::test_equal_texts_are_sent_once_and_placed_at_every_position | verified | With an external model, `embedding_tokens` is the provider's count for the texts actually sent: repeated and remembered texts add nothing. Reef adds `lock_wait_ms`. |
| Unknown write fields rejected | not specified | writes.py | t:test_writes.py::test_invalid_columns | verified | probe: `400 Empty request or unsupported write fields: ['bogus']`. |
| Read-only namespace rejects writes | §7.2 | store.py:Store.write | f:metadata_read_only | verified | |

## 7. Copy, branch and pinning (§4.3, §7)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `copy_from_namespace` as a string | §4.1 | store.py:Store.copy | f:copy_string | verified | Copies payloads within the same database. |
| `copy_from_namespace` as an object | §4.1 | store.py:normalize_copy | f:copy_object | verified | |
| Copy into a non-empty destination returns 400 | §4.3, §14 | store.py:Store.copy | t:test_api.py::test_restart_rollback_and_copy_on_write | verified | probe: `400 Destination namespace must be empty`. The reference message is `destination namespace already exists`. |
| Cross-org copy (`source_api_key`) | §4.1, §4.3 | access.py:Grant.check_sources | t:test_copy_credentials.py | partial | Separate local source credential with read permission across prefix scopes. No remote organization transfer. |
| Cross-region copy (`source_region`) | §4.1, §4.3 | access.py:Grant.check_sources | t:test_copy_credentials.py | missing | A matching local REEF_REGION is accepted. A different region is rejected. No cross-region transfer. |
| Copy inherits encryption / sharding / `read_only` unless overridden | §4.1 | store.py:Store.copy | t:test_storage_edges.py::test_copy_preserves_empty_destination_layout_unless_overridden | verified | |
| `branch_from_namespace` (string or object) | §4.1 | store.py:Store.copy, copying.py | f:m7_branch; t:test_copy_steps.py | partial | Branching copies document references, so it takes linear time, not constant time. Payloads are shared until they diverge. The documentation promises constant time. |
| Branch survives deletion of its parent | §4.3, §9 | store.py | f:m7_branch | verified | |
| Branch into a non-empty namespace fails | §4.3 | store.py:Store.copy | f:m7_branch (`nonempty_status`) | verified | |
| Metadata `branching: {"parent", "depth"}` | §7.1 | api.py:metadata | f:m7_branch | verified | |
| Branch does not inherit pinning | §4.1 | store.py | t:test_compat_coverage.py::test_branch_of_pinned_namespace_starts_unpinned | verified | probe: a branch of a pinned namespace has no `pinning` field in its metadata. |
| `pinning: {"replicas": n}` / `true` / `false` / `null` | §7.2 | readers.py:configure | t:test_pinning_status.py | partial | One to eight local worker slots and up to 256 pinned namespaces, read through the index when there is one. No independent machines. |

## 8. Query request fields (§5.1)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `rank_by` required unless `aggregate_by` is set | §5.1 | query.py:_single | t:test_query.py::test_invalid_queries; t:test_reference_parity.py::test_order_by_is_accepted_wherever_rank_by_is, t:test_reference_parity.py::test_order_by_answers_exactly_as_rank_by , t:test_documented_forms.py::test_a_query_without_a_ranking_is_ordered_by_id | partial | `order_by` is an alias (query.py:accept_order_by). With neither, Reef orders by `id` ascending (query.py:rank_by_id) where the documentation requires `rank_by`: the owner's decision of 2026-12-29. With both: `400 Specify exactly one of rank_by and aggregate_by`. |
| `top_k` / `limit` (int or `{"total"}`), max 10,000 | §5.1, §12 | query.py:_parse_limit | f:error_limit; t:test_query.py::test_invalid_queries; t:test_reference_parity.py::test_limit_0_agrees_with_the_scan | verified | 0 returns no rows. |
| `limit.per` diversification | §5.1 | query.py:_page | f:limit_per; t:test_query.py::test_projection_and_diversification | verified | |
| `offset` | §5.1, §5.7 | query.py:_page | f:offset | verified | |
| `limit + offset` < 10,000 | §5.1, §12 | query.py:_parse_limit | t:test_compat_coverage.py::test_query_limit_offset_is_exclusive_with_positive_offset | verified | With a positive offset the sum must be below 10,000. Standalone limit may be 10,000. |
| `filters` | §5.1, §6 | filters.py:compile_filter | f:filter_* | verified | |
| `include_attributes` as a list, `true` or `false`; default `id` only | §5.1, §14 | query.py:_project_attributes | f:include, every `include_attributes: True` fixture | verified | probe: an unknown name returns `400 Unknown attribute 'nope'`. |
| `exclude_attributes` (mutually exclusive with include) | §5.1 | query.py:_project_attributes | f:exclude | verified | |
| `compute_attributes` (max 256) | §5.1, §5.4 | query.py:_computed_attributes | f:m7_highlight; models_embed_write_and_query (`VectorDist`) | verified | probe: 257 fields returns 400. |
| `aggregate_by` (max 8) | §5.1, §5.3 | query.py:_aggregate_spec | f:aggregate_*; t:test_query.py::test_invalid_queries | verified | |
| `group_by` (max 10k groups returned) | §5.1, §5.3 | query.py:_group_aggregates | f:aggregate_group, t:test_compat_coverage.py::test_aggregation_offset_requires_group_by_and_pages_groups | verified | Current public aggregation examples permit omitted limits. |
| `rerank_by` model on a single query | §5.1 | models.py:_rerank_options | models_rerank_single | verified | Local lexical or operator-configured models only. |
| `distance_metric` on a query (legacy) | §5.1 | ranking.py:rank | t:test_compat_coverage.py::test_legacy_query_distance_metric_override | verified | probe: `euclidean_squared` on a cosine namespace returned `$dist 2.0`, so it overrides the namespace metric. |
| `vector_encoding` `float` / `base64` | §5.1 | query.py:_wire_value | f:base64; t:test_query.py::test_grouped_vector_encoding | verified | Under `REEF_LEGACY_I8=1`, i8 output is raw signed bytes. |
| Reading base64 `f16` and `i8` vectors with the SDK helpers `decode_vector` and `decodeVector` | §5.1 | query.py:_wire_value | Python SDK 3.5.1 and TypeScript SDK 2.16.0, 2026-12-25 ([report](docs/reports/r10/final/newest-sdks.md)) | partial | Reef sends float32 for every element type, as the public query documentation says. The SDKs' own comments say that the bytes have the vector's own type, so `decode_vector(value, "f16")` or `"i8"` returns wrong numbers from Reef without an error. Call the helper without a type. With `REEF_LEGACY_I8=1`, `"i8"` is right for `i8` vectors. Hosted behavior is unconfirmed. |
| `consistency.level: strong` | §5.1 | query.py:query | f:strong | verified | |
| `consistency.level: eventual` with `max_staleness_seconds` | §5.1, §12 | query.py:query | t:test_query_validation.py | partial | Validates 1 through 3600. The local committed snapshot is shared with strong reads. |
| Unknown query fields rejected | not specified | query.py:_single, _check_ranked_attributes | t:test_query.py::test_invalid_queries; t:test_review2_semantics.py::test_ranking_by_an_unknown_attribute_is_rejected | verified | probe: `400 Unsupported query option 'bogus'`. Since 16b0e2a ranking by an attribute or vector column that is not in the schema (`["nope","asc"]`, `["nope","ANN",v]`, `VectorDist`) also returns 400 instead of 200 with unsorted or empty rows. |
| Export by `["id","asc"]` and an `id Gt` cursor | §5.7 | query.py | f:export_page, f:export_full | verified | |

## 9. `rank_by` forms (§5.2)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `[attr, "ANN", vector]` | §5.2 | ranking.py:_dense, ann.py:select | f:ann, f:ann_recall | verified | By default, columns of at most 10,000 vectors and those that fit `REEF_VECTOR_CACHE_BYTES` are compared exactly. Others may probe IVF approximately, more of it for long pages and under filters. Explicit REEF_ANN_PROBES overrides automatic selection. See tests/test_recall_memory.py and [results](benchmarks/results/single-instance.md). |
| `[attr, "ANN", [[...],...]]` (multi-vector) | §5.2 | ranking.py:_late_interaction | f:m7_multivector | verified | |
| `[attr, "ANN", ["Embed", text, {model}]]` | §5.2 | models.py:_resolve | models_embed_write_and_query; t:test_review2_semantics.py::test_invalid_query_makes_no_provider_call, t:test_review2_semantics.py::test_provider_embeddings_are_capped_and_batched | verified | Since 16b0e2a the query is validated before any provider call, and an external model gets at most 16 distinct texts per query in one batched call (more returns 400). |
| `[attr, "kNN", vector]` | §5.2 | ranking.py:_dense | f:knn | verified | |
| `kNN` requires `filters` | §5.2 | api.py:payload | t:test_query_validation.py | partial | Set REEF_REQUIRE_KNN_FILTERS=1 for strict public requests. The default allows unfiltered exact searches. |
| `kNN` with Multi and Embed forms | §5.2 | ranking.py, models.py | t:test_search_properties.py::test_random_late_interaction_matches_minimum_per_query_token | verified | probe: `["text","kNN",["Embed","coral"]]` returns 200. |
| Query vector must match the column dimension | §5.2 | ranking.py:_dense | f:error_dimensions | verified | |
| `[attr, "SparseKNN", {...}]` (and inside `Sum`/`Max`/`Saturate`) | §5.2 | ranking.py:_score | f:m7_sparse | verified | |
| `[attr, "BM25", "text"]` | §5.2 | ranking.py:_bm25, text_index.py:select | f:bm25_single, f:bm25_multi; t:test_search_properties.py::test_random_bm25_matches_reference_with_statistics_before_filtering | verified | Corpus statistics cover the whole namespace (filters do not change them). With the text index they come from persisted postings and statistics; shapes the index cannot serve (see README) fall back to a scan that recomputes them. |
| `[attr, "BM25", ["tok", ...]]` (`pre_tokenized_array`) | §5.2 | ranking.py:_bm25 | t:test_ranking.py::test_pre_tokenized_and_ascii_folding | verified | |
| BM25 `last_as_prefix` (prefix match scores 1.0) | §5.2, §14 | ranking.py:_bm25 | f:bm25_prefix; t:test_ranking.py::test_bm25_prefix_and_corpus; t:test_text_and_date_answers.py | verified | If analysis drops the last word of the query, no word is a prefix. |
| `Sum` | §5.2 | ranking.py:_score | f:score_sum | verified | |
| `Max` | §5.2 | ranking.py:_score | f:score_max | verified | |
| `Product` (weight first or second; non-negative) | §5.2 | ranking.py:_score | f:score_product; t:test_oracle.py::test_product_accepts_weight_after_expression | verified | probe: a negative weight returns 400. |
| Filter used as a score (1 or 0) | §5.2 | ranking.py:_score | f:score_sum, f:score_max | verified | |
| `["Attribute", x]` | §5.2 | ranking.py:_score | f:score_attribute (wrapped in `Max`) | verified | |
| Signed `Attribute` must be wrapped in `Max`/`Saturate` | §5.2 | ranking.py:_score | t:test_query_validation.py; t:test_review2_semantics.py::test_max_requires_nonnegative_literal_to_protect_signed_attribute | verified | A [protective Max](https://turbopuffer.com/docs/fts.md) requires a nonnegative scalar alongside the signed attribute. |
| `Saturate` | §5.2 | ranking.py:_score | f:score_saturate; t:test_ranking.py::test_composite_boost | verified | |
| `Decay` | §5.2 | ranking.py:_score | f:score_decay | verified | |
| `Dist` on a numeric attribute | §5.2 | ranking.py:_distance | f:score_dist | verified | probe: a missing numeric value is treated as distance 0, so `Decay` gives it the highest score (1.0). The reference does not specify this case. |
| `Dist` on a datetime with an ISO origin and `"6h"` midpoint | §5.2 | ranking.py:_score | t:test_query_validation.py; t:test_text_and_date_answers.py | partial | The origin is cut to milliseconds. Missing dates use the Unix epoch. Hosted behavior unconfirmed. |
| Documents scoring 0 are dropped | §5.2, §14 | ranking.py:rank | f:score_sum, f:bm25_single | verified | |
| Order by attribute `asc` / `desc` | §5.2 | ranking.py:_attribute_sort | f:order_asc, f:order_desc | verified | |
| Multiple order keys | §5.2 | ranking.py:_attribute_sort | f:order_multiple | verified | |
| Nulls first in asc, last in desc; ties | §5.2, §14 | ranking.py:_attribute_sort | f:order_ties; t:test_oracle.py::test_attribute_order_puts_nulls_first_ascending | verified | |
| At most 8 order keys; array attributes not orderable | §5.2, §12 | ranking.py:_attribute_sort | t:test_query_validation.py | verified | Rejects arrays and a ninth key. |
| `$dist` omitted when ordering by attribute | §5.2, §5.6 | ranking.py:rank | f:order_asc | verified | |
| Full-text query length max 8,192 | §12 | ranking.py:_bm25_query | t:test_query_validation.py | verified | Counts BM25 query characters across input terms. |

## 10. Filters (§6)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `Eq` (and `Eq null` = missing) | §6.2 | filters.py:_prepare | f:filter_eq, f:filter_null; t:test_query_validation.py::test_filters_on_unknown_attributes_are_answered_with_a_warning | verified | An attribute the namespace does not have counts as null in every document, for every operator, and the status stays 200. `/v2` query responses then add `x-reef-warnings: unknown-attribute=<name>`: percent-encoded, at most five names, each cut at 128 bytes. The legacy `/v1` query, write conditions and filter writes have no warning. |
| `NotEq` (and `NotEq null` = present) | §6.2 | filters.py | f:filter_noteq, f:filter_not_null | verified | |
| `Eq` on an array value | §6.2 | filters.py:_equal | t:test_compat_coverage.py::test_array_equality_preserves_order_multiplicity_and_empty_arrays; t:test_r1a_empty_arrays.py | verified | probe: `["tags","Eq",["a"]]` matched only the row whose array is exactly `["a"]`; `Eq []` matched the empty array. That includes an empty array of an attribute without a type. |
| `In`, `NotIn` | §6.2 | filters.py | f:filter_in, f:filter_notin | verified | |
| `Contains`, `NotContains` | §6.2 | filters.py | f:filter_contains, f:filter_notcontains | verified | |
| `ContainsAny`, `NotContainsAny` | §6.2 | filters.py | f:filter_containsany, f:filter_notcontainsany | verified | |
| `Lt`, `Lte`, `Gt`, `Gte` (including the null rules) | §6.2, §14 | filters.py | f:filter_lt, f:filter_lte, f:filter_gt, f:filter_gte; t:test_filters.py::test_boolean_and_null_semantics | verified | |
| `AnyLt`, `AnyLte`, `AnyGt`, `AnyGte` | §6.2 | filters.py | f:filter_anylt, f:filter_anylte, f:filter_anygt, f:filter_anygte | verified | |
| `Glob`, `NotGlob` | §6.2 | filters.py:_glob_regex | f:filter_glob, f:filter_notglob, f:m7_regex_glob | partial | A translation to regular expressions, not Rust `globset`; `test_filter_properties` checks it against `fnmatch`. Nested `{...}` and POSIX classes such as `[[:digit:]]` work as in `globset`. A literal prefix, or with the option `glob`, `regex` or `fuzzy` three literal characters in a row, narrow the candidates. |
| `IGlob`, `NotIGlob` | §6.2 | filters.py:_glob_regex | f:filter_iglob, f:filter_notiglob; t:test_text_and_date_answers.py | verified | Case is ignored character by character, also inside ranges. |
| `Regex` (requires `regex: true`) | §6.2 | filters.py:_regex | f:m7_regex_glob; t:test_filters.py::test_regex | verified | probe: without `regex` returns `400 plain requires regex`. |
| `Fuzzy` with `max_edit_distance` and `case_sensitive` | §6.2 | filters.py:_fuzzy_test | f:m7_fuzzy, f:m7_fuzzy_invalid; t:test_filters.py::test_fuzzy_matches_dynamic_programming_reference | verified | Uses the trigram index of the attribute, except where its pieces are common to more than half of the documents. t:test_r3b_grams.py |
| `ContainsAllTokens` (and `last_as_prefix`) | §6.2 | filters.py:_token_test | f:filter_containsalltokens; t:test_filters.py::test_tokens; t:test_text_and_date_answers.py | verified | If analysis drops the last word of the query, no word is a prefix. |
| `ContainsAnyToken` (and `last_as_prefix`) | §6.2 | filters.py:_token_test | f:filter_containsanytoken; t:test_text_and_date_answers.py | verified | If analysis drops the last word of the query, no word is a prefix. |
| `ContainsTokenSequence` | §6.2 | filters.py:_token_test | f:filter_containstokensequence; t:test_filter_properties.py::test_phrase_filter_keeps_string_array_boundaries | verified | |
| `And`, `Or`, `Not` | §6.1 | filters.py:compile_filter | f:filter_and, f:filter_or, f:filter_not | verified | |
| Filter on `id` | §6.1 | filters.py | f:export_page | verified | |
| Datetime filter values as ISO strings | §6.1 | filters.py:_datetime | t:test_filters.py::test_glob_and_datetime | verified | |
| `$ref_new` in write conditions; rejected in query filters | §4.1, §6.1 | filters.py:compile_filter | t:test_filter_properties.py::test_query_filter_cannot_reference_new_write_values | verified | |
| Token and pattern operators need the matching index | §6.2 | filters.py | t:test_schema_limits.py::test_text_filter_indexes_require_the_supported_types | verified | |
| Legacy object filter `{"attr": [["Eq", v]]}` | §6.2, §13 | legacy.py:filters | f:legacy_object_filter | verified | |

## 11. Aggregations, computed attributes and highlighting (§5.3, §5.4)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `["Count"]` | §5.3 | query.py:_aggregates | f:aggregate_count | verified | |
| `["Sum", attr]` | §5.3 | query.py:_aggregates | f:aggregate_sum; t:test_review2_semantics.py::test_integer_sum_is_range_checked | verified | Since 16b0e2a an integer `Sum` outside the 64-bit range of its type returns 400. |
| `["Min", attr]`, `["Max", attr]` (any scalar except bytes) | §5.3 | query.py:_aggregates | f:aggregate_min, f:aggregate_max | verified | probe: `Min` on a string returned `"lazy dog"`. |
| Deprecated `["Count", attr]` | §5.3, §13 | query.py:_aggregates | t:test_aggregate_expr.py | verified | Counts non-null values. |
| `group_by` attribute list | §5.3 | query.py:_group_aggregates | f:aggregate_group | verified | |
| `group_by` with `ForEachUnique` | §5.3 | query.py:_group_fields | f:aggregate_foreachunique; t:test_query.py::test_group_array_deduplicates | verified | |
| `offset` with aggregations | §5.1 | query.py | t:test_compat_coverage.py::test_aggregation_offset_requires_group_by_and_pages_groups | verified | Grouped pagination is supported and ungrouped offset is rejected per current query docs. |
| `["attr","VectorDist", vector]` computed attribute | §5.4 | query.py:_computed_attributes | models_embed_write_and_query (with `Embed`) | verified | probe: plain-vector form returns 200. |
| Rank expression as a computed attribute (for example BM25) | §5.4 | query.py:_computed_attributes | t:test_compat_coverage.py::test_computed_bm25_scoring_uses_global_corpus | verified | probe: `{"b":["t","BM25","fox"]}` returned `0.693...`. |
| `Highlight`: `fragment_by` word / sentence / paragraph / none | §5.4 | highlight.py | f:m7_highlight; t:test_text_rules.py::test_word_fragments_are_the_words_of_the_analyzer | verified | Words are those of the attribute's tokenizer. A match range inside a compound covers the part that matched. |
| `Highlight`: `include_offsets` utf-8 / utf-16 / codepoints | §5.4 | highlight.py | f:m7_highlight; t:test_query.py::test_highlight_utf16 | verified | |
| `Highlight`: `fragment_limit` (max 1024) | §5.4, §12 | highlight.py | f:m7_highlight | verified | probe: 1025 returns 400. |
| `Highlight`: `rank_fragments_by` with `$fragment` | §5.4 | highlight.py | f:m7_highlight; t:test_query.py::test_highlight_ranks_fragments_by_composite_score | verified | |
| `Highlight` on `[]string` (`array_index`) and for Fuzzy | §5.4 | highlight.py | f:m7_highlight; t:test_query.py::test_highlight_fuzzy_match_ranges_are_substrings | verified | |

## 12. Multi-query and fusion (§5.5)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| Up to 16 subqueries on one snapshot | §5.5 | query.py:query, readers.py | f:multi_query; t:test_query.py::test_invalid_queries; t:test_review2_semantics.py::test_multi_query_enforces_combined_slot_limit | verified | probe: 17 returns 400. The [combined slot limit](https://turbopuffer.com/docs/limits.md) also applies. Eight kNN queries use all 16 slots. |
| `["RRF"]` with defaults | §5.5 | query.py:_fuse | f:multi_rrf | verified | |
| `["RRF", {"rank_constant", "weights"}]` | §5.5 | query.py:_fuse | t:test_oracle.py::test_oracle_aggregates_and_fusion_match_recorded_turbopuffer; t:test_fusion_order.py::test_equal_scores_from_other_ranks_are_in_the_order_of_the_ids | verified | Reef orders rows by the exact sum, then by ascending ID; `$dist` is that sum rounded to a float. How turbopuffer orders such ties was not compared. |
| RRF requires 2 or more ranked subqueries | §5.5 | query.py:_fuse | t:test_query.py::test_multi_query_and_fusion_shapes | verified | probe: one subquery returns `400 RRF requires at least two ranked subqueries`. |
| Model `rerank_by` across subqueries (deduplicated) with root `limit`/`offset` | §5.5 | models.py:_rerank_options | models_rerank_multi_query | verified | |
| Root-only `vector_encoding` and `consistency` | §5.5 | query.py:query | t:test_query.py::test_multi_query_and_fusion_shapes | verified | |

## 13. Query response (§5.6)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| Flat `rows` with `id`, attributes, computed attributes and `$dist` | §5.6 | query.py | f:filter_*, f:ann | verified | |
| `aggregations` / `aggregation_groups` | §5.6 | query.py | f:aggregate_* | verified | |
| `results` for multi-query | §5.6 | query.py | f:multi_query | verified | |
| Required `performance` fields (`cache_hit_ratio`, `cache_temperature`, `server_total_ms`, `query_execution_ms`, `exhaustive_search_count`, `approx_namespace_size`) | §5.6 | api.py:search | t:test_contract.py::test_error_shape_and_performance; the harness checks their types on every query | verified | Values are local: `cache_temperature` is only `hot` (pinned snapshot hit) or `cold`. |
| `performance.last_included_write_at` | §5.6 | api.py:search | harness type check | verified | |
| `performance.embedding_tokens` / `embedding_ms` on queries | §5.6 | models.py | models_embed_write_and_query; t:test_provider.py::test_a_query_text_is_embedded_once_for_three_namespaces | verified | Counts the texts actually sent to an external model, so it is 0 for a query text whose vector is remembered (`REEF_EMBED_CACHE_BYTES`). |
| `performance.reranking_tokens` / `reranking_ms` | §5.6 | models.py:_scores | t:test_local_extensions.py; t:test_review2_semantics.py::test_local_reranking_tokens_count_the_query_per_candidate | verified | Provider usage, local word counts or a byte-based estimate. Local counts follow §5.6 since 16b0e2a (query once per candidate plus candidate text; 0 without candidates). |
| `billing.billable_logical_bytes_queried` / `returned` | §5.6 | api.py:search | harness type check | verified | Local byte estimates. |

## 14. Namespace metadata, listing and recall details (§7, §8, §11)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `approx_row_count`, `approx_logical_bytes` | §7.1 | api.py:metadata | f:metadata (harness checks for non-negative integers) | verified | Exact counts. |
| `created_at`, `updated_at`, `last_write_at` | §7.1 | api.py:metadata, store.py | t:test_write_contract.py::test_conditional_skips_leave_schema_and_write_time_unchanged | verified | |
| `index` status | §7.1 | index.py:status | f:metadata; t:test_operability.py::test_healthz_answers_while_backfill_runs_and_queries_fall_back_to_scans | verified | `{"status":"updating","unindexed_bytes":...,"unindexed_rows":...}` while the namespace has no valid index, as after an upgrade or `DELETE .../index`; these are then the size and the document count of the whole namespace, because writes maintain a valid index in their own transaction. While entries for a schema change are built, they are the documents still without them and their share of the size. Encrypted namespaces, and every namespace under `REEF_INDEX=0`, have no index to wait for and report `up-to-date`. |
| `encryption` mode | §7.1 | api.py:metadata | f:metadata; t:test_layout.py::test_ciphertext_integrity_branch_rekey_and_wrong_key | partial | `default` means plain text on disk; only a customer-managed key encrypts. |
| `sharding` (only when sharded) | §7.1 | api.py:metadata | t:test_layout.py::test_shards_match_full_scan_and_copy | verified | |
| `read_only` (omitted when false) | §7.1 | api.py:metadata | f:metadata_read_only | verified | |
| `pinning` status object | §7.1 | readers.py:Readers.status | t:test_pinning_status.py | partial | Local worker capacity and its use at the moment of the request, which is `updated_at`. All workers are ready unless the encryption key of the namespace is unavailable. They count as ready before their cache is warm. |
| v1 metadata field names | §7.1 | api.py:metadata (`v1=True`) | t:test_api.py::test_legacy_and_pagination | partial | `/v1/.../metadata` uses `approx_num_rows`, `approx_size_bytes` and `{"sse": false}`, which the reference calls stale names. SDKs call `/v2` and are not affected. |
| Listing in lexicographic order | §8 | api.py:namespaces | f:list_pagination | verified | |
| Recall `num`, `top_k`, `filters` | §11 | recall.py:evaluate | f:debug_recall; t:test_contract.py::test_recall_detects_lost_candidate; t:test_documented_forms.py::test_recall_samples_a_column_of_any_name | partial | Samples `vector` if there is one, else the first vector column. `num` stops at 100. |
| Recall `rank_by` | §11 | recall.py:evaluate | t:test_compat_coverage.py::test_recall_rank_by_uses_named_vector_and_explicit_sample | partial | probe: `rank_by: ["vector","ANN",[1,0]]` with `num: 1` returned 200 with `avg_recall: 1.0`. A text to embed works too. Rankings without a vector return 400. |
| Recall `include_ground_truth` | §11 | recall.py:evaluate | t:test_contract.py::test_async_recall_and_polling | verified | |

## 15. Limits (§12)

Limits already listed in earlier tables (top_k, multi-query count, compute attributes, aggregate functions, order keys, fragments, shards, filter-write limits, FTS query length, concurrency) are not repeated here.

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| Max 8 vector columns | §3, §12 | schema.py:merge_schema | t:test_compat_coverage.py::test_namespace_supports_eight_vector_columns | verified | probe: 9 columns returns `400 A namespace can have at most 8 vector attributes`. |
| Max 4 embedded attributes | §12 | schema.py | t:test_compat_coverage.py::test_namespace_supports_four_embedding_sources | verified | probe: 5 returns `400 A namespace can have at most 4 embedded attributes`. |
| Dense dims max 10,752 | §12 | schema.py | t:test_schema_properties.py::test_typed_rows_roundtrip_through_json_and_metadata | verified | |
| Sparse dims max 4,096 per vector | §12 | schema.py | t:test_schema_properties.py::test_malformed_schema_raises_value_error_without_changing_original | verified | |
| Max 256 auto-embedded rows per write | §12 | models.py:auto_embed | models_embed_write_limit | verified | Configurable through `REEF_EMBED_MAX_BATCH_SIZE`. |
| Write request max 512 MB; other requests 4 MiB | §4, §12 | api.py:payload, body_limits | t:test_limits.py::test_body_parsed_off_event_loop; t:test_request_limits.py::test_query_route_rejects_amplified_gzip_bodies_before_parsing | verified | The cap on non-write requests (4 MiB decoded and 100,000 JSON containers since 851e6fd; 64 MiB before) is Reef's own; the reference does not give one. |
| Attribute value max 8 MiB; filterable value max 4 KiB | §12 | schema.py:_scalar | t:test_schema_limits.py::test_filterable_arrays_apply_element_and_total_byte_limits | verified | |
| Document max 64 MiB | §12 | schema.py:validate_row | t:test_schema_limits.py::test_document_limit_does_not_commit_inferred_attributes | verified | |
| Attribute name max 128 bytes, no leading `$` | §3, §12 | schema.py:_attribute_name | t:test_schema_properties.py::test_malformed_schema_raises_value_error_without_changing_original | verified | |
| Max 1,024 attribute names | §3, §12 | schema.py:merge_schema, validate_row | t:test_compat_coverage.py::test_namespace_and_row_support_1024_attribute_names | verified | probe: a row with 1,025 attributes returns `400 A document can have at most 1024 attributes`. |
| Namespace name `[A-Za-z0-9-_.]{1,128}` | §4, §12 | store.py:check_name | t:test_api.py::test_reader_key_cannot_mutate_including_reserved_names | verified | |
| Max aggregation groups 10k | §12 | query.py | t:test_limits.py::test_group_by_total_memberships_bounded | verified | Excess groups are truncated to 10,000 without an error (probe). |

## 16. Embeddings and reranking (§3, §5, §13)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| Automatic embedding on write (`embed` schema) | §3 | models.py:auto_embed | models_embed_write_and_query (local and HTTP provider runs) | verified | Built-in `local/hash-v1` is a hashed bag of words, not a neural model. |
| Query by `$embed_<attr>` alias and `include_attributes` of the generated vector | §3 | models.py:_resolve, schema.py:embedding_aliases | models_embed_write_and_query | verified | |
| Supplying the vector directly; patching an embedded source returns 400 | §3 | models.py, writes.py | models_embed_supplied_vectors | verified | |
| Unknown or hosted model names return 400 | §13 | models.py | f:m7_unsupported_models; models_embed_unknown_model | verified | probe: `voyage/voyage-4` returns `400 Unknown embedding model` unless an operator maps the name to a model of their own endpoint in `REEF_EMBED_MODELS`; the documented dimensions of the hosted model then apply. |
| Embedding dimension mismatch with a target column returns 400 | §3 | schema.py | models_embed_dimension_mismatch | verified | |
| External OpenAI-compatible embedding endpoint | §13 | models.py:_remote_embeddings | models 7/7 provider run; t:test_write_path.py::test_http_embedding_errors; t:test_provider.py | verified | Operator-configured (`REEF_EMBED_*`, `REEF_MODEL_*`). |
| Model reranking (`rerank_by` model) | §5.1 | models.py:_scores | models_rerank_single, models_rerank_multi_query | verified | Local `local/lexical-v1` or a Cohere-style endpoint (`REEF_RERANK_*`). |

## 17. Legacy v1 API (§13)

| Feature | Reference section | Implemented in | Evidence | Status | Known differences |
| --- | --- | --- | --- | --- | --- |
| `POST /v1/namespaces/{ns}` columnar upsert (`ids`, `vectors`, `attributes`) | §13 | legacy.py:translate | f:legacy_columns | verified | |
| `POST /v1/namespaces/{ns}` row upserts | §13 | legacy.py:translate | f:legacy_rows | verified | |
| Delete by upserting `vectors: null` | §13 | legacy.py:translate | f:legacy_deletes | verified | |
| v1 `delete_by_filter` | §13 | legacy.py | f:legacy_delete_filter | verified | |
| v1 `copy_from_namespace` | §13 | legacy.py | f:legacy_copy | verified | |
| `POST /v1/namespaces/{ns}/query` (nested `attributes`, `dist`) | §13 | legacy.py:search | f:legacy_query | verified | |
| `GET /v1/namespaces/{ns}` export with a cursor | §13 | legacy.py:export | f:legacy_export; t:test_request_limits.py::test_legacy_full_namespace_reads_share_the_global_query_cap | verified | Admitted under the query cap since 851e6fd. Each page still loads and sorts the whole namespace. |
| `HEAD /v1/namespaces/{ns}` metadata headers | §13 | legacy.py:head | f:legacy_head; t:test_request_limits.py::test_legacy_full_namespace_reads_share_the_global_query_cap | verified | Admitted under the query cap and no longer decodes the namespace (851e6fd). |
| `DELETE /v1/namespaces/{ns}` | §13 | api.py:delete | t:test_compat_coverage.py::test_legacy_delete_returns_lowercase_status_and_removes_namespace | verified | v1 returns lowercase ok. |
| `DELETE /v1/namespaces/{ns}/index` | §13 | api.py:delete_index | t:test_local_extensions.py | verified | Drops derived indexes only. Scan fallback until manual rebuild or startup backfill. |

## Not checked

* The `/v1/vectors/*` routes (deprecated in December 2024) do not exist in Reef and answer 404. This matrix has no row for them.
* Audit logs, the IP allow list and the MCP server of the documentation do not exist in Reef. This matrix has no rows for them; the [API map](docs/API-MAP.md) has.
* Behavior that depends on hosted infrastructure, such as regions, throughput figures, billing amounts, and maximum documents per namespace, is outside the scope of a single-host engine. This matrix has no rows for it.
* Tokenizer output, the CJK analyzers and the stemmers were compared with the analyzer that turbopuffer publishes, not with the hosted service. The [API map](docs/API-MAP.md#t-rows) lists the differences.
* `encryption` with keys from `REEF_KEYS_FILE` was probed and works. No cloud key service was used.
