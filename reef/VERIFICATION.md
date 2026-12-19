# How to verify Reef

Run these commands from `reef/` with Python 3.12, the development requirements and Lean 4.8.0 installed. The `lean-toolchain` file selects that release when using elan. Use an isolated test environment without production keys. The HTTP tests need loopback sockets.

## Status at 16b0e2a (2026-12-19)

* `python -m pytest -q`: 895 passed, 12 subtests passed in about 60 s (893 at 16b0e2a; two benchmark tests were added afterwards in the uncommitted working tree).
* `python -m scripts.check_refinement`: Lean and SQLite agree on 7,203 traces, Lean and the Python query gate on 2,187, Lean and the aggregate evaluator on 1,248 (reported by both review-2 fix runs).
* `REEF_TEST_SEEDS=0,1,2,3,4,5,6,7 REEF_TEST_STEPS=256 python -m pytest -q tests/test_simulation.py`: 8 passed (reported by the 16b0e2a fix run).
* Not re-run since 2026-12-14: `scripts/verify.sh` as a whole, the 121 SDK fixtures, the model and retry scenarios and the Node SDK checks. The figures in the next section are from effd372.

New regression files since the review: [tests/test_request_limits.py](tests/test_request_limits.py) (query caps, health probe, body limits, recall bounds, startup recovery), [tests/test_index_maintenance.py](tests/test_index_maintenance.py) (training publication, drain pause and resume, WAL checkpoint, posting limit, read-only check, backup cleanup, process lock) and [tests/test_review2_semantics.py](tests/test_review2_semantics.py) (literals, integer Sum, Max protection, kNN multi-query admission, query deadline, provider calls, write-only grants, admin key length, reranking tokens, unknown rank attributes).

## Expanded Python contract run

At effd372 the following command passed 861 tests, 12 subtests, 10,638 Lean comparisons, 121 SDK fixtures in legacy i8 mode, two sets of seven model cases, four retry cases and TypeScript smoke and retry checks. Starlette issued one AnyIO deprecation warning.

```sh
export OPENBLAS_NUM_THREADS=1 REEF_WIRE_STEPS=3000 REEF_TEST_STEPS=512
export REEF_TEST_SEEDS=$(seq -s, 0 31)
scripts/verify.sh
```

[AggregateInt.lean](proofs/AggregateInt.lean) adds eight theorems about checked integer results, bounds, nulls, signs and division. The 1,248 comparisons cover six operators with signed and unsigned 64-bit inputs. The nested expression parser, datetime operations, casts and floating-point results rely on executable tests. The [versioned corpus](docs/PYTHON-CONTRACT.md#replay-format-v1) includes all three models. The verification command checks freshly exported bytes against the pinned gzip contents before running SDK fixtures.

## BM25 index checks

Run `python -m pytest -q tests/test_index.py -k bm25`. These tests compare complete rows and scores with the exhaustive path, exercise filtered and composite rankings, and verify migration, rollback, copies, encryption and fallback behavior. The performance regression compares SQLite virtual machine instruction counts for one document patch as the number of unrelated postings grows. See [the HTTP measurements](benchmarks/results/s4-10k-384.md) for reproduction commands and overhead.

## Index checks

Run `python -m pytest -q tests/test_index.py tests/test_oracle.py tests/test_legacy_sdk.py`. The independent oracle compares exhaustive, partitioned and indexed execution. ANN is approximate, so these tests check index consistency, not recall. Measure recall with the [HTTP benchmark](benchmarks/README.md) on both `--corpus clustered` and `--corpus gaussian` (results in [single-instance.md](benchmarks/results/single-instance.md)), and with `/_debug/recall` on real data. The training tests stall k-means and check concurrent writes, postcommit failure recovery and upgrade from a database without change counters. The v1 tests replay wire payloads, without installing an old SDK.

The [checkpoint](docs/review-6df9698/README.md) passed 761 tests and 12 subtests at 494fde0. The Python comparison runner explicitly sets `REEF_LEGACY_I8=1` for its older fixtures. Default float32 wire output is covered separately.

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

## Lean specification and executable comparison

[Reef.lean](proofs/Reef.lean) contains 12 theorems over a partial map of integer document IDs to versions, an ownership relation and partition ranks. They cover batch rejection, rollback, read-after-write, untouched keys, commuting independent writes, monotonic and order-independent conditional updates, survival of shared references, and why a global top-k candidate survives a shard-local cut given the same deterministic total order.

The [comparison runner](scripts/check_refinement.py) compiles and runs the Lean file with warnings treated as errors. It evaluates all four-operation sequences over seven operations from three initial states. These are two ordinary puts, two conditional puts, two erases and a rejected write. For each of the 7,203 traces it runs production writes under a SQLite savepoint and compares acceptance plus both final values with Lean. Changing the alphabet requires updating both implementations.

[Admission.lean](proofs/Admission.lean) adds eight theorems covering the 16-slot invariant, release at any position, immediate restoration, and namespace isolation. The same command checks 2,187 three-operation schedules (nine operations, three initial occupancies) against the production Python gate. It compares each decision and both namespace totals, then checks cleanup. Run `python -m pytest -q tests/test_admission.py` for HTTP routing, barrier-controlled overlap, waiter wakeup and exception cleanup. The Lean model receives a slot weight. HTTP parsing, the operating system scheduler, wall-clock timeouts and fairness are outside its scope, and so is the process-wide `QueryLimit` added in 851e6fd (covered by tests/test_request_limits.py only).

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

Use a clean checkout. The command runs code from that pinned revision and uses temporary databases on loopback ports 18787–18789. It checks 121 recorded scenarios, seven embedding/reranking scenarios with the local models, four SDK backpressure and retry scenarios, and the same seven model scenarios with an HTTP test provider. The provider checks protocol behavior with deterministic word overlap. It cannot measure the quality of production embeddings. The reference suite normalizes timestamps, billing and performance, allows score tolerances and handles tied rankings. No paid endpoint is contacted.

The separate indexed deployment needs its own build, corpus, restore drill and resource measurements. A successful SQLite comparison says nothing about multi-node durability or production throughput. Preserve your source documents and benchmarks when evaluating either engine.
