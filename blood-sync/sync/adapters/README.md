# Blood Sync extensions

The native worker embeds the Blood store. Node handles shard routing, compression and Yjs. The motion module uses browser-compatible JavaScript. Python handles operator-initiated backups. These are embeddable components. The old socket benchmark still uses its fixed workload.

## Build and test

Use the Blood and SQLite setup in ../RECOVERY.md. Run the following from the `blood-sync` folder with Node 24, Python 3.11+ and psutil.

```bash
source env.sh
cd sync/adapters
npm ci --ignore-scripts
bash build.sh
npm test
python3 profile.py --max-old-space-size=32 --max-semi-space-size=2
cd ../tools
python3 -m pip install -r requirements-s3.txt
python3 s3_test.py
```

`env.sh` expects Blood in `~/.blood` and SQLite in `~/.cache/blood-sqlite`. The S3 test uses a mock bucket and temporary credentials. The stale-generation test intentionally causes one worker to emit a Blood failure and verifies that the adapter refuses the store.

## Shards and documents

```js
import * as Y from 'yjs'
import { Rooms, changes, syncDoc } from './rooms.mjs'

// Provision once in a new directory. On restart use Rooms.open('./data').
const rooms = await Rooms.open('./data', 2)
try {
  const local = new Y.Doc()
  local.getText().insert(0, 'Hello')
  const delta = changes(local)
  const [receipt] = await rooms.append('tenant1/doc7', [['device1/edit1', delta]])
  const replica = new Y.Doc()
  const cursor = await syncDoc(rooms, 'tenant1/doc7', replica)
  console.log(replica.getText().toString(), receipt, cursor)
} finally { await rooms.close() }
```

Use a canonical, authorized room ID and globally unique request keys within each room. Persist the exact packed update and key for retry. Pass a known Yjs state vector as the second argument of changes to send only missing content. syncDoc applies a page at a time and returns the last applied BigInt cursor. Persist document state and cursor together. A receipt is not a read cursor. Concurrent replacements converge but can retain both insertions, so product-level undo and conflict UX still matter.

Each worker owns one SQLite file and serializes calls. A room always maps to the same worker by SHA-256 prefix modulo the provisioned count. Different rooms on different workers can commit concurrently. There is no cross-shard transaction. Never change count in place. Migrating requires a fenced copy and updated route and generation. Protect the shard manifest and binary generation files independently of the data. A generation check on startup cannot replace session checks or fencing an old owner. A worker exit or 15-second call timeout requires supervision and retry with original keys after reopening.

Each shard admits up to 256 queued calls or 4 MiB of request bodies. A group can contain up to 256 single-delta requests and 1 MiB total. One conflict aborts its group. One update must fit in 65,536 bytes including the codec tag. pack uses raw DEFLATE only when smaller and unpack limits an inflated result to 1 MiB. Keep credentials and secrets out of compressed user data. Bound document size and validate untrusted Yjs updates before storage. Large snapshot chunking and full client outbox management are separate tasks.

## Motion and prediction

1. Create a Grid per authorized world, update integer positions and remove departed IDs. nearby selects the closest visible candidates within a radius up to the cell width. Apply authorization and occlusion separately. The grid inspects nine cells and sorts candidates, so dense hotspots need separate profiling.
2. Share a Broadcast only among viewers permitted to see exactly the same entities. Publish strictly increasing positive ticks with up to 255 entities, uint16 IDs and signed int16 positions. Reset both endpoints when the session changes or before tick wrap. A frame lists the entire visible set. Removing an ID removes it from the view. Absolute frames refresh every 20 ticks. Compact signed-byte offsets refer to the current keyframe. Large movements and new IDs use absolute coordinates.
3. Give each peer a Cadence and provide measured RTT, loss fraction, queued bytes, throughput and worst-case frame bytes to feedback. Call send(peer, milliseconds) on updates. The peer exposes bufferedAmount, cadence, baseAck and a read-only send(bytes) callback. Send a keyframe acknowledgment only after Viewer.receive applies that keyframe. On resync clear baseAck. Treat stale frames as drops. The channel retains one keyframe and the latest frame. Transport queues still need their own limits.
4. Predict movement with new Predictor(initialState, pureFixedStep). Pass each input to input(command) and transmit its returned sequence with the command. Reconcile with increasing server ticks, the last contiguous acknowledged input and authoritative state. After 120 unacknowledged inputs, pause prediction and request a fresh state. The server validates gameplay.

## Incremental S3 backup

Use one trusted bucket prefix per shard. Set up a private, versioned, encrypted bucket with restricted permissions and an independent catalog for the returned snapshot IDs. The following commands would access a configured service. They were tested only with Moto.

```bash
python3 ../tools/s3_snapshot.py BUCKET tenant1/shard0 ./data/0.db
python3 ../tools/s3_snapshot.py BUCKET tenant1/shard0 ./new-restore --restore SNAPSHOT_ID
```

The existing SQLite backup API produces a full validated local copy. Upload divides it into 1 MiB content-addressed blocks. Only new blocks are uploaded, and an immutable manifest is written last. Existing blocks are checked by stored checksum or downloaded if the provider omits it. Restore verifies the manifest against its trusted ID and checks every block and the full database before generating a fresh history. Follow ../RECOVERY.md to fence old writers, reconcile any lost tail, install the new database and update the shard generation file and manifest before starting clients. A snapshot per shard is not an atomic global snapshot. Do not delete shared blocks until no retained manifest references them. Scheduling, retention, authenticated catalog storage, replication and cloud IAM testing remain deployment work.

## Measurements

Three local runs under the existing two-core quota for each Node configuration. See measurements.jsonl and bounded.jsonl. Commit timings exclude generating updates, verifying replicas and worker startup. One shard ran first each time. This is a small workload comparison, not a sustained capacity claim.

On this disk with 10,000 people, one writer was at least as fast as two: see [saving in parallel](../../COMPARISON.md#measured-saving-in-parallel). New servers start with one.

| Metric, median | Default Node heap | Smaller Node heap |
|---|---:|---:|
| One shard, 100 grouped commits | 163 ms | 188 ms |
| Two shards, same commits | 94 ms | 138 ms |
| One native worker peak PSS | 2.70 MiB | 2.71 MiB |
| Both native workers combined peak PSS | 3.06 MiB | 3.05 MiB |
| Node driver including Yjs and synthetic data | 139.98 MiB | 74.96 MiB |

Each run generated 100 independent concurrent edits to the same text selection in each of 100 documents. It checked the resulting 10,000 inserts with two replicas per document, one receiving updates in reverse order. The clients were generated offline, then the 100 room batches were submitted concurrently. They were not 10,000 simultaneous WebSocket sessions.

The grid test queried 10,000 positions and selected 24 per observer. One moving group at a modeled 400 ms RTT and 5% loss sent 50 frames totaling 6,930 payload bytes over ten simulated seconds. Encoding the same 50 frames as full positions would cost 8,850 bytes. Separate tests check a skipped delta, stale packet rejection, correction replay and reuse of a single buffer by 10,000 mock recipients. No real network loss or radio performance is inferred from this workload.

The emulator snapshot drill transferred 4,980,736 chunk bytes initially and 1,896,448 after one added 60,000-byte delta. Both versions restored, and a damaged chunk failed validation. Actual savings depend on SQLite page layout and churn.
