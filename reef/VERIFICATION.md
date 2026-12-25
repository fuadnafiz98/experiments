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

**The whole suite was last run before the latest fixes, and that run was not green.** It ran on 25 December 2026 at commit `e6b11c4`, on a shared machine with four cores ([report](docs/reports/r10/round-5/full-run.md)). The fixes for its failures are in `a65c5c5`. After them only the affected tests and the SDK comparison were repeated, so no complete green run exists for the current code.

| Step | At `e6b11c4` | After the fixes |
| --- | --- | --- |
| Ruff, lint and format | clean | not recorded for the whole tree |
| Whole suite | **13 failed**, 2,917 passed, 1 skipped, 12 subtests passed, in 14 minutes | **not repeated**; nine files, those of the failing tests and their neighbours: 596 passed |
| Lean comparison and replay corpus | pass: 7,203, 2,187 and 1,248 cases, 20,000 filter traces, 4,560 `limit.per` traces | not repeated |
| SDK fixtures | **120 of 121** (`m7_regex_glob`, step 8) | 121 of 121 |
| Model and SDK retry scenarios | 7 of 7, 4 of 4 | 7 of 7, 4 of 4 |
| TypeScript SDK | pass | not repeated |
| Locked responses | 207 valid, 0 errors | not repeated |

The failures had these causes:

* Nine tests of damaged documents and one of a rebuilt copy expected behavior that had changed on purpose. The expectations were changed, and the behavior is declared in COMPATIBILITY.md.
* Three tests of an interrupted backfill watched code that the builder no longer uses. They now watch the builder. No leak was found.
* The SDK fixture failed because of an earlier fix to case-insensitive globs. The code follows the reference again.

One failure is open: `test_background_faults.py::test_a_worker_starts_again_after_a_job_outlived_its_stop` fails when it runs after `test_index.py`, where one test leaves a worker thread running. The report says that a plain full run is not affected.

The longer gates ran separately, also at `e6b11c4`, and found no failure ([report](docs/reports/r10/round-5/long-gates.md)):

| Gate | Length | Result |
| --- | --- | --- |
| Simulation | seeds 101 to 104, 1,024 steps each | 4 passed |
| Wire fuzz | seed 4242, 3,000 steps | 1 passed |
| Differential test | seed 4242, 1,500 requests for each family and profile | all 58 passed, but in two runs: the first reached its limit of 8 minutes after 40 |
| Differential modes, all | seed 4242, 20 requests for each family and profile | 8 passed; the check that every switch was used needs 300 and did not run |
| Oracle | default seeds | 356 passed |

Not run at `e6b11c4` or later: the differential test with 20,000 requests and three seeds that the plan asks for, the fuzz campaign script, a latency comparison with the baseline of Round 0, upgrade and way back against the release at scale, and the suite with `REEF_BODY_FORMAT=2`. The reports name no run of 100 durability kills either.

The last complete gate that passed is that of Round 1: `scripts/verify.sh` with 1,593 tests and 1 skipped (the replay test, which needs a file), the SDK checks in Python and TypeScript, the 207 locked responses, three differential seeds with 5,000 requests for each family and profile, two seeds of the fuzz campaign, and two runs in which the release and the new build took turns on one file.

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

[test_differential_modes.py](tests/test_differential_modes.py) covers what this file leaves out, in four modes: `switches` turns off one path at a time, `pinned` queries pinned namespaces, `extensions` turns the extensions on, and `interleaved` sends requests while namespaces are written and indexed. The suite runs a few requests of each. `REEF_DIFF_MODES=all` (or names separated by commas) runs them with `REEF_DIFF_QUERIES` requests; use at least 300, because only then does the test check that every switch was used.

```sh
REEF_DIFF_MODES=all REEF_DIFF_QUERIES=300 python -m pytest -q tests/test_differential_modes.py
```

Limits: no mode stores documents in body format 2; only `tests/test_body_format.py` does. Three thresholds are not shrunk: `source.READ_COST`, `predicate.MAX_PARAMETERS` and `vector_cache.LOAD_ROWS`.

## Locked responses

`benchmarks/read_perf/responses.json` holds status, content type and a hash of the body for 207 fixed requests. `python -m benchmarks.read_perf.run --out DIR` starts a server on a generated database, compares all of them and fails on a difference; then it measures latency with `k6`, which must be installed for that second part. `--lock report` lists the differences instead. An entry may change only in a commit that says which and why. No package has changed or added one.

## Durability

[tests/test_durability.py](tests/test_durability.py) starts a real server, lets four clients write, kills the process at a random moment and opens the database again. Every acknowledged write must be there. `REEF_DURABILITY_KILLS` (default 3) and `REEF_DURABILITY_SEED` (default 7) set the length and the seed. P70 ran 100 kills with 13,855 acknowledged writes and lost none. Killing a process does not lose what the operating system holds in memory, so this does not test a power failure. A separate test checks that every write asks SQLite for the flush (`synchronous=FULL`).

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
