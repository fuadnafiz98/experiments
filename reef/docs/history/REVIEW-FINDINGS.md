# Review findings (code at commit 8f3e401)

Five of six reviewers finished (the `tests` reviewer was stopped before reporting). Adversarial verification finished only for writes-schema and storage; the other dimensions are UNVERIFIED and must be reproduced before fixing.


## writes-schema (verified)

### [high] Untyped empty array followed by a scalar of the same attribute causes 500s on patches, filter writes, conditional writes and copies
- Where: `reef/schema.py:537`
- Verdict: confirmed - Reproduced with my own script /tmp/claude-0/s/917863154995/scratchpad/review/verify-ws/v.py (and v2.py) via TestClient. After upserting {'id':1,'tags':[]} and then {'id':2,'tags':'abc'} (both 200), I observed: delete_by_filter -> 500; patch_by_filter -> 500; copy_from_namespace -> 500; a single batch mixing [] and 'abc' into a new namespace -> 500; patch of row 1 -> 400 'Invalid value for tags: Expected string value'. The query endpoint still returns row 1 with tags: [] under a string schema.

The reported scope is overstated in two places. In my run a plain patch_rows on a different row (id 3) returned 200, and so did a conditional upsert or conditional patch that does not read the poisoned row. Rows are loaded lazily, so the 500 only occurs when the write scans the namespace (filter writes, copy) or point-reads the [] row (a conditional upsert targeting id 1 returned 500). So it is not 'every write that computes query billing'.

Recovery is easier than reported: a full upsert of row 1 with a string value, or deleting id 1, clears the condition, after which delete_by_filter returned 200. The [] followed by a []string value case is benign (200s). Severity high still stands: two valid-looking 200 writes leave filter writes and copies failing with 500 until the row is found and replaced.
- Verifier fix notes: The suggested fix is sound in direction. The most compatible option is what Blowfish does (crates/bf-engine/src/write.rs: 'Infer all types before validating rows, so an empty array can use a later non-empty value'): infer types across the whole batch first, then reject or null a [] that conflicts with a scalar type. For already-stored rows, rejecting the later scalar write would need a namespace scan, so making value_size/logical_size tolerate a mismatched value (treat [] as size 0) is the cheap part and should be done regardless. Normalising stored [] to null on read is also acceptable.
- Description: validate_row skips type inference for an empty list (_inferred returns None) and stores the raw [] with no schema entry (schema.py lines 523-531 and 537-538). A later row, or another row in the same batch, may then infer a scalar type for that attribute, such as string. The stored [] is never checked against the new type. From then on logical_size/value_size (writes.py line 220, schema.py line 493) calls _size([]) and raises AttributeError, which is not a ValueError and so returns HTTP 500. Every write that computes query billing over the namespace fails: patch_rows on any other row, delete_by_filter, patch_by_filter, any conditional write, and copy_from_namespace out of it. Patching the [] row itself returns 400 permanently because re-validation fails. A single upsert batch containing both shapes also returns 500. The same root cause applies if the attribute is later declared explicitly, for example as bytes. Dropping the attribute through the schema clears it, since the drop strips the value from stored rows.
- Repro: Script: /tmp/claude-0/s/917863154995/scratchpad/review/writes-schema/t3.py (helper h.py builds TestClient(create_app(tmp_db, 'k'))).

c = client()
w(c,'a',{'upsert_rows':[{'id':1,'tags':[]},{'id':3,'k':1}]})
w(c,'a',{'upsert_rows':[{'id':2,'tags':'abc'}]})
w(c,'a',{'patch_rows':[{'id':3,'k':2}]})
w(c,'a',{'delete_by_filter':['k','Eq',99]})
w(c,'a',{'upsert_rows':[{'id':9,'k':2}],'upsert_condition':['k','Eq',1]})
w(c,'a2',{'copy_from_namespace':'a'})
w(c,'a',{'patch_rows':[{'id':1,'x':1}]})
w(c,'z',{'upsert_rows':[{'id':1,'tags':[]},{'id':2,'tags':'abc'}]})
- Observed: Both initial upserts return 200. Then:
- patch of another row: 500 Internal Server Error
- delete_by_filter: 500
- conditional upsert: 500
- copy_from_namespace: 500
- patch of row 1: 400 'Invalid value for tags: Expected string value'
- single mixed batch into new namespace 'z': 500

Traceback (t8.py): schema.py line 493 in value_size -> line 66 in _size: AttributeError: 'list' object has no attribute 'encode'. GET schema shows tags as {'type': 'string', 'filterable': True}.
- Suggested fix: When an attribute gains a type, do not leave incompatible untyped values behind. Either reject a scalar type when existing or same-batch rows hold [] for that attribute, or normalise the stored [] to null. In addition, make value_size and logical_size tolerate a value that does not match the schema type, so a mismatch can never surface as a 500.

### [medium] Vector schema returned by the metadata endpoint is rejected when sent back with a write
- Where: `reef/schema.py:307`
- Verdict: confirmed - Reproduced in /tmp/claude-0/s/917863154995/scratchpad/review/verify-ws/v.py. Metadata schema for an implicit vector namespace is {'id': {'type': 'uint'}, 'vector': {'type': '[2]f32', 'ann': {'distance_metric': 'cosine_distance'}}}. Sending it back (whole, or only the vector entry) with an upsert returned 400 'Cannot change ann on an existing attribute'. A namespace created with ann: {'distance_metric': 'cosine_distance'} then rejected ann: true with the same 400. Sending GET /v1/namespaces/v/schema output back returned 400 'filterable must be a boolean', because that output contains filterable: None and full_text_search: None. The control case (full-text namespace metadata schema sent back) returned 200.

Cause is the plain equality at reef/schema.py line 307 (prior.get('ann', default_ann) != ann) comparing stored True against the rendered dict. The Blowfish API notes (docs/research/turbopuffer-api.md lines 155 and 162) list both `true` and the dict form as valid input and say metadata echoes the dict form, so a client that declares the schema on every write in either form will hit this. Nothing is corrupted and the failure is a clean 400, so medium is right.
- Verifier fix notes: Canonicalising ann before comparison is sound: compare the effective metric (dict's distance_metric, else the namespace metric) and late_interaction. Keep rejecting a dict whose distance_metric differs from the namespace metric, otherwise a real metric change would be silently accepted. Accepting null for filterable/full_text_search as 'unset' is reasonable, but the v1 schema round trip is the weaker half of this finding; alternatively stop emitting nulls there.
- Description: merge_schema compares the stored ann setting with the incoming one by plain equality (`prior.get('ann', default_ann) != ann`). For an implicit vector column the stored value is `True`, but the metadata endpoint renders it as `{'distance_metric': <metric>}`, which is the full form the reference API notes say the server echoes. A client that sends that schema back with a write gets 400 'Cannot change ann on an existing attribute', even though nothing changed. The notes say the schema may be sent on every write. The reverse also fails: a namespace created with `ann: {'distance_metric': 'cosine_distance'}` rejects a later `ann: true`. Embedding namespaces fail the same way. GET /v1/namespaces/{ns}/schema output cannot be sent back either, because it contains `filterable: null` and `full_text_search: null`, which merge_schema rejects.
- Repro: Script: /tmp/claude-0/s/917863154995/scratchpad/review/writes-schema/t4.py

c = client()
w(c,'v',{'upsert_rows':[{'id':1,'vector':[1,2]}],'distance_metric':'cosine_distance'})
md = c.get('/v2/namespaces/v/metadata').json()['schema']
w(c,'v',{'schema':md,'upsert_rows':[{'id':2,'vector':[1,2]}]})
w(c,'v',{'schema':{'vector':md['vector']},'upsert_rows':[{'id':2,'vector':[1,2]}]})
w(c,'v',{'schema':c.get('/v1/namespaces/v/schema').json()})
w(c,'v2',{'schema':{'vector':{'type':'[2]f32','ann':{'distance_metric':'cosine_distance'}}},'upsert_rows':[{'id':1,'vector':[1,2]}],'distance_metric':'cosine_distance'})
w(c,'v2',{'schema':{'vector':{'type':'[2]f32','ann':True}},'upsert_rows':[{'id':1,'vector':[1,2]}]})
- Observed: Metadata schema: {'id': {'type': 'uint'}, 'vector': {'type': '[2]f32', 'ann': {'distance_metric': 'cosine_distance'}}}
- resend full metadata schema: 400 'Cannot change ann on an existing attribute'
- resend vector entry only: 400, same error
- resend GET /v1 schema: 400 'filterable must be a boolean'
- v2 created with the dict form: 200; then `ann: true`: 400 'Cannot change ann on an existing attribute'

By contrast, resending the metadata schema of a full-text-search namespace returns 200.
- Suggested fix: Canonicalise ann before comparing: treat `True` and `{'distance_metric': <namespace metric>}` as equal, and compare effective metric and late_interaction on both sides. Accept null for filterable and full_text_search as 'unset' so the server's own schema output is valid input.

### [medium] Duplicate document IDs in one write are accepted and silently collapsed instead of returning 400
- Where: `reef/writes.py:154`
- Verdict: confirmed - Reproduced in /tmp/claude-0/s/917863154995/scratchpad/review/verify-ws/v.py. Two upserts of id 1 in one request: 200, rows_upserted 1, stored row is the last one ('a':'y'). Upsert plus delete of id 2: 200, rows_affected 2, rows_upserted 1, rows_deleted 1, nothing stored. delete_by_filter + upsert + patch on id 1: 200, rows_upserted 1, rows_patched 0, rows_deleted 1, and the stored row is {'id':1,'a':'new'} with the patch b=5 dropped. Two spellings of one UUID: 200 with one upserted id. I also saw duplicate ids within patch_rows and within deletes return 200.

This is a contract deviation, not intended behaviour: the Blowfish notes (docs/research/turbopuffer-api.md lines 71 and 229) say a duplicate ID anywhere in the request returns 400, and Blowfish enforces it in crates/bf-engine/src/write.rs lines 180-197 ('duplicate document ID in write request') across upserts, patches and deletes. I found no Reef test or doc that documents last-write-wins as deliberate. Medium is appropriate: no crash, but counts are wrong and a client bug loses documents silently.
- Verifier fix notes: The fix is sound: collect normalised ids across upsert_rows/upsert_columns, patch_rows/patch_columns and deletes and raise ValueError on a repeat before staging. Scope it to explicit ids only, as Blowfish does. Ids selected by delete_by_filter/patch_by_filter must not count as duplicates, because the documented order of operations explicitly allows a filter delete followed by an upsert or an ignored patch of the same id in one request. The delete_by_filter + upsert + patch example therefore should fail only because the upsert and the patch name the same id.
- Description: apply() stages operations into an overlay keyed by id and never checks for repeats. The reference API notes (blowfish docs/research/turbopuffer-api.md, lines 71 and 229) state that the same document ID twice in one write fails with HTTP 400. Reef returns 200 instead. Two upserts with the same id keep only the last, and rows_upserted reports 1 for 2 submitted rows. An id in both upsert_rows and deletes returns rows_affected 2 with nothing stored, and on a new namespace it creates an empty namespace. With delete_by_filter, an upsert and a patch on the same id, the patch is silently skipped because of the `row_id in affected['deleted']` check at line 181, while rows_affected counts both the delete and the upsert. Two spellings of one UUID in a uuid-id namespace are collapsed the same way. A client bug that would be a loud 400 upstream becomes silent document loss here.
- Repro: Scripts: /tmp/claude-0/s/917863154995/scratchpad/review/writes-schema/t1.py and t5.py

c = client()
w(c,'b',{'upsert_rows':[{'id':1,'a':'x'},{'id':1,'a':'y'}],'return_affected_ids':True})
w(c,'b',{'upsert_rows':[{'id':2,'a':'x'}],'deletes':[2]})
q(c,'b')
w(c,'c',{'upsert_rows':[{'id':1,'a':'old'}]})
w(c,'c',{'delete_by_filter':['a','Eq','old'],'upsert_rows':[{'id':1,'a':'new'}],'patch_rows':[{'id':1,'b':5}],'return_affected_ids':True})
q(c,'c')
w(c,'u',{'schema':{'id':'uuid'},'upsert_rows':[{'id':'12345678-1234-5678-1234-567812345678','a':1},{'id':'12345678123456781234567812345678','a':2}],'return_affected_ids':True})
- Observed: - duplicate upsert: 200, rows_affected 1, rows_upserted 1, upserted_ids [1]; query returns [{'id': 1, 'a': 'y'}]
- upsert plus delete of id 2: 200, rows_affected 2, rows_upserted 1, rows_deleted 1; nothing stored
- delete_by_filter + upsert + patch on id 1: 200, rows_affected 2, rows_upserted 1, rows_patched 0, rows_deleted 1, upserted_ids [1], deleted_ids [1]; query returns [{'id': 1, 'a': 'new'}], so the patch b=5 was dropped
- two spellings of one UUID (t5.py, which also sends a third distinct id): 200 with one upserted id for the pair

No case returns 400.
- Suggested fix: After id normalisation, track the ids seen across upsert_rows/upsert_columns, patch_rows/patch_columns and deletes, and raise ValueError (HTTP 400) on any repeat. Do this before staging so the request stays atomic.

### [low] Enabling filterable on an attribute with existing long strings is accepted and leaves those rows unpatchable
- Where: `reef/schema.py:262`
- Verdict: confirmed - Reproduced in /tmp/claude-0/s/917863154995/scratchpad/review/verify-ws/v.py. Upsert of a 5000-byte string into a filterable:false string attribute: 200. Schema update {'t': {'filterable': True}}: 200, rows_affected 0. Then patch_rows {'id':1,'k':2} -> 400 'Invalid value for t: String exceeds attribute size limit', and patch_by_filter on k -> the same 400. The patch does not touch t; the failure comes from re-validating the whole merged row in writes.py. It is a clean 400, reversible by setting filterable back to false or re-upserting the row, and needs an unusual sequence, so low is right.
- Verifier fix notes: Of the two options, validating only the attributes named in the patch is the safer one: it also avoids a full namespace scan under the write lock on every schema tightening. Rejecting the schema change after scanning existing rows is correct too but adds an O(N) check to schema updates. Either way the stored over-limit value would remain filterable-but-oversized if only the patch path is changed, so decide explicitly whether that state is allowed.
- Description: merge_schema lets `filterable` flip from false to true on an existing string attribute without checking stored data against the 4096-byte filterable limit enforced in _scalar (line 395). Patches re-validate the whole current row (writes.py lines 147 and 185). After the flip, every patch_rows or patch_by_filter that touches a row holding a longer value fails with 400, even when the patch does not touch that attribute. One matching row aborts an entire patch_by_filter. The schema change itself returns 200. Setting filterable back to false restores patching.
- Repro: Script: /tmp/claude-0/s/917863154995/scratchpad/review/writes-schema/t6.py

c = client()
w(c,'a',{'schema':{'t':{'type':'string','filterable':False}},'upsert_rows':[{'id':1,'t':'x'*5000,'k':1}]})
w(c,'a',{'schema':{'t':{'filterable':True}}})
w(c,'a',{'patch_rows':[{'id':1,'k':2}]})
w(c,'a',{'patch_by_filter':{'filters':['k','Eq',1],'patch':{'k':3}}})
- Observed: - initial upsert: 200
- schema change to filterable true: 200, rows_affected 0
- patch_rows on k: 400 'Invalid value for t: String exceeds attribute size limit'
- patch_by_filter on k: 400, same error
- Suggested fix: When a schema update tightens a constraint, validate existing rows inside the same transaction and reject the change if any row violates it. Alternatively, have patches validate only the attributes being written rather than the whole stored row.

### [low] The 1,024 attribute-name limit per namespace is bypassed by attributes whose values are [] or null
- Where: `reef/schema.py:523`
- Verdict: confirmed - Reproduced in /tmp/claude-0/s/917863154995/scratchpad/review/verify-ws/v.py. Three rows with 1000 distinct attribute names each, all valued []: 200, rows_upserted 3, and GET /v1/namespaces/b/schema has 1 entry. The same request with null values also returned 200 with a 1-entry schema. The same request with integer values returned 400 'A namespace can have at most 1024 attributes'.

One detail differs for nulls: querying the null namespace with include_attributes returned a row with only 1 key, so null-valued unknown keys are either not stored or not returned, and the practical bypass is the [] case, where the keys are stored and returned by queries (as seen with tags: [] in the first finding). Impact is limited to a limit bypass and schema-less stored keys, bounded by 1,024 per document and normal size limits, so low is right.
- Verifier fix notes: Not persisting untyped [] keys is sound and also removes the root cause of the first finding, but it changes query output (a row upserted with tags: [] would no longer return that key until the attribute is typed). If that visibility matters, register a placeholder schema entry that counts toward the 1,024 limit instead; that needs a type-less entry the rest of schema.py does not currently expect, so it is the larger change.
- Description: The namespace attribute limit is enforced only in merge_schema, which counts schema entries (line 348). validate_row creates no schema entry for an attribute whose value is null or an empty list (lines 523-531) but still stores the key in the document (line 538). A namespace can therefore accumulate an unlimited number of distinct attribute names, bounded only by 1,024 per document, while the schema reports only `id`. The same request with integer values is correctly rejected.
- Repro: Script: /tmp/claude-0/s/917863154995/scratchpad/review/writes-schema/t6.py

c = client()
rows = [{'id':i, **{f'a{i}_{j}':[] for j in range(1000)}} for i in range(3)]
w(c,'b',{'upsert_rows':rows})
len(c.get('/v1/namespaces/b/schema').json())
rows = [{'id':i, **{f'a{i}_{j}':1 for j in range(1000)}} for i in range(3)]
w(c,'b2',{'upsert_rows':rows})
- Observed: - 3,000 distinct attribute names with [] values: 200, rows_upserted 3; schema has 1 entry (id only)
- same request with integer values: 400 'A namespace can have at most 1024 attributes'
- Suggested fix: Do not persist keys that have no schema entry: store null/[] only for attributes that are already typed, or register a placeholder entry that counts toward the 1,024 limit. This also removes the untyped [] values behind the 500s in the first finding.


## storage (verified)

### [medium] Async copy/recall is stranded in 'running' forever if its background completion hits a busy writer lock (no retry until process restart)
- Where: `reef/operations.py:69`
- Verdict: confirmed - Reproduced with my own script /tmp/claude-0/s/917863154995/scratchpad/review/storage-verify/v1.py. It does not delay operations.complete; instead a second sqlite3 connection takes BEGIN IMMEDIATE immediately after enqueue() commits (another writer winning the lock race) and holds it 16.5 s. Observed: submit 202 after 15.0 s (complete() hit the 15 s busy timeout inside the BackgroundTask); a later normal write returned 200 (lock free); polls returned 200 {"status":"running","progress":"copy: queued"} repeatedly; dst metadata 404; pending count (1,). After back-dating operations.created by 2 h the poll still returned 200 running, because pending rows are exempt from expiry. Only a fresh create_app() entered as a lifespan context (recover()) finished it: 'namespace cloned successfully'. Code confirms nothing catches or re-queues: api.py start_copy/evaluate_recall use tasks.add_task(operations.complete, ...) and recover() is called only at api.py:118. The trigger needs a writer holding the lock for more than 15 s, which the documented embedding-call-under-write-lock or a large sync copy makes realistic, so medium stands. I also probed async recall with malformed bodies (v1b.py) looking for a non-ValueError escape that would strand permanently; none found, all ended in a finished error state.
- Verifier fix notes: Suggested fix is sound. A retry or drain loop must stay idempotent, which complete() already is (it re-checks the pending row inside the write transaction). When recording a terminal error for unexpected exceptions, _finish() itself needs the write lock, so it also needs retry; otherwise the same stranding recurs. A periodic drain of `pending` using the recover() code path is the simplest robust option.
- Description: api.start_copy / evaluate_recall commit the operation + pending row, return 202, then run operations.complete() as a Starlette BackgroundTask. complete() opens store.transaction(write=True) (BEGIN IMMEDIATE, 15 s busy timeout). If another writer holds the SQLite write lock for longer than 15 s (large upsert, a big synchronous copy, or the documented embedding call under the write lock), complete() raises sqlite3.OperationalError inside the background task. Nothing catches it, nothing re-queues it, and the only replay path is operations.recover() at process start. The client already received 202 and polls a row that says status=running / progress='copy: queued' indefinitely; the pending row is exempt from the one-hour expiry, so it never turns into an error or a 404 either. The same applies to any other unexpected exception escaping complete(). Net effect: an accepted durable job is silently not executed for the lifetime of the process.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/storage/stuck.py (run with the reef venv python). It creates namespace src, submits POST /v2/namespaces/dst/async {copy_from_namespace: src} through TestClient(create_app(path,'k')), and while the background task is about to run, a second sqlite3 connection holds BEGIN IMMEDIATE for 17 s (stand-in for a long writer; operations.complete is only wrapped with a 0.6 s delay to order the interleaving). After the blocker rolls back it polls the Location URL three times, then checks dst metadata and the pending table.
- Observed: submit 202 {"token":"_kDpEtsqb5AZzyJyov0C2hb_9tpXgEpC"}
elapsed 15.6
poll 200 {"status":"running","start_time":"2026-12-14T15:36:06.408849Z","progress":"copy: queued"}   (x3, lock long since released)
dst exists? 404
pending rows (1,)
- Suggested fix: Wrap the background invocation so failures are handled: retry complete() with backoff on sqlite3.OperationalError (or run a small in-process worker loop that drains `pending` periodically, the same code recover() uses), and for non-retryable exceptions record a finished error result via _finish() so pollers see a terminal state.

### [medium] Global Readers.lock is held across the full cold scan of a pinned namespace, stalling queries on every other namespace
- Where: `reef/readers.py:113`
- Verdict: confirmed - Reproduced with /tmp/claude-0/s/917863154995/scratchpad/review/storage-verify/v2.py (120k-row `big`, 1-row `tiny`, 4 trials per condition, tiny query started 100 ms after a concurrent big query). Observed tiny latency: baseline [8, 5, 5, 5] ms; while UNPINNED big is scanned [25, 27, 27, 32] ms (GIL contention only); big PINNED with one 1-row write before each trial [462, 501, 509, 473] ms; big pinned and warm [7, 5, 12, 4] ms. So the unrelated namespace's query is blocked for roughly the whole reload, about 18x worse than the unpinned case. Code matches: readers.py submit() runs scan() inside `with self.lock` on a generation miss, and the unpinned path calls self.release(name), which takes the same lock. HANDOFF only says pins share RAM and CPU, so this is not a documented limitation. Downgraded to low: it is a latency/isolation defect bounded by one scan duration per write to a pinned namespace, with no wrong results or data loss.
- Verifier fix notes: Direction is right, but two caveats. (1) If the scan moves outside the lock, pool.submit() must still be protected against a concurrent replace/release that calls shutdown(wait=False) on the pool just looked up; otherwise submit raises RuntimeError ('cannot schedule new futures after shutdown') and the query returns 500. Keep the submit under the lock or catch and retry. (2) Concurrent misses will double-scan and an older snapshot may overwrite a newer entry; that is harmless for correctness because of the generation check, but a per-namespace lock or shared future avoids the doubled memory. Skipping release() when the name is not in self.pools is safe.
- Description: Readers.submit() takes the single process-wide self.lock and, on a generation miss, performs the whole SQLite scan + JSON decode (+ decrypt) of the pinned namespace while holding it (lines 113-121). Every unpinned query on any other namespace also needs that lock, because the pin-absent path calls self.release(name) (line 109 -> 99), as do DELETE and PATCH metadata. Since every write to a pinned namespace changes its generation, the next query after each write reloads it under the lock. So one large, frequently written pinned namespace serialises all /v2 query traffic in the service behind its reload (and those blocked requests sit with an open SQLite read transaction). HANDOFF says pins share RAM and CPU, but not that pinning one namespace blocks reads of unrelated ones; the unpinned scan of the same namespace does not have this effect.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/storage/hol.py: creates `big` (150k small rows) and `tiny` (1 row) via TestClient; times a `tiny` query (rank_by id asc, top_k 1) started 150 ms after a concurrent `big` query in three situations: big unpinned, big pinned + cold, and big pinned after a single one-row write to big.
- Observed: tiny baseline ms (big unpinned): [25, 11, 7]
tiny ms while UNPINNED big is being scanned: 65
tiny ms while PINNED big cold-loads: 509
big cold pinned query ms: 871
big warm pinned ms: 145
tiny ms after one write to big (reload): 931
- Suggested fix: Do not scan under the global lock. Use the lock only to look up/replace the dict entry: on a miss, release it, scan, then re-acquire and install (or use a per-namespace lock / future so concurrent misses for the same namespace share one load). Avoid taking the lock at all on the unpinned path when the name is not in self.pools (e.g. check membership first).

### [low] In-flight pinned query re-installs the snapshot after DELETE/unpin released it; the deleted namespace's rows and worker thread are never evicted
- Where: `reef/readers.py:121`
- Verdict: confirmed - Reproduced end to end over HTTP with /tmp/claude-0/s/917863154995/scratchpad/review/storage-verify/v3.py. Instead of calling Readers.submit directly, a real POST /query on a worker thread is paused after its snapshot is established (inside readers.partitioned, before cache.submit) while DELETE runs. Observed: delete {'status': 'OK'} pools: []; in-flight query returned 200 and pools became {'p': (2000, 2040890)}; later queries on p returned 404 twice; namespace list empty; still cached {'p': (2000, 2040890)} with thread 'reef-read_0' alive. The unpin variant (PATCH pinning: null during an in-flight query) also re-installed the entry, but it self-healed on the next query to that namespace via the pin-is-None release path, so only the delete case leaks until restart or name reuse. The race window is narrow (between a query's first read and cache.submit) and the leak is bounded to one snapshot per deleted name, so low is right.
- Verifier fix notes: A release epoch/tombstone checked at install time works, but the epoch map must not itself grow per deleted name without bound. Calling cache.release(name) on the Missing path of the query handler is the cheapest self-heal, though it only fires if someone queries the deleted name again. Reconciling self.pools against the pins table is the most complete.
- Description: api.delete (api.py:256-261) and PATCH metadata commit and then call cache.release(name). A query whose SQLite snapshot predates that commit still sees the pins row, so when it reaches Readers.submit() after the release it scans its old snapshot and stores (generation, pool, rows, size) back into self.pools. Eviction only happens from submit() (pin missing in the caller's snapshot) or release(); once the namespace is deleted, every later query fails in store.info() with 404 before reaching submit(), so the entry - the full decoded document set plus a ThreadPoolExecutor - stays in memory until a namespace with the same name is created and queried or the process exits. Each delete of a pinned namespace under read load can leak the whole namespace's decoded contents (also plaintext of an encrypted namespace) for the process lifetime.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/storage/leak.py: builds a pinned namespace `p` (2000 rows x 1 KB), then deterministically interleaves: open store.transaction() and read info (reader snapshot) -> DELETE /v2/namespaces/p via TestClient (commit + release) -> readers.submit(db, info, body) with the reader's snapshot -> three more queries on the deleted namespace.
- Observed: delete: {'status': 'OK'} | pools after delete: []
namespace now: 404
pools after late reader: {'p': (2000, 2040890)}
query deleted ns: 404 (x3)
still cached: {'p': (2000, 'bytes=2040890')} threads: ['reef-read_0']
- Suggested fix: Make stale installs impossible or self-healing: e.g. keep a per-name tombstone/epoch bumped by release() and refuse to install a pool whose load started before the latest release; or on the Missing path in the query handler call cache.release(name); or periodically reconcile self.pools against the pins table.

### [low] Async operation results (recall ground-truth ids and vectors) outlive namespace deletion: still pollable and still on disk
- Where: `reef/api.py:259`
- Verdict: confirmed - Reproduced with /tmp/claude-0/s/917863154995/scratchpad/review/storage-verify/v4.py. After async recall with include_ground_truth and DELETE /v2/namespaces/secret: poll returned 200 with ground_truth containing {"id":0,"vector":[0.0,1.0],...}. After re-creating `secret` with a different single row (id 99), the same token still returned 200 with the old namespace's id 0. After back-dating created by 2 h the poll returned 404, but the row was still on disk: [('secret', 377)]. Caveats that keep this at low, bordering on informational: (a) the token is a 24-byte secret and the poll still requires a grant covering that namespace name, so there is no cross-principal exposure; (b) HANDOFF item 8 already documents 'results are available for one hour after completion, with old rows cleaned on subsequent submissions', and priority 6 lists 'test async recovery across namespace deletion and recreation' as open work, so the cleanup-only-on-next-submission part is a documented limitation; (c) results for encrypted namespaces are sealed. The undocumented residue is that deletion does not purge that namespace's finished operation results and a re-created namespace of the same name serves its predecessor's results.
- Verifier fix notes: Deleting finished operations for the name inside the delete transaction is safe. Do not blindly delete pending ones: complete() tolerates a missing pending row (returns early), so removing them is functionally safe, but a queued copy INTO that name would be silently cancelled and its token would 404; decide that explicitly. Timer or poll-time expiry is an independent improvement.
- Description: Deleting a namespace cascades docs, payloads, layouts, pins, branches and write_windows, but `operations` has no relationship to `namespaces` and the delete handler does not touch it. A finished async recall with include_ground_truth stores document ids and vectors of the namespace in operations.result; after DELETE the poll endpoint keeps returning them for an hour, and the row itself is only removed by the cleanup statement in operations._schedule (operations.py:34), i.e. only if someone later submits another async operation - otherwise the deleted namespace's vectors stay in the database file (and in every backup) indefinitely. For unencrypted namespaces this is plaintext. It also means a namespace re-created under the same name inherits pollable results from its predecessor.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/storage/ops.py: create namespace `secret` with 3 vector rows; POST /v1/namespaces/secret/_debug/recall with header Prefer: respond-async and body {rank_by:[vector,ANN,[0,1]], include_ground_truth:true}; DELETE /v2/namespaces/secret; GET the Location URL; then inspect the operations and docs tables with sqlite3.
- Observed: recall 202
delete {'status': 'OK'}
poll after delete 200 {"status":"finished",...,"result":{"success":{"avg_ann_count":3.0,...,"ground_truth":[{"query_vector":[0,1],"nearest_neighbors":[{"id":0,"vector":[0.0,1.0],"$dist":0.0},{"id":1,"vector":[1.0,1.0],"$dist":1.0},...
rows on disk: [('secret', 377)] (0,)   # operations row remains, docs count is 0
- Suggested fix: In the namespace delete transaction also delete finished operations for that name (DELETE FROM operations WHERE name=? AND token NOT IN (SELECT token FROM pending)), and decide explicitly what to do with pending ones (cancel recalls). Additionally run the expiry cleanup on a timer or at poll time rather than only on the next submission.

### [low] Copy/branch into a pre-created empty namespace silently drops its pin (and creation time) while keeping its sharding/encryption
- Where: `reef/store.py:215`
- Verdict: confirmed - Reproduced with /tmp/claude-0/s/917863154995/scratchpad/review/storage-verify/v5.py for both copy and branch. Copy: before {'pinning': {'replicas': 3}, 'sharding': {'num_shards': 4}, 'created_at': '...36.471648Z'}; 200 'namespace cloned successfully'; after {'pinning': None, 'sharding': {'num_shards': 4}, 'created_at': '...36.509165Z'}. Branch: identical outcome ('namespace branch successful', pinning None, sharding 4 kept, created_at changed). Cause is store.py copy(): DELETE FROM namespaces WHERE name=? cascades pins and write_windows, and only the layout is restored from saved defaults. Impact is limited to losing a performance setting and resetting a timestamp; query results stay correct (the namespace just falls back to unpinned scans). A new created_at for a namespace whose contents were replaced is arguably defensible; the pin loss is the real inconsistency given the layout is deliberately preserved. tests/test_storage_edges.py:162 only asserts the pin survives a FAILED copy (rollback), so no test defines the success-path behaviour. Nothing in the Blowfish notes specifies this case. Low is right.
- Verifier fix notes: UPDATE-in-place needs care: the current DELETE also clears any stale `branches` row on the destination, so an in-place update must explicitly delete or replace it (a copy must not keep old branch lineage), and layouts must still go through create_layout with the saved defaults. The simpler, lower-risk fix is to capture the pins.workers value before the DELETE and re-insert it afterwards with a fresh generation, optionally carrying `created` over as well.
- Description: Store.copy() reads the destination's existing layout as defaults, then executes DELETE FROM namespaces WHERE name=? and re-inserts the row. The layout is re-created from the saved defaults, but everything else that cascades from the namespace row is lost on the success path: the pins row (pinning configuration), the original created timestamp, and write_windows accounting. The operation reports plain success. A destination that was provisioned with sharding and pinning before the copy therefore ends up sharded but unpinned with no indication, which is inconsistent with how the layout is deliberately preserved (and with the existing regression test that asserts the pin survives a failed copy).
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/storage/pin.py: create src with one row; create dst with {create_namespace:true, schema:{id:uint}, sharding:{num_shards:4}}; PATCH /v1/namespaces/dst/metadata {pinning:{replicas:3}}; POST /v2/namespaces/dst {copy_from_namespace:'src'}; GET metadata before and after.
- Observed: before: {'pinning': {'replicas': 3}, 'sharding': {'num_shards': 4}, 'created_at': '2026-12-14T15:40:06.941326Z'}
namespace cloned successfully
after:  {'pinning': None, 'sharding': {'num_shards': 4}, 'created_at': '2026-12-14T15:40:06.953550Z'}
- Suggested fix: Update the existing destination row in place (UPDATE namespaces SET schema_json/metric/read_only/updated/last_write_at) instead of DELETE + INSERT, or capture and restore the pins row and created timestamp alongside the layout defaults (the invalidate trigger will still refresh the pin generation).


## query-ranking (NOT yet verified)

### [high] group_by ForEachUnique cross-product is unbounded: a ~300-byte read-only query pins a worker for minutes/hours (exponential CPU + memory)
- Where: `reef/query.py:211`
- Verdict: unverified
- Description: _group_fields places no cap on the number of group_by fields and allows the same array attribute to be expanded repeatedly under different aliases. _group_aggregates then iterates itertools.product(*dimensions) per row, materialising len(array)^k group keys (each stored in `grouped` and `originals`). With a 10-element array, each extra alias multiplies cost by 10. Any key with query permission (including a read-only grant) can exhaust CPU and memory of the single-process service with a tiny request against a tiny namespace; `limit` does not help because all groups are built before slicing.
- Repro: Script /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t4.py (TestClient via reef.api.create_app). Namespace with 3 rows, each `tags` = 10 strings. Then for k in 1..7:
POST /v2/namespaces/g/query {"aggregate_by":{"c":["Count"]},"group_by":[{"a0":["ForEachUnique","tags"]},...,{"a<k-1>":["ForEachUnique","tags"]}],"limit":1}
- Observed: ForEachUnique aliases 4 status 200 seconds 0.07 bytes 200
ForEachUnique aliases 5 status 200 seconds 0.65 bytes 235
ForEachUnique aliases 6 status 200 seconds 7.05 bytes 270
ForEachUnique aliases 7 status 200 seconds 83.44 bytes 305
(10x per extra alias on only 3 rows x 10 tags; 10 aliases would be ~1 day and tens of GB of group keys.)
- Suggested fix: Cap group_by length (e.g. <= 8 fields, and at most one or two ForEachUnique expansions / reject the same attribute expanded twice), and enforce a hard ceiling on total generated groups/combinations per query (fail with 400 when exceeded) instead of materialising the full cross product before applying limit.

### [medium] 500 Internal Server Error: Sum/Max/Product over ["Attribute", <non-numeric attr>] raises uncaught TypeError
- Where: `reef/ranking.py:207`
- Verdict: unverified
- Description: ["Attribute", name] returns the raw stored value (string, list, dict, datetime string...) without type validation (line 214). The final _number() check in rank() only runs after combination, so Sum (builtin sum), Max (builtin max with mixed types) and Product (weight * value, line 212) hit TypeError on strings/arrays/sparse maps first. TypeError is not a ValueError so the API's exception handler does not map it and the client receives a 500. Reachable from rank_by, from compute_attributes, inside multi-queries, and on the pinned-reader path. A bare ["Attribute","name"] correctly returns 400.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t1.py and r1.py. Namespace with a string attribute `name`, []string `tags`, FTS `text`:
POST /v2/namespaces/a/query {"rank_by":["Sum",[["Attribute","name"],["text","BM25","fox"]]],"top_k":10}
{"rank_by":["Max",[["Attribute","name"],["text","BM25","fox"]]],"top_k":10}
{"rank_by":["Product",2,["Attribute","name"]],"top_k":10}
{"rank_by":["id","asc"],"limit":4,"compute_attributes":{"x":["Sum",[["Attribute","name"]]]}}
Module level: reef.query.query(rows, body, schema, 'cosine_distance')
- Observed: HTTP: 500 "Internal Server Error" for all four bodies (a 30k-request grammar fuzz, fz.py, found 20 500s, all this class or the Min/Max-sparse one).
Module: TypeError unsupported operand type(s) for +: 'int' and 'str' / TypeError '>' not supported between instances of 'float' and 'str' / TypeError can't multiply sequence by non-int of type 'float'
- Suggested fix: Validate in the Attribute branch: require the schema type to be int/uint/float (or datetime only under Dist) and convert each value with _number (null -> 0), raising ValueError otherwise; alternatively wrap combination in a TypeError->ValueError guard so the request returns 400.

### [medium] 500 Internal Server Error: Min/Max aggregate on a sparse ({}f16) attribute
- Where: `reef/query.py:127`
- Verdict: unverified
- Description: _aggregate_spec rejects Min/Max only for kinds starting with '[', 'sparse', 'vector' or equal to 'bytes'. The sparse vector type string is '{}f16', which passes that check, so _aggregates calls min()/max() on dict values (lines 156-159) and raises an uncaught TypeError -> 500.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t3.py. Schema {"sp":{"type":"{}f16","sparse_knn":{"distance_metric":"dot_product"}}}, rows with sp {"a":1.0}, {"b":2.0}:
POST /v2/namespaces/a/query {"aggregate_by":{"m":["Min","sp"]}}
- Observed: 500 "Internal Server Error" (module level: TypeError '<' not supported between instances of 'dict' and 'dict')
- Suggested fix: Whitelist scalar kinds for Min/Max (string, int, uint, float, bool, datetime, uuid) instead of blacklisting prefixes; reject '{}'-prefixed kinds with a 400.

### [medium] Unbounded score-expression width: every BM25 clause re-tokenizes the whole corpus, so a ~1 KB query costs K x full-corpus scans
- Where: `reef/ranking.py:51`
- Verdict: unverified
- Description: _score bounds nesting depth (64) but not the number of clauses in Sum/Max, and _bm25 rebuilds `documents = {id: Counter(tokenize(...))}` for the entire namespace on every clause (no memoisation per field/config). A single request with K identical BM25 clauses therefore performs K full tokenization passes; with the 64 MiB body limit K can be in the millions. compute_attributes (up to 256 entries) multiplies it again. This is beyond the documented single O(N) scan: cost is controlled by request size, letting one query-only caller tie up a worker for an arbitrary time.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t6.py. Namespace `big` with 2000 rows, text = 'lorem ipsum dolor sit amet fox ' * 20 (FTS enabled).
POST /v2/namespaces/big/query {"rank_by":["Sum",[["text","BM25","fox"]]*k],"limit":1} for k in 1, 10, 40
- Observed: BM25 clauses 1 200 0.39s body bytes 59
BM25 clauses 10 200 3.66s body bytes 284
BM25 clauses 40 200 15.65s body bytes 1034
- Suggested fix: Cache the per-(field, tokenizer config) tokenized corpus/statistics for the duration of one query (compute once, reuse across clauses and computed attributes), and cap the total number of score clauses per request.

### [medium] ["Dist", ["Attribute", <datetime>], origin] fails with 400 whenever any candidate lacks the attribute, and always for a millisecond origin
- Where: `reef/ranking.py:179`
- Verdict: unverified
- Description: Attribute maps a null/missing value to integer 0 (line 214) while present datetimes are stored ISO strings. _distance only handles (str, str) or (number, number): for a row missing the datetime it gets (0, '2024-06-01...') and calls _number on the string -> ValueError 'expected finite number'. So the documented recency-boost form ["Decay",["Dist",["Attribute","published_at"],"<iso>"],{"midpoint":"30d"}] is unusable on any namespace where even one candidate document has no value (every attribute is nullable). Likewise a numeric (epoch ms) origin against a datetime attribute always fails, although filters accept ms integers for datetimes.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t2.py and r1.py. Schema d: datetime; rows 1 and 4 have d, rows 2 and 3 do not.
{"rank_by":["Dist",["Attribute","d"],"2024-06-01T00:00:00Z"],"top_k":10}
{"rank_by":["Decay",["Dist",["Attribute","d"],"2024-06-01T00:00:00Z"],{"midpoint":"30d"}],"top_k":10}
{"rank_by":["Dist",["Attribute","d"],"2024-06-01T00:00:00Z"],"top_k":10,"filters":["d","NotEq",null]}
r1.py: {"rank_by":["Dist",["Attribute","d"],1717200000000],"limit":5,"filters":["d","NotEq",null]}
- Observed: 400 {"status":"error","error":"expected finite number"} for the first two bodies; with the NotEq-null filter the same query returns 200 {"rows":[{"id":4,"$dist":18489600000.0},{"id":1,"$dist":13132800000.0}]}. The ms-origin variant: ValueError expected finite number even with all-non-null candidates.
- Suggested fix: Normalise both operands of Dist to epoch milliseconds when the attribute's schema type is datetime (reuse filters._datetime; accept int ms or ISO origin), and define the null case explicitly (e.g. treat as 0 / score 0) instead of raising.

### [medium] Attribute ordering puts nulls last for asc; reference contract is nulls/missing first in asc (wrong first page for order-by queries)
- Where: `reef/ranking.py:257`
- Verdict: unverified
- Description: _attribute_sort always appends null rows after populated rows regardless of direction. The API notes in the reference checkout (docs/research/turbopuffer-api.md lines 332 and 643, DESIGN.md line 103) state nulls and missing values sort first in asc and last in desc; this is also consistent with Reef's own filter semantics where null is the lowest value (Lt/Lte match nulls). With a top_k smaller than the population, an asc order-by returns a different set of rows than a turbopuffer client expects. (An untracked tests/test_oracle.py in the tree already carries a strict xfail for this, so it is known to someone but not fixed or documented in HANDOFF.)
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t1.py: rows id1 n=5, id2 n=null, id3 n=7, id4 n=-1.
POST /v2/namespaces/a/query {"rank_by":["n","asc"],"top_k":10}
- Observed: 200 {"rows":[{"id":4},{"id":1},{"id":3},{"id":2}]}  (expected id 2, the null, first: [2,4,1,3]). Desc gives [3,1,4,2], which is correct.
- Suggested fix: In _attribute_sort, emit `nulls + sorted(populated)` when order == 'asc' and `sorted(populated, reverse=True) + nulls` for desc (keeping the stable multi-key pass).

### [low] Documented reversed form ["Product", expr, weight] is rejected with 400
- Where: `reef/ranking.py:208`
- Verdict: unverified
- Description: _score only accepts the weight in position 1 and calls _number(expr[1]); when the expression comes first the list fails _number and the query is rejected. The reference API notes (turbopuffer-api.md line 318) list `["Product", expr, 2.0]` as an allowed form, so clients that emit it break. (Also flagged by a strict xfail in the untracked tests/test_oracle.py.)
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t1.py:
POST /v2/namespaces/a/query {"rank_by":["Product",["text","BM25","fox"],2],"top_k":10}
- Observed: 400 {"status":"error","error":"expected finite number"}; the same query as ["Product",2,[...]] succeeds.
- Suggested fix: In the Product branch detect which of expr[1]/expr[2] is the numeric weight (type int/float) and treat the other as the sub-expression.

### [low] In/NotIn/ContainsAny do a linear scan of the operand list per row: O(rows x values), so the recommended id-exclusion pagination is quadratic
- Where: `reef/filters.py:158`
- Verdict: unverified
- Description: _prepare builds `values` as a list and `contains` runs `any(_equal(actual, expected) for expected in values)` for every row (and every array element for ContainsAny). The reference notes recommend paginating search with ["id","NotIn",[...seen ids]], which makes each page slower than the last; a few thousand ids against a modest namespace takes many seconds on top of the documented O(N) scan.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/r2.py: rows = [{id:i,n:i} for i in range(20000)], schema {id:uint,n:int};
reef.query.query(rows, {"rank_by":["id","asc"],"limit":10,"filters":["id","NotIn",list(range(k))]}, schema, None) for k in 100, 1000, 5000
- Observed: NotIn 100 ids over 20000 rows: 0.25s
NotIn 1000 ids over 20000 rows: 2.36s
NotIn 5000 ids over 20000 rows: 10.55s
- Suggested fix: Pre-build a hash set of the converted operand values (keeping bool/number distinction, e.g. keys of (type-class, value)) and test membership in O(1); fall back to the linear path only for unhashable operands.

### [low] Deprecated-but-supported ["Count", "attr"] aggregate (count of non-null values) is rejected
- Where: `reef/query.py:110`
- Verdict: unverified
- Description: _aggregate_spec fixes Count's arity at 1, so the older form `["Count", "attr"]` (documented in the reference notes, turbopuffer-api.md line 340, as deprecated: counts non-null values of attr) returns 400. Existing clients written against the earlier aggregation API fail instead of getting a count.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t2.py:
POST /v2/namespaces/a/query {"aggregate_by":{"c":["Count","n"]}}
- Observed: 400 {"status":"error","error":"Invalid aggregate expression"}  ({"aggregate_by":{"c":["Count"]}} returns {"aggregations":{"c":4}})
- Suggested fix: Accept arity 2 for Count: validate the attribute name and return the number of rows where the attribute is non-null.

### [low] Query vector is not rounded to the stored element precision: an exact-match f32 query has non-zero $dist
- Where: `reef/ranking.py:128`
- Verdict: unverified
- Description: Stored vectors are quantised to f32 (0.1 -> 0.10000000149011612) but a JSON-array query vector is kept as float64 and compared in float64 (lines 128, 150-154). Searching with the same literal that was written therefore yields a tiny positive euclidean distance instead of exactly 0, and cosine self-distance comes out as 2.2e-16. The same query sent as base64 float32 (which is quantised) returns a different $dist than the JSON-array form, so results depend on the client's wire encoding; exact-duplicate detection via $dist == 0 breaks and near-ties can order differently from an engine that scores in f32.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/query-ranking/t6.py: upsert {id:1, vector:[0.1,0.2,0.3]}, {id:2, vector:[0.3,0.2,0.1]} with distance_metric euclidean_squared (and a second namespace with cosine_distance);
POST query {"rank_by":["vector","ANN",[0.1,0.2,0.3]],"limit":2,"include_attributes":["vector"]}
- Observed: euclidean: {"id":1,"vector":[0.10000000149011612,0.20000000298023224,0.30000001192092896],"$dist":1.5321077758025132e-16}
cosine: {"id":1,"$dist":2.220446049250313e-16}
(expected $dist 0.0 for the identical vector)
- Suggested fix: Cast the query vector to the column's element type (np.float32 / f16 / i8) before promoting to float64 for scoring, so JSON and base64 queries score identically and identical vectors give distance 0; clamp cosine results within ~1 ulp of 0 to 0.


## text (NOT yet verified)

### [high] Quadratic backtracking in Highlight sentence regex: one stored string pins a CPU for seconds to hours per query
- Where: `reef/highlight.py:11`
- Verdict: unverified
- Description: `_SENTENCE = re.compile(r".+?(?:[.!?]+[\"'’”»\])]*(?=\s|$)|[。！？]+|$)", re.MULTILINE)` is run over every highlighted string (fragment_by defaults to "sentence"). For a run of N terminator characters that is not followed by whitespace/end-of-line (e.g. "......x", a dotted leader, a long "?!?!?!" run, base64/URL-like text with dots), at every start offset the lazy `.+?` hands the rest of the run to the greedy `[.!?]+`, the lookahead fails, and the engine backtracks through the whole run: O(N^2). Any caller who can write a document and issue a Highlight query (or any reader, if such a document already exists) can burn a worker thread for an arbitrarily long time; measured growth is exactly quadratic (5k: 0.38s, 10k: 1.6s, 20k: 5.5s, 40k: 22.6s), so a 1 MB attribute costs hours of CPU for a single query. Not one of the documented O(N)-scan limitations: it is super-linear in the size of one value.
- Repro: import sys,time,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
from reef import highlight as H
for n in (5000,10000,20000,40000):
    t=time.time(); list(H._fragment_ranges('fox '+'.'*n+'x','sentence')); print(n, round(time.time()-t,2))
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
c.post('/v2/namespaces/d',json={'upsert_rows':[{'id':1,'t':'fox '+'.'*20000+'x'}],'schema':{'t':{'type':'string','full_text_search':True}}})
t=time.time(); r=c.post('/v2/namespaces/d/query',json={'rank_by':['t','BM25','fox'],'top_k':1,'compute_attributes':{'h':['Highlight','t']}}); print(r.status_code, round(time.time()-t,2))
- Observed: sentence 5000 0.38 / 10000 1.64 / 20000 5.54 / 40000 22.56 (seconds, _fragment_ranges alone). Via HTTP: a single 20 KB document -> query returns 200 after 5.66 s; 40 KB document -> 23.39 s. (Other requests were still served from other threads during the 23 s query, so this is per-thread CPU exhaustion rather than a full freeze.)
- Suggested fix: Replace the regex with a linear scanner (or a real UAX #29 sentence segmenter, e.g. `regex` with a possessive/atomic form such as `[.!?]++["'’”»\])]*+(?=\s|$)`), and cap the highlighted input length / add a time budget. Add a regression test with 100k terminator characters.

### [medium] max_token_length is measured in UTF-8 bytes, so ordinary non-ASCII words are silently dropped from the index and from queries
- Where: `reef/text.py:144`
- Verdict: unverified
- Description: `_analyze` drops a token when `len(word.encode()) > max_length` (also line 136 for CJK tokenizers). The reference analyzer (alyze `within_token_length_limit`, and Blowfish's test `token_length_is_checked_before_normalization_expands_it`, documented as 'Maximum token length in Unicode scalar values, as measured by the live oracle') counts characters. With the default limit of 39, Reef discards every Cyrillic/Greek/Arabic/Hebrew word longer than 19 characters and every Devanagari/Thai/CJK-script word longer than 13 characters, both at index time and query time, so those terms can never be matched by BM25, ContainsAllTokens, etc. (and the dropped tokens also change document lengths and therefore BM25 scores of the remaining terms). For Thai/Lao/Khmer, where UAX #29 yields long unsegmented runs, this removes most of the text.
- Repro: import sys,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from reef.text import tokenize
print(tokenize('éé ééé ok',{'max_token_length':2}))
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
c.post('/v2/namespaces/a',json={'upsert_rows':[{'id':1,'t':'Привет превысокомногорассмотрительствующий мир'},{'id':2,'t':'नमस्ते अंतरराष्ट्रीयकरण'}],'schema':{'t':{'type':'string','full_text_search':True}}})
print(c.post('/v2/namespaces/a/query',json={'rank_by':['t','BM25','превысокомногорассмотрительствующий अंतरराष्ट्रीयकरण'],'top_k':5}).json()['rows'])
- Observed: tokenize('éé ééé ok', max_token_length=2) -> ['ok'] (reference test expects [('éé',0),('ok',2)]). The BM25 query for a 35-character Russian word and a 16-character Hindi word (both under the 39 limit) returns [] in Reef; the Blowfish reference binary returned the matching rows for the same data (e.g. id 6 score 2.5486 for the Russian word and id 5 for ContainsAllTokens 'ééééééééééééééééééééééé' where Reef returned []).
- Suggested fix: Compare `len(word)` (code points) against max_token_length, on the original token before lowercasing/folding, for both the standard and CJK paths; add tests with multi-byte tokens at the boundary.

### [medium] remove_stopwords uses stopwords-iso lists that are 2-4x larger than the reference Snowball lists, deleting content words, digits and single letters
- Where: `reef/text.py:71`
- Verdict: unverified
- Description: For every non-English language `_stopwords` returns `stopwordsiso.stopwords(code)`. The reference analyzer (and the documented turbopuffer behaviour: Snowball stop lists) uses the Snowball lists. Comparing the lists against alyze 0.2.0's `stopwords.rs`: danish 170 vs 94, dutch 413 vs 101, finnish 847 vs 229, french 691 vs 154, german 620 vs 231, hungarian 789 vs 198, italian 632 vs 279, norwegian 221 vs 172, portuguese 560 vs 203, russian 559 vs 159, spanish 732 vs 308, swedish 418 vs 114 (Reef is a strict superset in every case). The extra entries include real content words (German 'jahr', 'gut', 'zwei', 'menschen', 'acht'; Russian 'белый', 'большой'; Norwegian 'arbeid', 'folk'), all digits '0'-'9' and '_' for Spanish, and single letters for French ('a', 'e', 'x', 'i'). Documents and queries containing these terms become unsearchable on fields with remove_stopwords, with no error.
- Repro: import sys; sys.path.insert(0,'/home/user/experiments/reef')
from reef.text import tokenize
print(tokenize('Das Jahr war gut, zwei Menschen kamen',{'language':'german','remove_stopwords':True}))
print(tokenize('habitación 5 del año 2 con 9 camas',{'language':'spanish','remove_stopwords':True}))
print(tokenize('plan a, vitamine e, rayon x',{'language':'french','remove_stopwords':True}))
- Observed: ['kamen']
['habitación', 'año', 'camas']   (the numbers 5, 2, 9 are removed)
['plan', 'vitamine', 'rayon']
Differential run against the Blowfish binary with {language: french, remove_stopwords: true}: BM25 'e', 'x', 'a', 'i', 'a,b', 'x/y' match documents in the reference and return [] in Reef.
- Suggested fix: Vendor the Snowball stop lists (the same ones tantivy/alyze ship) per language instead of stopwords-iso, and add a per-language test pinning list sizes plus a few must-keep words/digits.

### [medium] ContainsTokenSequence ignores token positions: phrases match across removed stopwords and over-length tokens
- Where: `reef/filters.py:323`
- Verdict: unverified
- Description: `_token_test` (and `_token_matcher` in reef/highlight.py line 69-83) compare `tokenize(part, config)` lists as contiguous windows. `tokenize` drops stopwords and over-length tokens without leaving position gaps (reef/text.py `_analyze` computes `position` but `tokenize` discards it; `tokenize_positions` exists but is never called). The reference keeps gaps ('Every word-like token consumes a position, even if a downstream filter (length, stopword) drops it, which is important for phrase-distance accuracy') and its test asserts that 'fox dog' does not match 'fox the dog' with stopword removal while 'fox the dog' does. Reef therefore returns false-positive phrase matches (and corresponding false highlight match_ranges) whenever a stopword or a >max_token_length token sits between the phrase terms, even on the default schema.
- Repro: import sys,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
rows=[{'id':1,'t':'quick the fox'},{'id':2,'t':'quick fox'},{'id':3,'t':'quick '+'x'*50+' fox'}]
c.post('/v2/namespaces/a',json={'upsert_rows':rows,'schema':{'t':{'type':'string','full_text_search':{'remove_stopwords':True}}}})
c.post('/v2/namespaces/b',json={'upsert_rows':rows[1:],'schema':{'t':{'type':'string','full_text_search':True}}})
q={'filters':['t','ContainsTokenSequence','quick fox'],'rank_by':['id','asc'],'top_k':9}
print([r['id'] for r in c.post('/v2/namespaces/a/query',json=q).json()['rows']], [r['id'] for r in c.post('/v2/namespaces/b/query',json=q).json()['rows']])
- Observed: Reef: [1, 2, 3] with remove_stopwords and [2, 3] on the default schema (id 3 is 'quick <50 x> fox'). The Blowfish reference binary returns only [2] in both cases; conversely for the query 'quick a fox' with remove_stopwords the reference returns [1, 3] while Reef returns [1, 2, 3].
- Suggested fix: Use `tokenize_positions` (per array element) for both document and query and match on relative positions (doc_pos - start_pos == query_pos - first_query_pos), in filters._token_test and highlight._token_matcher.

### [medium] Highlight fragment_by "word" uses a \w regex that disagrees with the tokenizer: no highlights for text with combining marks or tokens containing . , _
- Where: `reef/highlight.py:10`
- Verdict: unverified
- Description: Word fragments come from `_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")`, while tokens come from UAX #29 word segmentation (`regex` `\b` with WORD). Python's `\w` excludes combining marks (Mn/Mc) and the pattern splits on '.', ',', ':' and '_'. Consequently a UAX #29 token such as 'दुनिया' (Devanagari vowel signs), NFD 'été', 'example.com', '3.14' or 'foo_bar' is cut into several fragments, none of which analyzes to the query token, so every fragment is discarded and the Highlight is an empty list even though the row matched on that exact token. Whole scripts (Hindi, Bengali, Tamil, Thai, Arabic with harakat, any NFD-normalized Latin) can never be highlighted by word; it also glues CJK and Latin ('東京のfox' is one fragment where the reference yields 'fox').
- Repro: import sys,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
docs=['नमस्ते दुनिया','un été chaud','see example.com for 3.14 and foo_bar']
c.post('/v2/namespaces/a',json={'upsert_rows':[{'id':i+1,'t':d} for i,d in enumerate(docs)],'schema':{'t':{'type':'string','full_text_search':True}}})
for q in ('दुनिया','été','example.com 3.14 foo_bar'):
    for fb in ('word','none'):
        print(fb, c.post('/v2/namespaces/a/query',json={'rank_by':['t','BM25',q],'top_k':9,'compute_attributes':{'h':['Highlight','t',{'fragment_by':fb,'include_offsets':'utf-8'}]}}).json()['rows'][0]['h'])
- Observed: fragment_by=word -> [] for all three queries, while fragment_by=none on the same rows reports the matches (match_ranges [[19,37]], [[3,10]], [[4,15],[20,24],[29,36]]). The Blowfish reference returns word fragments [{'text':'दुनिया','fragment_range':[7,13] (utf-16)...}], [{'text':'été','fragment_range':[3,10]}] and [example.com, 3.14, foo_bar] respectively.
- Suggested fix: Derive word fragments from the same UAX #29 segmentation the tokenizer uses (text._WORD_BOUNDARY spans filtered to non-whitespace), not from `re`'s `\w`.

### [medium] Fuzzy highlight span search is O(text x term^2) on repetitive input: 8 KB value takes ~20 s while the filter itself takes 10 ms
- Where: `reef/highlight.py:123`
- Verdict: unverified
- Description: `_fuzzy_spans` seeds a candidate start for every occurrence of each of the d+1 term blocks (+/- d), then for every start runs `_edit_distance` (a Python dict-based banded DP, O(len(term) x d)) for 2d+1 candidate ends. When the block text repeats throughout the value (e.g. runs of one character, padded/tabular data, repeated n-grams) there are ~len(text) starts, giving len(text) x 5 x len(term) x 5 dictionary operations. The equivalent Fuzzy filter (`_fuzzy_substring`, Myers bit-vector) is linear, so adding Highlight with include_offsets to a Fuzzy query turns a 10 ms request into tens of seconds for a single small row; cost grows with text length times term length and there is no cap on term length.
- Repro: import sys,time,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
c.post('/v2/namespaces/z',json={'upsert_rows':[{'id':1,'t':'a'*8000}],'schema':{'t':{'type':'string','fuzzy':True}}})
rank=['t','Fuzzy','a'*300,{'max_edit_distance':[{'min_query_chars':9,'distance':2}]}]
for extra in ({'compute_attributes':{'h':['Highlight','t',{'fragment_by':'none','include_offsets':'utf-8'}]}},{}):
    t=time.time(); r=c.post('/v2/namespaces/z/query',json={'rank_by':rank,'top_k':1,**extra}); print(r.status_code, round(time.time()-t,2))
- Observed: With Highlight: 200 after 19.62 s. Without Highlight: 200 after 0.01 s. Direct calls: _fuzzy_spans('a'*n,'a'*300,2,True) took 4.34 s (n=2000), 10.4 s (n=4000), 19.91 s (n=8000).
- Suggested fix: Locate match end positions with the same linear bit-vector scan used by the filter (tracking where score <= distance) and only run the DP backwards from those ends to recover starts; bound the Fuzzy query length and dedupe candidate starts per match region.

### [low] ContainsAllTokens / ContainsAnyToken do not match punctuation-delimited subwords of word_v3/word_v4 tokens
- Where: `reef/filters.py:334`
- Verdict: unverified
- Description: `test()` requires the query token to equal (or prefix) a whole stored token. With the default UAX #29 tokenizer, 'user@example.com', "don't" and '3.14' are indexed as the single tokens 'example.com', "don't", '3.14'. The reference implementation's boolean token filters additionally match the alphanumeric subwords of such stored terms for word_v3/word_v4 (`boolean_term_matches`/`subwords` in bf-text, covered by its test `arrays_stopword_gaps_repetitions_and_boolean_subwords` with queries 'don', '3', 'foo'), so `ContainsAllTokens 'example'` finds 'example.com'. Reef returns no rows, so clients filtering on domain parts, contraction stems or integer parts of decimals get different result sets.
- Repro: import sys,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
c.post('/v2/namespaces/a',json={'upsert_rows':[{'id':1,'t':"user@example.com paid 3.14 don't"}],'schema':{'t':{'type':'string','full_text_search':True}}})
print(c.post('/v2/namespaces/a/query',json={'filters':['Or',[['t','ContainsAllTokens','example'],['t','ContainsAllTokens','don'],['t','ContainsAnyToken','3']]],'rank_by':['id','asc'],'top_k':9}).json()['rows'])
- Observed: Reef: [] . Blowfish reference binary on the same document: ContainsAllTokens 'example' -> [id], 'don' -> [id], '3' -> [id] (each individually).
- Suggested fix: For word_v3/word_v4 fields, also test the query token against the subwords obtained by splitting each stored token on characters that are neither alphanumeric nor '_' (exact or prefix as appropriate).

### [low] Highlight sentence fragmentation is an ad-hoc regex, not Unicode sentence segmentation: splits at abbreviations/lowercase continuations, ignores U+2029, and fragment_by none is not trimmed
- Where: `reef/highlight.py:29`
- Verdict: unverified
- Description: `_fragment_ranges` splits a sentence at every `[.!?]+` followed by whitespace, regardless of what follows. UAX #29 (used by the reference via `split_sentence_bound_indices`) does not break when the next letter is lowercase (SB8) and does break on paragraph separators. As a result the default Highlight returns different `text`, `fragment_range`, fragment count and per-fragment ranking than the reference for common prose ('3.14 p.m. in the', 'e.g. the', 'fox. no. fox'), and with the default fragment_limit=3 can omit matches the reference returns in one fragment. Separately, for fragment_by 'none' the code yields (0, len(text)) without the whitespace trimming applied to every other mode, so `text`/`fragment_range` include leading/trailing whitespace unlike the reference.
- Repro: import sys,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
docs=['fox fox fox. fox. no. fox fox','Smith saw a fox at 3.14 p.m. in the U.S. yesterday.','yes fox para fox.','  leading fox  ']
c.post('/v2/namespaces/a',json={'upsert_rows':[{'id':i+1,'t':d} for i,d in enumerate(docs)],'schema':{'t':{'type':'string','full_text_search':True}}})
for fb in ('sentence','none'):
    for r in c.post('/v2/namespaces/a/query',json={'rank_by':['t','BM25','fox'],'top_k':9,'compute_attributes':{'h':['Highlight','t',{'fragment_by':fb,'include_offsets':'codepoints','fragment_limit':9}]}}).json()['rows']: print(fb, r['id'], r['h'])
- Observed: Reef sentence: id1 -> three fragments 'fox fox fox.' [0,12], 'fox fox' [22,29], 'fox.' [13,17]; id2 -> 'Smith saw a fox at 3.14 p.m.' [0,28]; id3 -> single fragment 'yes fox para fox.' [0,17]. Reference: id1 -> one fragment [0,29] with six match ranges; id2 -> whole sentence '... p.m. in the U.S. yesterday.'; id3 -> two fragments 'yes fox' and 'para fox.'. Reef none: id4 -> text '  leading fox  ' fragment_range [0,15]; reference trims to 'leading fox' [2,13]-style range (observed [2,37] vs Reef [0,39] on a longer sample).
- Suggested fix: Use a UAX #29 sentence segmenter (e.g. implement SB rules or use an ICU/`regex`-based segmenter) and apply the same strip logic to the 'none' fragment.

### [low] Token filters whose query analyzes to zero tokens match nothing (reference: vacuously match all)
- Where: `reef/filters.py:314`
- Verdict: unverified
- Description: `_token_test` returns `lambda actual: False` whenever the analyzed query is empty (query consisting only of stopwords on a remove_stopwords field, only punctuation, the empty string, or only over-length tokens). The reference treats an empty token set as vacuously satisfied for ContainsAllTokens and ContainsTokenSequence (`matches_token_sequence` returns true when there is no first query token), so such a filter is a no-op rather than an empty result. In Reef a user typing a stopword-only search ('the', 'to be or not') into an AND-filter gets zero rows and `Not [ContainsAllTokens ...]` returns every row, the opposite of the reference in both cases.
- Repro: import sys,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
c.post('/v2/namespaces/a',json={'upsert_rows':[{'id':1,'t':'quick fox'},{'id':2,'t':'the'}],'schema':{'t':{'type':'string','full_text_search':{'remove_stopwords':True}}}})
for f in (['t','ContainsAllTokens','the'],['t','ContainsAllTokens','...'],['t','ContainsTokenSequence','the'],['Not',['t','ContainsAllTokens','the']]):
    print(f, [r['id'] for r in c.post('/v2/namespaces/a/query',json={'filters':f,'rank_by':['id','asc'],'top_k':9}).json()['rows']])
- Observed: Reef: ContainsAllTokens 'the' -> [], '...' -> [], ContainsTokenSequence 'the' -> [], Not[...] -> [1, 2]. Blowfish reference binary: [1, 2], [1, 2], [1, 2], and [] respectively (ContainsAnyToken 'the' is [] in both).
- Suggested fix: Return a constant-true predicate for ContainsAllTokens/ContainsTokenSequence when the analyzed query is empty (keep false for ContainsAnyToken), matching the reference; add tests for stopword-only and punctuation-only queries.

### [low] ascii_folding over-folds via NFKD: keycap emoji collide with digits and symbols such as ™, Ⅷ, İ fold to ASCII unlike the reference
- Where: `reef/text.py:83`
- Verdict: unverified
- Description: `_ascii_fold` applies NFKD to each grapheme and strips every category-M code point, keeping the result whenever it is ASCII. This is much broader than the reference's Lucene-style ASCII folding table: compatibility decompositions turn '™' into 'tm', 'Ⅷ' into 'viii', 'ℌ' into 'h'; U+20E3/U+FE0F are category M so the emoji token '1️⃣' becomes the plain token '1'; 'İ' becomes 'i'. On fields with ascii_folding these produce false-positive matches (a search for the number 1 returns documents containing the keycap emoji; 'tm' matches the trademark sign) and result sets that differ from the reference for the same schema.
- Repro: import sys,tempfile,os; sys.path.insert(0,'/home/user/experiments/reef')
from fastapi.testclient import TestClient; from reef.api import create_app
c=TestClient(create_app(os.path.join(tempfile.mkdtemp(),'t.db'),'k'),headers={'Authorization':'Bearer k'})
c.post('/v2/namespaces/a',json={'upsert_rows':[{'id':1,'t':'press 1️⃣ now'},{'id':2,'t':'İstanbul ™ Ⅷ'}],'schema':{'t':{'type':'string','full_text_search':{'ascii_folding':True}}}})
print([r['id'] for r in c.post('/v2/namespaces/a/query',json={'rank_by':['t','BM25','1 tm viii'],'top_k':9}).json()['rows']])
- Observed: Reef returns [2, 1]: doc 1 matches '1' through the keycap emoji and doc 2 matches 'tm' and 'viii'. In the differential run against the Blowfish binary with ascii_folding:true, the reference returned no match for BM25 'viii', 'tm', 'h' (ℌ) or 'istanbul' (İstanbul) and did not return the keycap-emoji document for '1', while Reef matched all of them.
- Suggested fix: Fold with an explicit Lucene ASCIIFoldingFilter-equivalent mapping table (Latin letters/digits/punctuation variants only) instead of generic NFKD + mark stripping, and never fold tokens that are emoji graphemes.


## api-security (NOT yet verified)

### [high] 65 KB gzip request from a read-only key stalls the whole server for ~27 s and allocates 3.3 GB (body decoded and parsed on the event loop)
- Where: `reef/api.py:35`
- Verdict: unverified
- Description: `payload` is an `async def` dependency, so gzip inflation, `json.loads`, the `encode(body)` re-serialisation and the pure-Python depth walk all run on the single asyncio event loop. The only limit is decoded bytes (64 MiB; 512 MB on the two write routes), not decoded object count. A body of 22 million `[]` elements compresses about 1000:1, passes every check (authenticated, under the size limit, depth 3) and is only rejected later by query validation. While it is processed no other request is served, including `/healthz`, so a compose healthcheck would fail. Any authenticated key can do this, including a prefix-scoped read-only grant, and the compressed size is small enough to pass a reverse-proxy body limit. The same pattern on the write routes has an 8x larger limit (not measured; expected to exhaust memory on a 15 GB host).
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t9.py: starts real uvicorn (`reef.api:create_app --factory`) with a grant `{key:reader, prefix:'t-', permissions:['read']}`, creates `t-a`, then as `reader` POSTs `/v2/namespaces/t-a/query` with `Content-Encoding: gzip` and body `gzip.compress(b'{"filters":[' + b'[],'*22369600 + ...)` while another thread polls `/healthz` every 50 ms.
- Observed: decoded bytes 67108813, compressed bytes 65282, ratio 1027
baseline healthz max latency s 0.006
bomb as READ-ONLY scoped key -> (400, 'Specify exactly one of rank_by and aggregate_by') took 27.0
healthz max latency during request s 26.98 samples 1
server VmHWM: 3294140 kB (was 71372 kB before)
(Timing was taken while other fuzz jobs shared the 4 cores, so the stall is somewhat inflated; the single blocked healthz sample and the RSS peak are not.)
- Suggested fix: Make `payload` a sync dependency or run decode/parse via `run_in_threadpool`, behind a small semaphore. Use a much smaller decoded limit for non-write routes (query, recall, metadata, schema). Bound element count during the existing walk and drop the redundant `encode(body)` pass (use `parse_constant` to reject NaN/Infinity). Consider capping the compression ratio.

### [high] Legacy v1 routes reject the payloads the official turbopuffer 0.1.37 SDK sends: every upsert and every query returns 400
- Where: `reef/legacy.py:26`
- Verdict: unverified
- Description: The old Python SDK serialises absent optional fields as explicit nulls and always includes `distances` in column upserts. `translate()` passes `distances` through to `Store.write`, which rejects unknown fields; `attributes: null` fails the `isinstance(attributes, dict)` check; and the legacy query handler rejects `include_vectors: null` / `include_attributes: null` (and would treat `vector: null` as an ANN query, and `top_k: null` as invalid). So `ns.upsert(...)` and `ns.query(...)` from the real legacy client all fail, against the stated goal of running existing clients. The Blowfish reference strips nulls (`input.retain(|_, v| !v.is_null())`, with the comment "The old SDK serializes absent optional fields as null") and ignores unknown write fields. Blowfish's own `compat/legacy_smoke.py` uses exactly these SDK calls.
- Repro: Wire capture from the real SDK (pip-installed turbopuffer==0.1.37 into the scratch dir): /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t13.py. Replay through TestClient: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t14.py, e.g.
c.post('/v1/namespaces/cap', json={'ids':[1],'vectors':['AACAPwAAAAA='],'attributes':{'label':['a']},'distances':None,'distance_metric':'cosine_distance'})
c.post('/v1/namespaces/cap/query', json={'vector':[1.0,0.0],'distance_metric':None,'top_k':2,'include_vectors':None,'include_attributes':None,'filters':None,'rank_by':None,'consistency':None,'vector_encoding_format':None})
End to end with the SDK against uvicorn: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t12.py.
- Observed: sdk upsert -> 400 Empty request or unsupported write fields: ['distances']
sdk upsert no attrs -> 400 Expected columns of equal length
sdk bm25 query -> 400 Invalid legacy projection
sdk ann query -> 400 Invalid legacy projection
sdk filter query -> 400 Invalid legacy projection
With the real SDK (t12.py): `ns.upsert(ids=..., vectors=..., attributes=...)` and `ns.upsert([VectorRow(...)])` raise APIError HTTP 400 with the same messages.
- Suggested fix: In both legacy handlers drop keys whose value is null before translation, drop `distances` from writes, and treat `attributes: null` as `{}`. Add a test that replays the captured 0.1.37 payloads (or runs Blowfish's `compat/legacy_smoke.py`).

### [medium] Legacy v1 query silently ignores rank_by: BM25 and ordered queries return id-ascending rows with 200
- Where: `reef/legacy.py:90`
- Verdict: unverified
- Description: The legacy query handler builds its own spec and only looks at `vector`; when there is no `vector` it hard-codes `["id","asc"]`. A client-supplied `rank_by` (BM25 text search, `["id","desc"]`, any attribute order) is discarded without error, as are `distance_metric` and `consistency`. The response is a 200 with the wrong rows and no `dist`, so a legacy client doing full-text search gets plausible but incorrect results. The Blowfish reference only inserts a default `rank_by` when none is supplied (`input.entry("rank_by").or_insert(...)`) and passes other fields through.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t14.py. Seed labels 1='apple pie', 2='banana split', 3='banana banana cherry' with `full_text_search` on `label`, then:
c.post('/v2/namespaces/cap/query', json={'rank_by':['label','BM25','banana'],'top_k':2})
c.post('/v1/namespaces/cap/query', json={'rank_by':['label','BM25','banana'],'top_k':2})
c.post('/v1/namespaces/cap/query', json={'rank_by':['id','desc'],'top_k':2})
- Observed: v2 bm25 (truth) -> 200 {"rows":[{"id":3,"$dist":0.598...},{"id":2,"$dist":0.499...}]}
v1 bm25 -> 200 [{"id":1},{"id":2}]   (doc 1 does not contain 'banana')
v1 id desc -> 200 [{"id":1},{"id":2}]
- Suggested fix: Use `body['rank_by']` when present and non-null, fall back to the vector ANN form, then to id ascending. Pass through or explicitly reject other query fields instead of dropping them.

### [medium] One read-only query triggers hundreds of serial paid embedding-provider calls before the query is validated
- Where: `reef/models.py:302`
- Verdict: unverified
- Description: `search()` resolves every `["Embed", text]` in `rank_by` and `compute_attributes` via `_resolve` before `query()` validates anything. Each distinct text is its own blocking provider request (no batching, 15 s timeout each). There is no cap on distinct texts: the 256-field `compute_attributes` limit and all other validation run afterwards, and nested `rank_by` (Sum of ANN terms x 16 subqueries) is bounded only by the 64 MiB body. A read-only key can therefore burn provider credits and hold a worker thread for a long time with a request that ends in 400. The handoff lists low credit use as a goal. The same ordering applies to writes on a smaller scale: `Store.submit` calls the provider before row, condition and id validation, so writes that are then rejected still cost a provider call.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t11.py: local counting HTTP server as `REEF_EMBED_URL` (`REEF_EMBED_MODEL=m1`, `REEF_EMBED_DIMS=4`), namespace `em` with `schema={'t':{'type':'string','embed':{'model':'m1'}}}`, key `reader` with permissions ['read']. Then:
c.post('/v2/namespaces/em/query', headers=reader, json={'rank_by':['id','asc'],'top_k':'INVALID','compute_attributes':{f'c{i}':['t','VectorDist',['Embed',f'text {i}']] for i in range(300)}})
c.post('/v2/namespaces/em/query', headers=reader, json={'queries':[{'rank_by':['Sum',[['t','ANN',['Embed',f'q{j} {i}']] for i in range(50)]],'top_k':1} for j in range(16)]})
- Observed: query many 400 {"error":"limit must be an integer from 1 to 10000"} provider calls 300 (7.34 s)
multi 400 {"error":"embed_t is not filterable"} provider calls 800
bad write 400 Cannot infer attribute type -> provider calls 1
bad cond 422 Unknown operator: BadOp -> provider calls 1
- Suggested fix: Validate the query (limits, field names, compute_attributes count, rank_by shape) before any provider call. Collect distinct Embed texts first, enforce a small per-request cap, and send them as one batched provider request. For writes, run the cheap structural validation before `auto_embed`.

### [medium] A write-only grant can read attribute contents through filter and conditional writes with return_affected_ids
- Where: `reef/access.py:47`
- Verdict: unverified
- Description: The grant model separates `read` from `write` (a write-only key gets 403 on query, export, metadata GET, and on copy/branch sources). But `POST /v2/namespaces/{name}` needs only `write`, and it evaluates arbitrary client filters (`patch_by_filter`, `delete_by_filter`, `*_condition`) over stored rows, returning matching ids and counts (`patched_ids`, `rows_affected`, `billing.query.billable_logical_bytes_returned`). A write-only key can recover any attribute value by iterating `Glob`/`Eq`/range filters with a no-op patch. The legacy `POST /v1/namespaces/{name}` path exposes the same via `delete_by_filter`.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t5.py: grant `{key:'w', prefix:'a-', permissions:['write']}`; admin writes `a-z` with rows `{id:1,s:'topsecret'}` and `{id:2,s:'other'}`. Then as `w`:
c.post('/v2/namespaces/a-z/query', ...)  -> 403
c.post('/v2/namespaces/a-z', headers=w, json={'patch_by_filter':{'filters':['s','Glob','top*'],'patch':{'k':1}},'return_affected_ids':True})
- Observed: w query 403 {"error":"read permission required"}
w oracle 200 {"status":"OK","rows_affected":1,"rows_patched":1,"patched_ids":[1],"billing":{..."query":{"billable_logical_bytes_queried":46,"billable_logical_bytes_returned":25}}}
w oracle2 (non-matching filter) 200 rows_affected 0
- Suggested fix: Require `read` as well as `write` when a write body contains `patch_by_filter`, `delete_by_filter`, any `*_condition` or `return_affected_ids` (do it in `check_sources`, renamed). Alternatively document that `write` implies read and reject write-only grants in `access.load`.

### [medium] Malformed embedding/rerank provider responses surface as unhandled 500 instead of 502
- Where: `reef/models.py:94`
- Verdict: unverified
- Description: `_post` catches `HTTPError`, `URLError`, `OSError` and `ValueError`. `http.client.HTTPException` subclasses (BadStatusLine, IncompleteRead on truncated chunked bodies, invalid chunk size, LineTooLong, too many headers) are not OSErrors and urllib does not wrap them, and a deeply nested JSON response raises `RecursionError` in `json.loads`. These escape every registered handler, so writes with auto-embedding, Embed queries and `rerank_by` return a bare `500 Internal Server Error` in plain text. That breaks the JSON error contract and the SDK retry classification that the 502 `ModelUnavailable` mapping is meant to provide. No partial data was committed (the row from failed writes was absent afterwards).
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t3.py: raw-socket fake provider set as `REEF_EMBED_URL` / `REEF_RERANK_URL`. For each mode it runs `c.post('/v2/namespaces/em', json={'upsert_rows':[{'id':2,'t':'second doc'}]})` on a namespace with `embed:{model:'m1'}`, and a query with `rerank_by:{'model':'rr','query':'hello','attribute':'t'}`. Modes: `garbage\r\n\r\n` status line; 200 with body `'['*100000+']'*100000`; chunked body cut mid-chunk; chunk size `zz`; a 70 KB header line; 200 header lines.
- Observed: write badstatus 500 Internal Server Error
write deep 500 Internal Server Error
write chunked_trunc 500 Internal Server Error
write badchunk 500 Internal Server Error
write longhdr 500 Internal Server Error
write manyhdr 500 Internal Server Error
rerank badstatus 500 Internal Server Error
rerank deep 500 Internal Server Error
(for comparison: truncated Content-Length body, HTTP 500, 302, null, NaN -> 502 as intended)
- Suggested fix: Extend the final except in `_post` to `(error.URLError, OSError, ValueError, http.client.HTTPException, RecursionError)` and raise `ModelUnavailable`. Add a catch-all exception handler in `create_app` that returns the JSON error envelope for anything unexpected.

### [low] Async copy/recall stays "running" forever if its background completion hits a 15 s SQLite lock timeout
- Where: `reef/operations.py:72`
- Verdict: unverified
- Description: `operations.complete` runs as a FastAPI background task and opens write transactions with a 15 s busy timeout. If another writer holds the lock longer (a large copy, a patch/delete-by-filter scan, a schema-route embedding call), `sqlite3.OperationalError` propagates out of the task and nothing catches or reschedules it. The 202 was already returned, the `pending` row remains, and because pending tokens never expire the poll endpoint reports `status: running, progress: "copy: queued"` indefinitely. The work is only retried by `operations.recover` at the next process start; `recover` has no error handling either, so the same exception there aborts `create_app`. Clients polling the Location never see completion or failure.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t10.py: wraps `operations.complete` so a second sqlite3 connection holds `BEGIN IMMEDIATE` on the same DB file while the real `complete` runs (simulating a long concurrent writer), POSTs `/v2/namespaces/dst/async` with `{'copy_from_namespace':'src'}`, releases the lock, then polls the Location three times.
- Observed: background task died: OperationalError database is locked after 15.0 s
202 {'token': 'FbeI5JRc...'}
poll (lock long released): {"status":"running","start_time":"...","progress":"copy: queued"}   (x3, never changes)
dst exists? 404
pending rows: (1,)
- Suggested fix: Wrap `complete` in a retry loop on `sqlite3.OperationalError` with backoff, and on final failure either record a retryable error result or leave it for a periodic in-process sweeper of `pending`. Make `recover` tolerate per-token failures so one cannot block startup.

### [low] Legacy DELETE /v1/namespaces/{name} returns status "OK"; the 0.1.37 SDK asserts "ok" and raises after the namespace is already deleted
- Where: `reef/api.py:261`
- Verdict: unverified
- Description: The v1 and v2 delete routes share one handler returning `{"status":"OK"}`. The legacy Python SDK's `delete_all()` asserts `status == 'ok'` (lowercase), so every legacy namespace deletion raises `AssertionError` client-side even though the server deleted the data. The Blowfish reference's legacy delete returns `{"status":"ok"}`, while the v2 fixture (`compat/fixtures/delete_namespace.json`) uses `"OK"`.
- Repro: /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t12.py (real turbopuffer==0.1.37 against uvicorn): `ns.delete_all()`. Direct: `c.delete('/v1/namespaces/cap', headers=admin)` in /tmp/claude-0/s/917863154995/scratchpad/review/api-security/t14.py.
- Observed: delete_all -> EXC AssertionError Invalid delete_all() response: {'_content': b'{"status":"OK"}', ... 'status_code': 200 ...}
v1 delete -> 200 {"status":"OK"}
- Suggested fix: Return `{"status":"ok"}` when the request path starts with `/v1/` and keep `"OK"` for v2, as `get_metadata` already branches on the path.
