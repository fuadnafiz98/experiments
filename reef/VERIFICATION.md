# How to verify Reef

Run these commands from `reef/` with Python 3.12, the development requirements and Lean 4.8.0 installed. The `lean-toolchain` file selects that release when using elan. Use an isolated test environment without production keys. The HTTP tests need loopback sockets.

## Full verification

Install the tools in a Python 3.12 virtual environment. Install Node.js 20.18.1 or later with npm to include the TypeScript checks.

```sh
python -m pip install -r requirements-dev.txt ruff==0.17.7
export OPENBLAS_NUM_THREADS=1
export REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512
export REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000
scripts/verify.sh
```

The runner checks lint and formatting, runs pytest and the Lean comparisons, verifies the versioned replay corpus against its checked-in gzip contents, and runs the SDK suites. It fetches the pinned Blowfish revision by default. Pass a local checkout with `scripts/verify.sh /path/to/blowfish`. The TypeScript checks require Node and npm and install their dependencies through npm.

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
| Suite with `REEF_BODY_FORMAT=2` | 11 failed, 2,925 passed, 1 skipped; all 11 look at how format 1 is stored |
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
| [Lean](#lean-specification-and-executable-comparison) | Theorems, and traces of the model against the code | `python -m scripts.check_refinement` | yes |
| [Official SDKs](#official-sdk-comparison) | Recorded client scenarios | `python scripts/compat.py CHECKOUT` | yes |

"Short" means that the suite runs it with a small default length. Raise the variables for a gate.

## Differential test

[tests/differential.py](tests/differential.py) generates namespaces and requests, and [test_differential.py](tests/test_differential.py) sends every request three times: with the scan (`REEF_INDEX=0`), with the index but all newer read paths switched off, and with all paths on. Rows, scores, errors and, where it is defined, billing must be equal. There are 13 request families: sorts, counts, groups, BM25, BM25 with a filter, word filters, prefixes, formulas, vectors, vectors with a filter, one result per group, highlights and multi-queries. Each runs under two profiles: the thresholds of the product, and thresholds shrunk until a namespace of a few hundred documents crosses them. One more test ends queries at random moments and expects the whole answer or none, and one compares filter writes. Planted faults prove that the harness notices a wrong path.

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

## Lean specification and executable comparison

[Reef.lean](proofs/Reef.lean) contains 12 theorems over a partial map of integer document IDs to versions, an ownership relation and partition ranks. They cover batch rejection, rollback, read-after-write, untouched keys, commuting independent writes, monotonic and order-independent conditional updates, survival of shared references, and why a global top-k candidate survives a shard-local cut given the same deterministic total order.

The [comparison runner](scripts/check_refinement.py), about one minute long, compiles and runs the Lean files with warnings treated as errors. It evaluates all four-operation sequences over seven operations from three initial states. These are two ordinary puts, two conditional puts, two erases and a rejected write. For each of the 7,203 traces it runs production writes under a SQLite savepoint and compares acceptance plus both final values with Lean. Changing the alphabet requires updating both implementations.

[Admission.lean](proofs/Admission.lean) adds eight theorems covering the 16-slot invariant, release at any position, immediate restoration, and namespace isolation. The same command checks 2,187 three-operation schedules (nine operations, three initial occupancies) against the production Python gate. It compares each decision and both namespace totals, then checks cleanup. Run `python -m pytest -q tests/test_admission.py` for HTTP routing, barrier-controlled overlap, waiter wakeup and exception cleanup. The Lean model receives a slot weight. HTTP parsing, the operating system scheduler and wall-clock timeouts are outside its scope, and so is the process-wide `QueryLimit` added in 851e6fd (covered by tests/test_request_limits.py only).

[AggregateInt.lean](proofs/AggregateInt.lean) adds eight theorems about checked integer results, bounds, nulls, signs and division. The 1,248 comparisons cover six operators with signed and unsigned 64-bit inputs. The nested expression parser, datetime operations, casts and floating-point results rely on executable tests.

[ReadPaths.lean](proofs/ReadPaths.lean) adds 33 theorems about answers from the index. Filtering a superset of the matches equals filtering every document, and so does the first page in a total order, ties included. The planners that split a filter into index conditions and a residual select such a superset, or precisely the matches, for any nesting of And, Or and Not. A page with `limit.per` found by deepening equals the page of the whole ranking. The command compares 20,000 filter traces (three documents in ten states each, 20 filters) with the candidate planner, the predicate and the pages of the query engine, and 4,560 rankings with `IndexedSource._deepened`. The model takes from Python which single conditions the index answers. BM25 and vector scores, billing, SQL generation for other operators and the budgets are outside its scope.

[WorkerStep.lean](proofs/WorkerStep.lean) adds ten theorems about a background step that reads rows without the write lock and applies them later only if they have not changed: for every interleaving with one writer, an index without older entries is that of a full rebuild. It covers the vector drain of `reef/ivf.py`. Index builds work under the lock and are not two-phase. [ArrivalOrder.lean](proofs/ArrivalOrder.lean) adds 31 theorems about the queue of the query gate: if running requests finish, every accepted request gets its slots or gives up by itself, at the latest after as many finished requests as there are slots and queue places. The command checks both files but does not compare them with Python. The wait for an executing slot in `QueryLimit` has no order, and no theorem covers it.

The six files have 102 theorems, helper lemmas included, without `sorry` or axioms beyond Lean's `propext`, `Quot.sound` and `Classical.choice`. The replay corpus holds the traces of the first three files only.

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
