# Operating the SQLite store

## Build and compatibility

Use Blood 0.0.23 and Clang 19. This workspace has a private static SQLite 3.55.0 archive under /workspace/toolchain/sqlite-3.55, selected by the compiler wrapper in /workspace/env.sh. The system library was left untouched. Run a clean build for deployments. On another Linux machine, install Clang, curl, unzip, ar and OpenSSL and run the following commands.

```sh
# From the sync package. Put the compiled dependency outside the checkout.
sh tools/build-sqlite.sh "$HOME/.local/blood-sqlite-3.55"
export BLOOD_CC="$HOME/.local/blood-sqlite-3.55/sqlite-cc"
blood test --release
blood check
blood lint
python3 tools/contention.py
python3 tools/recovery_test.py
```

The build script verifies the SQLite amalgamation against its published SHA3-256 before compiling. Review and update both the version and checksum together when upgrading. The runtime guard for file-backed stores recognizes the upstream WAL-reset fix in 3.51.3+, 3.50.7+ on the 3.50 branch and 3.44.6+ on the 3.44 branch. Older distro version numbers with downstream patches are conservatively rejected. Use a maintained release. The version check alone does not establish patch provenance. Check the actual binary and its link map. Python recovery uses its own SQLite runtime and requires Python 3.11+ with a supported SQLite version.

## Provisioning

1. Stop older writers and take a verified pre-migration backup of existing stores with SQLite's online backup API. The new snapshot CLI requires metadata and cannot snapshot an unmigrated store. Verify existing tables and log coverage before migration. Reserve store creation and migration for an operator. Never bootstrap automatically on a serving path.
2. On new or validated legacy stores call `Store.open(path)` once. It creates any missing tables and adds one metadata row, preserving sequences and receipts. Record `store.generation()?` as **16 binary bytes** in deployment configuration outside this file. Keep the application schema version and generation separate. Do not mix old and new binaries across a restore.
3. Serving workers use `Store.open_bound(path, expected_generation)?`. A missing file, unavailable required tables, wrong history, unsupported SQLite version or ineffective WAL/FULL setting must fail readiness. Do not fall back to Store.open. Stop the worker and diagnose. The guard checks the expected history at open. It is not a distributed lease or a check on every RPC. Never swap an open database under a running worker.
4. The existing v1 page and write methods have no generation field. The transport must require and compare generation on every session, read, write and reply before deployment. Keep the expected value in the authenticated session. On mismatch, freeze pending writes, discard stale responses, show any unsynced changes to the user and obtain a fresh authorized snapshot. Reconcile intent with current state before resubmitting. A generation is a history label, never an authorization credential.

## Snapshot and restore drill

Use trusted private directories on a persistent local filesystem. Each destination must be a new directory. A missing READY.json means incomplete. Each snapshot contains a closed standalone SQLite file and a manifest. The backup includes committed WAL data. A local digest detects accidental changes only, so protect the manifest as strongly as the data.

```sh
python3 tools/recovery.py snapshot /srv/sync/live.db /srv/backups/run-001
python3 tools/recovery.py restore /srv/backups/run-001 /srv/restore/drill-001
```

Use a new source backup ID and restore destination on each run. Keep both snapshot files immutable. Copy them to protected independent storage and recheck the digest on retrieval. Off-host automation, encryption, key management and retention policies are still required. Monitor disk space, backup progress and the last **verified restorable** checkpoint. A five-minute copy deadline can abort a busy backup. Completion time is not a guarantee of how current the snapshot is.

Restore always uses a new generation. Test it in isolation. Compare history against an independently recorded last acknowledged position for each room. Identify later acknowledged writes missing from the backup. A snapshot cannot recover those writes. Keep the former writer fenced and preserve its storage for reconciliation. Never automatically promote a stale copy. Obtain incident approval for any data loss. For a cutover, drain and stop old owners, update the authoritative routing and generation, start only the restored owner using the decoded generation in READY.json, check readiness and require client rebootstrap. Store.open_bound will enable WAL again. The restore checksum describes the initial file only and becomes stale once the store is opened for writes.

The release drill verifies live WAL capture, refusal to overwrite, digest and receipt checks, generation rotation, stale-open refusal, a replayed batch, and different histories at the same sequence. It does not simulate power loss, regional outage or quorum failover.

See [SQLite online backup](https://sqlite.org/backup.html), [WAL-reset fix](https://sqlite.org/wal.html), [synchronous modes](https://sqlite.org/pragma.html#pragma_synchronous), [SQLite downloads](https://sqlite.org/download.html).
