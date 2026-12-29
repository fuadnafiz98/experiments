# Reproduction

In the prepared Cloud workspace run these commands from Bash.

```bash
source /workspace/env.sh
cd /workspace/sync
blood test --release --show-output
python3 tools/contention.py
blood check
blood lint
```

Blood can reuse cached tests. To repeat timings run in a fresh copy. The native tests need Blood 0.0.23, Clang 19 and SQLite development files. The contention harness also needs Python 3 and a POSIX host.

## One local release run

256 serial commits of 16 × 32-byte deltas on a temporary SQLite file, WAL and FULL synchronous. Every seventh request is retried outside the timing interval. Batch commit p50 was 1.47 ms, p95 3.84 ms and p99 13.85 ms. This includes local storage latency. Performance varies with the host and storage. The separate contention harness kills one writer after seeing a commit, then launches four processes including overlapping request IDs. It checks SQLite integrity, each receipt, all 768 sequence positions and the content of all 384 batches.

## Reconnecting 256 updates behind

The first two data columns come from reading actual encoded pages at cursor 3,840 of 4,096. The last three are a separate deterministic simulation with 256 distinct updates from cursor zero. Both use 32-byte deltas and a three-byte page header.

| Page limit | Pages | Bytes without loss | Attempts with loss | Bytes with loss | Modeled time |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1,200 | 8 | 8,472 | 10 | 10,854 | 6.358 s |
| 4,096 | 3 | 8,457 | 4 | 12,552 | 3.670 s |
| 16,384 | 1 | 8,451 | 2 | 16,902 | 3.414 s |

The model charges 400 ms round trip per serial request plus payload bytes at 64 kbit/s rounded up to milliseconds. It discards full responses 1, 6, 11 etc. and adds 500 ms per retry. It excludes transport headers, setup, uplink, radio scheduling and server CPU. This is a sensitivity test, not a cellular benchmark. A larger page saves round trips while risking a larger retransmission. For this workload 4 KiB saves 4,350 bytes over 16 KiB for 256 ms more. Measure with actual traffic before picking a default.
