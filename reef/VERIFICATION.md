# How to verify Reef

## What "formally verified" means here

The models are proven in Lean or checked exhaustively within stated bounds by the TLA+ model checker TLC, and the code is checked against the models on generated traces. This is not a machine-checked proof of the Python or TypeScript source.

So a theorem holds for the model in every case, or in every state of the listed bounds. For the code, the comparison is a test: it shows that the code and the model gave the same answers in the cases that were run. SQLite, Python, NumPy, the operating system and the disk are assumed to do what they document.

`python -m scripts.check_models` checks all of it; see [Formal models](#formal-models).

## Coverage of every module

The sizes are those of `scripts.check_models`. Files under `proofs/` are Lean, files under `tla/` are TLA+. "Tests" names what covers a module instead. "Model only" means that no script compares the model with the code.

| Module | What is formally modelled | How it is tied to the code | Not covered and why |
| --- | --- | --- | --- |
| `access.py` | `proofs/Access.lean`: by a table of the endpoints written by hand, a key without `write` or `admin` changes nothing, a key reaches only names that its grant lists or that start with one of its prefixes, the source of a copy must be readable, one more key never takes access away, a key without `read` gets no stored content. The first two assume that an endpoint changes only the namespace in its path | `refine_access`: 17,280 decisions, 3,024 HTTP requests to 12 servers, which also test that assumption | Timing of the key comparison, HTTP parsing. What counts and error texts tell a key without `read`: whether an ID exists, the type of an attribute. Reading the file again and the lookup by hash. Tests: `test_key_reload.py` |
| `admission.py` | `proofs/Admission.lean`, `proofs/ArrivalOrder.lean`, `tla/QueryAdmission.tla`: never more than the slots, every slot comes back, no lost wake-up, arrival order within an owner, a stopped query never starts, the owner with the fewest queries gets the next executing slot, one owner stays within its share while another has a query, a query whose wait is over starts late only in a spare slot | `check_refinement`: 2,187 schedules. `refine_admission_deadline`: 1,500 traces, every step. `ArrivalOrder.lean`: model only | Queries that call a model provider, which share nothing between owners. The benefit of the share, which is measured. Python's own locks. Tests: `test_admission.py`, `test_query_share.py` |
| `aggregate_expr.py` | `proofs/AggregateInt.lean`: results, bounds, nulls, signs and division of 64-bit integers | `check_refinement`: 1,248 cases | The parser, datetimes, casts and floating point. Tests: `test_aggregate_expr.py` |
| `ann.py` | `proofs/FirstPass.lean`: the rows kept by the bounds of a first pass contain the nearest ones with their ties. `tla/VectorCache.tla` covers the cached column that its exact scan reads, also that a column larger than the budget is probed (`LargerColumnsAreProbed`) | `refine_vector_cache` compares the vectors that such a scan sees | Floating point distances and the choice of clusters, whose answer is approximate by design. Tests: `test_differential.py`, `test_index.py`, `test_recall_memory.py`, `test_r3c_recall.py`, the recall benchmarks |
| `api.py` | Only parts: the table of 24 endpoints and what each may change or show (`Access.lean`), `run_query` (`QueryAdmission.tla`), the moment of an answer (`Durability.tla`) | `refine_access`, `refine_admission_deadline`, `refine_durability`, all through the real application | Routing, validation, encoding and compression of HTTP, which belong to FastAPI and Starlette or are plain plumbing. Tests: `test_api.py`, `test_contract.py`, `test_wire_fuzz.py`, the SDK comparison, the locked responses |
| `ascii_folding.py` | None | None | A table of characters, compared once with the output of Lucene 9.12.1. Tests: `test_text_rules.py` |
| `attributes.py` | `proofs/ReadPaths.lean`: filtering a superset of the matches gives the same answer, for any And, Or and Not | `check_refinement`: 20,000 filter traces | Which superset a single condition reads is an input of the model. That a value is stored in `attrs` or in `ordered`, never in both, is checked by `refine_worker_builder` for one attribute. Tests: `test_predicate.py`, `test_many_operands.py`, `test_differential.py` |
| `audit.py` | None | None | All of it: the lines, the rotation, the behaviour when the file cannot be written or renamed. Tests: `test_audit.py`, `test_audit_faults.py` |
| `backup.py` | None: the model of a plain backup is the identity | `refine_backup` compares plain backups with SQLite's own copy byte for byte | SQLite's backup function does the work. Tests: `test_index_maintenance.py`, `test_api.py` |
| `bodies.py` | `proofs/Bodies.lean`: both formats give the document back bit for bit, the billed size and the references computed from a whole body are right | `refine_bodies`: 3,003 documents, 3,000 odd or damaged texts, 278 documents written in format 2 | `stored_references`, which a write uses and which reads only the first 256 bytes, is compared and not modelled. Damaged binary bodies, reads that leave vectors out, rounding. Tests: `test_body_format.py` |
| `builder.py` | `tla/WorkerBuilder.tla`: readers always have a complete index, old or new; a build goes on after a crash; every build is finished in the end. `tla/NamespaceDrop.tla`: the removal of a deleted namespace, also after a power failure | `refine_worker_builder`: 200 histories with crashes. `refine_namespace_drop` | Several attributes at once, format upgrades, the rebuild command. Tests: `test_text_rebuild.py`, `test_index.py`, `test_kill_background.py` |
| `bulk.py` | None | Only used by `check_refinement` and `refine_ordered_walk` on their way | It relies on how SQLite writes and Python reads JSON. Tests: `test_bulk.py` |
| `chunkstore.py` | `proofs/Backup.lean`: a listed backup restores after any sequence of backups, prunes and interruptions; a new one restores whatever was damaged before; a damaged one is refused and never restored wrongly | `refine_backup`: 250 directories, compared after every command | SHA-256 is taken as free of collisions. Power loss. Two programs in one directory |
| `cjk.py` | None | None | Dictionaries of third parties (rjieba, janome, MeCab), without a specification. Tests: `test_text_rules.py`, `test_text_and_date_answers.py`; the output was not compared with the hosted service |
| `config.py` | None | None | It reads settings, and with `FileReloader` the files of keys again when they change. Tests: `test_key_reload.py`, `test_switches.py`, `test_limits.py`, `test_operability.py` |
| `copying.py` | No model of its own. Until its last transaction a copy in steps is what `tla/NamespaceDrop.tla` calls `dropped` with `rows`: nobody reads it, a client that wants the name waits or gives up, and a start after a crash or power failure removes it. The last transaction is the one that publishes a copy in `tla/Durability.tla`, with the result of the operation | None. `refine_durability` copies small namespaces, in one transaction | That the steps store what one transaction stores, that they read one snapshot, that the rows of a running copy are not removed by the worker, and conversions by `rewrite.py` meanwhile. Tests: `test_copy_steps.py`, with signal 9 before and after the commit of every step |
| `counts.py` | None | None | The counts are SQL over the index; a model would restate SQLite. Tests: `test_group_counts.py`, `test_count_read.py`, `test_differential.py` |
| `deadline.py` | `tla/QueryWatchdog.tla`: a query that must stop is interrupted and ends, no other is, the thread never sleeps past a time limit | `refine_query_watchdog`: 1,500 traces, every step; `refine_admission_deadline` | How SQLite reacts to an interrupt. Tests: `test_cancellation.py`, `test_timeout_after_waiting.py` |
| `export.py` | `proofs/Backup.lean`: loading a dump gives the namespace back, an accepted load holds every document of the file, a failed load changes nothing (a namespace that it created is gone and an existing one is as it was), a namespace with documents is never overwritten | `refine_backup`: 300 files, unchanged and edited | Another client that writes meanwhile. A load stopped by a signal is tested, not modelled. Tests: `test_load_undo.py`, `test_export.py` |
| `filters.py` | `proofs/ReadPaths.lean` has And, Or and Not over conditions that it takes as given | `check_refinement`: 20 filters over 1,000 states | The meaning of each operator (globs, fuzzy words, dates). Tests: `test_filter_properties.py` and the second implementation in `tests/oracle/` |
| `grams.py` | None of its own. `proofs/ReadPaths.lean` assumes only that the candidates of a condition contain its matches | None: `check_refinement` uses no pattern | That a match has the trigrams that are looked up is tested, not proved: against RE2 with random patterns, and case folding for every character. Tests: `test_r3b_grams.py`, `test_differential.py` |
| `highlight.py` | None | None | Passage scores are floating point over tokenized text. Tests: `test_highlight_limits.py`, `test_highlight_one_document.py`, `test_text_rules.py` |
| `index.py` | None of its own: it calls the modules that `WorkerBuilder.tla`, `VectorCache.tla` and `OrderedWalk.lean` cover | `refine_worker_builder` and `refine_backup` call its verifier | Dropping, cloning and trust after a failure. Tests: `test_index.py`, `test_index_maintenance.py`, `test_background_faults.py` |
| `index_cli.py` | None | None | A thin command. Tests: `test_index_maintenance.py`, `test_failed_builds.py` |
| `index_meta.py` | `tla/WorkerBuilder.tla` has the state, the signature and the cursor of an index; `tla/VectorCache.tla` its identity and revision | `refine_worker_builder`, `refine_vector_cache` | The upgrade of older formats and the size triggers. Tests: `test_release_database.py`, `test_index.py`, `test_r3b_postings.py`, `test_schema_change_during_upgrade.py`, `test_text_rules.py` |
| `ivf.py` | `proofs/WorkerStep.lean`: a drain that applies rows only if they have not changed gives the index of a full rebuild. `tla/VectorCache.tla`: the log of changed vectors | `WorkerStep.lean`: model only. `refine_vector_cache` for the log | k-means, centroids and distances are floating point. Tests: `test_index_maintenance.py`, `test_vector_cache.py`, the recall benchmark |
| `layout.py` | None. `RankingMerge.lean` proves that the best of the shards' best are the best of all, but nothing compares it with the shards of this module | `refine_backup` and `refine_bodies` store sharded and encrypted namespaces on their way | AES-GCM is a third-party library. Tests: `test_layout.py`, `test_oracle.py` |
| `legacy.py` | None | Only the permissions of its routes, in `refine_access` | It translates an old request format. Tests: `test_legacy_sdk.py`, the SDK comparison |
| `maintenance.py` | `tla/WorkerBuilder.tla` (the backfill) and `tla/Durability.tla` (the recovery of operations) model `Startup`; `tla/NamespaceDrop.tla` its part in the removal of deleted namespaces, after a power failure too | `refine_worker_builder`, `refine_durability`, `refine_namespace_drop` | Vacuum and statistics, which are SQLite's work. Tests: `test_vacuum_safety.py`, `test_operability.py` |
| `metrics.py` | None | None | Counters and log lines decide nothing. Tests: `test_operability.py`, `test_r7w_metrics.py`, `test_namespace_metrics.py` |
| `models.py` | None | `refine_vector_cache` sends its searches through it | Local lexical models and floating point. Tests: `test_models.py`, `test_texts_too_long.py`, `test_model_addresses.py`, `test_provider_stages.py` |
| `operations.py` | `tla/Durability.tla`: a copy or recall finishes once, never takes effect twice, never shows a result before it is complete, survives crashes, and finishes without a restart once storage errors stop | `refine_durability`: 120 histories with kills at random SQL statements, 3 servers under load | Branches and copies between regions. Tests: `test_operations.py`, `test_operation_fixes.py`, `test_operation_retries.py` |
| `ordered.py` | `proofs/OrderedWalk.lean`: the walk returns the first documents of the sort, ties by ID; no match lies outside the derived range; cut strings compare like whole ones, and strings that begin alike lie in one range | `refine_ordered_walk`: 5,000 queries, 16,249 pages | `UNSORTABLE` values, more than 100 conditions, array elements, and which prefix a glob pattern has. Tests: `test_r9_ordered.py`, `test_r2b_attribute_indexes.py`, `test_differential.py` |
| `plan.py` | None. `OrderedWalk.lean` and `ReadPaths.lean` say that each path they cover gives the same answer, whichever is chosen | None for `plan.py` itself: `refine_ordered_walk` switches paths off and shrinks thresholds at random, not the thresholds of the product | The choice affects speed only, as long as every path is right. Tests: `test_plan_record.py`, `test_switches.py`, `test_differential_modes.py` |
| `predicate.py` | `proofs/ReadPaths.lean`: splitting a filter into index conditions and a residual selects a superset, or exactly the matches | `check_refinement`: 20,000 filter traces | The generated SQL of the other operators. Tests: `test_predicate.py`, `test_differential.py` |
| `provider.py` | None | None | A client for servers of others over HTTP. Tests: `test_provider.py`, `test_provider_secrets.py`, `test_provider_stages.py` |
| `query.py` | `proofs/RankingMerge.lean`: pages and rank fusion with exact scores. `proofs/ReadPaths.lean`: `limit.per` | `refine_ranking_merge`: 10,500 cases. `check_refinement`: 4,560 rankings | The rounded score values, which the comparison checks only to a relative 2^-50; the order of a fusion is exact. Projections and grouping. Tests: `test_query.py`, `test_fusion_order.py`, `tests/oracle/` |
| `ranking.py` | `proofs/RankingMerge.lean`: the heap gives the first documents of the full sort in every arrival order; the page of a formula may be taken from any set of documents that holds the best ones (`topk_superset`, `formula_page`) | `refine_ranking_merge`, with scores put in | The scores: BM25, distances and formulas are floating point. Tests: `test_boosted_formulas.py`, `test_boosted_formulas_per_group.py`, `test_ranking.py`, `test_search_properties.py`, `tests/oracle/` |
| `readers.py` | None | None | Not modelled in this round. Tests: `test_pinned_index.py`, `test_reader_fixes.py`, `test_pinning_status.py` |
| `recall.py` | None. `Durability.tla` covers when a recall operation finishes, not its number | `refine_durability` runs it | A measured share over floating point distances. Tests: `test_recall_memory.py`, `test_index.py` |
| `rewrite.py` | Only `bodies.converted`, which it calls for each document (`proofs/Bodies.lean`): there and back restores the original bytes, a second run changes nothing | `rewrite.py` is tested, not modelled: `refine_bodies` converts 450 stored documents in small steps | Its cursor, SQL and index references have no theorem. A stop between two steps and writers beside it. Tests: `test_body_format.py` |
| `sampler.py` | None | None | It only measures and warns. Tests: `test_recall_sampler.py` |
| `schema.py` | `proofs/Schema.lean`: a type never changes without a drop, limits hold, a returned schema can be sent back to create a namespace with the same schema, and sent to the same namespace it changes nothing | `refine_schema`: 7,407 requests in 1,724 histories. It also shows that a refused request changes nothing, which the model has by definition | `embed`, parsing of dates and UUIDs, conversion of values, attributes that have only empty arrays. Tests: `test_schema.py`, `test_schema_properties.py`, `test_schema_sent_back.py`, `test_empty_arrays_without_type.py` |
| `source.py` | `proofs/ReadPaths.lean`: pages from candidates equal pages from all documents, also with `limit.per` | `check_refinement`: 20,000 filters, 4,560 rankings; `refine_ordered_walk` | BM25 and vector paths, billing. The documents that a sort tests for a phrase, in `test_phrase_order.py`. Tests: `test_differential.py`, `test_source.py` |
| `sparse_index.py` | None. `RankingMerge.lean` covers the order of a full ranking, not these postings | None | Its build is not part of `WorkerBuilder.tla`. Scores are floating point, compared with the scan bit for bit. Tests: `test_r3a_sparse_index.py`, `test_differential.py` |
| `stopwords.py` | None | None | Word lists of the Snowball project. Tests: `test_text_rules.py` |
| `store.py` | `proofs/Reef.lean`: rollback, conditional writes, shared payloads. `tla/Durability.tla`: an acknowledged write survives a crash, also when several share one commit. `tla/FilterWrites.tla`: no lost write. `tla/NamespaceDrop.tla`: no deleted row is read, a new namespace of the name holds no old row, a removal in steps ends after crashes and power failures, which undo steps of it and never the acknowledged delete | `check_refinement`: 7,203 traces. `refine_durability`: 120 histories. `refine_filter_writes`: 1,000 traces from four threads. `refine_namespace_drop`: 300 histories | Branches beyond ownership, write backpressure, power loss outside the removal of a namespace, the order in which writers take turns. Tests: `test_write_turns.py`, `test_group_commit.py`, `test_simulation.py`, `test_durability.py`, `test_storage_edges.py` |
| `text.py` | None | None | The regex module, Unicode tables and Snowball stemmers have no specification to prove against. Tests: `test_text_and_date_answers.py`, `test_filters.py`, `test_filter_properties.py`, `test_text_rules.py` |
| `text_index.py` | `proofs/RankingMerge.lean`: keeping the best documents from batch to batch gives the full ranking, and ranking first and then filtering gives the same page as filtering first (`rank_filter`). `tla/WorkerBuilder.tla`: the switch of options | `refine_ranking_merge`: 1,500 batched pages of one term and 1,500 combined pages; `refine_worker_builder` | Bounds for several terms rest on floating point. The arrays of filters, attributes, distances and sparse vectors in a formula, compared with the scan bit for bit in `test_formula_columns.py`. Tests: `test_bm25_combined.py`, `test_bm25_broad_filter.py`, `test_boosted_formulas.py`, `test_bm25_page.py`, `test_bm25_filtered.py`, `test_r8t_bm25_union.py` |
| `vector_cache.py` | `tla/VectorCache.tla`: a search sees exactly the vectors of its snapshot, memory stays bounded, a later column is never replaced by an older one, a column in use is not pushed out by another (`InUseStays`). `proofs/FirstPass.lean`: the first pass of `Ranking.nearest` keeps the nearest rows | `refine_vector_cache`: 1,000 traces of threads, replayed by TLC | A missing lock would not show, because one thread runs at a time. That the float32 bounds hold, and when a column counts as overtaken, is tested. Tests: `test_vector_cache.py`, `test_first_pass.py`, `test_vector_path.py`, `test_repeated_vector_searches.py` |
| `walk.py` | `proofs/OrderedWalk.lean`: the walk under a filter and by two attributes | `refine_ordered_walk`: 5,000 queries | That the chosen path is the fastest |
| `warm.py` | Only its loads, as readers of `tla/VectorCache.tla` | `refine_vector_cache` | The queue of hints, which changes no data. Tests: `test_warm_hint.py` |
| `worker.py` | `tla/WorkerBuilder.tla`: no unfinished build is forgotten, also after a stop or crash | `refine_worker_builder`: 200 histories | Vector drains, space reclaiming, hand-over of time and the length of the pauses. A build that fails is tried again; after 8 failures in a row it waits for the next write or start (`WorkerBuilderGivesUp.cfg`). Tests: `test_failed_builds.py`, `test_worker_handover.py`, `test_background_faults.py` |
| `writes.py` | `tla/FilterWrites.tla`: a filter holds at the commit, conditions are tested at the commit, a document that matches the patch filter throughout is patched or deleted, or the answer says that rows remain. The index names a superset of the matches, which gives the same selection (`CandidatesSuffice`, `ReadPaths.lean`). `proofs/Reef.lean`: order of conditional writes | `refine_filter_writes`: 1,000 traces, 8,000 requests | Patches of vectors and embedding. Tests: `test_writes.py`, `test_filter_write_phases.py`, `test_filter_write_overlap.py` |
| Shoal: `apps/web/lib/scoped.ts` | `shoal/proofs/Scope.lean`: no row, count, marked text or suggestion of a channel that the person may not read, whatever the index answers, also if a message with a waiting write moves to another channel during the request | `npm run verify:scope`: 4,000 cases, 28,072 comparisons | Maintenance queries of `rebuild.ts` and `index-admin.ts`, which do not go through it. The meaning of word conditions, sessions and sign-in, reads of the app database without a search. The rest of Shoal has no model; `npm test` covers it |

`reef/__init__.py` is empty.

### Findings of the models

The models describe the code as it is. The findings of this list so far are fixed, each with a test. What the models show and what stays as it is:

- **A build that fails 8 times in a row is given up** until the next write that needs it or the next start; vector maintenance after 5 times. `WorkerBuilderGivesUp.cfg` shows it ([README-worker_builder.md](tla/README-worker_builder.md)). A store without a worker does not try again by itself.
- **A failed load can leave its namespace behind** if taking it back fails as well, after `kill -9`, or if the namespace holds more documents than the load sent, because another client is then writing to it. A document of another client can be lost if that count does not show it, for example when the client overwrote a loaded ID.
- **Shoal checks permissions for each request to Reef.** A search or count that sends several requests builds each part at its own moment.

Fixed since:

- Access: a key with only `write` could read the schema.
- Rank fusion: the order of the subqueries could swap tied documents. Rounding could decide a tie between documents whose equal exact scores come from different ranks or weights. `query._exact_order` now compares scores that are too close to tell apart as exact fractions; the score in the response is still the rounded one.
- Schemas: the schema of a searchable ID could not be sent back; sending a schema back built the text index again; and `ann: {}` let documents lack the vector and showed no metric. Giving an attribute another type in one request answered 500 or left old entries in the index.
- Loads: a load accepted a file with a document lost and another one doubled. A load that was refused for a doubled ID, or interrupted, left the namespace that it had created.
- Backups and bodies: a backup kept a damaged piece of the right size, and a body in format 2 that was cut short could be read.
- Operations: an operation stayed pending until the next start after five storage errors in a row, and the recovery failed one with 503 after a single storage error.
- Index builds: a text or filter index build that failed once was not tried again until the next write or start; and `reef.index rebuild` could report success for an emptied namespace and leave an index that was not used.
- Filter writes: a request with `delete_by_filter` and `patch_by_filter` could leave a document unpatched, without saying so, when another write changed it between the two phases.
- Shoal: a row whose write was still waiting and whose channel changed during a request was returned and counted once under its old channel, also for somebody who could not read the new one.

## How to run it

Run these commands from `reef/` with Python 3.12, the development requirements, Lean 4.8.0, Java 11 or later and [`tla2tools.jar` 1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0) installed. The `lean-toolchain` file selects that release when using elan. Use an isolated test environment without production keys. The HTTP tests need loopback sockets.

## Full verification

Install the tools in a Python 3.12 virtual environment. Install Node.js 20.18.1 or later with npm to include the TypeScript checks.

```sh
python -m pip install -r requirements-dev.txt ruff==0.17.7
export OPENBLAS_NUM_THREADS=1 TLA_TOOLS_JAR=/path/to/tla2tools.jar
export REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512
export REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000
scripts/verify.sh
```

The runner checks lint and formatting, runs pytest and [all formal models](#formal-models), verifies the versioned replay corpus against its checked-in gzip contents, and runs the SDK suites. It fetches the pinned Blowfish revision by default. Pass a local checkout with `scripts/verify.sh /path/to/blowfish`. The TypeScript checks require Node and npm and install their dependencies through npm.

### Last results

**`scripts/verify.sh` passed as a whole on commit `f63121a` on 25 December 2026** ([report](docs/reports/r10/final/verify.md)), with the lengths shown above. The other final checks ran on the same commit. The two defects that they found were fixed in the commit after it, on which the whole of this table has not run.

| Check on `f63121a` | Result |
| --- | --- |
| Whole suite | 2,965 passed, 1 skipped, 0 failed |
| Lean comparison and replay corpus | pass |
| SDK fixtures, Python SDK 3.5.0 | 121 of 121; models 7 of 7, retries 4 of 4 |
| TypeScript SDK 2.16.0, smoke tests | 2 of 2 |
| Locked responses | 207 of 207 equal |
| [Kills with signal 9](docs/reports/r10/final/kills-upgrade-format2.md) | 228, no acknowledged write lost |
| Upgrade and way back, generated data | pass: 16 comparisons of 1,000 queries, no row differs |
| [Upgrade, restore and way back at 2.8 GB](docs/reports/r10/final/rehearsal.md) | 0 of 40 answers different |
| Full disk | writes answer 507, reads go on, no acknowledged document lost |
| Suite with `REEF_BODY_FORMAT=2` | 11 failed, 2,925 passed, 1 skipped; all 11 looked at how format 1 is stored. Since round U4 they check both formats, and the whole suite passes with format 2, now the default, and with `REEF_BODY_FORMAT=1`: 4,847 passed, 2 skipped each |
| [Old against new](docs/reports/r10/final/long-gates.md) | seed 9137 with 5,000 requests for each family and profile and seed 9421 with 1,500 pass; seeds 9001 and 9803 found one defect each |
| All differential modes, 300 requests | 12 of 12 |
| Oracle | 374 of 374 |
| Sequence and concurrency fuzzers, fresh seeds | **fail**; the evidence points to the tests, which do not know the background worker and the build of text options |
| Wire fuzz and simulation, seeds 9701 and 9702 | pass, at reduced length |

The two defects: an invalid filter inside a score formula answered 500 instead of 400, and a query out of time could answer 503 with the text "Storage unavailable" instead of the one about the time limit. Neither gave a wrong row.

Not run or shortened: a night under load and a run in a container were not possible on that machine. The comparison of old against new was planned with 20,000 requests on three seeds.

**Earlier results.** The whole suite passed on commit `a65c5c5` on 25 December 2026: 2,954 passed, 1 skipped, 0 failed ([report](docs/reports/r10/round-5/full-run.md#whole-suite-on-commit-a65c5c5)). It ran in two halves on a shared machine with four cores. The SDK comparison on the same commit gave 121 of 121. The automatic checks on the remote passed on the next commit, `cc8aa0f`: the job `verify`, which runs `scripts/verify.sh`, and the job `docker-smoke`, which builds the image, starts it with Compose, writes and queries, stops it and reads the data after a new start.

| Step | Commit | Result |
| --- | --- | --- |
| Whole suite | `a65c5c5` | 2,954 passed, 1 skipped, 0 failed |
| SDK fixtures | `a65c5c5` | 121 of 121 |
| `scripts/verify.sh` on the remote | `cc8aa0f` | pass |
| Image build and start on the remote | `cc8aa0f` | pass |
| Model and SDK retry scenarios | after the fixes that became `a65c5c5` | 7 of 7, 4 of 4 |
| Lean comparison and replay corpus | `e6b11c4` | pass: 7,203, 2,187 and 1,248 cases, 20,000 filter traces, 4,560 `limit.per` traces |
| Locked responses | `e6b11c4` | 207 valid, 0 errors |

An earlier run at `e6b11c4` had 13 failures and one failing SDK fixture; the report gives their causes. All are fixed. So are two findings of the last review: two threads that start the background worker at once now get one thread, and `tests/test_index.py` no longer leaves a worker thread behind that made a later test fail.

The longer gates ran separately, at `e6b11c4`, and found no failure ([report](docs/reports/r10/round-5/long-gates.md)):

| Gate | Length | Result |
| --- | --- | --- |
| Simulation | seeds 101 to 104, 1,024 steps each | 4 passed |
| Wire fuzz | seed 4242, 3,000 steps | 1 passed |
| Differential test | seed 4242, 1,500 requests for each family and profile | all 58 passed, but in two runs: the first reached its limit of 8 minutes after 40 |
| Differential modes, the four that existed then | seed 4242, 20 requests for each family and profile | 8 passed; the check that every switch was used needs 300 and did not run |
| Oracle | default seeds | 356 passed |

Which checks are still to run, and on which commit, is in [docs/NEXT.md](docs/NEXT.md).

## The gates

| Gate | What it shows | Command | Part of `verify.sh` |
| --- | --- | --- | --- |
| Suite | Every test, with short default lengths of all fuzzers below | `python -m pytest -q` | yes |
| [Differential test](#differential-test) | The index gives the answers of the scan | `python -m pytest -q tests/test_differential.py` | short |
| [Locked responses](#locked-responses) | 207 recorded requests still give the same bytes | `python -m benchmarks.read_perf.run --out DIR` | no |
| Simulation | Random writes, branches, restarts and aborts against a dictionary | `REEF_TEST_SEEDS=42 REEF_TEST_STEPS=2048 python -m pytest -q tests/test_simulation.py` | short |
| Wire fuzz | Mutated requests give no unexpected status and no exception | `REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py` | short |
| [Sequence and concurrency fuzzers](#fuzz-campaigns) | Whole request histories, and clients that overlap | `scripts/fuzz_campaign.sh 1000 8 DIR` | short |
| [Durability](#durability) | An acknowledged write survives `kill -9` | `REEF_DURABILITY_KILLS=100 python -m pytest -q tests/test_durability.py` | short |
| [Independent oracle](#independent-oracle) | Index and scan give the answers of a second implementation | `python -m pytest -q tests/test_oracle.py tests/test_oracle_http.py tests/test_oracle_edges.py` | yes |
| [Formal models](#formal-models) | Theorems and model checking, and traces of the models against the code | `python -m scripts.check_models` | yes |
| [Official SDKs](#official-sdk-comparison) | Recorded client scenarios | `python scripts/compat.py CHECKOUT` | yes |

"Short" means that the suite runs it with a small default length. Raise the variables for a gate.

## Differential test

[tests/differential.py](tests/differential.py) generates namespaces and requests, and [test_differential.py](tests/test_differential.py) sends every request three times: with the scan (`REEF_INDEX=0`), with the index but all newer read paths switched off, and with all paths on. Rows, scores, errors and, where it is defined, billing must be equal. There are 14 request families: sorts, counts, groups, BM25, BM25 with a filter, word filters, prefixes, formulas, vectors, vectors with a filter, one result per group, highlights, multi-queries and sparse vectors. Each runs under two profiles: the thresholds of the product, and thresholds shrunk until a namespace of a few hundred documents crosses them. One more test ends queries at random moments and expects the whole answer or none, and one compares filter writes. Planted faults prove that the harness notices a wrong path.

```sh
REEF_DIFF_SEED=1 REEF_DIFF_QUERIES=20000 python -m pytest -q tests/test_differential.py
```

`REEF_DIFF_QUERIES` is the number of requests for each family and profile (default 300), `REEF_DIFF_SEED` the seed (default 1). The switches are names in `index_settings.disabled` (`reef/config.py`), which no environment variable sets; every newer read path skips itself if its name is in the set. The exceptions, where billing or the plan may differ between the runs, are the tables `DIFFERS_TODAY`, `DIFFERS_WHEN_ENABLED` and `CHANGES_PLAN` in `tests/differential.py`.

[test_differential_modes.py](tests/test_differential_modes.py) covers what this file leaves out, in five modes: `switches` turns off one path at a time, `pinned` queries pinned namespaces, `extensions` turns the extensions on, `interleaved` sends requests while namespaces are written and indexed, and `format2` stores the documents in body format 2 and compares every answer with a second database in format 1. The suite runs a few requests of each. `REEF_DIFF_MODES=all` (or names separated by commas) runs them with `REEF_DIFF_QUERIES` requests; use at least 300, because only then does the test check that every switch was used.

```sh
REEF_DIFF_MODES=all REEF_DIFF_QUERIES=300 python -m pytest -q tests/test_differential_modes.py
```

Limits: three thresholds are not shrunk: `source.READ_COST`, `predicate.MAX_PARAMETERS` and `vector_cache.LOAD_ROWS`.

## Locked responses

`benchmarks/read_perf/responses.json` holds status, content type and a hash of the body for 207 fixed requests. `python -m benchmarks.read_perf.run --out DIR` starts a server on a generated database, compares all of them and fails on a difference; then it measures latency with `k6`, which must be installed for that second part. `--lock report` lists the differences instead. An entry may change only in a commit that says which and why. No package has changed or added one.

## Durability

[tests/test_durability.py](tests/test_durability.py) starts a real server, lets four clients write, kills the process at a random moment and opens the database again. Every acknowledged write must be there. `REEF_DURABILITY_KILLS` (default 3) and `REEF_DURABILITY_SEED` (default 7) set the length and the seed. The last run, on `f63121a`, made 100 kills with 10,485 acknowledged writes and lost none. That run used body format 1; the server under test takes `REEF_BODY_FORMAT` from the caller and no other `REEF_` variable. Killing a process does not lose what the operating system holds in memory, so this does not test a power failure. A separate test checks that every write asks SQLite for the flush (`synchronous=FULL`).

## Independent oracle

`tests/oracle/` is a second, simple implementation of the query semantics. It takes only the output of Reef's tokenizer from Reef. [test_oracle_http.py](tests/test_oracle_http.py) builds random namespaces over HTTP and compares the answers from the index and from the scan with it; [test_oracle_edges.py](tests/test_oracle_edges.py) checks the oracle by hand-worked cases, and Reef at the edges. Scores must agree within 1e-9, everything else exactly, except the order of documents whose equal scores were computed from different values. `REEF_ORACLE_SEEDS=200,201` chooses the seeds (default `0,1,2`, which are 936 requests). A run of 30 more seeds, 9,360 requests, found no difference. Three small faults that it found at the edges are fixed (`IGlob`, `Dist` on dates, `last_as_prefix`).

Not covered: `ApproxPercentile`, `Highlight`, extensions, vector searches that probe clusters, encrypted and pinned namespaces, and billing. Sharded namespaces are covered only by [test_oracle.py](tests/test_oracle.py).

## BM25 index checks

Run `python -m pytest -q tests/test_index.py -k bm25`. These tests compare complete rows and scores with the exhaustive path, exercise filtered and composite rankings, and verify migration, rollback, copies, encryption and fallback behavior. The performance regression compares SQLite virtual machine instruction counts for one document patch as the number of unrelated postings grows. See [the HTTP measurements](benchmarks/results/s4-10k-384.md) for reproduction commands and overhead.

## Index checks

Run `python -m pytest -q tests/test_index.py tests/test_oracle.py tests/test_legacy_sdk.py`. The independent oracle compares exhaustive, partitioned and indexed execution. These comparisons check index consistency. Above the automatic exact threshold, IVF recall depends on the corpus and probe settings. Measure recall with the [HTTP benchmark](benchmarks/README.md) on both `--corpus clustered` and `--corpus gaussian` (results in [single-instance.md](benchmarks/results/single-instance.md)), and with `/_debug/recall` on real data. The training tests stall k-means and check concurrent writes, postcommit failure recovery and upgrade from a database without change counters. The v1 tests replay wire payloads, without installing an old SDK.

## Reproduce a failure

```sh
python -m pytest -q
REEF_TEST_SEEDS=42 REEF_TEST_STEPS=512 python -m pytest -q tests/test_simulation.py
REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py
python -m scripts.check_refinement
```

Record the Git commit, Python version, seed, failing operation index and failing body. The simulation includes the seed and failing step as exception notes. Replay the prefix through that step by setting the step count to the index plus one. For the larger storage run, use `REEF_TEST_SEEDS=$(seq -s, 0 31) REEF_TEST_STEPS=512 python -m pytest -q tests/test_simulation.py` on Linux. That runs 16,384 state transitions. The default tests use shorter fixed seeds.

The test design draws on [TigerBeetle's VOPR](https://github.com/tigerbeetle/tigerbeetle/blob/700761beba6448ca0685f5ab112a6edc95696a83/docs/internals/vopr.md), its [storage fault model](https://github.com/tigerbeetle/tigerbeetle/blob/700761beba6448ca0685f5ab112a6edc95696a83/src/testing/storage.zig) and [separate fuzz runners](https://github.com/tigerbeetle/tigerbeetle/blob/700761beba6448ca0685f5ab112a6edc95696a83/src/fuzz_tests.zig). Reef replays operation choices and controlled failures on a real single-node SQLite engine. OS scheduling, power loss, actual network timing and replica consensus are outside the deterministic model.

| Evidence | What it checks |
| --- | --- |
| [State machine](tests/test_simulation.py) | A dictionary oracle tracks conditional writes, patches, filters, branches, deletion, reopening and aborts. Each step checks visible state, payload ownership and foreign keys. |
| [Process crashes](tests/test_crash.py) | A child exits at the second payload insertion, immediately before COMMIT or after COMMIT while another reader keeps the WAL open. The parent checks full recovery, branch isolation, integrity and the next durable write. |
| [Storage faults](tests/test_api.py) | A real SQLite page ceiling forces a full-disk error during a batch. Both schema and documents must roll back. Backups must reopen and return the committed data. |
| [API mutations](tests/test_wire_fuzz.py) | A seeded mutator changes nested JSON values in the v1/v2 corpus. Unexpected status codes and uncaught exceptions fail the run. Separate focused tests check response semantics. |
| [Search](tests/test_search_properties.py), [filters](tests/test_filter_properties.py), [schema](tests/test_schema_properties.py) | Independent scalar calculations, filter evaluators, generated typed rows and malformed values exercise ranking, grouping, token matching, vector encodings and projections. |
| [Shards and encryption](tests/test_layout.py) | Compare partitioned top-k with exhaustive results after resharding and branching. Reject tampered ciphertext and wrong keys. |
| [Models and pressure](tests/test_models.py) | Check embedding generation, externally supplied vectors, invalid provider output rollback and deterministic write windows using an injected clock. |

## Fuzz campaigns

Two fuzzers run whole request histories. Their short defaults are part of the normal suite.

[Request sequences](tests/test_sequence_fuzz.py) sends one seeded history to the HTTP application: writes of every kind (some mutated), copies, branches, schema changes, deletes, restarts, and the queries of `tests/differential.py`. A dictionary model written for the test predicts each accepted write. After every request it checks the status and response shape, that a read or a refused request left every stored table as it was, that no other namespace changed, that the scan and the index return the same documents and answers, that pages, subqueries, counts and `limit.per` agree with each other, and that the index verifier is clean. A failure prints the reduced requests and a JSON object; save that object to a file and set `REEF_SEQ_REPLAY` to its path to run it again.

[Concurrency](tests/test_concurrency_fuzz.py) runs clients against one application and records the state each write leaves, in commit order. Every answer must be the exhaustive evaluation of its query over one state between the newest acknowledged before the request and the newest recorded after it. Half of the rounds interrupt SQL statements at random; some clients leave before their answer. At the end nothing may be lost, open or half done. The seed fixes the requests, not the interleaving chosen by the operating system, so a failure may need several runs to come back. The held-snapshot test interleaves in one thread and repeats exactly. A round that hangs prints all stacks and ends the process with status 86.

```sh
REEF_SEQ_SEED=1,2 REEF_SEQ_STEPS=4000 python -m pytest -q -s tests/test_sequence_fuzz.py
REEF_CONC_SEED=1,2 REEF_CONC_ROUNDS=40 REEF_CONC_STEPS=80 python -m pytest -q -s tests/test_concurrency_fuzz.py
scripts/fuzz_campaign.sh 1000 8 /tmp/reef-campaign
```

The campaign script takes the first seed, the number of seeds and an output directory. It runs both fuzzers, the API mutations and the state machine one after another at the lowest priority, continues after a failure, and writes `summary.md` beside one log per run. Its status is nonzero if a run did not pass. `CAMPAIGN_FUZZERS` selects among `sequence concurrency wire simulation`; `CAMPAIGN_SEQUENCE_STEPS`, `CAMPAIGN_CONCURRENCY_ROUNDS`, `CAMPAIGN_CONCURRENCY_STEPS`, `CAMPAIGN_WIRE_STEPS` and `CAMPAIGN_SIMULATION_STEPS` set the length per seed, and `CAMPAIGN_RUN_SECONDS` the time limit of one run.

Neither fuzzer covers embedding and reranking providers, write backpressure, access keys other than the administrator's, approximate recall (every cluster is probed), or more than a few dozen documents per namespace. The sequence model does not tell an empty array from a missing attribute. Billing is compared by the differential tests, not here.

## Formal models

```sh
TLA_TOOLS_JAR=/path/to/tla2tools.jar python -m scripts.check_models
TLA_TOOLS_JAR=/path/to/tla2tools.jar python -m scripts.check_models 'tla/Vector*' scripts/refine_access.py
```

The command runs every Lean file of `proofs/` with warnings as errors and refuses the words `sorry`, `axiom` and `native_decide` in them (no file declares an axiom of its own, so there is no list of exceptions); every configuration of `tla/` with TLC, of which three have to violate a named property; and every comparison script. It prints one line for each and exits with 1 on any failure, also if a file is in none of its tables. The last run, on 25 December 2026, passed 52 of 52 checks in 18 minutes on four cores that also ran other tests. `REEF_CHECK_JOBS` (default 2) is the number of checks at once, each TLC run with two threads, and `REEF_CHECK_LOGS` a directory for the whole output. The sizes in `scripts/check_models.py` are small; for longer runs start a script by itself with the variables that its README names. The scripts that need TLC then take the jar from `TLA2TOOLS`.

Each model has a page with its theorems or invariants, its bounds, the faults planted to test the comparison, and what it leaves out: [access](proofs/README-access.md), [backups and exports](proofs/README-backup.md), [stored bodies](proofs/README-bodies.md), [ordered walk](proofs/README-ordered_walk.md), [ranking and fusion](proofs/README-ranking_merge.md), [schema](proofs/README-schema.md), [query slots and time limits](tla/README-admission_deadline.md), [durability](tla/README-durability.md), [filter writes](tla/README-filter_writes.md), [vector cache](tla/README-vector_cache.md), [worker and builder](tla/README-worker_builder.md), and [Shoal's permissions](../shoal/proofs/README.md). The six older Lean files are described here:

[Reef.lean](proofs/Reef.lean) contains 12 theorems over a partial map of integer document IDs to versions, an ownership relation and partition ranks. They cover batch rejection, rollback, read-after-write, untouched keys, commuting independent writes, monotonic and order-independent conditional updates, survival of shared references, and why a global top-k candidate survives a shard-local cut given the same deterministic total order.

The [comparison runner](scripts/check_refinement.py), about one minute long, compiles and runs the Lean files with warnings treated as errors. It evaluates all four-operation sequences over seven operations from three initial states. These are two ordinary puts, two conditional puts, two erases and a rejected write. For each of the 7,203 traces it runs production writes under a SQLite savepoint and compares acceptance plus both final values with Lean. Changing the alphabet requires updating both implementations.

[Admission.lean](proofs/Admission.lean) adds eight theorems covering the 16-slot invariant, release at any position, immediate restoration, and namespace isolation. The same command checks 2,187 three-operation schedules (nine operations, three initial occupancies) against the production Python gate. It compares each decision and both namespace totals, then checks cleanup. Run `python -m pytest -q tests/test_admission.py` for HTTP routing, barrier-controlled overlap, waiter wakeup and exception cleanup. The Lean model receives a slot weight. HTTP parsing, the operating system scheduler and wall-clock timeouts are outside its scope, and so is the process-wide `QueryLimit`, which [QueryAdmission.tla](tla/QueryAdmission.tla) covers.

[AggregateInt.lean](proofs/AggregateInt.lean) adds eight theorems about checked integer results, bounds, nulls, signs and division. The 1,248 comparisons cover six operators with signed and unsigned 64-bit inputs. The nested expression parser, datetime operations, casts and floating-point results rely on executable tests.

[ReadPaths.lean](proofs/ReadPaths.lean) adds 33 theorems about answers from the index. Filtering a superset of the matches equals filtering every document, and so does the first page in a total order, ties included. The planners that split a filter into index conditions and a residual select such a superset, or precisely the matches, for any nesting of And, Or and Not. A page with `limit.per` found by deepening equals the page of the whole ranking. The command compares 20,000 filter traces (three documents in ten states each, 20 filters) with the candidate planner, the predicate and the pages of the query engine, and 4,560 rankings with `IndexedSource._deepened`. The model takes from Python which single conditions the index answers. BM25 and vector scores, billing, SQL generation for other operators and the budgets are outside its scope.

[WorkerStep.lean](proofs/WorkerStep.lean) adds ten theorems about a background step that reads rows without the write lock and applies them later only if they have not changed: for every interleaving with one writer, an index without older entries is that of a full rebuild. It covers the vector drain of `reef/ivf.py`. Index builds work under the lock and are not two-phase. [ArrivalOrder.lean](proofs/ArrivalOrder.lean) adds 31 theorems about the queue of the query gate: if running requests finish, every accepted request gets its slots or gives up by itself, at the latest after as many finished requests as there are slots and queue places. The command checks both files but does not compare them with Python. The wait for an executing slot in `QueryLimit` has no order, and no theorem covers it.

These six files have 102 theorems and all twelve have 574, helper lemmas included, without `sorry` or axioms beyond Lean's `propext`, `Quot.sound` and `Classical.choice`. The replay corpus holds the traces of the first three files only.

See the [Python reference review](docs/PYTHON-CONTRACT.md) for what a future implementation must preserve.

The theorems hold in the stated mathematical model. The finite comparison connects the model to the tested Python implementation. It does not prove equivalence for arbitrary traces, real floating-point ranking, the SQLite implementation, the operating system, or any service availability target.

## Official SDK comparison

```sh
reference="$(mktemp -d)"
git -C "$reference" init -q
git -C "$reference" fetch --depth 1 https://github.com/Endgame-Labs/blowfish.git 937ca88c61a84ae0d119417823fb36e24d83bf42
git -C "$reference" checkout --detach FETCH_HEAD
python scripts/compat.py "$reference"
```

Use a clean checkout. The command runs code from that pinned revision and uses temporary databases on loopback ports 18787–18789. It sets `REEF_LEGACY_I8=1` for the older fixtures. Pytest covers default float32 output separately. It checks 121 recorded scenarios, seven embedding/reranking scenarios with the local models, four SDK backpressure and retry scenarios, and the same seven model scenarios with an HTTP test provider. The provider checks protocol behavior with deterministic word overlap. It cannot measure the quality of production embeddings. The reference suite normalizes timestamps, billing and performance, allows score tolerances and handles tied rankings. No paid endpoint is contacted.

For the TypeScript smoke and retry cases, see [SDK scripts](scripts/README.md). For deployment sizing, run the [HTTP benchmarks](benchmarks/README.md) with representative data.
