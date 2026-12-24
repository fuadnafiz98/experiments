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

At `ca24308`, this run passed 994 tests, 12 subtests, 16,384 simulation steps, 3,000 wire fuzz steps, 121 SDK fixtures, both seven-case model runs, four retry cases and both TypeScript checks. Starlette issued one AnyIO deprecation warning.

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

The [comparison runner](scripts/check_refinement.py) compiles and runs the Lean file with warnings treated as errors. It evaluates all four-operation sequences over seven operations from three initial states. These are two ordinary puts, two conditional puts, two erases and a rejected write. For each of the 7,203 traces it runs production writes under a SQLite savepoint and compares acceptance plus both final values with Lean. Changing the alphabet requires updating both implementations.

[Admission.lean](proofs/Admission.lean) adds eight theorems covering the 16-slot invariant, release at any position, immediate restoration, and namespace isolation. The same command checks 2,187 three-operation schedules (nine operations, three initial occupancies) against the production Python gate. It compares each decision and both namespace totals, then checks cleanup. Run `python -m pytest -q tests/test_admission.py` for HTTP routing, barrier-controlled overlap, waiter wakeup and exception cleanup. The Lean model receives a slot weight. HTTP parsing, the operating system scheduler, wall-clock timeouts and fairness are outside its scope, and so is the process-wide `QueryLimit` added in 851e6fd (covered by tests/test_request_limits.py only).

[AggregateInt.lean](proofs/AggregateInt.lean) adds eight theorems about checked integer results, bounds, nulls, signs and division. The 1,248 comparisons cover six operators with signed and unsigned 64-bit inputs. The nested expression parser, datetime operations, casts and floating-point results rely on executable tests.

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
