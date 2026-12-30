# Blood Sync private service

**Release decision — synthetic pilot only.** This is a working Node 24 TLS gateway over either the Blood SQLite workers or PostgreSQL. It is not approved for customer data. Local tests use disposable credentials, certificates and storage. No deployment, cloud data transfer or public listener was created.

## Status

| Roadmap area | Implemented and exercised | Still required before launch |
|---|---|---|
| Ordering and retry | Keyed receipts, conflicts, atomic groups, crash and replay on both stores | Power-cut tests on deployment volumes, investigate the original intermittent storage failure |
| Transport and access | TLS 1.3, server-resolved tenant, device and membership, role checks, revocation, per-session generation | Managed identity and enrollment, key rotation, independent review, handshake limits at the edge |
| Recovery | Offline SQLite outbox, atomic page application, generation refusal, verified WAL snapshot, protected S3 drill | Real cross-account AWS restore, externally protected receipt catalog, regional objectives and drills |
| Replication | Synchronous PostgreSQL standby, term checks, single gateway ownership and scripted failover on one machine | Independent hosts, external quorum and fencing controller, automatic routing and real partition tests |
| Load management | Per-peer, tenant and process limits, shared broadcasts, backpressure, measured TLS bursts and slow readers | Peak memory and commit latency budget, skew and overload sweeps, full-day external test |
| Collaboration | Yjs overlapping changes through authenticated TLS, presence, motion adapter and input reconciliation | Application-specific edit validation and undo, authoritative game simulation, adaptive interest routing in the gateway |
| Operations | Health, protected metric counters, correlated commit traces, monitoring CLI, systemd templates and staged cutover procedure | Install on target hosts, configure alerts, sustained capacity, rollback rehearsal with a real control plane |

## Reproduce

From the workspace root use Bash. See ../../RECOVERY.md for the pinned native build on other machines. The service uses Node 24, OpenSSL, Linux, PostgreSQL 17 tools for failover, Python 3.11+ and the locked npm dependencies. Set the descriptor limit to at least 16,384 per process.

```bash
source env.sh
cd sync/adapters
npm ci --ignore-scripts
bash build.sh
npm test
cd service
bash check.sh
PATH=/workspace/toolchain/pg/usr/lib/postgresql/17/bin:$PATH node failover.mjs
```

The failover drill starts private temporary Unix-socket databases as the calling non-root account. It uses trust authentication only inside a private directory. Never point it at persistent databases. The test stops its primary immediately, verifies the acknowledged tail on the survivor, promotes it, increments the term, rebuilds a synchronous standby and reconnects. A refused write with no standby is expected. The deployment test kills a disposable worker and expects the gateway to exit unhealthy. It starts another gateway and checks receipt continuity. No daemons are installed by these tests.

## Start a synthetic SQLite pilot

Use a private working directory and a trusted certificate matching the host. Create users.json containing entries like the following, with a real future expiration in Unix milliseconds. Replace the illustrative expiration.

```json
[{"tenant":"pilot","user":"u1","device":"laptop","rooms":["chat"],"write":true,"expires":1900000000000}]
```

```bash
node provision.mjs /var/lib/blood-sync/pilot /etc/blood-sync/tls.crt /etc/blood-sync/tls.key users.json
node server.mjs /var/lib/blood-sync/pilot/server.json
```

New stores get one storage writer. Pass a number after `users.json` for more, which helps when the files sit on separate disks and keeps one stopped writer from pausing every room. The count cannot change later. Provisioning refuses an existing directory. Distribute enrollment.json tokens individually through an authenticated channel and remove the plaintext enrollment file from the service host after enrollment. Keep the token hashes and metrics secret private. Pin the approved shard generations in independently protected deployment configuration. Do not recover the trust policy from a restored database. The default listener is 127.0.0.1:8443. The server reads certFile, keyFile, metricsFile, policyFile, backend and routing configuration once at startup. Set trace to true for opaque per-request admission and commit timing events. The sample does not provide a public sign-in route.

Replace the complete policy file atomically and signal SIGHUP. Changed or withdrawn grants terminate existing sessions. Malformed policy reload withdraws all grants. Writes already dispatched to storage can finish. Revocation cannot recall previously transmitted data. Rotate TLS material and metric credentials by a drained restart. SIGTERM marks the gateway unready and allows up to five seconds for application queues, with a final twenty-second process deadline. A lost worker or lost PostgreSQL authority causes a nonzero exit. Configure a supervisor and guard against repeated failed restarts. The supplied systemd templates assume /opt/blood-sync, /etc/blood-sync and /var/lib/blood-sync. Replace runtime paths and account ownership for the target system.

## Wire and offline behavior

Use one session per authorized room. The connection URL is wss://host/v1/ROOM with an Authorization Bearer header. Tokens are random 256-bit opaque values. The session derives tenant, device and user from its policy. The database room key includes tenant and room. Receipt keys include user, device and client-generated ID. Only a fixed audience may share a room. Do not mix private records with broadcast data. Wire v1 requires the room and generation returned by hello. It rejects mismatches. JSON envelopes carry base64 deltas, decimal string cursors and at most one outstanding durable request per connection. A loss of the reply can leave an unknown commit outcome. Retry the original ID and exact bytes.

```js
import { Session, Replica } from './client.mjs'
const options = {url:'wss://127.0.0.1:8443', room:'chat', token, ca}
const session = await Session.connect(options)
const local = new Replica(privateDbPath, session.binding)
try {
  local.enqueue(Buffer.from('hello'))
  await local.sync(session)
  console.log(local.cursor())
} finally {
  session.close()
  local.close()
}
```

Create one private local file per exact identity, room and generation. Run one sync loop per file. After first enrollment, reopen offline using the saved binding. Use Replica.follow(options, abortSignal, onChange) to reconnect with jitter, listen for notifications and poll every five seconds. Pull pages supply the authoritative sequence. Events are wakeups. The client handles an acknowledged push separately from advancing the applied cursor. A lost reply leaves the ID in the outbox. Received bytes and the cursor commit in one transaction. Rebuild Yjs state using document() only on a document room. Do not mix codecs. The local outbox and replay history currently grow with retained records. Restrict local file access, monitor storage and never prune log rows without checkpoint and receipt support. A resync error requires explicit reconciliation into a new local file. No offline edits cross generations automatically. The client is for Node, not browser IndexedDB.

Each gateway holds a 16 MiB admission budget and a separate 16 MiB outstanding-send budget. Writes have a 4 MiB tenant cap. Each shard admits at most 256 requests and 4 MiB of request bodies. These are payload limits, not process RSS bounds. Durable sends above 192 KiB per peer disconnect that reader. Live frames above the 4 KiB queue threshold are discarded. Limit application frames to 90,000 bytes including encoding. Initial pages target 4 KiB, with one whole record allowed up to 65,536 bytes. Local groups have at most 64 items. Conflicts split into smaller independent writes. Live traffic is replaceable and scoped to the room. Keep authority and simulation validation outside of client-originated presence.

## Replicated deployment

Apply postgres.sql once to an empty dedicated database with a migration role. Configure a separate non-superuser runtime login with schema usage, SELECT on the three tables, INSERT on sync_heads and sync_events, UPDATE on sync_heads.head and sync_authority.barrier, and access to required replication state via pg_read_all_stats. Restrict schema creation and use a trusted search path. Maintain exactly one approved synchronous candidate named standby with synchronous_standby_names set to standby. Require fsync, authenticated replication and protected primary/replica links. The service sets synchronous_commit to remote_apply in each transaction. It will refuse to start without write authority. Verify the managed provider supports these invariants before selecting this adapter.

Use the same TLS and policy fields as for SQLite. Set backend to postgres, generation to the sync_authority UUID, term to the externally approved decimal term and pg to an object containing host, port, user, database, passwordFile and caFile. Network PG connections require TLS verification. The local test uses a private Unix socket. Acquire the single-owner advisory lock before serving and force a replicated barrier. Transactions check generation, term, primary state and synchronous standby. A committed request is ordered by a locked room head. The single connection serializes calls. Scale by independent routing domains after measuring this path. The ten-thousand-client runs used Blood SQLite, not PostgreSQL.

**Emergency cutover.** Pause admission, disable automatic restarts of the old owner, isolate the failed primary at the storage or network layer and verify that it cannot write. Only promote an eligible replica known to contain the acknowledged WAL. Do not promote during ambiguous authority. Increment the externally controlled term, install a fresh synchronous candidate and switch the pinned route. Verify replay of a known receipt before allowing traffic. An advisory lock is local to one primary and cannot fence two independent primaries. A promotion that preserves history keeps the generation. A backup restore requires a new one. Do not roll back onto stale data.

## Operations and rollout

* GET /ready reports readiness. GET /metrics requires its own Bearer secret and returns counters, commit latency buckets, queue pressure, outstanding page age, CPU, RSS and event loop delay. SQLite workers also expose WAL and free-space totals through the gateway. Set drillFile to the protected backup job's verified marker. Run node check.mjs monitor.json from monitoring infrastructure with endpoint, certFile, metricsFile, maxRssMiB, requireDrill and maxBackupAgeSeconds. Wire failures to the on-call system. Use deltas over time for rates. Do not collect access tokens, raw messages or per-user labels.
* Before a change, record the active generation, term and a known acknowledged cursor. Verify a fresh backup and application compatibility on a copy. Apply additive schema changes first. Test a new binary on an isolated synthetic tenant. Move one complete routing domain at a time after the previous writer drains. Never run two independent writable authorities for a tenant. Stop rollout on receipt loss, access leakage, unexplained storage errors, unbounded queues, failed recovery or capacity gate violations. Roll back to a compatible binary using the same current authority and history. Rehearse irreversible migrations using separate data before cutover.
* Keep all history until there is a monotonic head independent of the retained log, an atomic snapshot watermark and a defined deduplication horizon. Current adapters intentionally perform no destructive pruning. Rate limits and backup jobs do not replace a retention design.
* For SQLite backups install ../../tools/requirements-s3.txt in an isolated venv. Run python3 ../../tools/vault_test.py against Moto. The blood-vault@ timer templates are opt-in. A real configuration requires profile, bucket, owner, kmsKey, retentionDays, prefix, database and receipts. Provision a separate AWS bucket owner, versioning, Object Lock, approved customer-managed KMS keys and a private receipt directory. Verify recovery-key access independently. The operator must explicitly approve real COMPLIANCE retention because it cannot be shortened. The job extends reused chunk retention, seals version-specific catalog entries and restores them in a temporary directory before publishing a marker. Retain the receipt off-host. Recover with vault.py CONFIG --recover RECEIPT --destination NEW_DIR. Follow ../../RECOVERY.md and reconcile every missing acknowledged tail before activation. Configure separate physical backups and point-in-time recovery for PostgreSQL.

## A relay in front

A relay keeps its own list of tokens, so it must hear when access changes. Pass `access` to the gateway. It is called with `(hash, entry)` for every token that `reload` adds, changes or removes, with `null` for a removed one. `lab/edge/heavy-serve.mjs` shows how to revoke the token in the relay and grant it again with its new expiry. Without this, a removed person can stay connected through the relay.

## Capacity checks

See [measured runs](report.html) and results/ for the raw observations. Run the following separately in this directory on an isolated Linux test machine with user namespaces, iproute2 and iptables. The driver creates a private network namespace. The loss rule drops every hundredth inbound TCP packet with PSH set on the test gateway port. The paced relay schedules encrypted chunks at 64 kbit/s plus 200 ms per direction. Chunk serialization can add further delay. A direct writer sends to paced recipients. This covers one slow leg and omits radio handoffs.

```bash
SHAPE=1 NET_LOSS=1 BURST=1 SECONDS_TO_RUN=60 bash load.sh
SECONDS_TO_RUN=120 bash load.sh
python3 report.py
```

Set CANARY_CONFIG to a private JSON file and run node soak.mjs from a separate machine for the full-day test. Default duration is 86,400 scheduled seconds. Configure network shaping on dedicated test hosts separately. Use an empty disposable deployment with synthetic set to true, url set to the WSS origin, metricsFile, certFile and enrollment set to protected local file paths. The enrollment array must contain users u0 through u9999 in order in tenant load, each allowed to write to room r followed by the integer part of their index divided by 100. Issue credentials lasting longer than the run. Confirm storage headroom before starting. The local preflight estimates 13.0 GB for 100 rooms with bursts, while only about 4.3 GB was available here. Monitor actual disk, CPU and peak memory in the server cgroup. The remote driver samples gateway process metrics only. The remote protocol was tested on loopback.

The harness measures event receipt, not durable application by every client. It tracks one writer per room. It drains pending events before a planned reconnect. Separate functional tests cover lost replies and replay. The first 90-second exploratory run sent more than one outstanding write per connection and triggered busy responses. Subsequent runs queue client writes and include that wait in delivery time. The 120-second burst test predates heartbeat staggering and buffer reuse. The final paced test includes cleanup of disconnected heartbeat subscribers. Use the same configuration for repeated trials before estimating an optimization effect. Check the histogram bucket containing p99 against the 100 ms queue and commit target. The test pass flag covers delivery and receipt counts only.

## Admission and recovery under pressure

The TCP listener accepts a bounded queue of 1,024 pending peers. It starts at most six TLS handshakes per 10 ms pump, rejects queued sockets older than five seconds and bounds the first header after TLS. Handshakes can still consume resources in flight. Enforce request and handshake budgets at the ingress. Watch handshakeQueue, handshakeQueuePeak and handshakeRejected. Revalidate the TCP to HTTPS handoff after any Node upgrade.

For SQLite, configure minFreeBytes in server.json. The default reserve is 1 GiB. Free space is sampled at startup and every two seconds. If the sample fails or falls to the reserve, readiness returns 503, reads remain available on the listener and new writes return unavailable before dispatch. A previously dispatched transaction can still finish. This guard cannot guarantee the filesystem won't fill between samples. The deployment test sets a deliberately high reserve and verifies replay after lifting it. Actual media failure and full-volume recovery still require a dedicated test disk.

Within one SQLite shard, independent writes can now share a transaction across rooms. Each room keeps its own sequence and receipt scope. A conflicting group rolls back before splitting. Rebuild the native worker with the adapter. The private IPC convention uses a zero room length for per-record room IDs in a write group. PostgreSQL continues to group only within a room.

A committed write can wake many subscribers. The gateway now services up to 128 durable notification recipients per event-loop turn, sharing the encoded message. The delivery queue admits up to 4 MiB of encoded notices and 65,536 outstanding recipient sends. The gateway starts refusing new writes above 3 MiB or 49,152 pending sends. If already committed work exceeds the hard limit it counts missed notices in noticeOverflow. The durable log remains authoritative. Always poll for recovery and apply ordered pages. Acknowledgment only means storage committed. Monitor noticeBytes, noticePeers and noticeOverflow. Live presence remains best effort.

See ../../../loadkit/README.md for the reusable HTTP and WebSocket drivers. The LoadKit Blood scenario verifies each author's receipt. The separate soak harness verifies fan-out and weak links.

The soak client retries transient busy, overload and unavailable responses up to eight times with increasing jitter, capped at two seconds per wait. Count attempts, retries and original offers separately. On a failed run, percentiles describe only completed deliveries. The 30-second burst trial and its repeat used BURST=10 SECONDS_TO_RUN=30 bash load.sh. The repeat did not encounter a rejection. Run node retry.test.mjs to force exactly ten initial refusals locally. The general-purpose LoadKit driver treats errors as failures.

## Local shard supervision and replay tuning

Pixelroom starts the SQLite supervisor automatically. To opt in on the standalone gateway set `"superviseShards": true` in the server configuration. The default retains process-wide draining on worker failure. A supervised replacement waits for the old worker to close, reopens with the generation file, and checks its reported generation against the approved in-memory manifest. Each shard can make three restart attempts per rolling minute with increasing delay. A failed generation check or exhausted budget leaves the shard unavailable. Inspect the protected metrics `workers` array, repair the underlying issue and restart the service after verifying the approved history. Existing clients on other shards continue to work. The strict readiness endpoint still reports 503 while any shard is down. Account for that behavior before configuring external load balancers.

The supervisor only coordinates local child processes owned by one gateway. Deploy one owner per directory. It cannot provide cross-host fencing or restore missing data. Client retries must preserve the original ID and bytes.

`catchupBytes` accepts integers from 4096 through 16384. The default is 4096. Pixelroom uses 16384 for a backlog of at least 32 events when the shared group has sufficient outbound capacity. Other reads use 4096. A single larger valid record may exceed the page target. Measure slow readers and peak process memory before increasing this in a deployment.
