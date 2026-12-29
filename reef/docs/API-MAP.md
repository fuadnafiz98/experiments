# API map: Reef against the turbopuffer documentation

This file compares Reef with the public turbopuffer documentation, item by item. It was measured on 2026-12-27 on commit `b0f1ad8`, which contains [rounds 1 to 3](COMPAT-ROUNDS.md). It covers 37 documentation pages and the public types of the official Python SDK 3.5.0 and TypeScript SDK 2.16.0. Two engineers worked on each area, one after the other, mostly with live HTTP requests or SDK calls to a fresh Reef. The second one checked every gap again, and many of the rows that are done. All nine areas were rechecked this way; 1,591 of the 1,730 rows of the first map were probed live again. That recheck changed the status of 6 rows, corrected the text of others and added 117 rows, which stand at the end of their tables. The hosted service was never called. So "done" means that Reef does what the page says, not that both services were compared. No real embedding or reranking model was called either; stand-ins were used. Timings come from a shared machine with 4 cores and are only rough.

## Counts

| Area | Rows | Done | Partial | Missing | Not applicable |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Writes and ingestion](#w-rows) | 221 | 182 | 20 | 2 | 17 |
| [Queries, aggregations, explain, performance](#q-rows) | 272 | 225 | 28 | 5 | 14 |
| [Filters](#f-rows) | 121 | 116 | 3 | 0 | 2 |
| [Full-text and hybrid search](#t-rows) | 178 | 160 | 10 | 1 | 7 |
| [Vector search, recall, sharding, testing](#v-rows) | 119 | 87 | 13 | 1 | 18 |
| [Schema, metadata, namespaces, pinning](#s-rows) | 272 | 225 | 22 | 2 | 23 |
| [Embedding, reranking, export, branching, backups](#d-rows) | 192 | 118 | 50 | 1 | 23 |
| [Service: API basics, errors, limits, security, roadmap](#a-rows) | 379 | 248 | 51 | 24 | 56 |
| [Official SDKs (Python 3.5.0, TypeScript 2.16.0)](#k-rows) | 93 | 78 | 10 | 0 | 5 |
| **Total** | **1847** | **1439** | **207** | **36** | **165** |

Without the rows that cannot apply, 1439 of 1682 rows are done (85.6 %).

How to read the status:

* **done**: Reef does what the page says. The last column shows a probe, or a small difference that does not break the item.
* **partial**: it works with a difference that a user can notice.
* **missing**: Reef does not have it.
* **not applicable**: prices, regions, hosted hardware, contracts or plain advice. There is nothing to build.

The areas overlap, because the pages repeat each other. One gap can therefore appear in several rows, and the row counts are higher than the number of different gaps. Some overlapping rows also have different statuses, because the engineers read different pages or judged the same point differently:

* Stemming together with `case_sensitive: true` is "done" for text search, because the vendor's published analyzer has the same rule. It is "partial" for the SDK, because no page states the rule. (T18, K56)
* Patterns made of common pieces scan all documents. The slow phrase filter is "partial" for this. `Glob`, `Regex` and `Fuzzy` are "done", because the pages describe their index as a help for finding matches and the answers are right. (F98; F68, F72, F77, F88, F108)

Row numbers such as W12 are used in the list of gaps below the tables. "First mapping" or "first mapper" in a row means the first of the two engineers; the second one did not repeat that point. Long texts are cut.

Many rows can be replayed: the [compatibility suite](../compatibility/README.md) holds the requests and the documented answers, and names the open rows that have no case.

<a id="w-rows"></a>

## Writes and ingestion

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| W1 | Endpoint POST /v2/namespaces/:namespace | [write](https://turbopuffer.com/docs/write) | done | 200 {status:OK, message, rows_affected, rows_upserted, billing, performance} |
| W2 | Namespace created implicitly by the first document | [write](https://turbopuffer.com/docs/write) | done | Upsert to a new name -> 200, then queryable |
| W3 | Namespace name must match \[A-Za-z0-9-_.\]{1,128} | [write](https://turbopuffer.com/docs/write) | done | 128 characters and 'A-z_0.9' -> 200; 129 characters and 'bad name' -> 400 Invalid namespace name |
| W4 | Requires a valid API key | [write](https://turbopuffer.com/docs/write) | done | Wrong token -> 401 {status:error, error:Invalid API key} |
| W5 | Requires the write role | [write](https://turbopuffer.com/docs/write) | partial | Deliberate difference: a key with only write is refused for conditional writes, filter writes, return_affected_ids, copies and branches, because their affected counts and results would disclose document contents. The write page and the roles table ask only for the write role. A read key gets 403 as documented. |
| W6 | Request payload up to 512 MB | [write](https://turbopuffer.com/docs/write) | partial | Reef's limit is 512,000,000 bytes, which matches '512 MB' here; the limits and errors pages say 512 MiB (536,870,912). Exactly 512,000,000 bytes -> 200, one more -> 413. Far above the limit the answer comes before the body is read, so a simple client can see a reset connection instead of the 413. |
| W7 | IDs: unsigned 64-bit integers | [write](https://turbopuffer.com/docs/write) | done | 18446744073709551615 -> 200 and returned exactly; 2^64 and -1 -> 400 Expected id type uint |
| W8 | IDs: 128-bit UUIDs | [write](https://turbopuffer.com/docs/write) | done | Page schema example with id:'uuid' -> 200, id returned the same |
| W9 | IDs: strings up to 64 bytes | [write](https://turbopuffer.com/docs/write) | done | Counted in bytes, not characters: 32 two-byte characters -> 200, 33 -> 400 id must fit in 64 bytes |
| W10 | Durable when acknowledged | [write](https://turbopuffer.com/docs/write) | done | Durable on the local disk, not on object storage |
| W11 | Documents immediately visible to consistent reads | [write](https://turbopuffer.com/docs/write) | done | Every read directly after a write returned the new rows |
| W12 | Upsert latency figure (512 kB: p50 165 ms) | [write](https://turbopuffer.com/docs/write) | not applicable | Object storage figure of the hosted service |
| W13 | upsert_rows | [write](https://turbopuffer.com/docs/write) | done | 2 rows with a vector -> rows_upserted:2, rows returned |
| W14 | upsert_rows overwrites the whole existing document | [write](https://turbopuffer.com/docs/write) | done | {id:1,a,s} then {id:1,a:100} -> s is gone |
| W15 | All documents must include all vector attributes if the namespace has vector indexes | [write](https://turbopuffer.com/docs/write) | done | Row without vector -> 400 Upserts require indexed vector attribute 'vector'; v1 and v2 declared, row without v2 -> 400 |
| W16 | Namespace without vector indexes | [write](https://turbopuffer.com/docs/write) | done | Rows without vector and without distance_metric -> 200 |
| W17 | upsert_columns | [write](https://turbopuffer.com/docs/write) | done | Page body -> rows_upserted:4, rows correct |
| W18 | upsert_columns overwrites existing documents | [write](https://turbopuffer.com/docs/write) | done | Id 7 {a,s} rewritten with column a -> s is gone |
| W19 | upsert_columns: id key required | [write](https://turbopuffer.com/docs/write) | done | Without id -> 400 upsert_columns requires an id array |
| W20 | upsert_columns: vector columns required if the namespace has vector indexes | [write](https://turbopuffer.com/docs/write) | done | {id:\[3\],vector:\[null\]} -> 400 Upserts require indexed vector attribute; first pass: column absent -> 400 |
| W21 | upsert_columns: all columns the same length | [write](https://turbopuffer.com/docs/write) | done | 2 ids and 1 value -> 400 all upsert_columns arrays must have the same length |
| W22 | upsert_columns: null for a missing value | [write](https://turbopuffer.com/docs/write) | done | Nulls in the page example -> attribute absent on that row, \[\] kept |
| W23 | patch_rows writes only the specified keys | [write](https://turbopuffer.com/docs/write) | done | Patch of s on id 5 -> a kept |
| W24 | patch_rows cannot patch vector attributes | [write](https://turbopuffer.com/docs/write) | done | 400 cannot patch vector attribute 'vector' |
| W25 | patch_rows cannot patch embedding sources | [write](https://turbopuffer.com/docs/write) | done | 400 cannot patch embedding source 'text': upsert the whole row ... |
| W26 | patch_rows ignores IDs that do not exist | [write](https://turbopuffer.com/docs/write) | done | Page example patches missing id 3 -> 200 rows_patched:0, nothing created |
| W27 | patch_columns writes only the specified keys | [write](https://turbopuffer.com/docs/write) | done | S patched on id 8, a kept |
| W28 | patch_columns cannot patch vector attributes | [write](https://turbopuffer.com/docs/write) | done | 400, also for a missing ID |
| W29 | patch_columns cannot patch embedding sources | [write](https://turbopuffer.com/docs/write) | done | {id:\[1\],text:\['zz'\]} -> 400; same check as patch_rows, which was re-probed |
| W30 | patch_columns ignores IDs that do not exist | [write](https://turbopuffer.com/docs/write) | done | Ids 8 and 50 -> patched_ids:\[8\] |
| W31 | Re-embedding: upsert_rows without the target vector generates a new vector | [write](https://turbopuffer.com/docs/write) | done | Re-probed with a mock embedding endpoint: embed_text generated from the text, embedding_tokens reported |
| W32 | Null or empty source text needs the target vector, else the write fails | [write](https://turbopuffer.com/docs/write) | done | Text:null and text:'' -> 400 Provide nonempty text or supply a vector; '' with the vector -> 200 |
| W33 | upsert_columns: null target vector regenerates only those rows | [write](https://turbopuffer.com/docs/write) | done | embed_text:\[null,\[9,9,9,9\]\] -> row 1 embedded, row 2 kept \[9,9,9,9\] |
| W34 | deletes (array of IDs) | [write](https://turbopuffer.com/docs/write) | done | Existing IDs deleted, unknown ones not counted. {deletes:5} -> 400 deletes must be an array |
| W35 | upsert_condition: existing document, condition met -> written | [write](https://turbopuffer.com/docs/write) | done | Version 2 -> 3 written |
| W36 | upsert_condition: existing document, condition not met -> skipped | [write](https://turbopuffer.com/docs/write) | done | Version 5 kept against 4 |
| W37 | upsert_condition: missing document -> created unconditionally | [write](https://turbopuffer.com/docs/write) | done | Id 103 created in the same request |
| W38 | upsert_condition with upsert_columns | [write](https://turbopuffer.com/docs/write) | done | {id:\[1,2\],updated_at:\[100,1\]} with the condition -> upserted_ids:\[1\] |
| W39 | Example: newer timestamp, Or \[Lt \$ref_new, Eq null\] | [write](https://turbopuffer.com/docs/write) | done | A row without updated_at was overwritten, older values skipped |
| W40 | Example: insert if not exists, \[id, Eq, null\] | [write](https://turbopuffer.com/docs/write) | done | Existing id 1 and new id 5 -> upserted_ids:\[5\] |
| W41 | \$ref_new reference as the operand of a condition | [write](https://turbopuffer.com/docs/write) | done | Lt, Eq, Not Eq, In and ContainsAny with {\$ref_new:...} evaluated correctly; a reference to an attribute the new document lacks acts as null. |
| W42 | \$ref_new in place of a literal inside a list | [write](https://turbopuffer.com/docs/write) | partial | A reference as one element of a list is refused. The page says references 'can be used in place of value literals' but shows no list form, so the hosted behaviour is not confirmed. |
| W43 | Native embedding runs before upsert_condition is evaluated | [write](https://turbopuffer.com/docs/write) | done | Skipped row with new text -> rows_upserted:0, embedding_tokens:3, one request at the mock endpoint |
| W44 | Supplying the target vector avoids embedding for that row | [write](https://turbopuffer.com/docs/write) | done | No embedding_\* fields and no request at the mock endpoint |
| W45 | Embedding counts toward embedding rate limits even if skipped | [write](https://turbopuffer.com/docs/write) | not applicable | Quota of the hosted service; Reef has none of its own |
| W46 | patch_condition for patch_rows | [write](https://turbopuffer.com/docs/write) | done | \[v, Lt, {\$ref_new:v}\] -> only the row that met it. a condition that is not met -> rows_patched:0 |
| W47 | patch_condition for patch_columns | [write](https://turbopuffer.com/docs/write) | done | {id:\[1,3,9\],v:\[2,2,2\]} -> patched_ids:\[3\] |
| W48 | patch_condition: missing IDs ignored without evaluating | [write](https://turbopuffer.com/docs/write) | done | Id 9 in the same request -> not patched and not created |
| W49 | patch_condition does not apply to patch_by_filter | [write](https://turbopuffer.com/docs/write) | done | patch_by_filter with a false patch_condition -> rows_patched:1 |
| W50 | delete_condition for deletes | [write](https://turbopuffer.com/docs/write) | done | Deletes \[1,2,9\] with a condition -> deleted_ids:\[2\] |
| W51 | delete_condition: \$ref_new is null for all attributes | [write](https://turbopuffer.com/docs/write) | done | \[v, Eq, {\$ref_new:v}\] keeps the document with v=4 and deletes the one without v |
| W52 | delete_condition does not apply to delete_by_filter | [write](https://turbopuffer.com/docs/write) | done | delete_by_filter with a false delete_condition -> rows_deleted:1 |
| W53 | patch_by_filter {filters, patch} | [write](https://turbopuffer.com/docs/write) | done | 6 matches -> rows_patched:6 and the ids; without patch -> 400 requires filters and patch |
| W54 | patch_by_filter runs after delete_by_filter, before the other writes | [write](https://turbopuffer.com/docs/write) | done | One request with all five operations: ids 1,2 deleted, 3,4 patched by filter, then id 3 overwritten by the upsert |
| W55 | patch_by_filter does not apply to rows deleted in the same request | [write](https://turbopuffer.com/docs/write) | done | Delete a\<=2 and patch a\<=4 -> only 3 and 4 patched by the filter |
| W56 | patch_by_filter cannot patch vector attributes | [write](https://turbopuffer.com/docs/write) | done | 400 cannot patch vector attribute 'v1' |
| W57 | patch_by_filter cannot patch embedding sources | [write](https://turbopuffer.com/docs/write) | done | 400 cannot patch embedding source |
| W58 | delete_by_filter | [write](https://turbopuffer.com/docs/write) | done | 1 match and 50,010 matches deleted, counts correct |
| W59 | delete_by_filter applied before the other operations (rewrite of overlapping IDs) | [write](https://turbopuffer.com/docs/write) | done | Id 1 in deleted_ids and upserted_ids, new row present |
| W60 | Patches to rows deleted by delete_by_filter are ignored | [write](https://turbopuffer.com/docs/write) | done | patch_rows id 2 after the filter deleted it -> not in patched_ids, not present |
| W61 | patch_by_filter_allow_partial=true | [write](https://turbopuffer.com/docs/write) | done | 50,010 matches -> rows_patched:50000, rows_remaining:true; repeated -> 10, rows_remaining:false |
| W62 | patch_by_filter_allow_partial=false (default): over the limit fails, nothing changed | [write](https://turbopuffer.com/docs/write) | done | 400 can modify at most 50000 documents; count of patched rows is 0 |
| W63 | delete_by_filter_allow_partial=true | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the limit lowered to 50 in my own process: 60 matches -> 50 deleted, rows_remaining:true; repeat -> 10, false |
| W64 | delete_by_filter_allow_partial=false (default): over the limit fails, nothing deleted | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the limit lowered to 50: 400, count still 60 |
| W65 | return_affected_ids=true | [write](https://turbopuffer.com/docs/write) | done | Mixed request -> upserted_ids:\[1,3\], patched_ids:\[3,4,5\], deleted_ids:\[1,2,6\] |
| W66 | return_affected_ids default false | [write](https://turbopuffer.com/docs/write) | done | Without it no \*_ids fields |
| W67 | return_affected_ids: only writes that succeeded | [write](https://turbopuffer.com/docs/write) | done | Conditional and filter writes listed only the rows written |
| W68 | distance_metric cosine_distance (0 to 2, lower is better) | [write](https://turbopuffer.com/docs/write) | done | \[1,0\] against \[1,0\],\[0,1\],\[-1,0\] -> \$dist 0, 1, 2 |
| W69 | distance_metric euclidean_squared = sum((x-y)^2) | [write](https://turbopuffer.com/docs/write) | done | \[1,2\] to \[4,6\] -> \$dist 25 |
| W70 | distance_metric required for vector columns, optional otherwise | [write](https://turbopuffer.com/docs/write) | done | First vector write without it -> 400 Vector writes require distance_metric; no-vector namespace -> 200; a changed metric -> 400 |
| W71 | distance_metric applies to all vector columns | [write](https://turbopuffer.com/docs/write) | done | Re-probed on the second column: v2 \[1,2,3\] to 0 -> \$dist 14 under euclidean_squared |
| W72 | copy_from_namespace as a string | [write](https://turbopuffer.com/docs/write) | done | 200 namespace cloned successfully, rows_affected:2, rows equal |
| W73 | copy: destination must be empty | [write](https://turbopuffer.com/docs/write) | done | 400 Destination namespace must be empty; an existing namespace whose rows were all deleted is accepted |
| W74 | copy: request cannot make schema changes or contain documents | [write](https://turbopuffer.com/docs/write) | done | With upsert_rows or schema -> 400 Copy or branch must be a standalone operation |
| W75 | copy object: source_namespace | [write](https://turbopuffer.com/docs/write) | done | 200 |
| W76 | copy object: source_api_key (other organization) | [write](https://turbopuffer.com/docs/write) | partial | Accepted only if it is one of this server's own keys with read access. A key of another Reef or of turbopuffer is refused. |
| W77 | copy object: source_region (other region or cloud) | [write](https://turbopuffer.com/docs/write) | not applicable | Only the region name configured in REEF_REGION is accepted |
| W78 | copy: destination inherits encryption | [write](https://turbopuffer.com/docs/write) | done | Metadata of the copy shows the same key_name |
| W79 | copy: encryption can be overridden (default to CMEK, CMEK to default, other key) | [write](https://turbopuffer.com/docs/write) | done | CMEK to {mode:default} and to another key -> 200, metadata shows it. default to CMEK. Local keyring |
| W80 | copy: destination inherits sharding | [write](https://turbopuffer.com/docs/write) | done | Copy of an 8-shard namespace -> metadata num_shards:8 |
| W81 | copy: sharding can be overridden (reshard, or shard an unsharded source) | [write](https://turbopuffer.com/docs/write) | done | 8 -> 2, 8 -> 16, unsharded -> 4: metadata shows the new count. 8 -> 1: metadata has no sharding field, as for every unsharded namespace. The shards are only local partitions of one database |
| W82 | copy: safe while the source is indexing, destination continues | [write](https://turbopuffer.com/docs/write) | done | Copied with unindexed_rows 100000 -> destination 'updating', later up-to-date, BM25 correct |
| W83 | copy: destination inherits read_only | [write](https://turbopuffer.com/docs/write) | done | Metadata of the copy read_only:true |
| W84 | copy: read_only changed independently afterwards | [write](https://turbopuffer.com/docs/write) | done | First pass on a copy; re-probed on a branch: PATCH read_only:false -> 200, source still read-only |
| W85 | copy: customer-managed key required for cross-region copies | [write](https://turbopuffer.com/docs/write) | not applicable | Another source_region is refused (400), so no such copy exists |
| W86 | SDK copy_from() | [write](https://turbopuffer.com/docs/write) | done | Performance is None in the result (see 'Operation result.success') |
| W87 | Asynchronous copy with Prefer: respond-async | [write](https://turbopuffer.com/docs/write) | done | 202, Preference-Applied: respond-async, Location: /v1/namespaces/as6/operations/TOKEN, {token} |
| W88 | branch_from_namespace | [write](https://turbopuffer.com/docs/write) | done | 200 namespace branch successful, rows equal |
| W89 | branch is instant regardless of size | [write](https://turbopuffer.com/docs/write) | partial | The time grows in step with the number of documents (document references and index entries are copied). It holds the write lock meanwhile, see Q206. 0.04 s for 10 rows, 5.5 s for 200,000. |
| W90 | branch: destination must be empty | [write](https://turbopuffer.com/docs/write) | done | 400 Destination namespace must be empty |
| W91 | branch: both namespaces fully independent | [write](https://turbopuffer.com/docs/write) | done | Wrote and deleted on the branch, then deleted the source; the branch kept its own rows |
| W92 | branch inherits read_only, changeable afterwards | [write](https://turbopuffer.com/docs/write) | done | read_only:true on the branch; PATCH false -> 200, source unchanged |
| W93 | SDK branch_from() | [write](https://turbopuffer.com/docs/write) | done | Re-probed, Python SDK 3.5.0 -> status OK |
| W94 | create_namespace=true creates an empty namespace | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the page example: 200 rows_affected:0, metadata 0 rows, query returns no rows |
| W95 | create_namespace=true: entire schema may be given | [write](https://turbopuffer.com/docs/write) | done | Id, vector and full-text attribute -> 200, schema endpoint shows all three |
| W96 | create_namespace=true needs the id type in schema | [write](https://turbopuffer.com/docs/write) | done | 400 Empty namespace requires an id type |
| W97 | create_namespace=true has no effect if the namespace exists | [write](https://turbopuffer.com/docs/write) | done | Repeated -> 200 rows_affected:0 |
| W98 | create_namespace=false: 404 if the namespace does not exist | [write](https://turbopuffer.com/docs/write) | done | Re-probed by HTTP -> 404 Namespace cf not found; the SDK raises NotFoundError |
| W99 | create_namespace=false has no effect if the namespace exists | [write](https://turbopuffer.com/docs/write) | done | Upsert -> 200 |
| W100 | create_namespace omitted: created by the first request that writes documents | [write](https://turbopuffer.com/docs/write) | done | An upsert creates it; only deletes, only patches or only schema on a new name -> 404 |
| W101 | schema parameter, types inferred otherwise | [write](https://turbopuffer.com/docs/write) | done | Re-probed from one row: id uint, then int, float, bool, string, \[\]int, \[\]string |
| W102 | schema: UUID types (\[\]uuid, uuid) | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the page example: stored as uuid and \[\]uuid; without a schema a UUID is inferred as string |
| W103 | schema: full_text_search true (sets filterable false, default settings) | [write](https://turbopuffer.com/docs/write) | done | Filterable:false, tokenizer word_v4 with defaults; BM25 finds the row |
| W104 | schema: filterable false | [write](https://turbopuffer.com/docs/write) | done | 1,000-byte value billed as 508 with the id. a filter on it -> 400 not filterable |
| W105 | schema: regex, glob and fuzzy indexing | [write](https://turbopuffer.com/docs/write) | done | Regex 'hel+o' and Fuzzy 'helo wrld' (distance 2) found 'hello world'; IGlob in the page's delete example matched |
| W106 | schema: native embedding (embed) | [write](https://turbopuffer.com/docs/write) | partial | Works only with a local model or a model endpoint that the operator configures; the hosted model names are not available by themselves |
| W107 | sharding.num_shards on the first write | [write](https://turbopuffer.com/docs/write) | done | {num_shards:8} -> 200, metadata num_shards:8 |
| W108 | sharding: 1 to 8 by default, up to 256 on request | [write](https://turbopuffer.com/docs/write) | done | Reef allows 1 to 256 without asking |
| W109 | sharding scales beyond a single index | [write](https://turbopuffer.com/docs/write) | partial | The setting is stored, but one process and one SQLite file serve every shard |
| W110 | sharding cannot be changed in place | [write](https://turbopuffer.com/docs/write) | done | Another num_shards on an existing namespace -> 400 |
| W111 | Re-sending the identical sharding configuration on later writes is allowed (sharding guide, linked from the parameter) | [write](https://turbopuffer.com/docs/write) | done | The same num_shards on a later write -> 200; another value -> 400 |
| W112 | create_namespace=true together with sharding (empty first write) | [write](https://turbopuffer.com/docs/write) | done | {create_namespace:true, schema:{id:'uint'}, sharding:{num_shards:8}} -> 200, metadata num_shards:8 |
| W113 | encryption mode customer-managed, GCP key name example | [write](https://turbopuffer.com/docs/write) | partial | The name selects a local AES key from REEF_KEYS_FILE; no cloud KMS is called |
| W114 | encryption mode customer-managed, AWS key ARN example | [write](https://turbopuffer.com/docs/write) | partial | Same: local keyring, no KMS |
| W115 | encryption mode default | [write](https://turbopuffer.com/docs/write) | done | Added row (encryption guide and SDK): {mode:'default'} on a new namespace -> 200; on a copy it removes the customer key |
| W116 | encryption.encryption_context (SDK type for AWS, not on the page) | [write](https://turbopuffer.com/docs/write) | missing | Refused; it has a meaning only with a real AWS KMS and must be enabled by turbopuffer |
| W117 | encryption set on an existing namespace: later writes are encrypted, earlier data unaffected | [write](https://turbopuffer.com/docs/write) | missing | Refused; only the first write or a copy can set it. The same setting may be sent again. The documentation contradicts itself: the encryption guide says the key 'cannot be changed after the first upsert' and names a copy as the way from default to CMEK. |
| W118 | encryption: key version rotation, revoked versions lose data | [write](https://turbopuffer.com/docs/write) | not applicable | KMS key versions do not exist in the local keyring |
| W119 | encryption: re-encrypt by copying with another key | [write](https://turbopuffer.com/docs/write) | done | copy_from_namespace with the other key_name -> 200, metadata shows the new key |
| W120 | disable_backpressure accepted for upserts and delete-by-id | [write](https://turbopuffer.com/docs/write) | done | upsert_rows, upsert_columns and deletes -> 200 |
| W121 | disable_backpressure refused for patches, filter writes and conditional writes | [write](https://turbopuffer.com/docs/write) | done | patch_rows, patch_columns, patch_by_filter, delete_by_filter and upsert_condition -> 400 disable_backpressure requires unconditional upserts or deletes by ID |
| W122 | HTTP 429 backpressure above 2 GB or 1 million unindexed rows | [write](https://turbopuffer.com/docs/write) | partial | No such threshold. Ordinary writes are indexed in the same transaction. The only 429 is an optional byte rate per namespace (REEF_WRITE_BYTES_PER_SECOND, off by default), which disable_backpressure bypasses. Probed with 1,050,000 rows not yet indexed after a schema change: the write -> 200. |
| W123 | Above the threshold strongly consistent queries fail and eventual ones search 128 MiB of unindexed data | [write](https://turbopuffer.com/docs/write) | partial | A backlog can arise after a schema change, but Reef does not refuse: with 1,050,000 unindexed rows strong and eventual queries both gave 200 and searched everything. BM25 took 21 to 26 s, near the default limit of 30 s, so a larger backlog may end in 503. |
| W124 | Thresholds per namespace, not per shard | [write](https://turbopuffer.com/docs/write) | not applicable | No unindexed-data threshold exists |
| W125 | Indexing progress in metadata: unindexed_bytes, unindexed_rows | [write](https://turbopuffer.com/docs/write) | done | After a schema change index {status:updating, unindexed_bytes:8245123, unindexed_rows:400000}. The first pass saw the numbers fall |
| W126 | approx_row_count and approx_logical_bytes not updated while indexing | [write](https://turbopuffer.com/docs/write) | done | Reef's values stay correct during indexing, which is better than documented |
| W127 | Response rows_affected | [write](https://turbopuffer.com/docs/write) | done | 2 upserted + 3 patched + 3 deleted -> 8 |
| W128 | Response rows_upserted, only with upserts | [write](https://turbopuffer.com/docs/write) | done | Present with both upsert forms, absent with deletes |
| W129 | Response rows_patched, only with patches | [write](https://turbopuffer.com/docs/write) | done | Present with patch_rows, patch_columns, patch_by_filter; counts only patched rows under a condition |
| W130 | Response rows_deleted, only with deletes | [write](https://turbopuffer.com/docs/write) | done | Present with deletes and delete_by_filter; counts only deleted rows under a condition |
| W131 | Response rows_remaining | [write](https://turbopuffer.com/docs/write) | done | True at 50,010 matches, false on the repeat; sent only with an allow_partial flag set to true |
| W132 | Limit 5M documents for delete_by_filter | [write](https://turbopuffer.com/docs/write) | done | Constant 5,000,000 in writes.py; enforcement re-probed only with the constant lowered to 50. 50,010 rows deleted in 1.5 s at the normal limit |
| W133 | Limit 50k documents for patch_by_filter | [write](https://turbopuffer.com/docs/write) | done | Re-probed at full size: 50,010 matches -> 400, or exactly 50,000 with allow_partial |
| W134 | Response upserted_ids, only if at least one | [write](https://turbopuffer.com/docs/write) | done | \[5\]; absent when nothing was upserted |
| W135 | Response patched_ids, only if at least one | [write](https://turbopuffer.com/docs/write) | done | \[3\]; absent when nothing matched |
| W136 | Response deleted_ids, only if at least one | [write](https://turbopuffer.com/docs/write) | done | \[2\]. absent when nothing was deleted |
| W137 | billing.billable_logical_bytes_written | [write](https://turbopuffer.com/docs/write) | partial | Vectors are counted at their stored width, not at 4 bytes per dimension whatever the type |
| W138 | billing.query.billable_logical_bytes_queried | [write](https://turbopuffer.com/docs/write) | partial | Present for conditional and filter writes (and for patches), but a plain local estimate: no 1.28 GB minimum and no discounts |
| W139 | billing.query.billable_logical_bytes_returned | [write](https://turbopuffer.com/docs/write) | done | The same response, returned 24 (one matching row) |
| W140 | performance.server_total_ms | [write](https://turbopuffer.com/docs/write) | done | In every direct write response; Reef adds lock_wait_ms, which the SDK accepts |
| W141 | performance.embedding_tokens | [write](https://turbopuffer.com/docs/write) | done | 2 texts -> 6 as reported by the mock provider; absent without embedding |
| W142 | performance.embedding_ms | [write](https://turbopuffer.com/docs/write) | done | 3 with embedding, absent without |
| W143 | Response status and message | [write](https://turbopuffer.com/docs/write) | done | {status:'OK', message:'documents committed successfully'} |
| W144 | Any combination of upsert_rows, patch_rows, patch_by_filter, deletes, delete_by_filter | [write](https://turbopuffer.com/docs/write) | done | All five in one request -> 200, counts, ids and final rows correct |
| W145 | Combination of upsert_columns, patch_columns, deletes, delete_by_filter | [write](https://turbopuffer.com/docs/write) | done | All four in one request -> upserted_ids:\[7,20\], patched_ids:\[8\], deleted_ids:\[7,5\], final rows correct |
| W146 | Same ID twice in a row-based request -> HTTP 400 | [write](https://turbopuffer.com/docs/write) | done | Twice in patch_rows -> 400 duplicate document ID in write request. First pass covered upsert, deletes and mixtures |
| W147 | Same ID twice in a column-based request -> HTTP 400 | [write](https://turbopuffer.com/docs/write) | done | Twice in patch_columns, and in upsert_columns and deletes -> 400 |
| W148 | Example: row-based write | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the page body: rows_affected 2, rows_patched 0, rows_deleted 0 |
| W149 | Example: configuring the schema | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the page body: schema shows uuid id, full-text text, \[\]uuid permissions |
| W150 | Example: column-based write | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the page body: 4 rows, nulls absent and \[\] kept |
| W151 | Example: conditional write (version check) | [write](https://turbopuffer.com/docs/write) | done | rows_affected:2; 101 -> version 3, 102 stays at 5, 103 created |
| W152 | Example: query without rank_by, ns.query(limit=10, include_attributes=True) | [write](https://turbopuffer.com/docs/write) | done | Reef answers 400, as the query page requires: rank_by is needed unless aggregate_by is set. The example on the write page leaves it out and contradicts that page. |
| W153 | Example: read back with order_by | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the SDK: order_by=\['id','asc'\], limit 10 -> rows; rank_by and order_by together -> 422 duplicate field rank_by as documented |
| W154 | Conditional write: missing document skipped for patches and deletes | [write](https://turbopuffer.com/docs/write) | done | Id 9 with patch_condition and with delete_condition -> not counted |
| W155 | Example: delete by ID | [write](https://turbopuffer.com/docs/write) | done | SDK write(deletes=\[2,3\]) -> rows_deleted 1 (only id 2 existed) |
| W156 | Example: delete by filter with And, IGlob, Lte | [write](https://turbopuffer.com/docs/write) | done | Re-probed with the page body: rows_affected 1 |
| W157 | Example: patch by filter with And, Eq, Lte | [write](https://turbopuffer.com/docs/write) | done | First pass, SDK: rows_affected 2; 101 and 103 archived, 102 published |
| W158 | Endpoint POST /v2/namespaces/:namespace/async | [write](https://turbopuffer.com/docs/write) | done | 202, Location header, {token} |
| W159 | async: requires the write role | [write](https://turbopuffer.com/docs/write) | partial | Deliberate difference: a write-only key is refused, because a copy would disclose the contents of its source. It is accepted (202) if copy_from_namespace is an object with a source_api_key that may read the source. |
| W160 | async: body contains only copy_from_namespace | [write](https://turbopuffer.com/docs/write) | done | Any other field, such as sharding, encryption or upsert_rows, and an empty body -> 400. A write with Prefer: respond-async keeps sharding and encryption. |
| W161 | async: copy_from_namespace takes the same values (string or object) | [write](https://turbopuffer.com/docs/write) | done | String re-probed; first pass: object with the local source_region -> 202 |
| W162 | async: always 202, never runs synchronously | [write](https://turbopuffer.com/docs/write) | done | 3-row copy, non-empty destination and missing source: always 202 with a token, the error is in the operation |
| W163 | Location header points to the operation | [write](https://turbopuffer.com/docs/write) | done | GET on /v1/namespaces/asd/operations/TOKEN -> 200; under another namespace -> 404 |
| W164 | Token in the response | [write](https://turbopuffer.com/docs/write) | done | Without the prefix tpuf-job-cfn- of the example; the SDK treats it as opaque |
| W165 | Endpoint GET /v1/namespaces/:namespace/operations/:token | [write](https://turbopuffer.com/docs/write) | done | 200 {status, start_time, ...}; unknown token -> 404 |
| W166 | Polling requires the read role | [write](https://turbopuffer.com/docs/write) | done | Read key -> 200; write-only key -> 403 read permission required |
| W167 | Operation field status: running or finished | [write](https://turbopuffer.com/docs/write) | done | Both seen |
| W168 | Operation field start_time | [write](https://turbopuffer.com/docs/write) | done | 2026-12-26T05:00:53.050970Z (with microseconds); the SDK parses it |
| W169 | Operation field progress | [write](https://turbopuffer.com/docs/write) | done | Without the volume and time of the example; the page says the format can change |
| W170 | Operation field progress_percent | [write](https://turbopuffer.com/docs/write) | done | 0, then 10 for 20,000 documents. 0 to 97 for 200,000 |
| W171 | Operation field finish_time | [write](https://turbopuffer.com/docs/write) | done | Absent while running, present once finished |
| W172 | Operation result.success with the fields of a write response | [write](https://turbopuffer.com/docs/write) | partial | Status, message, rows_affected and billing are there; performance is not. The SDK's copy_from() therefore returns performance=None, while a synchronous copy over HTTP has it. |
| W173 | Operation result.error with status_code and detail | [write](https://turbopuffer.com/docs/write) | done | Message differs from 'destination namespace already exists' |
| W174 | Result kept one hour, then 404 | [write](https://turbopuffer.com/docs/write) | done | Re-probed by moving the times in my own database: at 58 minutes -> 200, at 61 -> 404 Operation not found |
| W175 | SDK start_copy_from() | [write](https://turbopuffer.com/docs/write) | done | Re-probed, Python SDK 3.5.0: returns the token |
| W176 | SDK poll_copy_from() | [write](https://turbopuffer.com/docs/write) | done | Status finished, result.success.rows_affected 20000, times parsed |
| W177 | Billing: 10 KB minimum per request | [write](https://turbopuffer.com/docs/write) | not applicable | Price rule; Reef reports the raw bytes |
| W178 | Billing: batch discount up to 50% | [write](https://turbopuffer.com/docs/write) | not applicable | Price rule; the page says the field excludes this discount |
| W179 | Billing: attributes that are not filterable cost half | [write](https://turbopuffer.com/docs/write) | done | 1,000-byte string, not filterable -> 508 with the id |
| W180 | Billing: vectors at 4 bytes per dimension for every type | [write](https://turbopuffer.com/docs/write) | partial | F16 is reported at 2 and i8 at 1 byte per dimension |
| W181 | Billing: patches cost the patched attributes plus one query | [write](https://turbopuffer.com/docs/write) | done | Patch of one int on a 24-byte row -> written 8, queried 24 |
| W182 | Billing: delete_by_filter costs deletes plus one query | [write](https://turbopuffer.com/docs/write) | done | Written 8, query object present |
| W183 | Billing: patch_by_filter costs a write and two queries | [write](https://turbopuffer.com/docs/write) | partial | One query object with a single read of the namespace |
| W184 | Billing: a skipped conditional write bills no write bytes but the query | [write](https://turbopuffer.com/docs/write) | done | Written 0, queried 24 |
| W185 | Billing: embedding tokens billed even when the row is skipped | [write](https://turbopuffer.com/docs/write) | done | Skipped row -> embedding_tokens:3 reported |
| W186 | Billing: copy discount and returned bytes for cross-region copies | [write](https://turbopuffer.com/docs/write) | not applicable | Prices of the hosted service; a copy of 120 bytes reports 120 written |
| W187 | Billing: branching costs a flat \$0.032 | [write](https://turbopuffer.com/docs/write) | not applicable | Branch -> billable_logical_bytes_written:0 |
| W188 | branch inherits encryption; a different key is not supported | [write](https://turbopuffer.com/docs/write) | done | Added row (encryption guide): branch of an encrypted namespace shows the same key_name; branch with an encryption field -> 400 |
| W189 | branch_from_namespace as an object {source_namespace} (SDK type) | [write](https://turbopuffer.com/docs/write) | done | 200 namespace branch successful |
| W190 | Branch of a branch | [write](https://turbopuffer.com/docs/write) | done | Added row (branching guide): second-level branch -> 200, rows present |
| W191 | schema on a later write (turn on an index, no type change) | [write](https://turbopuffer.com/docs/write) | done | full_text_search added to an existing string attribute with an upsert -> BM25 finds old and new rows; string -> int gives 400 Cannot change attribute type |
| W192 | Ingestion synchronous, visible to queries at once | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Every read directly after a write saw it |
| W193 | Indexing asynchronous in the background | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Ordinary writes are indexed within the write; index builds after a schema change run in the background. Clients see no difference in results |
| W194 | Writes rejected with 429 when indexing is more than 2 GB behind | [ingestion](https://turbopuffer.com/docs/ingestion) | partial | Reef never refuses for this reason; ordinary writes are indexed at once. With 1,050,000 rows unindexed after a schema change a write still gave 200; see the row for HTTP 429 backpressure |
| W195 | Throughput over 150 MB/s | [ingestion](https://turbopuffer.com/docs/ingestion) | not applicable | Figure of the hosted cluster; Reef has one writer per database |
| W196 | Batches up to 512 MB | [ingestion](https://turbopuffer.com/docs/ingestion) | done | 504,001,130-byte batch -> 200. 520 MB -> 400 |
| W197 | Batching lowers cost by up to 50% | [ingestion](https://turbopuffer.com/docs/ingestion) | not applicable | Price rule |
| W198 | disable_backpressure=True on write (example) | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Re-probed by HTTP and SDK -> 200 |
| W199 | Query with consistency {level: eventual} (example) | [ingestion](https://turbopuffer.com/docs/ingestion) | done | ANN query by HTTP and SDK -> 200 with correct rows |
| W200 | Strongly consistent queries rejected with 429 above the WAL limit | [ingestion](https://turbopuffer.com/docs/ingestion) | partial | Never rejected for this reason. Strong query with 1,050,000 unindexed rows -> 200. |
| W201 | Backfill with disable_backpressure=True, later writes with False | [ingestion](https://turbopuffer.com/docs/ingestion) | done | True, then false on the same namespace -> 200 each |
| W202 | A larger unindexed log lets the indexer use bigger batches (side effect of disable_backpressure) | [ingestion](https://turbopuffer.com/docs/ingestion) | not applicable | Reef indexes ordinary writes within the write, so there is no log to grow |
| W203 | disable_backpressure not supported with patches, filter writes, conditional writes | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Five combinations -> 400; the first pass tried all seven |
| W204 | Concurrent write requests to one namespace | [ingestion](https://turbopuffer.com/docs/ingestion) | partial | All succeed, but SQLite applies them one after another. 16 batches of 2,000 rows with 128 dimensions: 17.2 s in sequence, 11.4 s with 8 parallel requests (one run) |
| W205 | Vectors as base64 instead of number arrays | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Base64 float32 decoded correctly; the Python SDK 3.5.0 sends base64 by itself for lists and numpy arrays, and Reef accepts it |
| W206 | Use more CPUs, use a bigger box | [ingestion](https://turbopuffer.com/docs/ingestion) | not applicable | Advice for the client, no API |
| W207 | filterable: false avoids an attribute index | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Accepted, half the billed bytes. filter refused |
| W208 | Smaller vector precision (f16, i8) | [ingestion](https://turbopuffer.com/docs/ingestion) | done | \[8\]f16, \[8\]i8 and \[1024\]f16 accepted with ann:true |
| W209 | UUIDs as document IDs | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Schema id:uuid accepted and returned |
| W210 | Separate namespaces for ANN and BM25 | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Advice; namespaces of both kinds, and one with both (page schema example), were created |
| W211 | Python example: schema {type:'\[1024\]f16', ann:true}, batches of 4,096, disable_backpressure | [ingestion](https://turbopuffer.com/docs/ingestion) | done | Run completely now with AsyncTurbopuffer in 4 processes (only address, key and process count adapted): 16,384 rows, index up-to-date, 23.5 s |
| W212 | Conditions accept the query filter syntax (And, Or, Not, In, Gt and so on), not only a single comparison | [write](https://turbopuffer.com/docs/write) | done | All 25 value operators of the filtering page (Eq to ContainsAnyToken, with Regex, Fuzzy and the AnyLt family) and Not, And, Or tried on rows of which one lacks the attributes. For 29 filters patch_condition, upsert_condition, delete_condition, patch_by_filter and delete_by_filter each wrote exactly the ids that a query with that filter returns; Fuzzy was tried as patch_condition and in both filter writes only. A tuple condition with And, Not and \$ref_new through the Python SDK 3.5.0 -> patched_ids:\[1\]. A missing attribute counts as null (it meets Lt, Lte, NotEq and NotIn). |
| W213 | upsert_condition, patch_condition and delete_condition together in one request, each applied only to its own operation | [write](https://turbopuffer.com/docs/write) | done | Upserts 1,2, patches 3,4 and deletes 5,6, each with its own condition -> upserted_ids:\[1\], patched_ids:\[4\], deleted_ids:\[5\], rows_affected:3; the other three rows unchanged |
| W214 | Example: patch_by_filter that changes the attribute it filters on (page_id 123 -> 124) | [write](https://turbopuffer.com/docs/write) | done | Page body -> 200 rows_patched:1; the row has page_id 124, the row with page_id 5 is unchanged |
| W215 | distance_metric not required with copy_from_namespace or branch_from_namespace | [write](https://turbopuffer.com/docs/write) | done | Copy and branch of a namespace with vectors without distance_metric -> 200, and a vector query on each gives the source's euclidean \$dist. Sending it anyway -> 400 Copy or branch must be a standalone operation; the page does not say whether that is allowed. |
| W216 | Copy includes the writes committed when it starts; later writes to the source do not appear in it | [write](https://turbopuffer.com/docs/write) | done | Asynchronous copy of 200,000 rows; while it ran the source got one upsert and a delete_by_filter of 10 rows (both 200). The copy has 200,000 rows without the new one, the source 199,991. Writes wait while the copy runs: those two took 19 s together. |
| W217 | Operation field result: present only once status is finished | [write](https://turbopuffer.com/docs/write) | done | Polling a 200,000-row copy: running answers have only status, start_time, progress and progress_percent; the finished answer has result and finish_time. A failed copy (missing source) has result.error with status_code 404 and detail. |
| W218 | SDK raises turbopuffer.APIError when a write fails (comment in the examples) | [write](https://turbopuffer.com/docs/write) | done | Python SDK 3.5.0: row without the vector -> BadRequestError (400), create_namespace=False on a missing name -> NotFoundError (404); both caught as turbopuffer.APIError. Repeats before the error were not tested. |
| W219 | Customer-managed encryption only on the scale and enterprise plans | [write](https://turbopuffer.com/docs/write) | not applicable | Contract rule of the hosted service; Reef accepts the encryption parameter without any plan |
| W220 | Namespace row counts and sizes in the dashboard are not updated while indexing | [write](https://turbopuffer.com/docs/write) | not applicable | Statement about the hosted dashboard; no request to probe |
| W221 | Run a one-time backfill from a large machine in the same cloud region | [ingestion](https://turbopuffer.com/docs/ingestion) | not applicable | Advice for the client, no API |

<a id="q-rows"></a>

## Queries, aggregations, explain, performance

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| Q1 | POST /v2/namespaces/:namespace/query | [query](https://turbopuffer.com/docs/query) | done | ANN limit 2 -> 200 {rows,billing,performance}; unknown namespace -> 404 {status:error,error} |
| Q2 | API key with read role is enough to query | [query](https://turbopuffer.com/docs/query) | done | REEF_READ_KEY query -> 200; write with it -> 'write permission required'; wrong key -> 401 |
| Q3 | Hosted latency figures, vector query (warm p50 14 ms at 10M docs) | [query](https://turbopuffer.com/docs/query) | partial | ANN p50 396 ms on 110,000 x 256 f16 vectors: slower at a far smaller size; 10M documents were not tested |
| Q4 | Hosted latency figures, full-text query (warm p50 13 ms at 1M docs) | [query](https://turbopuffer.com/docs/query) | partial | 110,000 documents: 6 ms for rare terms, 472 ms for very frequent ones; 1M documents were not tested |
| Q5 | Hosted latency figures, cold queries (vector p50 874 ms, full-text p50 316 ms) | [query](https://turbopuffer.com/docs/query) | not applicable | Measures reads from object storage, which Reef does not have. First query after a restart at 130,000 docs: ANN 68 ms, BM25 166 ms (file cache of the system was warm) |
| Q6 | rank_by required unless aggregate_by is set | [query](https://turbopuffer.com/docs/query) | done | {limit:2} -> 400 'Specify exactly one of rank_by and aggregate_by' |
| Q7 | rank_by ANN | [query](https://turbopuffer.com/docs/query) | done | All vectors are compared if there are at most 10,000 or the column fits the memory for vectors; otherwise clusters are probed |
| Q8 | rank_by kNN with filters | [query](https://turbopuffer.com/docs/query) | done | \["vector","kNN",\[0.1,0.1\]\] + filters id Gte 2 -> ids 2,3 |
| Q9 | kNN requires filters | [query](https://turbopuffer.com/docs/query) | partial | Not enforced by default; REEF_REQUIRE_KNN_FILTERS=1 enforces it |
| Q10 | rank_by BM25 | [query](https://turbopuffer.com/docs/query) | done | \["text","BM25","fox jumping"\] -> ids 2,5,1 with descending \$dist |
| Q11 | BM25 combined with Sum | [query](https://turbopuffer.com/docs/query) | done | \["Sum",\[title BM25, filter clause\]\] -> \$dist is the sum (1.575 = 0.575 + 1) |
| Q12 | BM25 combined with Max | [query](https://turbopuffer.com/docs/query) | done | \["Max",\[title BM25, text BM25\]\] -> 200, id 2 \$dist 2.13 |
| Q13 | Weighted BM25 with Product | [query](https://turbopuffer.com/docs/query) | done | \["Sum",\[\["Product",2,\[title BM25\]\],\[text BM25\]\]\] -> id 2 first, \$dist 5.55 |
| Q14 | rank_by SparseKNN | [query](https://turbopuffer.com/docs/query) | done | {dim0:0.1,dimt1:0.2} on a {}f16 attribute -> ids 6,5,4 with \$dist 0.8, 0.7, 0.6 |
| Q15 | rank_by attribute order | [query](https://turbopuffer.com/docs/query) | done | \["timestamp","desc"\] limit 2 -> ids 6,5 |
| Q16 | Documents with score zero are excluded | [query](https://turbopuffer.com/docs/query) | done | BM25 limit 10 -> only the 3 matching of 6 documents; SparseKNN on an unknown dimension -> no rows |
| Q17 | Late interaction query (query type list; private beta) | [query](https://turbopuffer.com/docs/query) | done | \[\]\[2\]f32 with ann.late_interaction, ANN with two query vectors -> \$dist 0.2, the sum of the closest distances; kNN with filters gives the same |
| Q18 | Native embedding: Embed on a source attribute with ANN | [query](https://turbopuffer.com/docs/query) | partial | Works after the operator configures an embedding endpoint; documented model names give 400 out of the box. The built-in local/hash-v1 only matches words |
| Q19 | Embed with kNN | [query](https://turbopuffer.com/docs/query) | partial | Same: needs a configured provider or local/hash-v1 |
| Q20 | Embed params: model on a vector attribute | [query](https://turbopuffer.com/docs/query) | partial | Only models that the operator registered; request shape is as documented |
| Q21 | Embed model required for a vector attribute | [query](https://turbopuffer.com/docs/query) | done | \["vector","ANN",\["Embed","x"\]\] -> 400 'Embed requires a model when ranking a vector attribute directly' |
| Q22 | Embed model optional for a source attribute with embed | [query](https://turbopuffer.com/docs/query) | done | Mock provider: with and without {model} -> 200, same first row |
| Q23 | order_by as alias of rank_by | [query](https://turbopuffer.com/docs/query) | done | order_by \["id","asc"\] and \["timestamp","desc"\] -> ordered rows |
| Q24 | order_by accepts every rank_by value | [query](https://turbopuffer.com/docs/query) | done | order_by \["vector","ANN",\[..\]\] -> same rows as rank_by |
| Q25 | order_by in multi-queries | [query](https://turbopuffer.com/docs/query) | done | 16 subqueries with order_by -> 200 |
| Q26 | rank_by and order_by together -> 422 'duplicate field rank_by' | [query](https://turbopuffer.com/docs/query) | done | 422 {error:'duplicate field rank_by'} |
| Q27 | Python SDK 3.5.0 order_by | [query](https://turbopuffer.com/docs/query) | done | Ns.query(order_by=('timestamp','desc'), filters=datetime Lt, limit=1000) -> rows 3,2,1 |
| Q28 | top_k as alias of limit.total | [query](https://turbopuffer.com/docs/query) | done | top_k 10 -> 6 rows; top_k with limit -> 400 'Specify only one of limit and top_k' |
| Q29 | top_k maximum 10,000 | [query](https://turbopuffer.com/docs/query) | done | 10000 -> 200; 10001 -> 400 'limit must be an integer from 1 to 10000' |
| Q30 | offset | [query](https://turbopuffer.com/docs/query) | done | Id asc limit 2 offset 2 -> ids 3,4 |
| Q31 | offset skips groups in key order | [query](https://turbopuffer.com/docs/query) | done | group_by category, top_k 1, offset 1 -> category b |
| Q32 | offset refused for aggregation without group_by | [query](https://turbopuffer.com/docs/query) | done | aggregate_by Count, offset 1 -> 400 'Aggregation offset requires group_by' |
| Q33 | limit + offset must be less than 10,000 | [query](https://turbopuffer.com/docs/query) | done | 5000+4999 -> 200; 5000+5000 -> 400; also for groups (2+9999 -> 400) |
| Q34 | filters | [query](https://turbopuffer.com/docs/query) | done | An unknown attribute in a filter gives 200, no rows and the header x-reef-warnings |
| Q35 | Filters combined with a vector index (native filtering) | [query](https://turbopuffer.com/docs/query) | done | Good for filters the index can test. A rare Glob, Regex or Fuzzy match with ANN tests the documents in order of distance, up to all of them, also with a trigram index. p50 on 110,000 x 256 vectors: 396 ms without a filter, 133 ms with an equality, 715 ms with a rare Glob (at most 1.8 s). |
| Q36 | include_attributes as list | [query](https://turbopuffer.com/docs/query) | done | List -> rows with id, those attributes and \$dist |
| Q37 | include_attributes: true | [query](https://turbopuffer.com/docs/query) | done | True -> all attributes including the vector |
| Q38 | include_attributes default is id only | [query](https://turbopuffer.com/docs/query) | done | Omitted -> {id,\$dist}; \[\] -> {id} |
| Q39 | Unknown attribute in include_attributes is not ignored | [query](https://turbopuffer.com/docs/query) | done | 400 "Unknown attribute 'missing_a'" |
| Q40 | exclude_attributes | [query](https://turbopuffer.com/docs/query) | done | Named attributes absent, all others present |
| Q41 | exclude_attributes ignores unknown attributes | [query](https://turbopuffer.com/docs/query) | done | List with an unknown name -> 200 |
| Q42 | exclude_attributes and include_attributes exclude each other | [query](https://turbopuffer.com/docs/query) | done | Both -> 400 'include_attributes and exclude_attributes are mutually exclusive' |
| Q43 | compute_attributes | [query](https://turbopuffer.com/docs/query) | done | Documentation example with three entries -> my_vector_score, my_bm25_score, my_highlights in the row |
| Q44 | Computed attributes do not affect matching or ranking | [query](https://turbopuffer.com/docs/query) | done | Order id asc with BM25 computed -> all 6 rows in id order, non-matching rows 0.0 |
| Q45 | Up to 256 computed attributes | [query](https://turbopuffer.com/docs/query) | done | 256 -> 200; 257 -> 400 |
| Q46 | compute VectorDist | [query](https://turbopuffer.com/docs/query) | done | \["vector","VectorDist",\[1,2,3\]\] -> 0.36 for \[1,2,2.4\] (euclidean_squared) |
| Q47 | compute BM25 | [query](https://turbopuffer.com/docs/query) | done | A positive score for the match, equal to the clause's part of \$dist |
| Q48 | compute other FTS operators | [query](https://turbopuffer.com/docs/query) | done | Sum, Max, Product, Fuzzy, Saturate, Decay, a filter clause and SparseKNN -> 200 with a number each |
| Q49 | compute Highlight | [query](https://turbopuffer.com/docs/query) | done | \["Highlight","text",..\] -> \[{text,..}\]; \[\] for a document without a match |
| Q50 | Highlight fragment_by: word | [query](https://turbopuffer.com/docs/query) | done | -> \[pufferfish\],\[pufferfish\] |
| Q51 | Highlight fragment_by: sentence (default) | [query](https://turbopuffer.com/docs/query) | done | Omitted -> sentences |
| Q52 | Highlight fragment_by: paragraph | [query](https://turbopuffer.com/docs/query) | done | Whole paragraphs, split at the empty line |
| Q53 | Highlight fragment_by: none | [query](https://turbopuffer.com/docs/query) | done | One fragment with the whole value |
| Q54 | Highlight rank_fragments_by with \$fragment | [query](https://turbopuffer.com/docs/query) | done | Sum of BM25 and Fuzzy over \$fragment -> ranked fragments with both kinds of match |
| Q55 | rank_fragments_by defaults to the query's rank_by | [query](https://turbopuffer.com/docs/query) | done | BM25 and a Sum over two attributes -> matching sentences; rank_by id -> 400 'requires a text ranking expression' |
| Q56 | Highlight fragment_limit (default 3, maximum 1024) | [query](https://turbopuffer.com/docs/query) | done | 4 matching sentences -> 3 by default; 1 -> 1. Earlier: 1024 -> 200; 1025 -> 400 |
| Q57 | Matches do not cross fragment boundaries | [query](https://turbopuffer.com/docs/query) | done | Matches are reported per fragment, each inside its fragment_range. A phrase across a sentence boundary gives \[\] with sentence fragments and one fragment with fragment_by none |
| Q58 | include_offsets: utf-8 | [query](https://turbopuffer.com/docs/query) | done | Rechecked, text with an accent and an emoji: fragment \[18,41\], match \[22,32\] |
| Q59 | include_offsets: utf-16 | [query](https://turbopuffer.com/docs/query) | done | Rechecked, same text: \[15,38\], \[19,29\] |
| Q60 | include_offsets: codepoints | [query](https://turbopuffer.com/docs/query) | done | Rechecked, same text: \[14,37\], \[18,28\] |
| Q61 | BM25 highlighting requires full_text_search | [query](https://turbopuffer.com/docs/query) | done | Attribute without it -> 400 '\$fragment must have full_text_search enabled' |
| Q62 | Fuzzy highlighting requires fuzzy | [query](https://turbopuffer.com/docs/query) | done | Attribute without it -> 400 '\$fragment requires fuzzy' |
| Q63 | Fragment fields text, fragment_range, match_ranges | [query](https://turbopuffer.com/docs/query) | done | Documentation example -> 'Pufferfish swim near a dolphin.', \[0,31\], \[\[0,10\],\[23,30\]\], as on the page |
| Q64 | Positions are half-open and absolute in the attribute value | [query](https://turbopuffer.com/docs/query) | done | A later sentence has offsets counted from the start of the value |
| Q65 | limit as number | [query](https://turbopuffer.com/docs/query) | done | Limit 3 -> 3 rows |
| Q66 | limit is required | [query](https://turbopuffer.com/docs/query) | done | 400 'limit or top_k is required' |
| Q67 | limit.total (required, maximum 10,000) | [query](https://turbopuffer.com/docs/query) | done | {total:2} -> 2 rows; {total:10001} -> 400; {per:..} without total -> 400 |
| Q68 | limit.per.attributes | [query](https://turbopuffer.com/docs/query) | done | \[category,public\] limit 1 -> one row for each pair |
| Q69 | limit.per.limit | [query](https://turbopuffer.com/docs/query) | done | \[category\] limit 1 -> 3 rows, one per category; also with BM25 and order by id |
| Q70 | With model rerank_by, limit sets the number of candidates | [query](https://turbopuffer.com/docs/query) | done | Limit 1 + rerank_by -> only the nearest document, although another matches the reranking query |
| Q71 | aggregate_by | [query](https://turbopuffer.com/docs/query) | done | {c:\["Count"\]} -> aggregations {c:6} |
| Q72 | aggregate_by cannot be combined with rank_by | [query](https://turbopuffer.com/docs/query) | done | Both -> 400 |
| Q73 | aggregate_by cannot be combined with include_attributes | [query](https://turbopuffer.com/docs/query) | done | 400 'Aggregations do not accept projections or limit.per' |
| Q74 | Aggregate Count | [query](https://turbopuffer.com/docs/query) | done | \["Count"\] -> 6 |
| Q75 | Aggregate Count with an attribute (Java example on the aggregations page, SDK type) | [aggregations](https://turbopuffer.com/docs/aggregations) | done | \["Count","id"\] -> 6; \["Count","score"\] with one null -> 5 |
| Q76 | Aggregate Sum (int, uint, float) | [query](https://turbopuffer.com/docs/query) | done | 21, 42, 27.0; string attribute -> 400 |
| Q77 | Aggregate Avg | [query](https://turbopuffer.com/docs/query) | done | Uint -> 7.0 (float); earlier: int 3.5, float with a null 5.4 |
| Q78 | Aggregate Min | [query](https://turbopuffer.com/docs/query) | done | Uuid, datetime, bool, id, string, float -> values; bytes -> 400 |
| Q79 | Aggregate Max | [query](https://turbopuffer.com/docs/query) | done | Rechecked, now with uuid: uuid, datetime, bool, id, string, float -> values; bytes -> 400 |
| Q80 | Aggregate ApproxPercentile | [query](https://turbopuffer.com/docs/query) | done | \["ApproxPercentile","n",0.5\] -> 3.0 (float); quantiles 0 and 1 accepted; 1.5 -> 400 |
| Q81 | Aggregate Distinct (sorted, non-null) | [query](https://turbopuffer.com/docs/query) | done | Six scalar types sorted, null left out; bytes -> 400; also over an expression |
| Q82 | Aggregate CountDistinct | [query](https://turbopuffer.com/docs/query) | done | Category 3, score with a null 5, uuid 6; bytes -> 400 |
| Q83 | Aggregate over an expression | [query](https://turbopuffer.com/docs/query) | done | \["Avg",\["Sub","finished_at","created_at"\]\] -> 60000.0 |
| Q84 | Avg, Min, Max, ApproxPercentile omitted if all values are null | [query](https://turbopuffer.com/docs/query) | done | Response has only {s:0,cd:0,d:\[\]} |
| Q85 | Sum of only nulls is 0 | [query](https://turbopuffer.com/docs/query) | done | S:0 |
| Q86 | ApproxPercentile error bound ln(max/min)/160 | [query](https://turbopuffer.com/docs/query) | done | 5,000 values from 10 to 1000, quantiles 0.01, 0.5, 0.9, 0.99: error at most 0.15%; bound is 2.9% |
| Q87 | Up to 8 aggregate functions | [query](https://turbopuffer.com/docs/query) | done | 9 -> 400 'must contain one to eight aggregations'; 8 -> 200 earlier |
| Q88 | group_by with attributes | [query](https://turbopuffer.com/docs/query) | done | \[category,public\] -> 6 groups with key fields and count |
| Q89 | group_by only with aggregate_by | [query](https://turbopuffer.com/docs/query) | done | rank_by + group_by -> 400 'group_by requires aggregate_by' |
| Q90 | group_by with an expression object | [query](https://turbopuffer.com/docs/query) | done | \[{hour:\["DateTrunc","hour","created_at"\]}\] -> groups with hour |
| Q91 | Up to limit.total groups, ordered by group key | [query](https://turbopuffer.com/docs/query) | done | Without limit Reef returns at most 10,000 groups |
| Q92 | queries (multi-query) | [query](https://turbopuffer.com/docs/query) | done | ANN + Count -> results with rows and aggregations in request order |
| Q93 | Up to 16 subqueries | [query](https://turbopuffer.com/docs/query) | done | 16 -> 200; 17 -> 400 |
| Q94 | Each subquery counts against the concurrency limit | [query](https://turbopuffer.com/docs/query) | done | 8 kNN subqueries -> 200, 9 -> 400 'a kNN query counts twice' |
| Q95 | Concurrent query limit of the namespace (16, linked limits page) | [query](https://turbopuffer.com/docs/query) | partial | The limit of 16 per namespace matches the page. Reef's own guard for the whole server comes first: 8 queries run at once and others wait, up to 0.8 s; while several namespaces have queries, they share the 8. REEF_MAX_CONCURRENT_QUERIES and REEF_QUERY_SHARE change it. With slow vector queries 16 clients got 24 of 48 answers as 429, 8 clients got none. |
| Q96 | vector_encoding and consistency only on the root object | [query](https://turbopuffer.com/docs/query) | done | Consistency in a subquery -> 400 'Unsupported query option'; root -> 200 |
| Q97 | queries excludes other query fields | [query](https://turbopuffer.com/docs/query) | done | Queries + filters -> 400 'Multi-query options belong inside each subquery' |
| Q98 | rerank_by model reranking, single query | [query](https://turbopuffer.com/docs/query) | partial | Needs a configured reranking endpoint; without one only local/lexical-v1 (word overlap) works |
| Q99 | rerank_by.model | [query](https://turbopuffer.com/docs/query) | partial | Only the model named in REEF_RERANK_MODEL and the local one |
| Q100 | rerank_by.attribute (stored string) | [query](https://turbopuffer.com/docs/query) | done | 'text' -> 200; int attribute -> 400 'Reranking requires a stored string field' |
| Q101 | rerank attribute must be in include_attributes | [query](https://turbopuffer.com/docs/query) | partial | Not enforced: Reef reranks without it |
| Q102 | rerank_by.query | [query](https://turbopuffer.com/docs/query) | done | 'reset my password' with local/lexical-v1 -> that document first, \$dist 1.0 |
| Q103 | Model reranking of a multi-query, one deduplicated list | [query](https://turbopuffer.com/docs/query) | done | ANN + BM25 with outer rerank_by, limit 3 -> results\[0\].rows, 3 distinct ids (mock provider) |
| Q104 | Reranking of aggregations is refused | [query](https://turbopuffer.com/docs/query) | done | Aggregation with rerank_by -> 400 'Reranking requires ranked candidates' |
| Q105 | Computed attribute as reranking input is refused | [query](https://turbopuffer.com/docs/query) | done | Attribute = computed Highlight -> 400 |
| Q106 | rerank_by \["RRF"\] | [query](https://turbopuffer.com/docs/query) | done | One list, id 1 \$dist 0.03227 = 1/61 + 1/63 |
| Q107 | RRF rank_constant (integer above 0, default 60) | [query](https://turbopuffer.com/docs/query) | done | 10 -> 0.2587 = 2/11 + 1/13 (weights 2,1); 0 -> 400 |
| Q108 | RRF weights (one positive number per subquery, default 1) | [query](https://turbopuffer.com/docs/query) | done | \[2,1\] applied; \[1\] for two subqueries -> 400 |
| Q109 | RRF requires at least two subqueries | [query](https://turbopuffer.com/docs/query) | done | 400 'RRF requires at least two ranked subqueries' |
| Q110 | RRF is refused for aggregations | [query](https://turbopuffer.com/docs/query) | done | Rank + aggregate subquery with RRF -> 400 |
| Q111 | Results in descending reranking score, in \$dist | [query](https://turbopuffer.com/docs/query) | done | Rechecked for the model and RRF |
| Q112 | Outer limit caps the combined list | [query](https://turbopuffer.com/docs/query) | done | An outer limit without rerank_by gives 400 |
| Q113 | Outer offset of a reranked multi-query (SDK parameter, not on the page) | [query](https://turbopuffer.com/docs/query) | done | RRF with limit 2, offset 1 -> second and third row |
| Q114 | vector_encoding: float (default) | [query](https://turbopuffer.com/docs/query) | done | -> \[0.10000000149011612,0.10000000149011612\] |
| Q115 | vector_encoding: base64 | [query](https://turbopuffer.com/docs/query) | done | -> 'zczMPc3MzD0=', little-endian float32; 'hex' -> 400 |
| Q116 | base64 is float32 whatever the element type | [query](https://turbopuffer.com/docs/query) | done | I8 \[-128,127\] -> 'AAAAwwAA/kI=', which is float32 -128 and 127 |
| Q117 | SDK helper decode_vector reads the base64 vectors | [query](https://turbopuffer.com/docs/query) | done | SDK 3.5.0 decode_vector('zczMPc3MzD0=') -> \[0.1,0.1\] |
| Q118 | vector_encoding has no effect without vectors in the response | [query](https://turbopuffer.com/docs/query) | done | Base64 on a multi-query without vectors -> 200, same rows |
| Q119 | consistency strong (default) sees all earlier writes | [query](https://turbopuffer.com/docs/query) | done | 50 writes each followed by a query -> 50 of 50 visible |
| Q120 | consistency eventual | [query](https://turbopuffer.com/docs/query) | done | Reads the same snapshot as strong, so never stale and no faster |
| Q121 | consistency.max_staleness_seconds (up to 3600) | [query](https://turbopuffer.com/docs/query) | done | Checked, but has no effect |
| Q122 | Eventual reads: 128 MiB window, 60 s node cache, staleness figures | [query](https://turbopuffer.com/docs/query) | not applicable | Behaviour of the hosted query nodes and object storage; Reef has one SQLite database |
| Q123 | Response rows | [query](https://turbopuffer.com/docs/query) | done | Present with rank_by, absent for aggregations |
| Q124 | Row fields id, requested and computed attributes | [query](https://turbopuffer.com/docs/query) | done | A requested attribute that is null is left out of the row |
| Q125 | \$dist, omitted for order by attribute | [query](https://turbopuffer.com/docs/query) | done | ANN, BM25, SparseKNN rows have it; ordered rows do not |
| Q126 | First-stage scores beside reranking scores | [query](https://turbopuffer.com/docs/query) | done | rerank_by + VectorDist -> \$dist 1.0 and d 0.25 |
| Q127 | Response results | [query](https://turbopuffer.com/docs/query) | done | Rows and aggregations objects in request order |
| Q128 | Response aggregations | [query](https://turbopuffer.com/docs/query) | done | Only without group_by |
| Q129 | Response aggregation_groups | [query](https://turbopuffer.com/docs/query) | done | \[{category:a,public:false,c:1},...\] sorted by key |
| Q130 | billing.billable_logical_bytes_queried (field) | [query](https://turbopuffer.com/docs/query) | done | A local byte estimate |
| Q131 | 1.28 GB minimum and discounts in the billed bytes | [query](https://turbopuffer.com/docs/query) | not applicable | 6 documents -> 591 bytes, no minimum; pricing of the hosted service |
| Q132 | billing.billable_logical_bytes_returned | [query](https://turbopuffer.com/docs/query) | done | 87 for 2 rows, 438 for 6 rows with text |
| Q133 | performance.cache_hit_ratio | [query](https://turbopuffer.com/docs/query) | partial | 0.0 for every query unless the namespace is pinned |
| Q134 | performance.cache_temperature (hot, warm, cold) | [query](https://turbopuffer.com/docs/query) | partial | Only cold or hot, and hot only for a pinned namespace. The code has no warm value |
| Q135 | performance.server_total_ms | [query](https://turbopuffer.com/docs/query) | done | Integer, close to the client's time (10747 ms of 11.0 s under load) |
| Q136 | performance.query_execution_ms | [query](https://turbopuffer.com/docs/query) | done | Reef executes 8 queries at once in one process, so the figure grows with load |
| Q137 | performance.exhaustive_search_count | [query](https://turbopuffer.com/docs/query) | partial | Counts documents of the search, not unindexed ones, so it cannot show the indexing backlog |
| Q138 | performance.approx_namespace_size | [query](https://turbopuffer.com/docs/query) | done | 6 and 130000, then 130001 after one more document |
| Q139 | performance.last_included_write_at | [query](https://turbopuffer.com/docs/query) | done | RFC 3339 time of the last write |
| Q140 | performance.embedding_tokens (only with native embedding) | [query](https://turbopuffer.com/docs/query) | partial | 0 when Reef still remembers the vector of the text |
| Q141 | performance.embedding_ms (only with native embedding) | [query](https://turbopuffer.com/docs/query) | done | 4 for a new text, 0 for a remembered one; absent for other queries |
| Q142 | Query vector needs the dimensions of the column | [query](https://turbopuffer.com/docs/query) | done | 3 numbers for a 2-dimensional column -> 400 'Invalid query dimensions! Query has dimensions=3, but index has dimensions=2' |
| Q143 | Example: vector search (curl and SDK) | [query](https://turbopuffer.com/docs/query) | done | SDK -> Row(id=1, vector=None, \$dist=...) |
| Q144 | Example: filters with datetime and bool | [query](https://turbopuffer.com/docs/query) | done | SDK with datetime -> id 5, timestamp '2024-03-03T00:00:00.000000000Z' |
| Q145 | Example: ordering by timestamp with filter | [query](https://turbopuffer.com/docs/query) | done | Rechecked through the SDK: rows 3,2,1 |
| Q146 | Order by up to 8 attributes with tie-breaks | [query](https://turbopuffer.com/docs/query) | done | \[\[category asc\],\[score desc\]\] -> 4,1,5,2,6,3; 8 keys -> 200; 9 -> 400 |
| Q147 | Order by an array attribute is not supported | [query](https://turbopuffer.com/docs/query) | done | 400 'tags cannot be ordered as an array' |
| Q148 | Null first in ascending, last in descending order | [query](https://turbopuffer.com/docs/query) | done | Id 3 (null) first in asc, last in desc |
| Q149 | Lookups: filters with order by id | [query](https://turbopuffer.com/docs/query) | done | Cat Eq 7, order id asc on 130k docs -> 10 rows in 19 ms |
| Q150 | Multi-query reads one consistent snapshot | [query](https://turbopuffer.com/docs/query) | done | 150 multi-queries of 3 reads during 68 writes -> 0 mismatches |
| Q151 | Example: hybrid multi-query (curl and SDK) | [query](https://turbopuffer.com/docs/query) | done | Ns.multi_query -> two Result objects |
| Q152 | Subqueries vary filters, limit, rank_by, aggregate_by | [query](https://turbopuffer.com/docs/query) | done | ANN, Count, grouped Count and filtered order with offset in one request -> 4 results |
| Q153 | All subqueries share the root consistency | [query](https://turbopuffer.com/docs/query) | done | Root eventual with max_staleness_seconds -> 200; on a subquery -> 400 |
| Q154 | Example: weighted RRF (curl and SDK) | [query](https://turbopuffer.com/docs/query) | done | rerank_by=("RRF",{"weights":\[2,1\]}) through the SDK -> one list of 6 |
| Q155 | Diversification example (limit.per) | [query](https://turbopuffer.com/docs/query) | done | Rechecked through the SDK: per category limit 5, total 50 -> 200 |
| Q156 | Pagination by excluding ids (NotIn) | [query](https://turbopuffer.com/docs/query) | done | BM25 + id NotIn \[2\] -> ids 1,5 |
| Q157 | Pagination by offset with vector and text search | [query](https://turbopuffer.com/docs/query) | done | ANN limit 2 offset 2 -> ids 3,4; BM25 offset 1 -> the next two |
| Q158 | Pagination by a filter on id | [query](https://turbopuffer.com/docs/query) | done | The SDK loop from the page, limit 2 -> \[1,2\],\[3,4\],\[5,6\],\[\] |
| Q159 | Query billing: queried plus returned data, late interaction billed twice, no queried charge when pinned | [query](https://turbopuffer.com/docs/query) | not applicable | Pricing of the hosted service |
| Q160 | Parallel connector (dashboard, saved API key, MCP URL) | [parallel](https://turbopuffer.com/docs/parallel) | not applicable | The connector is set up at Parallel and turbopuffer for hosted namespaces chosen by ID and region |
| Q161 | Headers x-turbopuffer-namespace and x-turbopuffer-region | [parallel](https://turbopuffer.com/docs/parallel) | not applicable | Headers for the hosted MCP server; Reef ignores them |
| Q162 | Read-only API key for the integration | [parallel](https://turbopuffer.com/docs/parallel) | done | REEF_READ_KEY query 200, write refused |
| Q163 | MCP server for a namespace | [parallel](https://turbopuffer.com/docs/parallel) | missing | Reef has no MCP endpoint. The page describes the hosted one only as part of the Parallel connector and gives no public address |
| Q164 | MCP tool Search | [parallel](https://turbopuffer.com/docs/parallel) | missing | The queries behind it work over HTTP: BM25, Embed, RRF, filters |
| Q165 | MCP tool List | [parallel](https://turbopuffer.com/docs/parallel) | missing | The queries behind it work over HTTP: 8 sort keys, id lookup, offset |
| Q166 | MCP tool Aggregate | [parallel](https://turbopuffer.com/docs/parallel) | missing | The queries behind it work over HTTP: 8 functions, 8 group keys, ForEachUnique |
| Q167 | Tool limits (100 rows, 1,000 groups per call) | [parallel](https://turbopuffer.com/docs/parallel) | missing | Part of the MCP tools |
| Q168 | Tools read the namespace schema to choose attributes | [parallel](https://turbopuffer.com/docs/parallel) | done | Only the underlying endpoint exists |
| Q169 | Filter operators And, Or, Not | [parallel](https://turbopuffer.com/docs/parallel) | done | Or with a nested Not -> expected id |
| Q170 | Filter operators: equality | [parallel](https://turbopuffer.com/docs/parallel) | done | Eq, NotEq, In, NotIn -> expected ids |
| Q171 | Filter operators: range | [parallel](https://turbopuffer.com/docs/parallel) | done | Lt, Lte, Gt, Gte -> expected ids |
| Q172 | Filter operators: array | [parallel](https://turbopuffer.com/docs/parallel) | done | Contains, NotContains, ContainsAny, NotContainsAny on tags -> expected ids |
| Q173 | Filter operator Glob | [parallel](https://turbopuffer.com/docs/parallel) | done | Correct. On an attribute with glob:true it uses the trigram index (5 ms on 110,000 documents); without it only a literal prefix is read from an index |
| Q174 | Filter operator Regex | [parallel](https://turbopuffer.com/docs/parallel) | done | Correct. It needs regex:true and narrows with the trigram index (see F77) |
| Q175 | Filter operator Fuzzy | [parallel](https://turbopuffer.com/docs/parallel) | done | 'jumpng' distance 1 -> ids 2,5 |
| Q176 | Full-text token filters | [parallel](https://turbopuffer.com/docs/parallel) | done | ContainsAllTokens, ContainsAnyToken, ContainsTokenSequence -> expected ids |
| Q177 | Parallel limitations (no reranking models, no weights, no pre_tokenized_array, ...) | [parallel](https://turbopuffer.com/docs/parallel) | not applicable | Restrictions of the Parallel integration, not of the API |
| Q178 | POST /v2/namespaces/:namespace/explain_query | [explain-query](https://turbopuffer.com/docs/explain-query) | done | {order_by:\[id,asc\],top_k:10} -> 200 {plan_text}; unknown namespace -> 404 |
| Q179 | explain_query needs the read role | [explain-query](https://turbopuffer.com/docs/explain-query) | done | Read key -> 200; write-only grant -> 403 |
| Q180 | Same request body as query | [explain-query](https://turbopuffer.com/docs/explain-query) | done | Filters, ANN, BM25, Embed, aggregate_by, group_by, rerank_by accepted; no limit -> 400 |
| Q181 | Does not run the query | [explain-query](https://turbopuffer.com/docs/explain-query) | done | Response has only plan_text, no rows, billing or performance |
| Q182 | Multi-queries return 400 | [explain-query](https://turbopuffer.com/docs/explain-query) | partial | Reef explains them, one line per subquery |
| Q183 | plan_text string | [explain-query](https://turbopuffer.com/docs/explain-query) | done | 'ordered-walk (130000 documents) -> Filter -> Exact ranking -> Project' |
| Q184 | Plan is a text tree of operators marked with a bullet, with properties and children | [explain-query](https://turbopuffer.com/docs/explain-query) | partial | One line per part naming the read path; no tree, bounds or limit. The page says the format is not stable |
| Q185 | Plan shows prefilters and postfilters | [explain-query](https://turbopuffer.com/docs/explain-query) | partial | The plan says only 'Filter'. For a scan it names a condition the index cannot answer, but not for ANN |
| Q186 | SDK explain_query | [explain-query](https://turbopuffer.com/docs/explain-query) | done | Ns.explain_query(order_by=('id','asc'),limit=10) -> NamespaceExplainQueryResponse(plan_text=...) |
| Q187 | 400 'index does not exist, cannot explain' without an index | [explain-query](https://turbopuffer.com/docs/explain-query) | partial | Reef always answers with a plan |
| Q188 | Sharded namespaces are not supported | [explain-query](https://turbopuffer.com/docs/explain-query) | partial | Reef explains them; no gap for a user |
| Q189 | Billing of explain_query | [explain-query](https://turbopuffer.com/docs/explain-query) | not applicable | Pricing of the hosted service; the response has no billing field, as documented |
| Q190 | Choose the closest region | [performance](https://turbopuffer.com/docs/performance) | not applicable | One server, one location |
| Q191 | Upsert latency figure (p50 165 ms) | [performance](https://turbopuffer.com/docs/performance) | not applicable | Object storage figure of the hosted service; Reef commits to SQLite |
| Q192 | Reuse HTTP connections | [performance](https://turbopuffer.com/docs/performance) | done | One httpx client and one SDK client sent all sequential probes |
| Q193 | Native embeddings lower latency, reported in performance.embedding_ms | [performance](https://turbopuffer.com/docs/performance) | partial | The operator supplies the embedding endpoint; the network call to it remains. Reef does not overlap it with the query: embedding_ms 303 + query_execution_ms 247, server_total_ms 552 |
| Q194 | Supply your own query vector to skip the embedding call | [performance](https://turbopuffer.com/docs/performance) | done | A plain vector can rank any vector attribute (SDK and HTTP probes) |
| Q195 | Native UUID ids | [performance](https://turbopuffer.com/docs/performance) | done | Schema id: uuid -> ids stored, returned and ranked |
| Q196 | Integer (u64) ids | [performance](https://turbopuffer.com/docs/performance) | done | Ids 0..129999 -> schema id type 'uint' |
| Q197 | Inverted index of filterable attributes | [performance](https://turbopuffer.com/docs/performance) | done | Rechecked, 130k docs: Count with cat Eq 7 4 ms, plan count-index; grouped count plan group-index |
| Q198 | filterable: false | [performance](https://turbopuffer.com/docs/performance) | done | Accepted; a filter on it -> 400 'nofilt is not filterable' |
| Q199 | 50% discount for unfilterable attributes | [performance](https://turbopuffer.com/docs/performance) | not applicable | Pricing |
| Q200 | Use small namespaces | [performance](https://turbopuffer.com/docs/performance) | done | Advice; it applies to Reef too: ANN on 6 documents 2 ms, on 130,000 about 64 ms |
| Q201 | Shard large namespaces | [performance](https://turbopuffer.com/docs/performance) | partial | The setting is accepted and reported; there is one SQLite database and one process either way |
| Q202 | Prewarm namespaces | [performance](https://turbopuffer.com/docs/performance) | done | 202 {status:ACCEPTED}; afterwards the vector column is in memory before any query (reef_vector_cache_bytes grows from 0). 30,000 x 512: the cache grew by 64 MB, first query 80 ms against 216 ms without the hint. At 130,000 vectors the hint gives 202 but the vector column is not loaded. |
| Q203 | Fewer dimensions are faster | [performance](https://turbopuffer.com/docs/performance) | done | 40,000 f32 vectors, ANN p50: 512 dims 66 ms, 128 dims 25 ms |
| Q204 | f16 vectors faster than f32 | [performance](https://turbopuffer.com/docs/performance) | partial | The type works, but f32, f16 and i8 were equally fast at 30,000 x 512 (39 to 45 ms) |
| Q205 | i8 vectors passed as JSON integers (-128 to 127) | [performance](https://turbopuffer.com/docs/performance) | done | \[-128,127\] stored and returned, 200 -> 400; at 30,000 x 512 as fast as f32 (39 to 45 ms) |
| Q206 | Branching | [performance](https://turbopuffer.com/docs/performance) | partial | The copy-on-write branch works, but its time grows with the namespace, and it blocks every write on the server meanwhile. The page promises constant time. 110,000 x 256: 10.8 s. During one branch of 22 s a write to another namespace failed with 503 after 15 s. |
| Q207 | Batch writes (request up to 512 MB) | [performance](https://turbopuffer.com/docs/performance) | done | A body near 512 MB was not sent; the limit is documented as 512,000,000 bytes |
| Q208 | Batch write discounts | [performance](https://turbopuffer.com/docs/performance) | not applicable | Pricing |
| Q209 | Concurrent writes | [performance](https://turbopuffer.com/docs/performance) | partial | All are accepted, but SQLite commits one at a time: 8 writers were 1.1 to 1.35 times faster than one |
| Q210 | Send vectors as base64 | [performance](https://turbopuffer.com/docs/performance) | done | 130,000 vectors as base64 float32 -> 200, each probe vector finds its own document first |
| Q211 | Return only the attributes you need | [performance](https://turbopuffer.com/docs/performance) | done | billable_logical_bytes_returned 124 without attributes, 283 for 6 rows with text |
| Q212 | Eventual consistency for higher throughput | [performance](https://turbopuffer.com/docs/performance) | partial | Accepted, but brings no throughput |
| Q213 | Pin namespaces with high query volume | [performance](https://turbopuffer.com/docs/performance) | partial | The setting is accepted; it reserves no compute and made little difference |
| Q214 | patch_by_filter | [performance](https://turbopuffer.com/docs/performance) | done | rows_patched 1 |
| Q215 | Avoid large attributes with frequent patches | [performance](https://turbopuffer.com/docs/performance) | done | Advice, and the same cost exists in Reef: patching one int in 100 documents took 0.97 s with a 1 MB attribute, 12 ms without. A separate namespace and an id lookup work |
| Q216 | Keep first-stage ranking simple | [performance](https://turbopuffer.com/docs/performance) | done | Advice; a simple first stage with limit and a second stage by rerank_by or RRF works |
| Q217 | Second-stage native reranking | [performance](https://turbopuffer.com/docs/performance) | partial | Needs a configured reranking endpoint |
| Q218 | Prefix Glob uses a range scan of the filterable index | [performance](https://turbopuffer.com/docs/performance) | done | turbo\* reads the range of the prefix in the attribute index |
| Q219 | IGlob | [performance](https://turbopuffer.com/docs/performance) | done | 'TURBO12\*' -> 11111, the same as the lower-case Glob. The attribute index is read once per case variant of the prefix |
| Q220 | last_as_prefix with ContainsAllTokens | [performance](https://turbopuffer.com/docs/performance) | done | 'quick fo' -> ids 1,5; 130k docs 34 to 63 ms from the index |
| Q221 | last_as_prefix with BM25 | [performance](https://turbopuffer.com/docs/performance) | done | 'puffer' {last_as_prefix:true} -> id 4, \$dist 1.0 |
| Q222 | glob: true in the schema for substring patterns | [performance](https://turbopuffer.com/docs/performance) | done | Trigram index: \*rbo\* among 3,000 documents answered from candidates. Patterns whose trigrams could be in more than half of the documents scan |
| Q223 | regex: true in the schema | [performance](https://turbopuffer.com/docs/performance) | done | Trigram index: a pattern with three literal characters in a row is answered from candidates |
| Q224 | Separate ANN and BM25 namespaces for indexing speed | [performance](https://turbopuffer.com/docs/performance) | done | Advice; both indexes in one namespace work: 130k docs with vectors and text loaded and indexed in 37 s |
| Q225 | Example: Sum and Count with filter (curl and SDK) | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Rechecked through the SDK: id Gte 2 -> {my_cool_sum:20,c:5} |
| Q226 | Up to 8 aggregations per query | [aggregations](https://turbopuffer.com/docs/aggregations) | done | 9 -> 400 |
| Q227 | group_by several attributes | [aggregations](https://turbopuffer.com/docs/aggregations) | done | One group for each pair |
| Q228 | ForEachUnique on an array attribute | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Electronics 2, mobile 1 (a repeated element counts once); documents without the array form a null group |
| Q229 | ForEachUnique with a regular attribute | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Rechecked through the SDK: \[{tag:..},'public'\] -> 4 groups |
| Q230 | Page through groups with top_k and offset | [aggregations](https://turbopuffer.com/docs/aggregations) | done | top_k 1, offset 1 -> category b |
| Q231 | Expression example (Avg of Sub by hour) | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Null group count 1 without avg; 10:00 60000.0 count 2; 11:00 10000.0 count 1, as on the page |
| Q232 | Missing value forms a null group | [aggregations](https://turbopuffer.com/docs/aggregations) | done | {hour:null,count:1}, first |
| Q233 | DateTrunc | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Second, minute, hour, day -> UTC datetimes with nanoseconds |
| Q234 | DatePart | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Second 7, minute 5, hour 10, day 21 (day rechecked) |
| Q235 | Add | [aggregations](https://turbopuffer.com/docs/aggregations) | done | I + 1 -> \[-6,2,8\] |
| Q236 | Sub | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Int -> \[-9,-1,5\] |
| Q237 | Sub of two datetimes in milliseconds | [aggregations](https://turbopuffer.com/docs/aggregations) | done | \[-60000,-10000\] |
| Q238 | Mul | [aggregations](https://turbopuffer.com/docs/aggregations) | done | -> \[-14,2,14\] |
| Q239 | Div, integer division truncates toward zero | [aggregations](https://turbopuffer.com/docs/aggregations) | done | -7/2 -> -3, 7/2 -> 3; floats -> 0.25, 1.25 |
| Q240 | Least | [aggregations](https://turbopuffer.com/docs/aggregations) | done | -> \[-7,1,2\] |
| Q241 | Greatest | [aggregations](https://turbopuffer.com/docs/aggregations) | done | -> \[2,7\] |
| Q242 | Least and Greatest of datetimes | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Rechecked for Least: the earlier datetimes |
| Q243 | Cast to int, uint, float | [aggregations](https://turbopuffer.com/docs/aggregations) | done | All three targets from int, uint and float -> 200 |
| Q244 | Units second, minute, hour, day only | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Month -> 400 |
| Q245 | DateTrunc and DatePart accept only datetimes | [aggregations](https://turbopuffer.com/docs/aggregations) | done | DateTrunc of an int -> 400 |
| Q246 | Operands must have the same type | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Int + float -> 400; Add of two datetimes -> 400 |
| Q247 | A number is converted to the type of the other operand | [aggregations](https://turbopuffer.com/docs/aggregations) | done | A fractional number with an int operand gives 400 |
| Q248 | Cast to combine numeric types | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Add i (Cast int u) -> \[-4,11,15\] |
| Q249 | Cast does not accept literal numbers | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Cast int 5 -> 400 |
| Q250 | Cast rounds halfway cases away from zero | [aggregations](https://turbopuffer.com/docs/aggregations) | done | 2.5 -> 3, 0.5 -> 1, -2.5 -> -3 |
| Q251 | Greatest as lower bound of a divisor | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Div i (Greatest zero 1) -> \[-7,1,7\] |
| Q252 | Null operand gives null; functions skip it | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Rechecked with the page's example: the null group has no avg |
| Q253 | Up to 16 operators, attributes and numbers | [aggregations](https://turbopuffer.com/docs/aggregations) | done | 16 -> 200; 17 -> 400 'exceeds 16 nodes' |
| Q254 | 400 on division by zero | [aggregations](https://turbopuffer.com/docs/aggregations) | done | 400 |
| Q255 | 400 on overflow | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Mul i 9223372036854775807 -> 400 |
| Q256 | 400 on subtracting a larger uint | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Uint 3 - 5 -> 400 'overflow for uint' |
| Q257 | 400 on a cast outside the range | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Cast uint of -7 -> 400 |
| Q258 | 400 on an operand of the wrong type | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Add of strings -> 400 |
| Q259 | Aggregations are not optimized for more than 1M documents (note) | [aggregations](https://turbopuffer.com/docs/aggregations) | not applicable | Advice about hosted v2 and v3 |
| Q260 | group_by: an object that gives a plain attribute another label, e.g. {"st":"status"} (an expression may be just an attribute name) | [aggregations](https://turbopuffer.com/docs/aggregations) | done | Group_by \[{"st":"status"}\] with Count -> 200, groups {st:null,c:1},{st:x,c:2},{st:y,c:1}; the same through SDK 3.5.0 |
| Q261 | group_by: several expression keys together with an attribute | [aggregations](https://turbopuffer.com/docs/aggregations) | done | \[{p:Div i 2},{dow:DatePart hour created_at},"status"\] -> one group per combination, ordered by key, null group first; also ForEachUnique + Mul + attribute |
| Q262 | Expressions: the number may be the first operand | [aggregations](https://turbopuffer.com/docs/aggregations) | done | \[op,100,"i"\] for i = -7,1,7: Sub \[93,99,107\], Mul \[-700,100,700\], Div \[-14,14,100\], Add, Least and Greatest also right; uint and float attributes too. Two numbers without an attribute -> 400 |
| Q263 | Every aggregate function accepts an expression in place of an attribute name | [query](https://turbopuffer.com/docs/query) | done | \[fn,\["Mul","i",2\]\] with Sum, Avg, Min, Max, CountDistinct, ApproxPercentile and Distinct -> right values, also with group_by; Min, Max, Distinct and CountDistinct over DateTrunc too |
| Q264 | Subqueries accept the other query fields: exclude_attributes, compute_attributes, limit.per, top_k, offset, group_by | [query](https://turbopuffer.com/docs/query) | done | Four subqueries that use all of them -> 200, each result identical to the same single query; also through SDK multi_query. rerank_by inside a subquery -> 400; the page tells users to set it on the outer request |
| Q265 | Response billing and performance objects of a multi-query | [query](https://turbopuffer.com/docs/query) | done | Subqueries with rows and groups -> one billing and one performance object on the root beside results; the SDK reads both |
| Q266 | Model reranking of a multi-query: each subquery's limit sets its own number of candidates | [query](https://turbopuffer.com/docs/query) | done | Subqueries with limit 2 and 3 (one shared id), outer limit 3 -> the local test endpoint received 4 documents in one request, the response has 3 rows |
| Q267 | include_attributes as boolean false | [query](https://turbopuffer.com/docs/query) | done | False -> 200, rows with only id and \$dist; also through the SDK |
| Q268 | Multi-queries are faster than separate queries on the same namespace | [query](https://turbopuffer.com/docs/query) | done | 110,000 docs, 4 different queries, median as a multi-query / one after another / in parallel: rare BM25 3.6 / 11.8 / 13.1 ms, Count 5.0 / 13.8 / 16.5 ms, frequent BM25 15 / 27 / 27 ms, filtered order 34 / 45 / 34 ms. For slow ANN (probing) the gain is small: 622 / 692 / 670 ms |
| Q269 | Embedding requests are batched | [performance](https://turbopuffer.com/docs/performance) | partial | 4 texts in one multi-query -> 1 request to the provider; 6 simultaneous queries -> 6 requests, no batching across queries |
| Q270 | filterable: false improves indexing performance | [performance](https://turbopuffer.com/docs/performance) | done | 20,000 documents with 4 string attributes, three rounds: 0.69 to 0.75 s with filterable false, 1.10 to 1.39 s with true |
| Q271 | vector_encoding base64 gives smaller responses | [performance](https://turbopuffer.com/docs/performance) | done | 100 rows with 256 dimensions: 139,325 bytes as base64, 353,597 bytes as numbers; earlier with 768 dimensions 415,130 against 1,058,967 |
| Q272 | Documentation search endpoint for AI agents (/api/search/docs/pages?q=...) and .md pages, llms.txt, llms-full.txt (named at the head and foot of every page) | [query](https://turbopuffer.com/docs/query) | not applicable | A service of the turbopuffer web site, not of the database API |

<a id="f-rows"></a>

## Filters

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| F1 | Condition form \[attr, op, value\]: \["attr_name","Eq",42\] | [filtering](https://turbopuffer.com/docs/filtering) | done | \["attr_name","Eq",42\] -> 200 ids \[1,3\] |
| F2 | Condition \["page_id","In",\["page1","page2"\]\] | [filtering](https://turbopuffer.com/docs/filtering) | done | -> 200 ids \[1,2\] |
| F3 | Condition \["user_migrated_at","NotEq",null\] (datetime attribute) | [filtering](https://turbopuffer.com/docs/filtering) | done | \["when","NotEq",null\] -> 200 \[1,2,3\]; doc 4 lacks the attribute |
| F4 | Filters with vector search | [filtering](https://turbopuffer.com/docs/filtering) | done | ANN and kNN with Eq, Lt, Glob, IGlob, Regex, Fuzzy and token filters -> 200, only matching rows, \$dist present |
| F5 | Filters with full-text search | [filtering](https://turbopuffer.com/docs/filtering) | done | rank_by \[text,BM25,lazy\], filters \[id,Gt,2\] -> rows 4 (0.469) and 5 (0.342) only |
| F6 | Filters with ordering by an attribute | [filtering](https://turbopuffer.com/docs/filtering) | done | rank_by \[name,desc\], filters \[g,Eq,2\] -> 200 ids 5,4,3 |
| F7 | Filters with lookups | [filtering](https://turbopuffer.com/docs/filtering) | done | Filters \[id,Eq,1\], rank_by \[id,asc\], include_attributes \[text\] -> {"rows":\[{"id":1,"text":"the walrus is lazy"}\]} |
| F8 | Filters with aggregations (also grouped) | [filtering](https://turbopuffer.com/docs/filtering) | done | aggregate_by {n:\[Count\]}, filters \[text,ContainsAnyToken,lazy\] -> {"aggregations":{"n":4}}. First mapping: group_by \[g\] with NotEq 3 -> g1:2, g2:3 |
| F9 | Filter as a boost next to BM25 inside Sum in rank_by | [filtering#when-to-use-it](https://turbopuffer.com/docs/filtering#when-to-use-it) | done | \["Sum",\[\[text,BM25,lazy\],\[id,Eq,3\]\]\] -> row 3 scores 1.0, and the BM25 rows are kept. Max with a Fuzzy filter also works |
| F10 | Filter used alone in rank_by returns only matching documents | [filtering#when-to-use-it](https://turbopuffer.com/docs/filtering#when-to-use-it) | done | rank_by \[text,ContainsAnyToken,bear\] -> only row 2, \$dist 1.0 |
| F11 | Example: basic And | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | And\[attr_name Eq 42, page_id In \[page1,page2\]\] -> 200 \[1\] |
| F12 | Example: Or nested in And | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | And\[page_id In.., Or\[public Eq 1, permission_id In \[3iQK2VC4,wzw8zpnQ\]\]\] -> 200 \[1,2\] |
| F13 | Nest conditions "as deep as you need" | [filtering#example](https://turbopuffer.com/docs/filtering#example) | partial | And, Or and Not nest 64 levels deep in every place that takes a filter. The page states no cap |
| F14 | Complete query example (ANN, limit 10, And/In/Eq/NotGlob/Or/Glob) | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | Rechecked with raw HTTP and SDK 3.5.0: rows 1 (\$dist 2.2e-16) and 3 (0.1056). /vendor/x.js, id 4 and key1=two are excluded |
| F15 | exclude_attributes in the example | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | Rows hold id, key1, public and \$dist, without vector or filename |
| F16 | limit in the example | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | Limit 1 -> one row; limit 10 -> both matches |
| F17 | Row-oriented result (rows) | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | {"rows":\[{"id":1,...,"\$dist":...}\],"billing":...,"performance":...}; SDK result.rows gives Row objects |
| F18 | SDK raises APIError on an error | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | 'except turbopuffer.APIError' catches BadRequestError 400 {'status':'error','error':"Expected string value for attribute 'key1'"} |
| F19 | Values must have the attribute's type | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | Uint Eq 1.5, uint Gt -1, a string attribute Eq 3 -> 400 naming the expected type and the attribute |
| F20 | Eq on \[\]string compares the whole array | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | \[sa,NotEq,\[a,b\]\] keeps the doc with \[b,a\]; \[ia,Eq,\[1,5\]\] -> \[1\]; a scalar -> 400 'Expected \[\]... array' |
| F21 | Contains / AnyLt take a single element on array attributes | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | \[tags,Contains,a\] -> \[1,2\]; \[n,AnyLt,5\] -> \[1\]; an array value for either -> 400 |
| F22 | ContainsAny takes an array of elements | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | \[tags,ContainsAny,\[a,q\]\] -> \[1,2\]; a scalar -> 400 'requires an array value' |
| F23 | In takes an array of values | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | \[page_id,In,"page1"\] -> 400 'In requires an array value'; array form -> 200; a list of about 50,000 ids -> 200 |
| F24 | In on an array attribute matches docs containing any value | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | \[tags,In,\[a,zz\]\] -> \[1,2\], same as ContainsAny |
| F25 | Filter on id | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | Rechecked with integer and string ids: In, Gt, NotEq and Glob return the expected rows |
| F26 | And array\[filter\] | [filtering#operators](https://turbopuffer.com/docs/filtering#operators) | done | And of two -> \[1\]; And \[\] -> all docs |
| F27 | Or array\[filter\] | [filtering#operators](https://turbopuffer.com/docs/filtering#operators) | done | Or in nested example -> \[1,2\]; Or \[\] -> none |
| F28 | Not filter | [filtering#operators](https://turbopuffer.com/docs/filtering#operators) | done | SDK (Not,(ui,Eq,1)) -> \[2,3\]; Not\[text ContainsAnyToken lazy\] -> \[3,6\], includes the doc without the attribute |
| F29 | Eq: exact match for id or attribute values | [filtering#param-Eq](https://turbopuffer.com/docs/filtering#param-Eq) | done | Int, string, bool, float, uuid, datetime and id matched. an upper-case uuid matches, and a date-only datetime equals midnight UTC |
| F30 | Eq null: documents missing the attribute | [filtering#param-Eq](https://turbopuffer.com/docs/filtering#param-Eq) | done | \[attr_name,Eq,null\] -> \[4\]; rechecked on an array attribute: the missing doc only, not the one with an empty array |
| F31 | NotEq: inverse of Eq | [filtering#param-NotEq](https://turbopuffer.com/docs/filtering#param-NotEq) | done | \[attr_name,NotEq,42\] -> \[2,4\], includes the doc without the attribute; rechecked on float and arrays |
| F32 | NotEq null: documents with the attribute | [filtering#param-NotEq](https://turbopuffer.com/docs/filtering#param-NotEq) | done | \[attr_name,NotEq,null\] -> \[1,2,3\]; rechecked with the SDK |
| F33 | In | [filtering#param-In](https://turbopuffer.com/docs/filtering#param-In) | done | \[attr_name,In,\[7,42\]\] -> \[1,2,3\]; In \[\] -> none; rechecked on float, and on datetime with a +01:00 offset |
| F34 | NotIn | [filtering#param-NotIn](https://turbopuffer.com/docs/filtering#param-NotIn) | done | \[attr_name,NotIn,\[42\]\] -> \[2,4\]; NotIn \[\] -> all; rechecked on \[\]int -> \[2,3\] |
| F35 | Contains | [filtering#param-Contains](https://turbopuffer.com/docs/filtering#param-Contains) | done | Rechecked on \[\]int, \[\]float and \[\]bool -> \[1\]; on a scalar attribute or id -> 400 |
| F36 | NotContains | [filtering#param-NotContains](https://turbopuffer.com/docs/filtering#param-NotContains) | done | \[ia,NotContains,1\] -> \[2,3\] (raw and SDK) |
| F37 | ContainsAny | [filtering#param-ContainsAny](https://turbopuffer.com/docs/filtering#param-ContainsAny) | done | \[\]uuid -> \[1\]; \[\] -> none; SDK form works |
| F38 | NotContainsAny | [filtering#param-NotContainsAny](https://turbopuffer.com/docs/filtering#param-NotContainsAny) | done | \[ia,NotContainsAny,\[1\]\] -> \[2,3\] (raw and SDK) |
| F39 | Lt on ints | [filtering#param-Lt](https://turbopuffer.com/docs/filtering#param-Lt) | done | \[attr_name,Lt,42\] -> \[2,4\]; rechecked with the SDK, and on float, bool and uuid |
| F40 | Lt on strings, lexicographic | [filtering#param-Lt](https://turbopuffer.com/docs/filtering#param-Lt) | done | \[s,Lt,"9"\] matches "10" only; \[page_id,Lt,page2\] -> \[1,4\] |
| F41 | Lt on datetimes, millisecond | [filtering#param-Lt](https://turbopuffer.com/docs/filtering#param-Lt) | done | \[when,Lt,2026-01-01T00:00:00.001Z\] -> \[1,4\]; the .001Z doc is excluded |
| F42 | Lt also matches null attribute values | [filtering#param-Lt](https://turbopuffer.com/docs/filtering#param-Lt) | done | \[f,Lt,2\] -> \[1,3\]; doc 3 has no f |
| F43 | Lt null does not match null | [filtering#param-Lt](https://turbopuffer.com/docs/filtering#param-Lt) | done | \[f,Lt,null\] -> \[\] |
| F44 | Lte on ints | [filtering#param-Lte](https://turbopuffer.com/docs/filtering#param-Lte) | done | \[attr_name,Lte,42\] -> \[1,2,3,4\] |
| F45 | Lte on strings | [filtering#param-Lte](https://turbopuffer.com/docs/filtering#param-Lte) | done | \[page_id,Lte,page2\] -> \[1,2,4\] |
| F46 | Lte on datetimes | [filtering#param-Lte](https://turbopuffer.com/docs/filtering#param-Lte) | done | \[when,Lte,...00.001Z\] -> \[1,2,4\] |
| F47 | Lte also matches null attribute values | [filtering#param-Lte](https://turbopuffer.com/docs/filtering#param-Lte) | done | \[f,Lte,1.5\] -> \[1,3\]; Lte null -> \[3\] |
| F48 | Gt on ints | [filtering#param-Gt](https://turbopuffer.com/docs/filtering#param-Gt) | done | \[attr_name,Gt,7\] -> \[1,3\] |
| F49 | Gt on strings | [filtering#param-Gt](https://turbopuffer.com/docs/filtering#param-Gt) | done | \[page_id,Gt,page1\] -> \[2,3\]; \[s,Gt,Z\] -> "a" |
| F50 | Gt on datetimes | [filtering#param-Gt](https://turbopuffer.com/docs/filtering#param-Gt) | done | \[when,Gt,2026-01-01T00:00:00Z\] -> \[2,3\]; rechecked with a Python datetime object through the SDK -> the doc 1 ms later |
| F51 | Gte on ints | [filtering#param-Gte](https://turbopuffer.com/docs/filtering#param-Gte) | done | \[attr_name,Gte,7\] -> \[1,2,3\] |
| F52 | Gte on strings | [filtering#param-Gte](https://turbopuffer.com/docs/filtering#param-Gte) | done | \[page_id,Gte,page2\] -> \[2,3\] |
| F53 | Gte on datetimes | [filtering#param-Gte](https://turbopuffer.com/docs/filtering#param-Gte) | done | \[when,Gte,...00.001Z\] -> \[2,3\] |
| F54 | AnyLt | [filtering#param-AnyLt](https://turbopuffer.com/docs/filtering#param-AnyLt) | done | \[n,AnyLt,5\] -> \[1\]; rechecked: the bound itself is excluded; \[\]datetime works |
| F55 | AnyLte | [filtering#param-AnyLte](https://turbopuffer.com/docs/filtering#param-AnyLte) | done | \[ia,AnyLte,1\] -> \[1\], while AnyLt 1 -> \[\] |
| F56 | AnyGt | [filtering#param-AnyGt](https://turbopuffer.com/docs/filtering#param-AnyGt) | done | \[n,AnyGt,5\] -> \[2\]; rechecked on \[\]float; the bound itself is excluded |
| F57 | AnyGte | [filtering#param-AnyGte](https://turbopuffer.com/docs/filtering#param-AnyGte) | done | \[ia,AnyGte,5\] -> \[1\]; \[sa,AnyGte,b\] -> \[1,2\] |
| F58 | Glob on string | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | Turbo\* -> turbopuffer, turbo-cli, not Turbo (the page's example) |
| F59 | Glob on \[\]string | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | Every glob probe gave the same rows on a \[\]string copy of the values |
| F60 | globset syntax: ? and \* | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | ? -> all one-character values including é; \* also crosses / and newlines |
| F61 | globset syntax: \*\*/ prefix, /\*\* suffix, /\*\*/ and bare \*\* | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | \*\*/foo -> foo, bar/foo; foo/\*\* -> foo/bar, foo/a/b (not foo); a/\*\*/b -> a/b, a/x/y/b; \*\* and \*\*/ alone -> everything |
| F62 | globset syntax: {a,b} alternation | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | {a,ab} -> a, ab; rechecked {foo,} -> foo and the empty string |
| F63 | globset syntax: nested {...} | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | {a{c,d},bd} matches ac and bd. Compared with globset 0.4.22 on 300,000 random patterns |
| F64 | globset syntax: \[ab\], \[!ab\] and ranges | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | \[!ab\] -> 7, G, g, space, é; \[a-g\] -> g |
| F65 | globset syntax: POSIX classes such as \[\[:digit:\]\], \[\[:alpha:\]\] | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | \[\[:digit:\]\] matches 7 and not d\]. The 12 classes hold ASCII characters only, as in globset |
| F66 | globset syntax: escapes \[\*\] and backslash | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | x\[\*\]y and x\\\*y -> x\*y; x\\\\y -> x\\y; f\\oo -> foo; \\{a\\} -> {a} |
| F67 | Start-anchored Glob narrows to a range scan on the filterable index | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | turbo\* on 40 documents: ids 1-5 with the plan candidates. A prefix of IGlob is narrowed too |
| F68 | glob schema option builds a trigram index for leading wildcards | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | \*rbo\* on an attribute with filterable:false and glob:true is answered from candidates. 9 ms instead of 1,120 on 100,000 documents. When the trigrams of the pattern are common it still scans: \*urb\*, in a third of 30,000 documents -> scan, 285 ms; \*kelp\*, in a sixth -> candidates. |
| F69 | NotGlob | [filtering#param-NotGlob](https://turbopuffer.com/docs/filtering#param-NotGlob) | done | Exact complement of Glob turbo\* on string and \[\]string; includes docs without the attribute. It scans, also with glob on (211 ms for 30,000 documents); the page promises an index only for finding matches. |
| F70 | NotGlob requires glob or filterable | [filtering#param-NotGlob](https://turbopuffer.com/docs/filtering#param-NotGlob) | done | Filterable:false without glob -> 400 'nf requires glob'; works with only glob (filterable false) and with only filterable |
| F71 | IGlob | [filtering#param-IGlob](https://turbopuffer.com/docs/filtering#param-IGlob) | done | Turbo\* -> turbopuffer, turbo-cli, Turbo, TurboPuffer; É matches é; \[\]string too; SDK works |
| F72 | IGlob uses the trigram index with glob on, otherwise a full scan | [filtering#param-IGlob](https://turbopuffer.com/docs/filtering#param-IGlob) | done | With glob on, from the trigram index, for rows and counts. Without it, a literal prefix is read from the attribute index, once per case variant, and other patterns scan. A pattern whose trigrams are common scans, see F68. |
| F73 | NotIGlob | [filtering#param-NotIGlob](https://turbopuffer.com/docs/filtering#param-NotIGlob) | done | \[name,NotIGlob,turbo\*\] -> \[5,6\]; nulls included; \[\]string and SDK work |
| F74 | Regex on string attributes | [filtering#param-Regex](https://turbopuffer.com/docs/filtering#param-Regex) | done | The page names no engine. Reef uses RE2: \\w and \\d are ASCII only ('ñfish' does not match \\w+fish), (?x) -> 400, and the class intersection \[a-z&&\[^s\]\] is accepted but ... |
| F75 | Regex requires the regex schema attribute | [filtering#param-Regex](https://turbopuffer.com/docs/filtering#param-Regex) | done | -> 400 'text requires regex' |
| F76 | Regex: look-around and backreferences unsupported | [filtering#param-Regex](https://turbopuffer.com/docs/filtering#param-Regex) | done | (?=a)b and (a)\\1 -> 400 'Invalid regular expression' |
| F77 | Regex narrows candidates with a trigram index | [filtering#param-Regex](https://turbopuffer.com/docs/filtering#param-Regex) | done | From the trigram index, for rows and counts: 9 ms instead of 1,122 on 100,000 documents. A pattern whose trigrams are common scans, see F68. |
| F78 | Regex patterns without literals (\[a-z\]+) work by exhaustive evaluation | [filtering#param-Regex](https://turbopuffer.com/docs/filtering#param-Regex) | done | 30,000 docs, \[a-z\]+ -> rows, count 30000, explain 'scan' |
| F79 | Fuzzy on string (page example) | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | "turbopufer" with the page's options -> doc 'Turbopuffer Inc'; SDK too |
| F80 | Fuzzy on \[\]string | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | -> \[1\] |
| F81 | Fuzzy requires the fuzzy schema attribute | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | -> 400 'text requires fuzzy' |
| F82 | Fuzzy max_edit_distance is required | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | No options, or a plain number -> 400 'Fuzzy requires max_edit_distance thresholds, for example ...' |
| F83 | Fuzzy threshold chosen by query length | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | 3 characters: 'tur' matches, 'tuz' does not (distance 0); 10 characters tolerate 1 edit |
| F84 | Fuzzy distance may be 0, 1 or 2 | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | 'trbpuffer' at distance 2 matches Turbopuffer; distance 3 -> 400 'Invalid Fuzzy threshold' |
| F85 | Fuzzy min_query_chars at least 3\*(distance+1) | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | (2,0), (5,1), (8,2) -> 400 naming the rule; (3,0), (6,1), (9,2) accepted |
| F86 | Fuzzy query shorter than the first threshold matches nothing | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | 'tu' with first threshold 3 -> 200 \[\] |
| F87 | Fuzzy case_sensitive, default true, case change costs 1 edit | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | Default: 'turbopufer' -> \[\], case_sensitive:false -> \[1\]; 'Mbcdef' at distance 1 -> Mbcdef and mbcdef, at distance 0 -> Mbcdef only |
| F88 | Fuzzy uses a trigram index | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | From the trigram index, for rows and counts. It still scans when a piece of the text is common: 'turbo-0012' at distance 1 with case_sensitive false, a piece in about a third of 30,000 documents -> scan, 308 ms |
| F89 | ContainsAllTokens | [filtering#param-ContainsAllTokens](https://turbopuffer.com/docs/filtering#param-ContainsAllTokens) | done | 'lazy walrus' -> 'the walrus is lazy' and 'lazy walrus', not 'lazy bear' |
| F90 | ContainsAllTokens requires full_text_search | [filtering#param-ContainsAllTokens](https://turbopuffer.com/docs/filtering#param-ContainsAllTokens) | done | -> 400 'c requires full_text_search' |
| F91 | ContainsAllTokens with last_as_prefix | [filtering#param-ContainsAllTokens](https://turbopuffer.com/docs/filtering#param-ContainsAllTokens) | done | Rechecked, raw and SDK: 'lazy wal' -> walrus and walnut docs \[1,4,5\]; without the option -> \[\] |
| F92 | ContainsTokenSequence | [filtering#param-ContainsTokenSequence](https://turbopuffer.com/docs/filtering#param-ContainsTokenSequence) | done | Rechecked, raw and SDK: 'walrus is lazy' -> \[1\], not 'lazy walrus'; on \[\]string no match across elements |
| F93 | ContainsTokenSequence requires full_text_search | [filtering#param-ContainsTokenSequence](https://turbopuffer.com/docs/filtering#param-ContainsTokenSequence) | done | -> 400 'c requires full_text_search' |
| F94 | ContainsAnyToken | [filtering#param-ContainsAnyToken](https://turbopuffer.com/docs/filtering#param-ContainsAnyToken) | done | 'lazy walrus' -> \[1,2,3,4,5\], includes 'lazy bear' and 'spotted walrus' |
| F95 | ContainsAnyToken requires full_text_search | [filtering#param-ContainsAnyToken](https://turbopuffer.com/docs/filtering#param-ContainsAnyToken) | done | -> 400 'c requires full_text_search' |
| F96 | ContainsAnyToken with last_as_prefix | [filtering#param-ContainsAnyToken](https://turbopuffer.com/docs/filtering#param-ContainsAnyToken) | done | Rechecked with the page's 'lazy wal' and with 'bear wal' -> all five docs; 'bear wal' without the option -> \[2\] |
| F97 | ContainsAllTokens / ContainsAnyToken (with last_as_prefix) run on the full-text index | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | Rechecked at 30,000 docs: 'ordered-walk' 6-8 ms, counts 'count-index' 4-20 ms, including last_as_prefix |
| F98 | ContainsTokenSequence narrows with the full-text index, then post-filters | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | partial | Correct rows; narrowed only when a word is rare. ContainsAllTokens on the same common words took 7 ms. On 30,000 documents: 'quick brownfox' 4 ms, 'walrus is lazy' and other common words 509 to 726 ms (scan). |
| F99 | End-anchored suffix (\*.pdf) with Glob, IGlob or Regex | [filtering#choose-a-string-filter](https://turbopuffer.com/docs/filtering#choose-a-string-filter) | done | The index path is covered in the trigram rows |
| F100 | Unanchored substring (\*term\*) with Glob, IGlob or Regex | [filtering#choose-a-string-filter](https://turbopuffer.com/docs/filtering#choose-a-string-filter) | done | The table lists 'glob or regex' for this group; Reef wants glob for Glob and regex for Regex, which is how the operator sections read |
| F101 | Case-insensitive prefix: lowercase on write, then Glob | [filtering#choose-a-string-filter](https://turbopuffer.com/docs/filtering#choose-a-string-filter) | done | name_lower Glob turbo\* reads the attribute index |
| F102 | Type-ahead search across words (ContainsAllTokens with last_as_prefix), table row | [filtering#choose-a-string-filter](https://turbopuffer.com/docs/filtering#choose-a-string-filter) | done | 30,000 docs, 'lazy w432' last_as_prefix -> 9 rows, 6 ms, not a scan |
| F103 | Typo-tolerant substring (Fuzzy with fuzzy on), table row | [filtering#choose-a-string-filter](https://turbopuffer.com/docs/filtering#choose-a-string-filter) | done | The index path is covered in the Fuzzy trigram row |
| F104 | Most filters use an inverted attribute index | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | Eq, In, Contains, float equality, string and uuid ranges and the Any\* comparisons are answered from the index, with the plans candidates or ordered-walk |
| F105 | String range filters (Lt/Lte/Gt/Gte) evaluated on the attribute index | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | Lt, Lte, Gt and Gte on a string use the index: plan ordered-walk or candidates instead of scan |
| F106 | Native vector filtering keeps recall high | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | partial | Only for columns that do not fit the memory for vectors, and only if the filter keeps more than a quarter of them; others are ranked exactly. There recall can fall below the documented 90 % because of the filter. 120,000 clustered 32-dimension vectors in 200 topics, index up-to-date, exact NumPy ranking as truth (kNN agrees with it 1.000). Without a filter: recall@10 1.000. Filters with 1 %, 10 % and 50 % of the documents, independent of the vector: 1.000. Filter \[topic,In,...\] that leaves out only the 20 topics nearest to the query and keeps 90 % of the documents: 0.875, 0.895 and 0.875 over three sets of 40 queries; 38 of 120 queries below 0.9, and a minimum of 0.1 in a further run with kNN from Reef as truth. All searches used the plan vector-probe. Small columns (up to 100,000 vectors) are ranked exactly. kNN is the way around it |
| F107 | Partial post-filtering can reduce recall on vector queries (stated trade-off) | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | Glob, IGlob, Regex, Fuzzy and ContainsTokenSequence with ANN: recall 1.000 at 30,000 docs. A column that fits the memory for vectors is ranked exactly. Above that only Glob was tried (120,000, two patterns: 1.000). |
| F108 | Unanchored patterns need 3 consecutive literals for the trigram index, shorter ones scan | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | \*rbo\* uses the trigram index, \*rb\* scans. The three characters may also stand inside alternatives such as (reef\|kelp). A pattern whose trigrams are common scans too, see F68. |
| F109 | Glob/IGlob without glob:true and without a literal prefix fall back to a full scan | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | \[name,IGlob,\*.pdf\], \[name,Glob,\*uff\*\] on a filterable attribute without glob -> 200, explain 'scan' |
| F110 | Every filterable attribute has a filter index | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | Which operators use it for row queries is covered in the inverted-index row |
| F111 | filterable: false skips the filter index | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | Schema a {filterable:false} -> \[a,Eq,x\] gives 400 'a is not filterable'; the schema returns filterable:false |
| F112 | Other indexes such as full_text_search are still built with filterable: false | [filtering#how-it-works](https://turbopuffer.com/docs/filtering#how-it-works) | done | T {filterable:false, full_text_search:true}: \[t,ContainsAllTokens,hello\] -> \[1\], while \[t,Eq,..\] -> 400. Rechecked for regex: Regex works while Eq gives 400 |
| F113 | A start-anchored Glob with a second literal part (foo\*bar) also narrows to a range scan on the filterable index | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | 30,000 documents, attribute with only the filterable index: \[name,Glob,reef-0\*pdf\] -> 200, x-reef-plan candidates, 36 ms, count 834, equal to a count in Python; \*urb\* on the same attribute -> scan, 471 ms |
| F114 | globset syntax: bracket edge cases and invalid patterns (linked syntax page) | [filtering#param-Glob](https://turbopuffer.com/docs/filtering#param-Glob) | done | \[^ab\] equals \[!ab\]; \[\]d\]\] and d\[\]\] match 'd\]'; \[\]-\] matches \] and -; {\*\*/foo,a} -> foo, bar/foo, a; \[z-a\], \[!\], \[\], \[ab, {a,b, a} and a trailing backslash -> 400 with a message |
| F115 | globset syntax: \*\* outside the three documented positions, used by the page's own example as \*\*.tsx and \*\*.js | [filtering#example](https://turbopuffer.com/docs/filtering#example) | done | \*\*.pdf -> report.pdf; \*\*foo -> foo, bar/foo; a\*\*b -> ab, a/b, a/x/y/b and a newline b; the page example returns ids 1 and 3, raw and with SDK 3.5.0. The linked globset page calls this use illegal, but the filtering page uses it, and Reef accepts it |
| F116 | Regex applies to string attributes only (Glob and Fuzzy also take \[\]string) | [filtering#param-Regex](https://turbopuffer.com/docs/filtering#param-Regex) | done | Schema {type:\[\]string, regex:true} -> 400 'Regex requires a string field'; the same with glob or fuzzy -> 200, and Glob and Fuzzy on \[\]string return the right rows |
| F117 | AnyLt and AnyLte follow the same rules as Lt and Lte: documents that lack the array | [filtering#param-AnyLt](https://turbopuffer.com/docs/filtering#param-AnyLt) | done | \[ia,AnyLt,100\] and \[ia,AnyLte,100\] -> \[1,2\], raw and SDK; documents without ia or with an empty array are not returned. The page is ambiguous: 'any element' needs an element, but Lt itself also matches null. The hosted behaviour is not known |
| F118 | Lt and Lte match null attribute values on strings and datetimes too, not only on numbers | [filtering#param-Lt](https://turbopuffer.com/docs/filtering#param-Lt) | done | \[s,Lt,B\] -> \[4,5\] and \[d,Lt or Lte,2000-01-01T00:00:00Z\] -> \[3,4,5\], exactly the documents without the attribute, raw and SDK; \[s,Lt,null\] -> \[\]. Gt and Gte with a value leave those documents out |
| F119 | Fuzzy is a substring match by Levenshtein distance (insertion, deletion and substitution cost 1 each) | [filtering#param-Fuzzy](https://turbopuffer.com/docs/filtering#param-Fuzzy) | done | On 'Turbopuffer Inc': puffer at distance 1 matches (substring); Turrbopuffer, Turopuffer and Turxopuffer match at distance 1; the swapped 'Trubopuffer' matches at distance 2 and not at 1 |
| F120 | Performance advice: longer literals, anchored patterns before unanchored ones, IGlob slower than Glob, lowercase on write | [filtering#choose-a-string-filter](https://turbopuffer.com/docs/filtering#choose-a-string-filter) | not applicable | Plain advice without a request form |
| F121 | Documentation search address named in the page header (/api/search/docs/pages?q=) | [filtering](https://turbopuffer.com/docs/filtering) | not applicable | A service of the documentation site, not of the database API |

<a id="t-rows"></a>

## Full-text and hybrid search

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| T1 | POST /v2/namespaces/{ns} write with schema (basic FTS example) | [fts#example](https://turbopuffer.com/docs/fts#example) | done | Page's own bash and Python blocks run unchanged except the host -> 200 {status OK, rows_affected 3, rows_upserted 3, billing, performance} |
| T2 | full_text_search: true on a string attribute | [fts#example](https://turbopuffer.com/docs/fts#example) | done | Write 200; schema shows the full default object (word_v4, english, k1 1.2, b 0.75, k3 8.0) |
| T3 | full_text_search on a \[\]string attribute | [fts#combine-and-weight-scores](https://turbopuffer.com/docs/fts#combine-and-weight-scores) | done | Tags \[\]string with full_text_search -> 200; rank_by \[tags,BM25,python\] -> ids 1,3 |
| T4 | full_text_search only on string/\[\]string | [fts](https://turbopuffer.com/docs/fts) | done | Schema n:{int, full_text_search:true} -> 400 'Full-text search requires string or \[\]string' |
| T5 | POST /v2/namespaces/{ns}/query with rank_by \[attr,"BM25",string\] | [fts#example](https://turbopuffer.com/docs/fts#example) | done | Rechecked with the page's bash block: ids 3,1,2, the order stated on the page |
| T6 | BM25 needs full_text_search in the schema | [fts](https://turbopuffer.com/docs/fts) | done | BM25 on a string without FTS -> 400 's must have full_text_search enabled' |
| T7 | ContainsAllTokens filter combined with BM25 | [fts#example](https://turbopuffer.com/docs/fts#example) | done | Filters \[content,ContainsAllTokens,'search engine'\] -> ids 1,2, as documented |
| T8 | limit (number) | [fts#example](https://turbopuffer.com/docs/fts#example) | done | Limit 10 accepted in every example; limit 2 and 3 return 2 and 3 rows |
| T9 | include_attributes (list) | [fts#example](https://turbopuffer.com/docs/fts#example) | done | Rows hold exactly the requested attributes plus id and \$dist |
| T10 | Response rows with id, attributes and \$dist score | [fts#filter-results](https://turbopuffer.com/docs/fts#filter-results) | done | {id:1, content, title, timestamp:'2024-12-29T00:00:00.000000000Z', \$dist:0.575} |
| T11 | Strongly consistent search | [fts](https://turbopuffer.com/docs/fts) | done | Write, then BM25 at once -> the new row is found |
| T12 | Region host in the URL / SDK region parameter | [fts#example](https://turbopuffer.com/docs/fts#example) | not applicable | The SDK builds the hosted region address from region (connection error here); with base_url in its place every Python sample of both pages works |
| T13 | Official Python SDK samples of the page (tuple syntax, datetime values) | [fts#example](https://turbopuffer.com/docs/fts#example) | done | All six Python blocks of fts.md run with SDK 3.5.0, only region replaced by base_url; results agree with the comments in the samples |
| T14 | BM25 with And filter (datetime Gte, bool Eq) | [fts#filter-results](https://turbopuffer.com/docs/fts#filter-results) | done | And\[timestamp Gte 2024-03-01, public Eq true\] -> id 1; with Gte 2025-03-01 -> no rows |
| T15 | Object form of full_text_search with language/stemming/remove_stopwords/case_sensitive | [fts#combine-and-weight-scores](https://turbopuffer.com/docs/fts#combine-and-weight-scores) | done | Advanced example write -> 200; schema returns the options as sent |
| T16 | Advanced example: Sum of Product-weighted BM25 on three attributes with filters | [fts#combine-and-weight-scores](https://turbopuffer.com/docs/fts#combine-and-weight-scores) | done | Bash -> ids 1 (3.762), 3 (2.909); the Python sample uses other weights -> 1 (4.762), 3 (2.864) |
| T17 | stemming option | [fts#combine-and-weight-scores](https://turbopuffer.com/docs/fts#combine-and-weight-scores) | done | Compared with alyze 0.2.0, the analyzer the vendor publishes for word_v4: English stems equal for 3,992 of 4,000 vocabulary words. |
| T18 | stemming / remove_stopwords together with case_sensitive:true is refused | [fts#combine-and-weight-scores](https://turbopuffer.com/docs/fts#combine-and-weight-scores) | done | Reef -> 400 with word_v4, v3 and v2. The vendor's own analyzer has the same rule: AnalysisOptions::valid() returns false ('stemming requires case insensitivity' ... |
| T19 | remove_stopwords option (English) | [fts#combine-and-weight-scores](https://turbopuffer.com/docs/fts#combine-and-weight-scores) | done | Same result as the vendor's analyzer (the short Lucene list) on the English vocabulary sample and on 10,704 lines of documentation. |
| T20 | case_sensitive option | [fts#combine-and-weight-scores](https://turbopuffer.com/docs/fts#combine-and-weight-scores) | done | Tags case_sensitive true: 'python' -> 1,3; 'Python' -> no rows |
| T21 | Sum operator | [fts#fts-operators](https://turbopuffer.com/docs/fts#fts-operators) | done | Title 1.2432 + content 1.3463 -> Sum 2.5896 |
| T22 | Max operator | [fts#fts-operators](https://turbopuffer.com/docs/fts#fts-operators) | done | Max of title 1.2432 and content 1.3463 -> 1.3463 |
| T23 | Nested operators (Max in Sum) | [fts#fts-operators](https://turbopuffer.com/docs/fts#fts-operators) | done | Sum\[Max\[title,description 'whale facts'\], content 'huge whale'\] -> 1.5780+1.7089 = 3.2868 |
| T24 | Product field weight | [fts#field-weights](https://turbopuffer.com/docs/fts#field-weights) | done | Sum\[Product 2 title, content\] -> 3.8328 = 2\*1.2432+1.3463 |
| T25 | Product weight must be non-negative | [fts#field-weights](https://turbopuffer.com/docs/fts#field-weights) | done | Product -1 -> 400 'Product weight must be non-negative'; Product 0 -> 200 |
| T26 | Rank by filter: 1 if the filter passes, else 0 | [fts#rank-by-filter](https://turbopuffer.com/docs/fts#rank-by-filter) | done | Sum\[u Gt 1, Not u Eq 5, Product 3 Or\[u Eq 5, id In \[3\]\]\] -> 4, 4, 1 as calculated by hand; token filters also score 1 |
| T27 | Product around a filter as the whole rank_by | [fts#rank-by-filter](https://turbopuffer.com/docs/fts#rank-by-filter) | done | \[Product,2.0,\[species,Eq,whale\]\] -> ids 1,3 with \$dist 2.0 |
| T28 | Attribute operator, Max \[0, Attribute\] | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Sum\[title BM25, Max\[0,Attribute clicks\]\] -> id1 101.2432 (clicks 100) |
| T29 | Attribute on a signed type refused unless wrapped in Max | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Bare Attribute on int -> 400 'Attribute scores require uint or protected signed numeric attributes'; uint -> 200 with \$dist 5 |
| T30 | Max scalar that protects Attribute must be non-negative | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Max\[-1,Attribute clicks\] -> 400; Max\[0,Attribute f\] on float -> 200 |
| T31 | Saturate formula | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Value 7, midpoint 7 -> 0.5; first pass: clicks 100, midpoint 50 -> 0.6667 |
| T32 | Saturate midpoint (required) | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Without midpoint -> 400 ('expected finite number'; without the options object the message is the unclear 'Invalid logical filter') |
| T33 | Saturate exponent (default 1) | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Midpoint 50 exponent 2 -> 0.8; exponent omitted equals exponent 1 |
| T34 | Saturate clamps to max(value,0), no Max needed | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Saturate on int with value -3 adds 0 to the BM25 score (0.5478 with and without) |
| T35 | Weighted Eq filters combined with Max | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Max\[Product 2 Eq whale, Product 1 Eq fox\] -> 2,2,1 |
| T36 | Product with Saturate in Sum (1.7 example) | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Sum\[title BM25, Product 1.7 Saturate midpoint 100\] -> 2.0932 = 1.2432+0.85 |
| T37 | Decay operator and formula | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Value 2 midpoint 2 -> 0.5; value 0 -> 1. A row without the attribute also gets 1 (counted as 0); the page does not say what should happen. Midpoint 0 or -1 -> 400 |
| T38 | Decay exponent | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Midpoint 2 exponent 2: value 6 -> 0.1 |
| T39 | Dist operator inside Decay on a datetime | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | Rechecked with the page's expression: 6 h away, midpoint '6h' -> +0.5 on top of the BM25 score. A row without the attribute counts as epoch and gets about 1.2e-05 |
| T40 | Decay midpoint as milliseconds | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | 3600000 gives the same scores as '1h' |
| T41 | Duration unit s | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | '3600s' equals '1h' |
| T42 | Duration unit m | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | '60m' equals '1h' |
| T43 | Duration unit h | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | '1h' -> 0.5 at one hour |
| T44 | Duration unit d | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | '1d' -> 0.96 at one hour, as the formula gives; '100ms' -> 400 'invalid duration' |
| T45 | Duration unit w | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | '1w' -> 0.9941 at one hour; first pass 0.5 at 7 days |
| T46 | ContainsTokenSequence: adjacent, same order | [fts#phrase-matching](https://turbopuffer.com/docs/fts#phrase-matching) | done | 'walrus is lazy' matches 'the walrus is lazy', not 'lazy is walrus' |
| T47 | ContainsTokenSequence on \[\]string never crosses elements | [fts#phrase-matching](https://turbopuffer.com/docs/fts#phrase-matching) | done | \['the walrus','is lazy'\] not matched, \['walrus is lazy'\] matched. With pre_tokenized_array, where each element is one token, it matches consecutive elements |
| T48 | ContainsTokenSequence usable with ANN and FTS queries | [fts#phrase-matching](https://turbopuffer.com/docs/fts#phrase-matching) | done | ANN + filter -> id 1; BM25 + filter -> ids 4,3 (both returned exactly the matching rows) |
| T49 | ContainsAllTokens: any order or position; And/Not example | [fts#phrase-matching](https://turbopuffer.com/docs/fts#phrase-matching) | done | And\[CAT 'lazy walrus', Not CAT 'polar bear'\] -> 1,2,4; the document with only 'bear' is kept |
| T50 | ContainsAllTokens on \[\]string matches across elements | [fts#phrase-matching](https://turbopuffer.com/docs/fts#phrase-matching) | done | Arr \['the walrus','is lazy'\] matches 'lazy walrus' |
| T51 | Positional index with proximity filters (private beta) | [fts#phrase-matching](https://turbopuffer.com/docs/fts#phrase-matching) | missing | No filter for tokens within a distance. The page and SDK 3.5.0 give no syntax; exact phrases already work through ContainsTokenSequence. |
| T52 | last_as_prefix on ContainsAllTokens | [fts#prefix-queries](https://turbopuffer.com/docs/fts#prefix-queries) | done | Rechecked with the page's bash and Python blocks: 'lazy wal' -> ids 1,2 |
| T53 | Earlier words stay full-token matches | [fts#prefix-queries](https://turbopuffer.com/docs/fts#prefix-queries) | done | 'laz wal' with last_as_prefix -> no rows |
| T54 | last_as_prefix on ContainsAnyToken | [fts#prefix-queries](https://turbopuffer.com/docs/fts#prefix-queries) | done | 'polar wal' -> ids 1,2,3 |
| T55 | last_as_prefix on BM25, prefix match scores 1.0 | [fts#prefix-queries](https://turbopuffer.com/docs/fts#prefix-queries) | done | 'lazy wal' -> 1.4700 = 0.4700+1.0 for both rows |
| T56 | order_by query parameter (prefix example) | [fts#prefix-queries](https://turbopuffer.com/docs/fts#prefix-queries) | done | order_by \['id','asc'\] with filters -> 200 ids 1,2, no \$dist |
| T57 | fuzzy: true schema setting | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | Write with fuzzy:true, glob:true -> 200; \[\]string also works |
| T58 | Fuzzy filter requires the fuzzy setting | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | Fuzzy on an attribute without it -> 400 'text requires fuzzy' |
| T59 | max_edit_distance with min_query_chars/distance steps | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | Steps (6,1),(9,2): a 9-character query with 2 edits matched, an 8-character one did not. |
| T60 | Queries shorter than the first threshold match nothing | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | 5-character 'müler' with threshold 6 -> no rows |
| T61 | Fuzzy matches substrings | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | 'turbopufer' matches 'turbopufer inc' and, with one edit, 'turbopuffer' |
| T62 | Missing, added or incorrect character costs 1 | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | Rechecked one by one against 'turbopuffer': 'turbopufer', 'turbopufffer', 'turbopuxfer' each -> none at distance 0, match at 1; swapped letters 'turbopfufer' only at 2 |
| T63 | Missing or added diacritic costs 1 | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | 'muller' vs 'müller gmbh': distance 0 -> none, distance 1 -> match |
| T64 | Case difference costs 1 unless case_sensitive:false | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | 'Turbopuffer' vs 'turbopuffer': distance 0 -> none, 1 -> match; all capitals with case_sensitive false -> match |
| T65 | Fuzzy as a direct filter | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | Filters \[company_name,Fuzzy,...\] -> ids 1,2,4; also combined with BM25 |
| T66 | Fuzzy and Glob inside rank_by (example) | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | Rechecked with the page's bash and Python blocks: id 2 -> 4.0, id 1 -> 1.0, as the page says |
| T67 | glob: true schema setting | [fts#fuzzy-matching](https://turbopuffer.com/docs/fts#fuzzy-matching) | done | Accepted together with fuzzy; the Glob clause scored 3 in the example |
| T68 | Highlight in compute_attributes with a chosen key | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | compute_attributes {mf:\['Highlight','text'\]} -> row.mf = \[{text:...},...\] |
| T69 | Highlighted attribute must be string or \[\]string | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Int attribute -> 400; \[\]string works and each fragment adds array_index, a field the page does not name |
| T70 | BM25 highlighting requires full_text_search | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | -> 400 '\$fragment must have full_text_search enabled' |
| T71 | Fuzzy highlighting requires fuzzy | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | -> 400 '\$fragment requires fuzzy' |
| T72 | Fragments ranked by the query's rank_by by default | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Rechecked with Sum, Max, Product and Saturate in rank_by: best fragments first |
| T73 | Highlight on any query | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | ANN query with rank_fragments_by \[\$fragment,BM25,..\] -> 200 with fragments. Without it, a query whose rank_by has no text clause on that attribute (ANN, order by id ... |
| T74 | rank_fragments_by with \$fragment | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Query-page example -> 'Pufferfish swim near a dolphin.' fragment_range \[0,31\], match_ranges \[\[0,10\],\[23,30\]\], identical to the documented response |
| T75 | fragment_limit | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Default 3; 1 -> 1 fragment; 1024 accepted; 0 and 1025 -> 400 |
| T76 | fragment_by sentence (default) | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Same result with and without the option. 399 of 430 documentation paragraphs split like the sentence function of the vendor's published library; most others differ because Reef also splits before a lower-case word ('e.g. grep') |
| T77 | fragment_by word | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | partial | Word fragments are cut by a rule other than the tokenizer's, so a matched token with an underscore, dot or emoji gives an empty highlight, and a run of Chinese characters is one fragment. |
| T78 | fragment_by paragraph (agent example) | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Whole matching paragraphs, each match listed |
| T79 | fragment_by none | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | One fragment with the whole value and all 4 matches |
| T80 | include_offsets adds fragment_range and match_ranges, half-open | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Rechecked by cutting the original text at every returned range, for all four fragment_by values and three units: always equal to text and to the matched words |
| T81 | include_offsets utf-8 | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Rechecked by slicing the bytes of a text with an emoji and an accented letter |
| T82 | include_offsets utf-16 | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Rechecked by slicing UTF-16 units of the same text |
| T83 | include_offsets codepoints | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Rechecked by slicing the Python string |
| T84 | utf-8 is the default of include_offsets | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | No unit-less way to ask exists: omitted or null returns text only, which agrees with the query page (offsets only 'with include_offsets'); true -> 400 |
| T85 | Fuzzy matching runs within one fragment | [fts#fuzzy-highlighting](https://turbopuffer.com/docs/fts#fuzzy-highlighting) | done | Fuzzy 'ahead log' with fragment_by word -> \[\]; a similar pattern with sentence -> match_ranges \[\[6,16\]\] |
| T86 | Highlighting free during beta | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | not applicable | Billing statement of the hosted service, nothing to call |
| T87 | Tokenizer word_v4 | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | Compared with the vendor's published analyzer (its README: in production as word_v4): 0 differences on 10,704 lines of real text in prose and code. |
| T88 | word_v4 is the default for new namespaces | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | full_text_search:true -> schema tokenizer 'word_v4' |
| T89 | Tokenizer word_v3 | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | Same tokens as word_v4 on the probe text, as the page describes. The hosted word_v3 edge cases are not public |
| T90 | Tokenizer word_v2: ideographs, alphanumeric runs, emoji; punctuation dropped | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 'foo' matches 'foo_bar', '東' matches '東京都', emoji with skin tone is one token |
| T91 | word_v2 classifies codepoints by Unicode 16.0 | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | partial | Reef uses its newer Unicode data for all tokenizers, so characters added in Unicode 17 become tokens instead of being discarded. |
| T92 | Tokenizer word_v1: ideographs count as alphanumeric | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | '東京都' is one token; '東' does not match |
| T93 | word_v1 classifies codepoints by Unicode 10.0 | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | partial | Characters added after Unicode 10 become tokens instead of being discarded (also applies to word_v0, which is defined by word_v1). |
| T94 | Tokenizer word_v0: like v1 without emoji | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | Emoji queries -> no rows; the other tokens equal word_v1 |
| T95 | Tokenizer whitespace: keeps punctuation, Unicode whitespace | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | Rechecked against the vendor's analyzer: 3 of 20,000 random strings differ (token length counted in bytes instead of characters, final Greek sigma) |
| T96 | whitespace refuses stemming | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 400 'Stemming and stopword removal require a case-insensitive word tokenizer' |
| T97 | whitespace refuses remove_stopwords | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 400, same message |
| T98 | Tokenizer smartcn (Chinese, dictionary) | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | partial | The option works, but Reef uses a different segmenter (jieba) that often keeps longer words, so a search for a common word can miss a document that the vendor's analyzer finds: 长江 in 南京市长江大桥, 机场 in 上海浦东国际机场, 语言 in 自然语言处理技术. 人民 in 中华人民共和国 is not found by the vendor's analyzer either. |
| T99 | Tokenizer kuromoji (Japanese, dictionary) | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | partial | Reef uses another library (janome) without splitting compound words, so parts of a compound are not found. |
| T100 | Tokenizer nori (Korean, dictionary) | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 23 of 25 sentences give exactly the vendor's published nori tokens; the 2 differences are verb stems (갈/가, 만들/만드). Live: parts of the compound 국립중앙박물관 are found. A second set of 10 sentences: no difference. |
| T101 | smartcn/kuromoji/nori refuse language | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | Each -> 400 '\<name> does not accept a language' |
| T102 | smartcn/kuromoji/nori refuse case_sensitive | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | True -> 400 for all three. An explicit false is accepted (as for the next three options); the page does not say what happens then |
| T103 | smartcn/kuromoji/nori refuse stemming | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | True -> 400 for all three |
| T104 | smartcn/kuromoji/nori refuse remove_stopwords | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | True -> 400 for all three |
| T105 | smartcn/kuromoji/nori refuse ascii_folding | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | True -> 400 for all three |
| T106 | Tokenizer pre_tokenized_array (example) | [fts#custom-tokenization](https://turbopuffer.com/docs/fts#custom-tokenization) | done | Rechecked with the page's Python block: \['self','evident'\] -> id 2 only; \['self-evident'\] -> id 1 only, as documented |
| T107 | pre_tokenized_array only on \[\]string | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | On type string -> 400 'pre_tokenized_array requires \[\]string and case sensitivity' |
| T108 | pre_tokenized_array: BM25 needs a \[\]string operand | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | BM25 'self' -> 400 'pre-tokenized text requires an array of strings' |
| T109 | pre_tokenized_array: ContainsAllTokens needs a \[\]string operand | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | \['self','evident'\] -> id 2; string -> 400 |
| T110 | pre_tokenized_array: case sensitive, no stemming, no stopwords | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | \['running'\] none, \['Running'\] id 3, \['Run'\] none, \['to'\] id 1; rechecked: \['self-evident'\] does not match 'Self-evident' |
| T111 | pre_tokenized_array refuses language | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 400 'pre_tokenized_array does not accept a language' |
| T112 | pre_tokenized_array refuses stemming:true | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 400; stemming:false -> 200 |
| T113 | pre_tokenized_array refuses remove_stopwords:true | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 400; false -> 200 |
| T114 | pre_tokenized_array refuses case_sensitive:false | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | 400; true -> 200 |
| T115 | pre_tokenized_array has no highlighting | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | -> 400 'Highlight does not support pre_tokenized_array' |
| T116 | Tokenizer chosen explicitly in the schema | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | All ten names accepted; 'word_v9' -> 400 'Invalid full_text_search tokenizer' |
| T117 | Language arabic (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 4,000 of 4,000 vocabulary words get the same stem as in the vendor's analyzer |
| T118 | Language danish (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 'bil' finds 'bilerne'; the vendor's analyzer gives the same stem (one word compared) |
| T119 | Language dutch (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | partial | Dutch stemming is accepted, but its stems are not the vendor's: Reef's snowballstemmer uses the newer Snowball Dutch algorithm, while the vendor's published analyzer (alyze 0.2.0) uses rust-stemmers 1.3.0. On 20,000 consecutive words of the Snowball Dutch list, 47 % of the stems differ; 9.2 % of the words no longer find a word form that the vendor's stems join, and 21 % find additional ones. No other language loses more than 0.8 %. Live, with language dutch and stemming true: 'verhelderd' does not find 'de verhelderde uitleg', 'bestuurlijk' does not find 'het bestuur', 'haaie' does not find 'drie haaien'; 'kat' finds 'katten', 'boom' finds 'bomen' and 'huis' finds 'huizen'. The page only promises language-aware stemming, so the gap is measured against the vendor's library, not the hosted service. |
| T120 | Language english (default) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | Default shown in the schema; stems differ from the vendor's analyzer for 8 of 4,000 words (organic/organ, geolog/geologist), from a newer Snowball version |
| T121 | Language finnish (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 10 of 4,000 vocabulary words differ from the vendor's analyzer |
| T122 | Language french (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 10 of 4,000 vocabulary words differ from the vendor's analyzer |
| T123 | Language german (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 138 of 4,000 vocabulary words (3 %) differ from the vendor's analyzer; Reef's newer Snowball rules reduce more forms ('artikeln' -> 'artikel') |
| T124 | Language greek (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 78 of 78 sample words equal to the vendor's analyzer |
| T125 | Language hungarian (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 'ház' finds 'házakban'; the vendor's analyzer gives the same stem (one word compared) |
| T126 | Language italian (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 4,000 of 4,000 vocabulary words equal to the vendor's analyzer |
| T127 | Language norwegian (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 4,000 of 4,000 vocabulary words equal to the vendor's analyzer |
| T128 | Language portuguese (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 4,000 of 4,000 vocabulary words equal to the vendor's analyzer |
| T129 | Language romanian (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 548 of 4,000 vocabulary words (14 %) differ from the vendor's analyzer. In the examples seen, Reef turns the old cedilla spelling (ş, ţ) into the comma spelling (ș, ț) ... Only 0.77 % of 20,000 words lose a match that the vendor has. |
| T130 | Language russian (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 2 of 4,000 vocabulary words differ: words over 39 bytes, which Reef drops as the schema page says while the vendor's library counts characters |
| T131 | Language spanish (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 4,000 of 4,000 vocabulary words equal to the vendor's analyzer |
| T132 | Language swedish (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 'bil' finds 'bilarna'; the vendor's analyzer gives the same stem (one word compared) |
| T133 | Language tamil (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | No stem differs from the vendor's analyzer on 20,000 words. Words over 39 bytes are dropped at the default max_token_length, as the schema page says |
| T134 | Language turkish (stemming) | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | 'kitap' finds 'kitaplar'; the vendor's analyzer gives the same stem (one word compared) |
| T135 | Stopword lists of the 12 languages other than English | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | partial | Reef removes far more words than the vendor: every vendor stopword plus many ordinary words. With remove_stopwords:true, a search for such a word silently returns nothing. Listed words that only Reef removes: from 42 (Norwegian) to 519 (Finnish); German 'drei' finds nothing. |
| T136 | No stopword removal for arabic, greek, romanian, tamil, turkish | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | done | Greek rechecked: remove_stopwords:true -> 400 'Stopword removal is unavailable for greek'; the other four gave the same in the first pass. |
| T137 | ascii_folding | [fts#supported-languages](https://turbopuffer.com/docs/fts#supported-languages) | partial | The usual French, Spanish, German, Polish and Nordic letters fold, but rarer Latin letters that have an ASCII form stay unfolded, although the schema page promises folding 'if one exists'. 360 of 1,128 letters, nearly all Latin, fold differently from the vendor: hello does not find ħello. |
| T138 | k1: small ignores term frequency, large is near linear, default 1.2 | [fts#advanced-tuning](https://turbopuffer.com/docs/fts#advanced-tuning) | done | 'cat' vs 'cat' x6: k1 0.001 -> 0.3569/0.3570; k1 1e6 -> 0.856/1.712; schema shows 1.2. 0 -> 400, 0.0001 -> 200 |
| T139 | b: 0.0 ignores length, 1.0 full normalization, default 0.75 | [fts#advanced-tuning](https://turbopuffer.com/docs/fts#advanced-tuning) | done | B 0: a 1-word and a 10-word document score the same (0.3567); b 1: 0.6195 vs 0.214. 0 and 1 accepted, 1.1 -> 400 |
| T140 | k3: near 0 ignores repeats, large is near linear, default 8.0 | [fts#advanced-tuning](https://turbopuffer.com/docs/fts#advanced-tuning) | done | Query 'cat cat cat dog', document 'cat': k3 0.001 -> 0.5235, k3 1e6 -> 1.5694 (3x), default 1.284. 0 -> 400, 1e9 -> 200 |
| T141 | Request a new tokenizer or language from support | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | not applicable | Contact with the hosted vendor, no API |
| T142 | Hybrid example write (vector + content, distance_metric) | [hybrid](https://turbopuffer.com/docs/hybrid) | done | The page's Python block runs, with a small stand-in for its local embedding package |
| T143 | Multi-query with an ANN and a BM25 subquery | [hybrid](https://turbopuffer.com/docs/hybrid) | done | results\[0\].rows by distance, results\[1\].rows by BM25 score, plus billing and performance |
| T144 | SDK ns.multi_query and response.results\[i\].rows | [hybrid](https://turbopuffer.com/docs/hybrid) | done | Plain, RRF and model-reranked calls of the page's sample all work with SDK 3.5.0 (the last with a configured endpoint) |
| T145 | rank_by \[vector, ANN, \[..\]\] | [hybrid](https://turbopuffer.com/docs/hybrid) | done | -> ids 1,2,3,4,5 with cosine distances 0.0048 to 0.7073 |
| T146 | rerank_by \["RRF"\] on a multi-query | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | 200, results holds one fused list, content kept in the rows; an outer limit 2 cuts it to 2 |
| T147 | RRF response: single list, descending score in \$dist | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | 0.032522, 0.032266, 0.016129, 0.015873; each id once |
| T148 | RRF formula sum(weight/(rank_constant+rank)), rank from 1 | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | Id at ranks 2 and 1 -> 1/62+1/61 = 0.032522; id only at rank 2 -> 1/62 = 0.016129 |
| T149 | rank_constant default 60, integer > 0 | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | 0 and 1.5 -> 400 'RRF rank_constant must be a positive integer' |
| T150 | weights default 1, number > 0 | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | {rank_constant 10, weights \[1.0,0.5\]} -> 0.129371 = 1/11+0.5/13; weight 0 -> 400 |
| T151 | Exactly one weight per subquery | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | 1 weight for 2 subqueries -> 400 'RRF weights require one positive number per subquery' |
| T152 | RRF needs at least two subqueries | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | One subquery -> 400 'RRF requires at least two ranked subqueries' |
| T153 | RRF not supported for aggregations | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | Subquery aggregate_by Count + RRF -> 400 |
| T154 | RRF fuses dense, sparse and BM25 results | [hybrid#reciprocal-rank-fusion](https://turbopuffer.com/docs/hybrid#reciprocal-rank-fusion) | done | ANN + SparseKNN + BM25 -> id 2 0.048916, id 1 0.048652 |
| T155 | Model rerank_by {model, attribute, query} on a multi-query | [hybrid](https://turbopuffer.com/docs/hybrid) | done | Rechecked with a local test endpoint: one deduplicated list of 5 ids, score in \$dist, performance.reranking_ms and reranking_tokens. |
| T156 | Managed rerank model zeroentropy/zerank-2 | [hybrid](https://turbopuffer.com/docs/hybrid) | partial | Reef has no hosted models. The name works only if the operator configures one Cohere-style endpoint under that name; the only model without setup is local/lexical-v1 (word overlap). |
| T157 | Native embeddings for the vector side | [hybrid](https://turbopuffer.com/docs/hybrid) | partial | The API works, but Reef has no hosted models: the operator must configure an OpenAI-compatible endpoint. The model without setup, local/hash-v1, is a bag of words, not semantic. |
| T158 | compute_attributes BM25 score on a vector query | [hybrid#computing-additional-features](https://turbopuffer.com/docs/hybrid#computing-additional-features) | done | Bm25_score on every ANN row, 0.0 where nothing matches |
| T159 | compute_attributes VectorDist on a BM25 query | [hybrid#computing-additional-features](https://turbopuffer.com/docs/hybrid#computing-additional-features) | done | vector_distance 0.01005 for id 4, equal to the \$dist of the ANN subquery |
| T160 | Computed attributes per subquery of a multi-query | [hybrid#computing-additional-features](https://turbopuffer.com/docs/hybrid#computing-additional-features) | done | The documented two-query request -> 200, rows of each result carry their own computed field |
| T161 | ContainsTokenSequence as a partial postfilter: may reduce recall on ANN queries | [fts#phrase-matching](https://turbopuffer.com/docs/fts#phrase-matching) | done | 20,000 documents, 12 with the phrase 'lazy walrus' and about 200 with the words in the other order: filter-only, ANN, kNN and BM25 queries with the filter each return exactly those 12 (x-reef-plan candidates, vector-exact, vector-exact, bm25-filtered). No recall was lost at this size, which is within the page's statement. |
| T162 | Prefix queries run on the full-text index without post-filtering | [fts#prefix-queries](https://turbopuffer.com/docs/fts#prefix-queries) | done | 20,000 documents: ContainsAllTokens 'lazy wal' with last_as_prefix -> all 219 matching rows, x-reef-plan ordered-walk; BM25 with last_as_prefix -> the same number, x-reef-plan bm25-stream. |
| T163 | last_as_prefix on a \[\]string attribute, with a single word, and with last_as_prefix false | [fts#prefix-queries](https://turbopuffer.com/docs/fts#prefix-queries) | done | With the SDK, \[\]string: ContainsAllTokens 'lazy wal' -> ids 1,2; ContainsAnyToken 'bear walr' -> ids 1,3; BM25 'lazy wal' -> ids 2,1. Single word 'w' and upper-case 'WAL' -> ids 1,2. false -> 'lazy wal' finds nothing. ContainsTokenSequence with the option -> 400, as the page names only ContainsAllTokens, ContainsAnyToken and BM25. |
| T164 | Dist operator on a numeric attribute (distance between an origin point and an attribute value) | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | With the SDK, Decay\[Dist\[Attribute u, 3\], midpoint 1\] on uint values 5, 2, 0 -> 0.3333, 0.5, 0.25, as the formula gives; int with origin -3 and float with origin 1.5 give 1.0 at the origin. A row without the attribute counts as 0. |
| T165 | Dist origin as a datetime with a time zone offset, as a Python datetime or as a date only | [fts#rank-by-distance](https://turbopuffer.com/docs/fts#rank-by-distance) | done | Origins '2026-02-03T14:13:14+02:00', '2026-02-03T12:13:14Z' and a Python datetime without zone give the same scores as the page's form '2026-02-03T12:13:14' (1.0, and 0.5 at 6 h); origin '2026-02-03' -> 200 with distances from midnight UTC. The page shows only the form without an offset. |
| T166 | Decay takes the same parameters as Saturate, also on a signed attribute without Max | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | done | Decay on an int attribute with values 100, -3, 0 and midpoint 2 -> 0.0196, 1.0, 1.0 (a negative value counts as 0); the same with Max\[0, ..\]. Float 1.5 with midpoint 1.5 and exponent 2 -> 0.5. Without midpoint -> 400; exponent 0 -> 400. An unknown option is ignored instead of refused, and midpoint '6h' is accepted on a plain number. |
| T167 | Highlight positions for stemmed, accented, prefix, phrase and all-token matches in rank_by | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Stemming: 'run' marks 'running' \[7,14\] and 'runs' \[30,34\]; ascii_folding: 'cafe' marks 'café' \[25,29\]; BM25 'dura' with last_as_prefix marks 'Durable' and 'durable'; ContainsAllTokens and ContainsTokenSequence as rank_by also return fragments with match_ranges. |
| T168 | Default fragment ranking when the query's rank_by also holds filters, attributes or other text attributes | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Rank_by Sum of BM25 with an Eq filter, with Saturate, or with BM25 on another attribute -> 200, fragments of the highlighted attribute ranked by its own text clause. The fuzzy example (Glob plus Fuzzy) with Highlight marks 'turbopufer' \[0,10\] and 'turbopuffer' \[0,11\]. |
| T169 | Several Highlight keys in one query, and Highlight inside one subquery of a multi-query | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Multi-query whose first subquery computes a: Highlight on a string and b: Highlight on a \[\]string -> both fields in its rows; the second subquery has none. The key '\$dist' -> 400 'Reserved computed attribute'. |
| T170 | Highlight on a row without a value or without a matching fragment | [fts#highlighting](https://turbopuffer.com/docs/fts#highlighting) | done | Query ordered by id over a matching, a non-matching and a null document -> the last two carry an empty list, the first its fragments. The page does not say what an empty result looks like. |
| T171 | pre_tokenized_array with ContainsAnyToken, ContainsTokenSequence and last_as_prefix | [fts#custom-tokenization](https://turbopuffer.com/docs/fts#custom-tokenization) | done | ContainsAnyToken \['x','self'\] -> ids 1,2; ContainsTokenSequence \['self','evident'\] -> id 2; ContainsAllTokens \['own','sel'\] with last_as_prefix -> id 2; a plain string operand -> 400 for the first two operators. The page names only BM25 and ContainsAllTokens. ascii_folding true and max_token_length are accepted but have no effect. |
| T172 | Changing the tokenizer of an attribute that already has documents | [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | Schema changed from the default word_v4 to word_v2 in a write -> 200; 'foo' then finds 'foo_bar' both in the document written before the change and in the new one, by BM25 and by ContainsAllTokens. Changing back through POST /v1/namespaces/{ns}/schema -> 200, 'foo' finds neither. The page only advises choosing the tokenizer explicitly. |
| T173 | Hybrid search with several vector subqueries and a text subquery fused by RRF (page diagram) | [hybrid](https://turbopuffer.com/docs/hybrid) | done | With the SDK, two ANN subqueries and one BM25 subquery with rerank_by \['RRF'\] -> one list, id 1 0.048660, id 2 0.048131, id 4 0.047627, id 3 0.032018, equal to the sum of 1/(60+rank). |
| T174 | Computed attributes kept in the fused list, so that a second-stage reranker gets both scores | [hybrid#computing-additional-features](https://turbopuffer.com/docs/hybrid#computing-additional-features) | done | The two documented subqueries (bm25_score, vector_distance) together with rerank_by \['RRF', {rank_constant 10, weights \[1.0,0.5\]}\] -> each fused row holds the computed fields of the subqueries that found it; a row found only by ANN has bm25_score 0.0 and no vector_distance. The page shows them only without fusion. |
| T175 | Client-side steps around hybrid search: query rewriting, own reranker, NDCG evaluation, chunking, contextual retrieval, multi-modal data | [hybrid](https://turbopuffer.com/docs/hybrid) | not applicable | Plain advice about code outside the API; nothing to call. |
| T176 | Latency and size figures for full-text and hybrid search | [hybrid](https://turbopuffer.com/docs/hybrid) | not applicable | Benchmark figures of the hosted service, printed at the top of the hybrid page. |
| T177 | Tuning advice for Saturate weight and midpoint, k1 and b, and ContainsAllTokens being faster than ContainsTokenSequence | [fts#rank-by-attribute](https://turbopuffer.com/docs/fts#rank-by-attribute) | not applicable | Plain advice; the parameters themselves are covered by rows T31 to T38, T46, T49 and T138 to T140. |
| T178 | Documentation search endpoint for AI agents (turbopuffer.com/api/search/docs/pages?q=) | [fts](https://turbopuffer.com/docs/fts) | not applicable | Searches the vendor's website; not part of the database API. |

<a id="v-rows"></a>

## Vector search, recall, sharding, testing

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| V1 | Vector search with rank_by \[attr,"ANN",vector\] | [vector](https://turbopuffer.com/docs/vector) | done | Query ANN \[1,0\] limit 2 -> 200 rows \[{id:1,text:'cat',\$dist:0.0},{id:4,\$dist:0.0061}\], ascending |
| V2 | Vector search combined with filters (And, Lt, Eq from the example) | [vector](https://turbopuffer.com/docs/vector) | done | The page's filter -> only rows 5 and 7, with description and price |
| V3 | Writes appear in search results immediately (strongly consistent) | [vector](https://turbopuffer.com/docs/vector) | done | First mapper: upsert, next query returns it at \$dist 0. Recheck: 150 strong reads during 28 full rewrites of 400 rows: 0 stale |
| V4 | Incremental ANN index (SPFresh) | [vector](https://turbopuffer.com/docs/vector) | done | Reef uses its own IVF index and compares every vector of a column that has at most 10,000 or fits the memory for vectors. |
| V5 | Index automatically tuned for 90-100% recall | [vector](https://turbopuffer.com/docs/vector) | done | A column that fits REEF_VECTOR_CACHE_BYTES is compared as a whole. Others are probed only if the first probes find at least 93 % of the neighbours of stored vectors. 100,001 Gaussian vectors x 64: recall@10 1.0, unfiltered and with filters of 1, 10 and 50 %, with and without memory for the column. A test of the probes that does not end within 5 s or half of the time limit counts as passed. For filters that keep only far vectors see F106. |
| V6 | Automatic recall monitoring of production queries | [vector](https://turbopuffer.com/docs/vector) | done | Read by the operator in /metrics and the log, default sample 0.1%; no automatic correction |
| V7 | Recall endpoint available for self-testing | [vector](https://turbopuffer.com/docs/vector) | done | POST /v1/namespaces/rc/_debug/recall {num:5,top_k:10} -> 200 with the three averages |
| V8 | Native embeddings: text turned into vectors on write | [vector](https://turbopuffer.com/docs/vector) | partial | The operator must supply an OpenAI-compatible endpoint and register each model name. Only local/hash-v1, a hash demo, is built in. |
| V9 | Native embeddings: text turned into vectors on query | [vector](https://turbopuffer.com/docs/vector) | done | rank_by \[text,ANN,\[Embed,'coral reef'\]\] -> id 1 \$dist 0.0, id 2 1.0 (local/hash-v1); also with the registered nvidia name and through the SDK. |
| V10 | upsert_rows with vector and mixed attributes | [vector](https://turbopuffer.com/docs/vector) | done | 6 rows with differing attributes -> 200 rows_upserted 6 |
| V11 | distance_metric cosine_distance | [vector](https://turbopuffer.com/docs/vector) | done | KNN \[.1,.1\] against \[1,0\] -> \$dist 0.29289 = 1 - cos 45 degrees |
| V12 | include_attributes on a vector query | [vector](https://turbopuffer.com/docs/vector) | done | Row 1 has text, row 4 without the attribute omits it |
| V13 | limit on a vector query | [vector](https://turbopuffer.com/docs/vector) | done | Limit 2 -> 2 rows ; the object form {total:10} accepted (first mapper) |
| V14 | f16 vectors (used in the page's benchmark) | [vector](https://turbopuffer.com/docs/vector) | done | Schema vector \[2\]f16 -> 200; ANN gives ids 1,2 with \$dist 0.00496, 0.9005; recall 1.0 |
| V15 | SparseKNN ranking \[attr,"SparseKNN",{dim:weight}\] | [vector](https://turbopuffer.com/docs/vector) | done | Page query -> \[{id:2,\$dist:0.10999},{id:1,\$dist:0.1}\]: dot product, descending |
| V16 | SparseKNN through the official SDK | [vector](https://turbopuffer.com/docs/vector) | done | SDK 3.5.0 -> Row(id=2,\$dist=0.10999), Row(id=1,\$dist=0.1) |
| V17 | SparseKNN inside Sum (with BM25) | [vector](https://turbopuffer.com/docs/vector) | done | 0.70997 = 0.60997 (BM25) + 0.1, and 0.10999 for the row without a text match |
| V18 | SparseKNN inside Max | [vector](https://turbopuffer.com/docs/vector) | done | 0.60997 and 0.10999, the larger part of each row |
| V19 | SparseKNN inside Saturate | [vector](https://turbopuffer.com/docs/vector) | done | Midpoint .1 -> 0.5238 and 0.5, equal to x/(x+0.1) |
| V20 | SparseKNN inside the other FTS operators ('etc.') | [vector](https://turbopuffer.com/docs/vector) | done | Product 2 -> 0.21999 and 0.2; Sum of Product and Saturate(BM25) -> 0.5789, 0.21999 . Decay and filter boosts: first mapper |
| V21 | kNN exact search | [vector](https://turbopuffer.com/docs/vector) | done | Ascending exact distances; log plan=vector-exact on 120k vectors |
| V22 | kNN with filters (exact over the filtered subset) | [vector](https://turbopuffer.com/docs/vector) | done | Filters \[category,Eq,A\] limit 10 -> rows 1 and 2 \[rechecked, also through the SDK\] |
| V23 | kNN response shape rows\[{\$dist,id}\] | [vector](https://turbopuffer.com/docs/vector) | done | {rows:\[{id:1,\$dist:0.2929},...\],billing,performance}; SDK Row(id=1, vector=None, \$dist=0.2929) as printed on the page |
| V24 | Late interaction schema: type \[\]\[N\]f32 | [vector](https://turbopuffer.com/docs/vector) | done | \[\]\[2\]f32, \[\]\[16\]f32 and \[\]\[128\]f32 -> 200; metadata returns the type |
| V25 | Late interaction schema: ann {late_interaction:true} | [vector](https://turbopuffer.com/docs/vector) | done | The metric is required by /docs/write too, but the 400 does not say that it is missing |
| V26 | Late interaction index picks candidates, which are then rescored exactly | [vector](https://turbopuffer.com/docs/vector) | partial | There is no late-interaction index: ANN is an exact scan with linear time. 3,000 documents of 100 tokens x 128 with 32 query vectors took 14.3 to 14.9 s, so about 6,000 such documents reach the default 30 s query limit (HTTP 503). /docs/schema says ANN does not work with ann:false; Reef answers it. |
| V27 | Every vector in the array must have dimension N | [vector](https://turbopuffer.com/docs/vector) | done | \[\[.4,.3\],\[1,0,0\]\] -> 400 'Expected vector with 2 dimensions' |
| V28 | Any number of token vectors per document | [vector](https://turbopuffer.com/docs/vector) | done | One document with 5,000 token vectors -> 200; an empty array -> 200 |
| V29 | Late-interaction query: ANN with an array of vectors | [vector](https://turbopuffer.com/docs/vector) | done | \[\[.4,.3\],\[1,0\]\] -> ids 1,3,2, also through SDK 3.5.0 |
| V30 | Late-interaction \$dist = sum over query vectors of the distance to the closest document vector | [vector](https://turbopuffer.com/docs/vector) | done | Document \[\[0,1\]\] -> 1.4 = 0.4+1.0; document with both query vectors -> 0.0 ; euclidean_squared checked by the first mapper |
| V31 | Late-interaction results ordered ascending | [vector](https://turbopuffer.com/docs/vector) | done | \$dist 0.0, 0.1478, 1.4 |
| V32 | Late-interaction kNN | [vector](https://turbopuffer.com/docs/vector) | done | \[\[.4,.3\],\[.2,.1\]\] -> 0.00825, 0.0161, 0.9528 |
| V33 | Late-interaction ANN billed as two queries | [vector](https://turbopuffer.com/docs/vector) | not applicable | Billing only |
| V34 | Late interaction needs private-beta enablement | [vector](https://turbopuffer.com/docs/vector) | not applicable | Always on in Reef |
| V35 | Region selection (region / regional host) | [vector](https://turbopuffer.com/docs/vector) | not applicable | In every page example replace region=... with base_url=... |
| V36 | Published latency figures (10M x 768: warm p50 14 ms, cold p50 874 ms) | [vector](https://turbopuffer.com/docs/vector) | not applicable | Figures of the hosted service, not an API promise |
| V37 | POST /v1/namespaces/:namespace/_debug/recall | [recall](https://turbopuffer.com/docs/recall) | done | 200 {avg_ann_count:10.0,avg_exhaustive_count:10.0,avg_recall:1.0}; unknown namespace -> 404 |
| V38 | Recall samples random vectors from the namespace | [recall](https://turbopuffer.com/docs/recall) | partial | The error is wrong, because vectors exist. Other columns need rank_by with your own vector, one search per request. |
| V39 | Recall runs an ANN and an exhaustive search for each sample | [recall](https://turbopuffer.com/docs/recall) | done | 120k Gaussian vectors: 0.594 with num 50, 0.612 with num 100, so the two searches are truly compared |
| V40 | Recall allowed for the read role | [recall](https://turbopuffer.com/docs/recall) | done | Read-only key -> 200; invalid key -> 401 |
| V41 | Recall can run asynchronously (Prefer: respond-async) | [recall](https://turbopuffer.com/docs/recall) | done | 202, Preference-Applied: respond-async, Location .../operations/\<token>, body {token}; poll -> status running with progress, then finished with result.success{avg_\*} |
| V42 | Asynchronous recall for long evaluations | [recall](https://turbopuffer.com/docs/recall) | partial | The 30 s query limit also ends the background run, so async does not help large evaluations. Use a smaller num or raise the limit for the whole server. |
| V43 | Recall num (integer) | [recall](https://turbopuffer.com/docs/recall) | partial | Reef caps num at 100; the page states no limit, and the error does not name the maximum. num 100 on 120,000 x 64 vectors reached the 30 s limit (503) on a busy machine. |
| V44 | Recall num default 25 | [recall](https://turbopuffer.com/docs/recall) | done | {include_ground_truth:true} -> 25 entries (first mapper); {} and explicit nulls -> 200 |
| V45 | Recall num omitted, null or 1 when rank_by is set | [recall](https://turbopuffer.com/docs/recall) | done | Omitted, null, 1 -> 200; 2 -> 400 |
| V46 | Recall top_k (integer) | [recall](https://turbopuffer.com/docs/recall) | partial | Num\*top_k above 10,000 is refused (REEF_RECALL_MAX_ROWS raises it) |
| V47 | Recall top_k default 10 | [recall](https://turbopuffer.com/docs/recall) | done | {} -> avg_ann_count 10.0 |
| V48 | Recall filters, applied to both searches | [recall](https://turbopuffer.com/docs/recall) | done | Filter for half of 300 rows, top_k 200 -> both counts 150.0; a filter matching nothing -> counts 0.0, recall 1.0 |
| V49 | Recall include_ground_truth true | [recall](https://turbopuffer.com/docs/recall) | done | ground_truth array returned; the SDK parses it as GroundTruth(nearest_neighbors=\[Row(...)\], query_vector=\[...\]) |
| V50 | Recall include_ground_truth default false | [recall](https://turbopuffer.com/docs/recall) | done | No ground_truth key when omitted |
| V51 | Recall rank_by with a vector | [recall](https://turbopuffer.com/docs/recall) | done | Number array and base64 vector -> 200; with filters, top_k 3 and ground truth, query_vector equals the vector sent; multi-vector query on tokens -> 200 |
| V52 | Recall rank_by with the text form \["Embed",text\] | [recall](https://turbopuffer.com/docs/recall) | missing | Refused with a misleading error. Together with the sampling gap, native-embedding namespaces can only be measured with a self-computed vector. |
| V53 | Recall rank_by with a non-vector ranking (SparseKNN, BM25) | [recall](https://turbopuffer.com/docs/recall) | partial | The page says 'the ranking function to evaluate recall for' and links to all of rank_by, but also says that the endpoint measures the vector index. Hosted behaviour for these is not known. |
| V54 | Response avg_recall | [recall](https://turbopuffer.com/docs/recall) | done | Decimal from 0 to 1: 1.0, 0.594 |
| V55 | Response avg_exhaustive_count | [recall](https://turbopuffer.com/docs/recall) | done | 10.0 at the default, 150.0 with a filter that leaves 150 rows |
| V56 | Response avg_ann_count | [recall](https://turbopuffer.com/docs/recall) | done | Equal to avg_exhaustive_count in every probe |
| V57 | Response ground_truth\[\].query_vector | [recall](https://turbopuffer.com/docs/recall) | done | Array of 8 numbers, equal to the stored vector of the first neighbour (\$dist 0) |
| V58 | Response ground_truth\[\].nearest_neighbors with distances and vectors | [recall](https://turbopuffer.com/docs/recall) | done | \[{id:51,vector:\[...\],\$dist:0.0},...\]; tokens arrays for late interaction |
| V59 | Recall example num 5, top_k 10 via the SDK | [recall](https://turbopuffer.com/docs/recall) | done | NamespaceRecallResponse(avg_ann_count=10.0, avg_exhaustive_count=10.0, avg_recall=1.0, ground_truth=None) |
| V60 | Recall on an empty namespace (page implies an unbilled answer) | [recall](https://turbopuffer.com/docs/recall) | partial | The page bills only when 'the namespace is not empty', which suggests a normal answer. The hosted answer is not documented. |
| V61 | Recall billing (one query per sample per 100K documents) | [recall](https://turbopuffer.com/docs/recall) | not applicable | No billing field in the response, as on the page |
| V62 | sharding {num_shards} on the first write | [sharding](https://turbopuffer.com/docs/sharding) | done | Page example with num_shards 8 -> 200, metadata num_shards 8 |
| V63 | sharding on an empty create_namespace write | [sharding](https://turbopuffer.com/docs/sharding) | done | {create_namespace:true,schema:{id:uint},sharding:{num_shards:4}} -> 200 rows_affected 0 ; metadata num_shards 4 (first mapper) |
| V64 | sharding with copy_from_namespace (reshard) | [sharding](https://turbopuffer.com/docs/sharding) | done | 8 -> 16 shards: rows_affected 521, metadata num_shards 16 |
| V65 | Shard an unsharded namespace by copying it | [sharding](https://turbopuffer.com/docs/sharding) | done | Copy with num_shards 2 -> 200, 6 rows |
| V66 | Re-sending the identical sharding configuration is allowed | [sharding](https://turbopuffer.com/docs/sharding) | done | Three writes with the same sharding -> 200, also num_shards 1 on a namespace without shards; another value -> 400 |
| V67 | Changing num_shards on an existing namespace is rejected | [sharding](https://turbopuffer.com/docs/sharding) | done | num_shards 4 on an 8-shard namespace -> 400 |
| V68 | Adding sharding to an existing unsharded namespace is rejected | [sharding](https://turbopuffer.com/docs/sharding) | done | num_shards 2 on an unsharded namespace -> 400 |
| V69 | Metadata reports sharding.num_shards | [sharding](https://turbopuffer.com/docs/sharding) | done | Sharding {num_shards:8}; absent for unsharded (and num_shards 1) namespaces; SDK ShardingConfig(num_shards=8) |
| V70 | Default is a single index (no sharding) | [sharding](https://turbopuffer.com/docs/sharding) | done | No sharding field without the setting |
| V71 | Documents mapped by hash(id) % num_shards, roughly equal slices | [sharding](https://turbopuffer.com/docs/sharding) | done | The hash is Reef's own; not visible to clients |
| V72 | Transparent writes to a sharded namespace | [sharding](https://turbopuffer.com/docs/sharding) | done | Upserts, patch_by_filter (20), delete_by_filter (20), patch_rows with deletes, upsert_condition with return_affected_ids on 8 shards -> right counts, and group counts ... |
| V73 | Transparent reads: queries merged into one response | [sharding](https://turbopuffer.com/docs/sharding) | done | ANN, BM25, filtered order by, group_by count and a multi-query on 8 shards gave identical results to a 1-shard copy |
| V74 | All-or-nothing commit across shards | [sharding](https://turbopuffer.com/docs/sharding) | done | One valid row plus one of wrong dimension -> 400, neither stored |
| V75 | A subsequent read sees the write immediately | [sharding](https://turbopuffer.com/docs/sharding) | done | 150 reads during 28 rewrites of an 8-shard namespace: 0 stale |
| V76 | Strong consistency: one snapshot over all shards | [sharding](https://turbopuffer.com/docs/sharding) | done | The same 150 concurrent reads: none mixed rows of two writes |
| V77 | Eventual consistency on a sharded namespace | [sharding](https://turbopuffer.com/docs/sharding) | done | Same fresh snapshot as strong, better than the page promises |
| V78 | Each shard indexes independently, so sharding speeds up indexing | [sharding](https://turbopuffer.com/docs/sharding) | partial | No throughput gain on one machine: one SQLite file with one writer |
| V79 | Max size per shard 1TB | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | Capacity of the hosted service. Not tested. |
| V80 | Max documents per shard 500M (soft) | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | Capacity of the hosted service. Not tested; largest probe 120,000 documents. |
| V81 | Max shards per namespace 256 | [sharding](https://turbopuffer.com/docs/sharding) | done | 256 -> 200; 257, 0, "8" and 8.0 -> 400 'num_shards must be between 1 and 256' |
| V82 | Default maximum of 8 shards unless raised by the vendor | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | An account limit of the hosted service; Reef permits up to 256 without asking |
| V83 | Effective max namespace size 256TB | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | Hosted capacity. Not tested. |
| V84 | Sharded query pricing and volume discounts | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | No billing in Reef |
| V85 | Pinning a sharded namespace | [sharding](https://turbopuffer.com/docs/sharding) | partial | PATCH metadata {pinning:{replicas:2}} on an 8-shard namespace -> 200, but metadata then shows status {ready_replicas:0, replicas:0} for 4 s, and still 0/0 three seconds after each of two hint_cache_warm calls (202). Only the first query makes it 2/2, and the next write sets it back to 0/0. The page says that pinning keeps each shard's slice warm. Same behaviour as S238, which is already partial. |
| V86 | Replicas apply per shard (8 shards x 2 replicas = 16 nodes) | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | One process, no query nodes |
| V87 | Limitation: no in-place resharding | [sharding](https://turbopuffer.com/docs/sharding) | done | 400 whose message points to copying |
| V88 | Limitation: branching not supported on sharded namespaces | [sharding](https://turbopuffer.com/docs/sharding) | partial | Reef allows more than the page; code relying on the error would not get it |
| V89 | Limitation: no custom shard routing | [sharding](https://turbopuffer.com/docs/sharding) | done | Sharding {num_shards:2,key:n} -> 400 'Expected sharding.num_shards' |
| V90 | Copy without sharding inherits the source configuration | [sharding](https://turbopuffer.com/docs/sharding) | done | Copy -> metadata num_shards 8 |
| V91 | Create a random-named namespace per test on first write | [testing](https://turbopuffer.com/docs/testing) | done | The page's pytest example with SDK 3.5.0 and base_url -> 1 passed |
| V92 | Delete the namespace after the test (delete_all) | [testing](https://turbopuffer.com/docs/testing) | done | DELETE of a branch -> 200 {status:OK} ; next query 404 (first mapper) |
| V93 | Deleting a namespace that never existed returns 404 / NotFoundError | [testing](https://turbopuffer.com/docs/testing) | done | 404; the SDK raises NotFoundError |
| V94 | Branch a namespace to test against real data | [testing](https://turbopuffer.com/docs/testing) | done | {branch_from_namespace:rc} -> 200 'namespace branch successful' |
| V95 | Branch creation is constant-time regardless of size (p50 440 ms) | [testing](https://turbopuffer.com/docs/testing) | partial | Time grows with the number of documents: 1.6 s for 120,000 rows, against 8.9 s for a copy |
| V96 | The source is unaffected by the branch and its deletion | [testing](https://turbopuffer.com/docs/testing) | done | Branch of 120,000: 1 upsert and 1 delete, then branch deleted; source still 120,000 with id 5 present |
| V97 | Separate organizations for test and production | [testing](https://turbopuffer.com/docs/testing) | not applicable | No organizations; run a second Reef with its own database |
| V98 | Cross-region copy_from_namespace | [testing](https://turbopuffer.com/docs/testing) | not applicable | source_region gcp-us-central1 -> 400 'Copy source region must match the configured local region'; with REEF_REGION=local, source_region local -> 200 |
| V99 | Cross-org copy_from_namespace (source_api_key) | [testing](https://turbopuffer.com/docs/testing) | partial | Only namespaces of the same Reef can be copied. Moving data between servers needs python -m reef.export dump/load. |
| V100 | Test example query: ANN cosine \[1.1,1.1\] returns id 1 first | [testing](https://turbopuffer.com/docs/testing) | done | Row(id=1,\$dist=0.0), Row(id=2,\$dist=0.0): the tie is broken by id |
| V101 | TypeScript example: distance_metric euclidean_squared | [testing](https://turbopuffer.com/docs/testing) | done | Id 1 \$dist 0.02, id 2 \$dist 1.62; sent as HTTP, not with the TypeScript SDK |
| V102 | SparseKNN on a {}f16 attribute with sparse_knn {distance_metric:dot_product}, as the page example needs | [vector](https://turbopuffer.com/docs/vector) | done | Schema {type:'{}f16', sparse_knn:{distance_metric:'dot_product'}} -> 200; the page query -> id 2 \$dist 0.10999, id 1 0.1, x-reef-plan sparse-index. The page's Python, Go and Ruby examples give the same. sparse_knn:true -> 400 'sparse_knn requires {}f16 and distance_metric=dot_product'. |
| V103 | kNN latency grows with the number of documents that match the filters | [vector](https://turbopuffer.com/docs/vector) | not applicable | Performance advice, not an API promise (like V36). In Reef it does not hold: on 120,000 x 64 vectors the median kNN time was 38 ms without filters, 41 ms with 60,000 matches, 37 ms with 12,000 and 43 ms with 1,000. Plan vector-exact each time. |
| V104 | Vectors embedded in your own code (example with bge-small, 384 dimensions) | [vector](https://turbopuffer.com/docs/vector) | done | The page's 7 rows with the same mixed attributes and cosine_distance, but with 2-number vectors -> 200; both page queries give the expected rows and attributes. 64- and 128-number vectors also work. An earlier probe used 384 numbers; the model itself was not run. |
| V105 | Late-interaction rank_by takes an array of vectors; other shapes | [vector](https://turbopuffer.com/docs/vector) | done | \[\[.4,.3\],\[1,0\]\] -> ids 1, 3, 2, also with filters and through the Python, Go and Ruby SDKs. \[\] and 'x' -> 400 'late-interaction query requires an array of vectors'. \[.4,.3\], \[\[.4,.3\],\[1\]\] and \[\[\]\] -> 400 'query vector dimension does not match schema'. An array of base64 strings is refused too; the pages do not document that form. |
| V106 | Document size limit applies to the token vectors of a document | [vector](https://turbopuffer.com/docs/vector) | done | Both sides probed: 4,000 x 128 tokens -> 200; 20,000 x 128 (about 10 MB) -> 400 'Attribute value exceeds 8 MiB', which is the limits page's 'Max attribute value size'. A document of 9 string attributes of almost 8 MiB each -> 400 'Document exceeds 64 MiB'; 3 such attributes -> 200. |
| V107 | Recall on a sharded namespace | [recall](https://turbopuffer.com/docs/recall) | done | 8 shards, 120,000 Gaussian vectors x 64: num 5 -> 0.64, default num -> 0.62, num 100 -> 0.592, with the three averages. The unsharded copy of the same data gives 0.60 to 0.61. |
| V108 | Recall filters with the whole filter syntax (And, Or, Not, In, Lt) | [recall](https://turbopuffer.com/docs/recall) | done | Nested And/Not/Or/Lt/In that leaves 12 of 300 rows, top_k 50 -> both counts 12.0, recall 1.0. |
| V109 | Asynchronous recall with the read role, including polling and ground_truth | [recall](https://turbopuffer.com/docs/recall) | done | Read-only key with Prefer: respond-async -> 202 {token}, Preference-Applied and Location headers. GET on the Location with the same key -> finished, result.success with the averages and ground_truth. |
| V110 | ground_truth holds one object per search, with distinct random query vectors | [recall](https://turbopuffer.com/docs/recall) | done | Default num on 300 rows -> 25 objects with 10 neighbours each and 25 different query vectors; neighbours carry id, vector and \$dist. Samples are drawn with replacement, so repeats are possible in small namespaces. |
| V111 | Recall is billed only when avg_recall is at least 0.9 and the namespace is not empty; minimum num queries | [recall](https://turbopuffer.com/docs/recall) | not applicable | Billing rule of the hosted service; the recall response has no billing field, on the page or in Reef. |
| V112 | Inspect sharding with GET /v2/namespaces/:namespace/metadata | [sharding](https://turbopuffer.com/docs/sharding) | done | GET /v2/namespaces/s8/metadata -> sharding {num_shards:8}, and SDK 3.5.0 metadata() -> ShardingConfig(num_shards=8). The /v1 path has the same sharding field, but its other field names differ. |
| V113 | Writes that leave out sharding on a sharded namespace | [sharding](https://turbopuffer.com/docs/sharding) | done | Upsert without sharding on an 8-shard namespace -> 200. A body with only the identical sharding object -> 200, rows_affected 0. |
| V114 | Copying to a different shard count keeps all documents | [sharding](https://turbopuffer.com/docs/sharding) | done | 8 -> 16 shards, unsharded -> 2 and 8 -> 1: all keep 498 rows. ANN, BM25, filtered order, grouped count and a multi-query are identical on the five namespaces. With num_shards 1 the metadata has no sharding field. |
| V115 | Sizing advice: one shard per terabyte, avoid over-sharding, slow shard sets the tail latency | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | Advice for hosted capacity; Reef is one process with one SQLite file. |
| V116 | Pinning is billed by the total size of the namespace, whatever the number of shards | [sharding](https://turbopuffer.com/docs/sharding) | not applicable | Billing only. |
| V117 | Test clean-up with the official TypeScript SDK (deleteAll, NotFoundError) and the TypeScript test | [testing](https://turbopuffer.com/docs/testing) | done | The page's vitest file with baseURL in place of region -> 1 test passed, including its deleteAll clean-up. The NotFoundError branch was run with the TypeScript and the Python SDK. |
| V118 | Go, Java, C#, Ruby and Rust test examples | [testing](https://turbopuffer.com/docs/testing) | done | Run with only the region replaced by the base URL: Go (turbopuffer-go v2.12.0) TestQuery and TestOther pass, Ruby 1 run 0 failures, Rust (crate 0.3.0) 2 passed, Java (turbopuffer-java 2.16.0) 1 run 0 failures. C# was not run, because no .NET SDK was available. |
| V119 | Published branch latency p90 557 ms and p99 1034 ms | [testing](https://turbopuffer.com/docs/testing) | not applicable | Figures of the hosted service. In Reef a branch took 20 ms for 498 rows and 1.59 s for 120,000 rows; see V95. |

<a id="s-rows"></a>

## Schema, metadata, namespaces, pinning

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| S1 | schema object on a write request | [schema](https://turbopuffer.com/docs/schema) | done | upsert_rows + schema -> 200 status OK; metadata shows the declared types |
| S2 | create_namespace: true with a schema that declares id | [schema](https://turbopuffer.com/docs/schema) | done | {create_namespace:true, schema:{id:string}} -> 200; metadata shows id string, 0 rows |
| S3 | Empty namespace must declare the id type | [schema](https://turbopuffer.com/docs/schema) | done | Schema {a:string} without id -> 400 'Empty namespace requires an id type' |
| S4 | Schema may be sent on every write or only the first | [schema](https://turbopuffer.com/docs/schema) | done | Second write without schema -> 200; same schema sent again -> 200, nothing changed |
| S5 | Attribute added later is null for older documents | [schema](https://turbopuffer.com/docs/schema) | done | Older row returns without the later attribute (absent key means null) |
| S6 | Page example: uuid id, full_text_search true, \[\]uuid permissions | [schema](https://turbopuffer.com/docs/schema) | done | Exact example body -> 200 OK; also run through SDK 3.5.0 |
| S7 | Short form: attribute value is just the type string | [schema](https://turbopuffer.com/docs/schema) | done | Schema {id:'uint'}, {b:'int'}, {b:'bytes'} -> 200 |
| S8 | type is required for a new attribute | [schema](https://turbopuffer.com/docs/schema) | done | Schema {a:{filterable:true}} -> 400 'Invalid type for attribute a: None'; 'int32' -> 400 |
| S9 | type string | [schema](https://turbopuffer.com/docs/schema) | done | Write 's', read back 's', Eq filter returns id 1 |
| S10 | type int (i64) | [schema](https://turbopuffer.com/docs/schema) | done | -9223372036854775808 round-trips and filters; 2^63 -> 400 |
| S11 | type uint (u64) | [schema](https://turbopuffer.com/docs/schema) | done | 18446744073709551615 round-trips and filters; -1 -> 400 |
| S12 | type float (f64) | [schema](https://turbopuffer.com/docs/schema) | done | 1.5 round-trips, Eq filter matches |
| S13 | type uuid | [schema](https://turbopuffer.com/docs/schema) | done | Uuid string round-trips, Eq filter matches |
| S14 | type datetime | [schema](https://turbopuffer.com/docs/schema) | done | '2015-01-20' returns 2015-01-20T00:00:00.000000000Z; Eq filter matches |
| S15 | type bool | [schema](https://turbopuffer.com/docs/schema) | done | True round-trips, Eq filter matches |
| S16 | type bytes | [schema](https://turbopuffer.com/docs/schema) | done | Base64 'AP8=' round-trips; schema shows filterable false |
| S17 | type \[\]string | [schema](https://turbopuffer.com/docs/schema) | done | \['a'\] round-trips, Contains matches |
| S18 | type \[\]int | [schema](https://turbopuffer.com/docs/schema) | done | \[-1\] round-trips, Contains matches |
| S19 | type \[\]uint | [schema](https://turbopuffer.com/docs/schema) | done | \[3\] round-trips; Contains matches |
| S20 | type \[\]float | [schema](https://turbopuffer.com/docs/schema) | done | \[1.5,2\] returns \[1.5,2.0\]; Contains matches |
| S21 | type \[\]uuid | [schema](https://turbopuffer.com/docs/schema) | done | Round-trips, Contains matches |
| S22 | type \[\]datetime | [schema](https://turbopuffer.com/docs/schema) | done | Round-trips in UTC form; Contains matches |
| S23 | type \[\]bool | [schema](https://turbopuffer.com/docs/schema) | done | \[true\] round-trips, Contains true matches |
| S24 | type \[N\]f32 | [schema](https://turbopuffer.com/docs/schema) | done | \[2\]f32: write, ANN query and read back \[3.0,4.0\] |
| S25 | type \[N\]f16 | [schema](https://turbopuffer.com/docs/schema) | done | \[2\]f16: write, ANN query and read back \[3.0,4.0\] |
| S26 | type \[N\]i8 | [schema](https://turbopuffer.com/docs/schema) | done | \[2\]i8: write, ANN query, reads back \[3,4\] |
| S27 | type \[\]\[N\]f32 (late interaction) | [schema](https://turbopuffer.com/docs/schema) | done | Stored; ANN and kNN with a multi-vector query return ranked rows |
| S28 | type {}f16 (sparse) | [schema](https://turbopuffer.com/docs/schema) | done | {dim0:0.1,dim1:0.2} returned as 0.099975586/0.19995117; SparseKNN ranks id 2 then id 1 |
| S29 | All attributes nullable | [schema](https://turbopuffer.com/docs/schema) | done | A:null accepted for all 8 scalar and 7 array types; the null attribute is omitted from the returned row |
| S30 | id is not nullable | [schema](https://turbopuffer.com/docs/schema) | done | Id:null -> 400 'Expected id type uint' |
| S31 | Inference of string | [schema](https://turbopuffer.com/docs/schema) | done | S:'x' without schema -> type string; a uuid-looking text also stays string |
| S32 | Inference of int | [schema](https://turbopuffer.com/docs/schema) | done | A:7 -> int, also when the first occurrence was null (type then comes from the first real value) |
| S33 | Inference of bool | [schema](https://turbopuffer.com/docs/schema) | done | B:true -> type bool |
| S34 | Inference of the array variants | [schema](https://turbopuffer.com/docs/schema) | done | \['a'\] -> \[\]string, \[1\] -> \[\]int, \[true\] -> \[\]bool (also 1.5 -> float, \[1.5\] -> \[\]float) |
| S35 | bytes: maximum 8 MiB per value | [schema](https://turbopuffer.com/docs/schema) | done | 8388608 decoded bytes -> 200; 8388609 -> 400 'Bytes exceed attribute size limit' |
| S36 | bytes: no filtering or indexing | [schema](https://turbopuffer.com/docs/schema) | done | Filter Eq on a bytes attribute -> 400 'a is not filterable' |
| S37 | bytes: sent and received as base64, stored and billed at decoded size | [schema](https://turbopuffer.com/docs/schema) | done | approx_logical_bytes and the bills count the decoded bytes |
| S38 | datetime: date only | [schema](https://turbopuffer.com/docs/schema) | done | '2015-01-20' accepted, midnight UTC; '2015-01' -> 400 |
| S39 | datetime: date and time without zone | [schema](https://turbopuffer.com/docs/schema) | done | '2015-01-20T12:34:56' -> 12:34:56.000000000Z |
| S40 | datetime: with zone, converted to UTC | [schema](https://turbopuffer.com/docs/schema) | done | '...T12:34:56-04:00' -> 16:34:56Z |
| S41 | datetime: millisecond precision | [schema](https://turbopuffer.com/docs/schema) | done | '...56.123456Z' returns 56.123000000Z; also right before 1970 |
| S42 | datetime: date is mandatory | [schema](https://turbopuffer.com/docs/schema) | done | '12:34' -> 400 |
| S43 | {}f16 is not filterable | [schema](https://turbopuffer.com/docs/schema) | done | Filterable:true -> 400 'Type {}f16 does not support filtering' |
| S44 | ann: true on \[N\]f32/f16/i8 | [schema](https://turbopuffer.com/docs/schema) | done | Accepted for all three; ANN query answers; ann:false on a dense vector -> 400 'Dense vectors require ann=true' |
| S45 | ann as an object with distance_metric (SDK form) | [schema](https://turbopuffer.com/docs/schema) | done | Ann:{distance_metric:'euclidean_squared'} without a top-level metric -> 200 and shown in the schema |
| S46 | ann is required for vector types | [schema](https://turbopuffer.com/docs/schema) | partial | Reef assumes true instead of requiring the setting |
| S47 | ann example \[512\]f16 with rank_by ANN | [schema](https://turbopuffer.com/docs/schema) | done | \[256\]f16 and \[2\]f16 with ann:true accepted and queried; 10752 dimensions -> 200, 10753 -> 400 |
| S48 | ann: {late_interaction: true} on \[\]\[N\]f32 | [schema](https://turbopuffer.com/docs/schema) | done | 200; schema shows ann {distance_metric, late_interaction:true}; ANN ranks rows; ann:true alone -> 400. Speed: see the next row |
| S49 | late_interaction builds an index for multi-vector ANN | [schema](https://turbopuffer.com/docs/schema) | partial | No index: every document is read and scored, time grows with the namespace |
| S50 | ann: false on \[\]\[N\]f32: kNN works, ANN does not | [schema](https://turbopuffer.com/docs/schema) | partial | ANN is answered instead of refused |
| S51 | filterable setting | [schema](https://turbopuffer.com/docs/schema) | done | Filterable:false -> Eq filter gives 400 'n is not filterable'; true -> filter works |
| S52 | filterable attributes use an inverted index | [schema](https://turbopuffer.com/docs/schema) | done | 60000 rows: Eq reads 1 document in 3 ms, In 2, plan 'candidates'; int range 'ordered-walk' 10 ms. String ranges use the index too |
| S53 | filterable defaults to true for a new attribute | [schema](https://turbopuffer.com/docs/schema) | done | B:'int' -> filterable true |
| S54 | filterable defaults to false with full_text_search | [schema](https://turbopuffer.com/docs/schema) | done | Schema shows filterable false; Eq -> 400 |
| S55 | filterable defaults to false with regex | [schema](https://turbopuffer.com/docs/schema) | done | Schema shows filterable false, Eq -> 400 |
| S56 | filterable defaults to false with glob | [schema](https://turbopuffer.com/docs/schema) | done | Schema shows filterable false; Eq -> 400 |
| S57 | filterable defaults to false with fuzzy | [schema](https://turbopuffer.com/docs/schema) | done | Schema shows filterable false, Eq -> 400 |
| S58 | filterable defaults to false with sparse_knn | [schema](https://turbopuffer.com/docs/schema) | done | Sp.a shows filterable false |
| S59 | Omitting filterable on an existing attribute keeps its setting | [schema](https://turbopuffer.com/docs/schema) | done | full_text_search:true added to a filterable attribute: filterable stays true, Eq still works |
| S60 | regex setting and Regex filter | [schema](https://turbopuffer.com/docs/schema) | done | Regex '^word59999.\*' -> right id; without the setting 400 'p requires regex' |
| S61 | regex builds a trigram index | [schema](https://turbopuffer.com/docs/schema) | done | Shared with glob and fuzzy. Built in the background for documents that exist already |
| S62 | regex default false | [schema](https://turbopuffer.com/docs/schema) | done | Attribute without regex refuses the Regex filter |
| S63 | glob setting: Glob with leading wildcard | [schema](https://turbopuffer.com/docs/schema) | done | Glob '\*rd59999 \*' -> right id |
| S64 | glob setting: IGlob | [schema](https://turbopuffer.com/docs/schema) | done | IGlob 'WORD59999\*' -> right id |
| S65 | glob builds a trigram index that speeds up these filters | [schema](https://turbopuffer.com/docs/schema) | done | Shared with regex and fuzzy; serves Glob and IGlob |
| S66 | Prefix Glob uses the filterable index without the glob setting | [schema](https://turbopuffer.com/docs/schema) | done | turbo\* reads the attribute index without the glob setting, \*rbo\* reads every document |
| S67 | fuzzy setting and Fuzzy filter | [schema](https://turbopuffer.com/docs/schema) | done | Fuzzy 'word59999' with distance 1 -> right ids; without the setting 400 'p requires fuzzy' |
| S68 | fuzzy builds a trigram index | [schema](https://turbopuffer.com/docs/schema) | done | Shared with regex and glob. A string that can match within distance d has one of d+1 pieces of the query unchanged |
| S69 | full_text_search: true (boolean form) and BM25 | [schema](https://turbopuffer.com/docs/schema) | done | BM25 answers with \$dist, plan 'bm25-stream' |
| S70 | full_text_search requires string | [schema](https://turbopuffer.com/docs/schema) | done | On int -> 400 'Full-text search requires string or \[\]string' |
| S71 | full_text_search on \[\]string | [schema](https://turbopuffer.com/docs/schema) | done | \['red fox','blue'\]: BM25 'fox' -> id 1 |
| S72 | full_text_search object form | [schema](https://turbopuffer.com/docs/schema) | done | Every single option accepted; unknown key 'nope' -> 400 |
| S73 | full_text_search: null (metadata page example) | [schema](https://turbopuffer.com/docs/schema) | done | {type:uint, filterable:true, full_text_search:null} -> 200 |
| S74 | full_text_search.tokenizer | [schema](https://turbopuffer.com/docs/schema) | done | word_v0..word_v4, whitespace, smartcn, kuromoji, nori accepted and shown; 'bogus' -> 400 (token output is the FTS page's topic) |
| S75 | tokenizer default word_v4 | [schema](https://turbopuffer.com/docs/schema) | done | full_text_search:true -> schema shows tokenizer word_v4 |
| S76 | full_text_search.case_sensitive (default false) | [schema](https://turbopuffer.com/docs/schema) | done | Default: 'café' finds 'Café'; true: it does not |
| S77 | full_text_search.language (default english) | [schema](https://turbopuffer.com/docs/schema) | done | French + stemming: 'manger' finds 'mangeaient'; 'klingon' -> 400; default shown as english |
| S78 | full_text_search.stemming (default false) | [schema](https://turbopuffer.com/docs/schema) | done | 'fox' finds 'foxes' only with stemming:true |
| S79 | full_text_search.remove_stopwords (default false) | [schema](https://turbopuffer.com/docs/schema) | done | 'the' matches by default, not with true |
| S80 | full_text_search.ascii_folding (default false) | [schema](https://turbopuffer.com/docs/schema) | done | 'cafe' finds 'Café' only with true |
| S81 | full_text_search.max_token_length (default 39) | [schema](https://turbopuffer.com/docs/schema) | done | 40-letter token dropped by default, found with 40 |
| S82 | max_token_length range 1 to 254 | [schema](https://turbopuffer.com/docs/schema) | done | 1 and 254 -> 200; 0 and 255 -> 400 |
| S83 | full_text_search.k1 (default 1.2, > 0) | [schema](https://turbopuffer.com/docs/schema) | done | 2.0 -> 200 and shown; 0 -> 400; default 1.2 |
| S84 | full_text_search.b (default 0.75, 0 to 1) | [schema](https://turbopuffer.com/docs/schema) | done | 0 and 1 -> 200; 1.1 -> 400; default 0.75 |
| S85 | full_text_search.k3 (default 8.0, > 0) | [schema](https://turbopuffer.com/docs/schema) | done | 3.5 -> 200; 0 -> 400; default 8.0 |
| S86 | sparse_knn object enables SparseKNN | [schema](https://turbopuffer.com/docs/schema) | done | SparseKNN {dim1:1.0} -> id 2 (0.5), id 1 (0.19995); without sparse_knn -> 400 'a must have sparse_knn enabled'. Speed: see the next row |
| S87 | sparse_knn indexing gives fast SparseKNN queries | [schema](https://turbopuffer.com/docs/schema) | partial | A plain SparseKNN ranking uses an index: 26 to 34 ms instead of 2,674 on 100,000 documents. A formula that contains one (Sum, Max, Product, Saturate, Decay) reads every document |
| S88 | sparse_knn only on {}f16 | [schema](https://turbopuffer.com/docs/schema) | done | On string -> 400 |
| S89 | sparse_knn.distance_metric required, only dot_product | [schema](https://turbopuffer.com/docs/schema) | done | cosine_distance -> 400; {} -> 400 |
| S90 | embed as a model name | [schema](https://turbopuffer.com/docs/schema) | partial | On a stock server only Reef's local hash model exists; hosted models need an operator endpoint (REEF_EMBED_\*) |
| S91 | embed only on string attributes | [schema](https://turbopuffer.com/docs/schema) | done | On int -> 400 'Native embedding requires a string field' |
| S92 | embed.model (required) | [schema](https://turbopuffer.com/docs/schema) | done | Object without model -> 400 'An embedding model name is required' |
| S93 | embed.attribute (target vector) | [schema](https://turbopuffer.com/docs/schema) | done | Attribute:'v' with v:\[256\]f16 -> 200, dims 256 and dtype f16 taken from v |
| S94 | Default computed attribute embed_\<attribute> | [schema](https://turbopuffer.com/docs/schema) | done | Schema shows embed_t \[512\]f32; also an additional alias entry \$embed_t that the page does not mention |
| S95 | embed.attribute required when enabling on an existing attribute | [schema](https://turbopuffer.com/docs/schema) | done | Without it -> 400 'Embedding an existing field requires a target attribute'; with it -> 200 |
| S96 | embed.dims | [schema](https://turbopuffer.com/docs/schema) | done | Dims:128 -> embed_a is \[128\]; default 512; 77777 -> 400 |
| S97 | embed.dims must match the target attribute | [schema](https://turbopuffer.com/docs/schema) | done | Dims 128 with a \[512\] target -> 400 'must have type \[128\]f32' |
| S98 | embed.dtype | [schema](https://turbopuffer.com/docs/schema) | done | Dtype f16 -> embed_a \[128\]f16 |
| S99 | embed.dtype must match the target; inferred when unset | [schema](https://turbopuffer.com/docs/schema) | done | F32 with an f16 target -> 400; unset -> f16 taken from the target |
| S100 | Attribute names up to 128 characters | [schema](https://turbopuffer.com/docs/schema) | done | 128 ASCII -> 200, 129 -> 400; 64 'é' (128 bytes) -> 200, 65 -> 400. The limits page states '128 bytes', which is exactly what Reef applies |
| S101 | Attribute names cannot start with \$ | [schema](https://turbopuffer.com/docs/schema) | done | '\$x' -> 400 |
| S102 | Limits on attribute size and number of names (linked limits page) | [schema](https://turbopuffer.com/docs/schema) | done | String 8388608 -> 200, +1 -> 400; filterable value 4096 -> 200, 4097 -> 400, applied per array element; id plus 1023 attributes -> 200, id plus 1024 -> 400 |
| S103 | Sort by a filterable attribute | [schema](https://turbopuffer.com/docs/schema) | done | rank_by \[p,asc\] -> 200, sorted |
| S104 | A non-filterable attribute cannot be filtered | [schema](https://turbopuffer.com/docs/schema) | done | Eq -> 400 'n is not filterable' |
| S105 | A non-filterable attribute cannot be sorted by | [schema](https://turbopuffer.com/docs/schema) | partial | Reef sorts anyway; the page says the query cannot. Such a query would fail on the hosted service |
| S106 | A non-filterable attribute can be returned | [schema](https://turbopuffer.com/docs/schema) | done | include_attributes \[n\] -> n:'abc' |
| S107 | Consistent value types per attribute | [schema](https://turbopuffer.com/docs/schema) | done | Int attribute given 's' or 1.5 -> 400 'Expected int value' |
| S108 | Attribute named vector is inferred as a vector | [schema](https://turbopuffer.com/docs/schema) | done | Vector:\[1,0\] without schema -> \[2\]f32 with ann |
| S109 | Other vector columns must be declared | [schema](https://turbopuffer.com/docs/schema) | done | Undeclared vec2:\[0.5,2.5\] becomes \[\]float, not a vector |
| S110 | Vectors as a JSON array | [schema](https://turbopuffer.com/docs/schema) | done | \[1,0\] accepted; f16 and i8 likewise |
| S111 | Vectors as base64 little-endian float32 | [schema](https://turbopuffer.com/docs/schema) | done | 'AABAQAAAgEA=' -> \[3,4\]; bad base64 -> 400 |
| S112 | base64 always float32, also for f16 and i8 columns | [schema](https://turbopuffer.com/docs/schema) | done | The same string gives \[3,4\] in f16 and i8 columns; vector_encoding base64 returns the same float32 form |
| S113 | SDK encodes vectors as base64 | [schema](https://turbopuffer.com/docs/schema) | done | Captured the Python SDK 3.5.0 request: a NumPy 'vector' and an ann-declared \[2\]f16 list both leave as base64; Reef stores and ranks them. Other SDKs not run |
| S114 | Vector arrays do not accept base64 | [schema](https://turbopuffer.com/docs/schema) | partial | Reef accepts base64 per token vector as an addition |
| S115 | All vectors of an attribute have the same dimensions | [schema](https://turbopuffer.com/docs/schema) | done | 3 then 2 numbers -> 400 'Expected vector with 3 dimensions' |
| S116 | Up to 8 vector columns | [schema](https://turbopuffer.com/docs/schema) | done | 8 -> 200; 9 -> 400 'at most 8 vector attributes' |
| S117 | Vector columns cannot be added after creation | [schema](https://turbopuffer.com/docs/schema) | done | Adding by schema or by writing 'vector' -> 400 'must be configured at namespace creation' |
| S118 | Vector columns cannot be removed after creation | [schema](https://turbopuffer.com/docs/schema) | done | Drop on title_embedding -> 400 'Vector attributes cannot be dropped' |
| S119 | Multiple vector columns with own dimensions and type (page example) | [schema](https://turbopuffer.com/docs/schema) | done | Exact example -> 200; ANN on the \[2\]f16 column ranks correctly |
| S120 | Pricing: filterable attributes cost once per vector column | [schema](https://turbopuffer.com/docs/schema) | not applicable | Billing; probe: 1000-character attribute with two vector columns -> 1024 billable bytes, counted once |
| S121 | Get the schema: GET /v1/namespaces/:namespace/metadata, schema field | [schema](https://turbopuffer.com/docs/schema) | done | 200, every attribute with type and settings |
| S122 | Schema response shape: id {type}, vector {type, ann:{distance_metric}} | [schema](https://turbopuffer.com/docs/schema) | done | Matches the page; declared vector columns also show filterable:false |
| S123 | Schema response: full_text_search shows all 10 options | [schema](https://turbopuffer.com/docs/schema) | done | All 10 options with the page's values |
| S124 | Returned schema can be sent to a new namespace (export and re-upsert) | [schema](https://turbopuffer.com/docs/schema) | done | The metadata schema with vector, FTS and glob sent unchanged on a first write -> 200 and an equal schema |
| S125 | SDK ns.schema() and ns.update_schema() | [schema](https://turbopuffer.com/docs/schema) | done | Added row, SDK methods linked to this page: GET and POST /v1/namespaces/:ns/schema -> 200, glob switched on through update_schema |
| S126 | Change filterable in place | [schema](https://turbopuffer.com/docs/schema) | done | False->true on 60000 rows: 200 and the filter works at once; true->false: the filter gives 400 |
| S127 | Change full_text_search in place | [schema](https://turbopuffer.com/docs/schema) | done | True on an existing attribute -> 200, BM25 answers at once |
| S128 | Change regex in place | [schema](https://turbopuffer.com/docs/schema) | done | On -> filter works; off -> 400 's requires regex' |
| S129 | Change glob in place | [schema](https://turbopuffer.com/docs/schema) | done | On -> 200, IGlob finds the row |
| S130 | Change fuzzy in place | [schema](https://turbopuffer.com/docs/schema) | done | On -> 200, Fuzzy answers |
| S131 | Add embed in place | [schema](https://turbopuffer.com/docs/schema) | done | Embed with attribute v on existing a -> 200, shown in the schema |
| S132 | Remove embed in place | [schema](https://turbopuffer.com/docs/schema) | done | Embed:null -> 200, gone from the schema; the vector column embed_t stays |
| S133 | embed cannot be modified | [schema](https://turbopuffer.com/docs/schema) | done | Other model -> 400 'Cannot change an existing embedding configuration' |
| S134 | Write with only a schema | [schema](https://turbopuffer.com/docs/schema) | done | {schema:{...}} -> 200, rows_affected 0 |
| S135 | Schema-only write needs an existing namespace | [schema](https://turbopuffer.com/docs/schema) | done | On a missing namespace -> 404 |
| S136 | Other index settings cannot be changed | [schema](https://turbopuffer.com/docs/schema) | done | Turning on sparse_knn -> 400 'Cannot change sparse_knn on an existing attribute'; changing ann -> 400 |
| S137 | Attributes cannot be deleted in place | [schema](https://turbopuffer.com/docs/schema) | partial | Works although the page says it cannot, and rows_affected counts the documents that lost a value; drop is part of the official SDK, not an invention of Reef |
| S138 | Type change returns HTTP 400 | [schema](https://turbopuffer.com/docs/schema) | done | Num int->string -> 400 in both schema forms |
| S139 | Type change error text | [schema](https://turbopuffer.com/docs/schema) | partial | Other wording |
| S140 | HTTP 409 while a new index is built | [schema](https://turbopuffer.com/docs/schema) | partial | Reef scans and never returns 409; code that handles 409 needs no change |
| S141 | 409 message text | [schema](https://turbopuffer.com/docs/schema) | missing | The message does not exist because Reef answers instead |
| S142 | index status shows when the new index is ready | [schema](https://turbopuffer.com/docs/schema) | done | After an FTS change: updating with 60000 unindexed_rows, up-to-date after 10.9 s. The trigrams of regex, glob and fuzzy and the index of sparse vectors are reported the same way |
| S143 | FTS option change rebuilds in the background, queries keep the old settings | [schema](https://turbopuffer.com/docs/schema) | done | Now shown: stemming:true on 60000 rows; 'fox' finds nothing (old setting) with 200 for the whole time, and finds rows at the moment the status becomes up-to-date. 30,000 rows took about 8 s. |
| S144 | Pricing: 50% rate without billed indexes | [schema](https://turbopuffer.com/docs/schema) | not applicable | Billing; response bytes follow it for filterable:false: 508 against 1008 for 1000 characters |
| S145 | Pricing: rate multiplied by the number of indexes | [schema](https://turbopuffer.com/docs/schema) | not applicable | Billing; Reef's number differs: full_text_search only -> 508 (page: 100%), with filterable -> 1008 (page: 200%) |
| S146 | Pricing: regex, glob and fuzzy count as one index | [schema](https://turbopuffer.com/docs/schema) | not applicable | Billing; all three together 508, regex + filterable 1008 (page: 200%) |
| S147 | GET /v2/namespaces/:namespace/metadata | [metadata](https://turbopuffer.com/docs/metadata) | done | 200 with the documented fields |
| S148 | Requires the read role | [metadata](https://turbopuffer.com/docs/metadata) | done | Read key 200; write-only and list-only keys 403; unknown key 401 |
| S149 | Metadata of a missing namespace | [metadata](https://turbopuffer.com/docs/metadata) | done | 404 'Namespace nope not found'; SDK raises NotFoundError |
| S150 | Published metadata latency (p50 11 ms, p99 29 ms) | [metadata](https://turbopuffer.com/docs/metadata) | not applicable | Figure of the hosted service; Reef on localhost, 60000 rows: p50 1.8, p99 7.6 ms |
| S151 | Field schema | [metadata](https://turbopuffer.com/docs/metadata) | done | Object with every attribute |
| S152 | Field approx_logical_bytes | [metadata](https://turbopuffer.com/docs/metadata) | done | Integer, 16 for one small row. It is the sum of the logical sizes that the writes were billed: 615,700 for 100 documents with 1,536 f32 values |
| S153 | Field approx_row_count | [metadata](https://turbopuffer.com/docs/metadata) | done | 60000 after 60000 upserts |
| S154 | With disable_backpressure the two approx fields wait for indexing | [metadata](https://turbopuffer.com/docs/metadata) | done | Write with disable_backpressure:true -> count 20000 at once; Reef has no delay |
| S155 | Field created_at | [metadata](https://turbopuffer.com/docs/metadata) | done | ISO 8601 with Z, unchanged by later writes |
| S156 | Field last_write_at | [metadata](https://turbopuffer.com/docs/metadata) | done | Unchanged by a schema-only change; absent for a namespace that never had a write |
| S157 | Field updated_at | [metadata](https://turbopuffer.com/docs/metadata) | done | Moves with a schema change (04:57:11 to 04:57:12); not moved by a metadata PATCH |
| S158 | Field encryption, default {mode:'default'} | [metadata](https://turbopuffer.com/docs/metadata) | done | V2 returns {"mode":"default"}; Reef stores this unencrypted, the hosted default is server-side encryption |
| S159 | Field encryption, customer-managed | [metadata](https://turbopuffer.com/docs/metadata) | done | key_name k1 -> {mode:'customer-managed', key_name:'k1'} |
| S160 | GCP KMS key names | [metadata](https://turbopuffer.com/docs/metadata) | done | The example's key name, listed in REEF_KEYS_FILE, is accepted and returned exactly as documented. The key itself comes from that file, never from cloud KMS |
| S161 | AWS KMS key names | [metadata](https://turbopuffer.com/docs/metadata) | done | The example ARN, listed in REEF_KEYS_FILE, works the same way; an unlisted name -> 400 'Unconfigured local encryption key' |
| S162 | index.status updating / up-to-date | [metadata](https://turbopuffer.com/docs/metadata) | done | Both values seen around an FTS change on 60000 rows |
| S163 | index.unindexed_bytes, only while updating | [metadata](https://turbopuffer.com/docs/metadata) | done | 6705850 while updating; absent when up-to-date |
| S164 | index.unindexed_rows, only while updating | [metadata](https://turbopuffer.com/docs/metadata) | done | 60000 while updating; absent when up-to-date |
| S165 | Unindexed data is still searched | [metadata](https://turbopuffer.com/docs/metadata) | done | Queries during updating return the right rows |
| S166 | Field pinning, only when pinned | [metadata](https://turbopuffer.com/docs/metadata) | done | Absent, then {replicas:2,...}, absent after null |
| S167 | pinning.replicas | [metadata](https://turbopuffer.com/docs/metadata) | done | Replicas 2 shown as set |
| S168 | pinning.status.ready_replicas | [metadata](https://turbopuffer.com/docs/metadata) | partial | Counts read slots opened since the last write. An idle or freshly written pinned namespace shows 0, so a monitor would report an outage |
| S169 | pinning.status.replicas | [metadata](https://turbopuffer.com/docs/metadata) | partial | Not the steady number of running replicas |
| S170 | pinning.status.utilization | [metadata](https://turbopuffer.com/docs/metadata) | done | 0.0 idle, 1.0 with 4 clients; a momentary share of busy slots, not an average over time. One client on one replica reads 0.0 and 1.0 in turn, so a monitor should average many samples. |
| S171 | pinning.status.updated_at (SDK model only) | [metadata](https://turbopuffer.com/docs/metadata) | missing | Code that reads updated_at gets None instead of a time |
| S172 | branching.parent, only for branches | [metadata](https://turbopuffer.com/docs/metadata) | done | {parent:'m', depth:1} on the branch, absent on the parent; depth is an additional field |
| S173 | sharding.num_shards, only for sharded namespaces | [metadata](https://turbopuffer.com/docs/metadata) | done | num_shards 4 -> {num_shards:4}; absent otherwise |
| S174 | read_only, omitted when false | [metadata](https://turbopuffer.com/docs/metadata) | done | True after PATCH, absent after false |
| S175 | Old field names in the page example (approx_size_bytes, approx_num_rows, encryption.sse) | [metadata](https://turbopuffer.com/docs/metadata) | done | GET /v1 metadata returns these names (sse false); v2 returns the names of the field list |
| S176 | SDK ns.metadata() | [metadata](https://turbopuffer.com/docs/metadata) | done | Python SDK 3.5.0 parses schema, index, pinning, encryption and times |
| S177 | Billed as a query with zero rows | [metadata](https://turbopuffer.com/docs/metadata) | not applicable | Billing |
| S178 | PATCH /v1/namespaces/:namespace/metadata | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | {read_only:true} -> 200; missing namespace -> 404; /v2 -> 405; empty or unknown body -> 400 |
| S179 | Requires the write role | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | Write key 200, read key 403 |
| S180 | pinning object | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | {pinning:{replicas:2}} -> 200, shown in the metadata |
| S181 | pinning.replicas optional, default 1 | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | {pinning:{}} -> replicas 1 |
| S182 | pinning: true | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | 200, replicas 1 |
| S183 | pinning: null removes it | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | 200, pinning absent afterwards |
| S184 | Each replica on its own node, more read throughput | [update-metadata](https://turbopuffer.com/docs/update-metadata) | partial | Replicas are 1 to 8 read slots in one Python process, not nodes. They help vector queries up to the CPU limit, not document scans |
| S185 | read_only: true rejects document writes | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | Upsert -> 400 '💔 Writes not permitted. This namespace is read-only.' |
| S186 | read_only: true rejects schema writes | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | Schema-only write -> 400, same message |
| S187 | read_only: false allows writes again | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | 200, next upsert 200 |
| S188 | Metadata updates remain available while read-only | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | Pinning set while read_only true -> 200 |
| S189 | Writes in progress may still commit | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | PATCH sent during a 60000-row write: both 200, 60000 rows present, next write 400 |
| S190 | Copies inherit read_only | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | copy_from_namespace of a read-only source -> read_only true |
| S191 | Branches inherit read_only | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | branch_from_namespace -> read_only true |
| S192 | read_only of a copy changes independently | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | Branch set to false, source stays true |
| S193 | Response is the updated metadata | [update-metadata](https://turbopuffer.com/docs/update-metadata) | partial | A key that may write but not read gets only the settings it sent; pinning.status is left out for everyone |
| S194 | Response encryption in v1 form, default {sse:true} | [update-metadata](https://turbopuffer.com/docs/update-metadata) | partial | Reports false because Reef does not encrypt by default |
| S195 | Response encryption in v1 form, CMEK {cmek:{key_name}} | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | PATCH -> {cmek:{key_name:'k1'}} |
| S196 | v1 encryption form also on GET /v1/.../metadata | [update-metadata](https://turbopuffer.com/docs/update-metadata) | partial | GET /v1 mixes both formats; the page describes the v1 format only for PATCH, so this is an inference |
| S197 | SDK ns.update_metadata(read_only / pinning) | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | Pinning {'replicas':2} and None, read_only False work with SDK 3.5.0 |
| S198 | Billed as a query with zero rows | [update-metadata](https://turbopuffer.com/docs/update-metadata) | not applicable | Billing |
| S199 | GET /v1/namespaces | [namespaces](https://turbopuffer.com/docs/namespaces) | done | 200 {namespaces:\[{id}\],next_cursor} |
| S200 | Requires the list role | [namespaces](https://turbopuffer.com/docs/namespaces) | done | List key -> 200 |
| S201 | The read role does not include list | [namespaces](https://turbopuffer.com/docs/namespaces) | done | Read key -> 403 'List permission required' |
| S202 | cursor parameter | [namespaces](https://turbopuffer.com/docs/namespaces) | done | Cursor continues with products-2, products-3; bad cursor -> 400 |
| S203 | prefix parameter | [namespaces](https://turbopuffer.com/docs/namespaces) | done | prefix=products- -> 5 names; no match -> empty array |
| S204 | page_size, default 100 | [namespaces](https://turbopuffer.com/docs/namespaces) | done | 105 namespaces -> 100 returned with a cursor |
| S205 | page_size range 1 to 1000 | [namespaces](https://turbopuffer.com/docs/namespaces) | done | 1000 -> 200; 0 and 1001 -> 400 'page_size out of range' |
| S206 | Field namespaces\[\].id | [namespaces](https://turbopuffer.com/docs/namespaces) | done | \[{"id":"products-0"},...\] |
| S207 | Field next_cursor (base64 of the last name in the example) | [namespaces](https://turbopuffer.com/docs/namespaces) | done | 'cHJvZHVjdHMtMQ==' = products-1 |
| S208 | next_cursor only present when more remain | [namespaces](https://turbopuffer.com/docs/namespaces) | partial | Null instead of absent; the SDK stops correctly |
| S209 | SDK iterates all pages | [namespaces](https://turbopuffer.com/docs/namespaces) | done | page_size=2 yields all 5 products |
| S210 | Published list latency (p50 32 ms, p99 66 ms) | [namespaces](https://turbopuffer.com/docs/namespaces) | not applicable | Figure of the hosted service; Reef on localhost p50 1.5, p99 6.5 ms |
| S211 | Listing is not billed | [namespaces](https://turbopuffer.com/docs/namespaces) | not applicable | Billing |
| S212 | DELETE /v2/namespaces/:namespace | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | 200; metadata and query then 404 |
| S213 | Requires the write role | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | Write key 200, read key 403 |
| S214 | Name can be reused after 200 | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | Write with a:5 after a was a string -> 200 |
| S215 | Path parameter namespace | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | 'bad name' -> 400 'Invalid namespace name' |
| S216 | Response status OK | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | {"status":"OK"}; the older /v1 route answers 'ok' |
| S217 | 404 for a namespace that does not exist | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | 404, and the SDK raises NotFoundError |
| S218 | 404 text: namespace '\<name>' was not found | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | The same text on delete. Other routes say 'Namespace \<name> not found' |
| S219 | SDK ns.delete_all() | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | NamespaceDeleteAllResponse(status='OK') |
| S220 | Delete is not billed, storage billing stops | [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | not applicable | Billing |
| S221 | GET /v1/namespaces/:namespace/hint_cache_warm | [warm-cache](https://turbopuffer.com/docs/warm-cache) | done | 202; missing namespace -> 404; POST -> 405 |
| S222 | Requires the read or the write role | [warm-cache](https://turbopuffer.com/docs/warm-cache) | done | Read 202, write 202, list-only 403 |
| S223 | 202 without waiting for the cache | [warm-cache](https://turbopuffer.com/docs/warm-cache) | done | 60000 rows: p50 1.5 ms, warming runs in the background (reef_warm_runs_total 2) |
| S224 | The hint gives later queries warm latency | [warm-cache](https://turbopuffer.com/docs/warm-cache) | done | First ANN query on 40000x128 vectors, two pairs: 444 and 435 ms without hint, 123 and 216 ms after it (busy machine). A second run: 490 and 451 ms without, 49 and 128 ms with the hint. |
| S225 | Field status ACCEPTED | [warm-cache](https://turbopuffer.com/docs/warm-cache) | done | "status":"ACCEPTED" |
| S226 | Field message: started or already warming | [warm-cache](https://turbopuffer.com/docs/warm-cache) | partial | The documented text is right, but the message never says that warming was already running |
| S227 | SDK ns.hint_cache_warm() | [warm-cache](https://turbopuffer.com/docs/warm-cache) | done | NamespaceHintCacheWarmResponse(status='ACCEPTED', message='cache warm hint accepted') |
| S228 | Published hint latency (p50 1 ms, p99 2 ms) | [warm-cache](https://turbopuffer.com/docs/warm-cache) | not applicable | Figure of the hosted service; Reef on localhost p50 1.5, p99 11.2 ms |
| S229 | Billing of the hint | [warm-cache](https://turbopuffer.com/docs/warm-cache) | not applicable | Billing |
| S230 | Pin an existing namespace through the metadata API | [pinning](https://turbopuffer.com/docs/pinning) | done | PATCH {pinning:{replicas:2}} -> 200 |
| S231 | pinning: true gives 1 replica | [pinning](https://turbopuffer.com/docs/pinning) | done | Metadata shows replicas 1 |
| S232 | pinning: null unpins | [pinning](https://turbopuffer.com/docs/pinning) | done | Pinning absent from the metadata |
| S233 | pinning: false unpins (C# example) | [pinning](https://turbopuffer.com/docs/pinning) | done | {pinning:false} -> 200, pinning absent |
| S234 | Inspect the setting with GET /v2/.../metadata | [pinning](https://turbopuffer.com/docs/pinning) | done | {replicas:2,status:{ready_replicas:2,replicas:2,utilization:0.0}} |
| S235 | Example: enable with 2 replicas | [pinning](https://turbopuffer.com/docs/pinning) | done | Example body and SDK -> replicas 2 |
| S236 | Example: disable | [pinning](https://turbopuffer.com/docs/pinning) | done | {pinning:null} and SDK pinning=None -> removed |
| S237 | Up to 256 pinned namespaces (linked limits page) | [pinning](https://turbopuffer.com/docs/pinning) | done | 256 pins -> 200, the 257th -> 400 'At most 256 namespaces can be pinned' |
| S238 | Pinning loads the namespace and keeps it hot | [pinning](https://turbopuffer.com/docs/pinning) | partial | Pinning does not warm by itself. ready_replicas stays 0, also after two warm hints; a query raises it, and the next write sets it back to 0. The hint does make the first query faster (S224) |
| S239 | Reserved compute and NVMe cache for one namespace | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Needs a fleet of nodes; Reef keeps 1 to 8 read slots in its one process |
| S240 | Multi-tenant default, smart caching across tenants | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Hosted architecture |
| S241 | Queries keep working while pinning takes effect | [pinning](https://turbopuffer.com/docs/pinning) | done | First query after PATCH -> 200 |
| S242 | Pinning does not change durability | [pinning](https://turbopuffer.com/docs/pinning) | done | Only a row in the settings table changes; reads and row count are the same after pinning |
| S243 | Pinning is not carried over by copy_from_namespace | [pinning](https://turbopuffer.com/docs/pinning) | done | Copy of the pinned namespace: no pinning |
| S244 | Pinning is not carried over by branch_from_namespace | [pinning](https://turbopuffer.com/docs/pinning) | done | Branch of the pinned namespace: no pinning |
| S245 | Pinning a sharded namespace, replicas per shard | [pinning](https://turbopuffer.com/docs/pinning) | partial | The 2 slots serve the whole namespace, not each shard |
| S246 | Replicas load-balance reads, throughput grows linearly | [pinning](https://turbopuffer.com/docs/pinning) | partial | One Python process: vector queries gain up to the CPU limit, not linearly; document scans gain nothing |
| S247 | 100 to 1000 QPS per replica | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Capacity of the hosted nodes; Reef gave 1 to 14 QPS here on a busy 4-core machine |
| S248 | Monitor pinning.status.utilization | [pinning](https://turbopuffer.com/docs/pinning) | done | Rises to 1.0 under load, 0.0 idle |
| S249 | HTTP 429 when the capacity is exceeded | [pinning](https://turbopuffer.com/docs/pinning) | done | 40 clients on 1 replica -> 10 x 200 and 224 x 429 with retry-after: 1; text 'Server query concurrency limit reached'. |
| S250 | Failover to a new replica after a hardware failure | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Needs several machines |
| S251 | No autoscaling of replicas | [pinning](https://turbopuffer.com/docs/pinning) | done | Replicas stay at 1 under full load |
| S252 | BYOC pinning | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | BYOC only |
| S253 | Limited pinning capacity in gcp-us-central1 | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Regions of the hosted service |
| S254 | Published 100B vector search latency | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Figure of the hosted service |
| S255 | GB-hour pricing, no per-query charge | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Billing |
| S256 | Billing floor of 128 GB and 10 minutes | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Billing |
| S257 | ann left out on \[\]\[N\]f32: late interaction is opt-in (SDK: 'Opt in ... Defaults to false') | [schema](https://turbopuffer.com/docs/schema) | partial | Schema '\[\]\[2\]f32' or {type:'\[\]\[2\]f32'} without ann -> 200, also through SDK 3.5.0; the schema then shows ann {distance_metric, late_interaction:true} and ANN is answered. Writing the default out as ann {late_interaction:false} -> 400 'Vector array indexing requires ann.late_interaction=true'; ann:true -> 400; ann:false is accepted. Related to S46, S50 and K54. |
| S258 | Settings combine: filterable:true together with full_text_search, regex, glob or fuzzy | [schema](https://turbopuffer.com/docs/schema) | done | Each of the four with filterable:true: metadata shows filterable true, and both Eq and the setting's own search or filter return the right id. All four settings plus filterable on one attribute also work |
| S259 | filterable:false skips only the filter index, other indexes still work | [schema](https://turbopuffer.com/docs/schema) | done | {filterable:false, full_text_search, regex, glob, fuzzy: true}: BM25, Regex, Glob and Fuzzy each return id 1; Eq -> 400 't is not filterable'. Same item as F112 on the filtering page |
| S260 | Index settings given as false (regex, glob, fuzzy, full_text_search) | [schema](https://turbopuffer.com/docs/schema) | done | Each with false on a new attribute -> 200 and filterable is true; switching one on and then sending false -> 200 and it is off; full_text_search:false -> BM25 gives 400 't must have full_text_search enabled' |
| S261 | ascii_folding is applied after stemming and stopword removal | [schema](https://turbopuffer.com/docs/schema) | done | Stopwords: French 'même' with remove_stopwords and ascii_folding is not found by 'meme', without remove_stopwords it is. Stemming: French 'généralité', 'sécurité' and 'célébrité' are found by 'general', 'secur' and 'celebr', which is only possible if the stem is taken before folding (folding first would give 'generalit'). Rare letters: see T137 |
| S262 | max_token_length is counted in bytes | [schema](https://turbopuffer.com/docs/schema) | done | Default 39: a token of 20 'é' (40 bytes) is dropped; 19 'é' (38 bytes) and 39 one-byte letters are found |
| S263 | bytes supports no indexing of any kind | [schema](https://turbopuffer.com/docs/schema) | done | Bytes with filterable, full_text_search, regex, glob, fuzzy, sparse_knn, ann or embed -> 400 each |
| S264 | Type is inferred from the first occurrence, also inside one batch | [schema](https://turbopuffer.com/docs/schema) | done | Batch {id:3,e:1},{id:4,e:'s'} -> 400 'Invalid value for e: Expected int value'; the reverse order -> 'Expected string value'; a leading null is skipped |
| S265 | Declare a new attribute on an existing namespace with a schema-only write | [schema](https://turbopuffer.com/docs/schema) | done | {schema:{n:'uuid'}} -> 200, rows_affected 0, metadata shows n uuid; the same through SDK write(schema=...) with datetime; a new vector attribute is refused (S117) |
| S266 | Base64 vectors in column form (as C# Columns.SetVectorColumn sends them, SDK encoding table) | [schema](https://turbopuffer.com/docs/schema) | done | Upsert_columns with a list of 20,000 base64 strings of 128 float32 -> 200, ANN returns the queried id with \$dist 0 and the stored values equal the input; Python SDK column write with a NumPy matrix also works. The C# SDK itself was not run |
| S267 | prefix also returns the namespace whose name equals the prefix | [namespaces](https://turbopuffer.com/docs/namespaces) | done | With foo, foo-bar, foobar, fo and Foo present, prefix=foo -> foo, foo-bar, foobar over HTTP and through the SDK |
| S268 | read_only also rejects patches, deletes and filter deletes, while queries go on | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | With read_only true: patch_rows, patch_columns, upsert_columns, deletes, delete_by_filter, patch_by_filter and schema -> 400 'Writes not permitted. This namespace is read-only.', also when nothing would match; query 200, warm hint 202. Deleting the whole namespace is still allowed (200); the page does not say |
| S269 | read_only and pinning in one PATCH | [update-metadata](https://turbopuffer.com/docs/update-metadata) | done | {read_only:false, pinning:true} -> 200, metadata shows replicas 1 and no read_only; {read_only:true, pinning:null} -> 200, the reverse; SDK update_metadata with both works |
| S270 | Path parameter namespace of the warm hint | [warm-cache](https://turbopuffer.com/docs/warm-cache) | done | 'bad name' and a name of 129 characters -> 400 'Invalid namespace name'; missing namespace -> 404 'Namespace nope not found' |
| S271 | When to pin: over 16 GB and 10 QPS, setup usually under 30 minutes | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Advice and a timing of the hosted service. In Reef a PATCH takes effect at once |
| S272 | Size of a sharded namespace for the price of pinning | [pinning](https://turbopuffer.com/docs/pinning) | not applicable | Billing |

<a id="d-rows"></a>

## Embedding, reranking, export, branching, backups

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| D1 | POST /v2/namespaces/:ns with branch_from_namespace (string) | [branching](https://turbopuffer.com/docs/branching) | done | B1 {branch_from_namespace:"bs"} -> 200 {"message":"namespace branch successful","rows_affected":0,...}; unknown source -> 404, non-empty destination -> 400 |
| D2 | SDK ns.branch_from(source_namespace=...) (object form) | [branching](https://turbopuffer.com/docs/branching) | done | Page's Python example run with SDK 3.5.0 (region= removed): branch shows 1,2,3, source 1,2; raw object form -> 200 |
| D3 | Constant-time creation regardless of size | [branching](https://turbopuffer.com/docs/branching) | partial | Time grows with the number of rows, because a reference per document is written. 38, 81 and 879 ms for 400, 4,000 and 40,000 rows. |
| D4 | Branch latency p50 440 / p90 557 / p99 1034 ms | [branching](https://turbopuffer.com/docs/branching) | not applicable | Hosted performance figure, not an API contract |
| D5 | Copy-on-write: storage shared with source | [branching](https://turbopuffer.com/docs/branching) | partial | Bodies are shared, but 430 to 659 bytes per row are written at once (id, a string of 60 to 200 characters, an int), against 791 to 907 for a full copy |
| D6 | Fully independent: writes on branch or source do not affect the other | [branching](https://turbopuffer.com/docs/branching) | done | Upsert 3 in b1; upsert 9 and delete 1 in bs -> bs \[2,9\], b1 \[1,2,3\], b2 \[1,2\]; BM25 for 'new' finds id 3 only in b1 |
| D7 | Branch from a branch (multi-level) | [branching](https://turbopuffer.com/docs/branching) | done | B2 branch_from b1 -> 200, rows 1,2; metadata carries branching {parent,depth} |
| D8 | Unlimited child branches per namespace | [branching](https://turbopuffer.com/docs/branching) | done | Tested to 1,000 |
| D9 | Unlimited branch chain length | [branching](https://turbopuffer.com/docs/branching) | done | Tested to 500 |
| D10 | Branch inherits read_only | [branching](https://turbopuffer.com/docs/branching) | done | PATCH /v1/namespaces/rs/metadata read_only true, branch -> metadata read_only:true; write -> 400 'Writes not permitted. This namespace is read-only.' |
| D11 | read_only can be changed independently on the branch | [branching](https://turbopuffer.com/docs/branching) | done | PATCH branch read_only false -> write 200; source still read_only:true |
| D12 | Pinning is not inherited; branch starts unpinned | [branching](https://turbopuffer.com/docs/branching) | done | Source metadata pinning {replicas:1}; branch metadata has no pinning field |
| D13 | Pricing: \$0.032 per branch, logical-byte storage billing | [branching](https://turbopuffer.com/docs/branching) | not applicable | Billing |
| D14 | Use copy, not branch, to re-encrypt with another key | [branching](https://turbopuffer.com/docs/branching) | done | Branch + encryption k2 -> 400 'Copy or branch must be a standalone operation'; plain branch keeps k1; copy with k2 -> 200 |
| D15 | Snapshot use: branch keeps the state at creation | [branching](https://turbopuffer.com/docs/branching) | done | Re-probed on small data: b2 keeps rows 1,2 after the source changed and was deleted. First mapper: 25,000 rows unchanged |
| D16 | Deleting a branch leaves the source | [branching](https://turbopuffer.com/docs/branching) | done | DELETE /v2/namespaces/b1 -> 200 {"status":"OK"}; source \[2,9\], its child branches b2 and b4 unchanged |
| D17 | Deleting the source leaves branches | [branching](https://turbopuffer.com/docs/branching) | done | DELETE bs -> 200, bs query -> 404, b2 still \[1,2\] |
| D18 | copy_from_namespace (server-side copy) | [backups](https://turbopuffer.com/docs/backups) | done | C1 {copy_from_namespace:"c0"} -> 200 'namespace cloned successfully', rows_affected 2; object form same |
| D19 | copy_from_namespace.source_region | [backups](https://turbopuffer.com/docs/backups) | partial | Refused unless the operator sets REEF_REGION to exactly that name |
| D20 | Copy across regions and cloud providers | [backups](https://turbopuffer.com/docs/backups) | not applicable | One instance has one region; no copy between two Reef servers |
| D21 | copy_from_namespace.source_api_key (other organization) | [backups](https://turbopuffer.com/docs/backups) | partial | Only keys of the same server; no copy from another server or organization |
| D22 | Full data isolation of a copy | [backups](https://turbopuffer.com/docs/backups) | done | Isolated logically, but in the same SQLite file, so it does not protect against loss of that file |
| D23 | Copies are fully writable namespaces | [backups](https://turbopuffer.com/docs/backups) | done | delete_by_filter on c1 -> 200, rows_deleted 1 |
| D24 | Copy throughput 72 MB/s same region, 50 MB/s cross-region | [backups](https://turbopuffer.com/docs/backups) | not applicable | Hosted performance figure |
| D25 | Billing: up to 75% write discount, returned bytes for cross-region | [backups](https://turbopuffer.com/docs/backups) | not applicable | Billing |
| D26 | encryption parameter on a copy (customer-managed key) | [backups](https://turbopuffer.com/docs/backups) | partial | Keys come from the local file REEF_KEYS_FILE; no cloud KMS |
| D27 | encryption is mandatory when the source has CMEK | [backups](https://turbopuffer.com/docs/backups) | done | The cross-region case does not exist on one instance. A copy that leaves encryption out inherits the key of the source, as the write page says; the backups page calls the field mandatory. |
| D28 | List namespaces by prefix with pagination (SDK namespaces(prefix=...)) | [backups](https://turbopuffer.com/docs/backups) | done | GET /v1/namespaces?prefix=c&page_size=2 -> {namespaces:\[{id:c0},{id:c1}\],next_cursor}; SDK iteration found both fts- namespaces |
| D29 | SDK copy_from(source_namespace, source_region) in the scheduled backup script | [backups](https://turbopuffer.com/docs/backups) | done | Needs REEF_REGION; region= of the client removed |
| D30 | Retention step: SDK delete_all of old backups | [backups](https://turbopuffer.com/docs/backups) | done | 'Deleting: backup-old-1000000000' |
| D31 | Recovery script: copy a backup to a new name | [backups](https://turbopuffer.com/docs/backups) | done | Region name has to be the local one |
| D32 | No automated backups are offered | [backups](https://turbopuffer.com/docs/backups) | not applicable | Reef has a separate local backup module, outside the HTTP API |
| D33 | order_by \["id","asc"\] | [export](https://turbopuffer.com/docs/export) | done | 15,000 rows in ID order over 2 pages |
| D34 | filters \["id","Gt",last_id\] paging | [export](https://turbopuffer.com/docs/export) | done | 2 pages, 15,000 distinct rows; page's SDK loop also ran on 10,000 rows (full page, then an empty one) |
| D35 | limit up to 10,000 documents per page | [export](https://turbopuffer.com/docs/export) | done | Limit 10000 -> 200; 10001 -> 400 'limit must be an integer from 1 to 10000' |
| D36 | Stop when a page returns fewer than limit | [export](https://turbopuffer.com/docs/export) | done | Second page returned 5,000 of 10,000 |
| D37 | include_attributes: true returns all attributes | [export](https://turbopuffer.com/docs/export) | done | Rows carry t; in an embedded namespace id, text, embed_text |
| D38 | Default without include_attributes: only id | [export](https://turbopuffer.com/docs/export) | done | {order_by,limit:1} -> {"rows":\[{"id":10}\]} |
| D39 | Export requires a key with the read role | [export](https://turbopuffer.com/docs/export) | done | Roles are defined in a local file (REEF_ACCESS_FILE) |
| D40 | Each page is billed as a query | [export](https://turbopuffer.com/docs/export) | not applicable | Billing |
| D41 | Branch instead of export to duplicate a namespace | [export](https://turbopuffer.com/docs/export) | done | Not instant for any size; see the constant-time row |
| D42 | Keep an isolated backup with copy_from_namespace | [export](https://turbopuffer.com/docs/export) | done | Same SQLite file |
| D43 | Copy to another region, cloud or organization | [export](https://turbopuffer.com/docs/export) | not applicable | See the backups rows for source_region and source_api_key |
| D44 | Copy, then delete_by_filter on the copy | [export](https://turbopuffer.com/docs/export) | done | C1 {delete_by_filter:\[n,Lt,2\]} -> 200 rows_deleted 1; c1 \[2\], c0 \[1,2\] |
| D45 | copy_from_namespace with a new encryption | [export](https://turbopuffer.com/docs/export) | done | Local keys only |
| D46 | copy_from_namespace with a new sharding | [export](https://turbopuffer.com/docs/export) | done | Sharding {num_shards:4} -> 200; metadata {num_shards:4}; rows present |
| D47 | Concurrent write: new document appears only if its ID sorts after the last page | [export](https://turbopuffer.com/docs/export) | done | Between pages: id 11 not seen, id 999999 seen |
| D48 | Concurrent delete: disappears only if not yet exported | [export](https://turbopuffer.com/docs/export) | done | Deleted id 30002 (unread) not seen; id 12 (already read) seen |
| D49 | Changes to already exported documents are missed | [export](https://turbopuffer.com/docs/export) | done | Id 10 changed after page 1; export holds the old value |
| D50 | Consistent snapshot: branch, export the branch, delete it | [export](https://turbopuffer.com/docs/export) | done | First mapper: branch export of 25,000 rows with old values, DELETE branch -> 200. Its parts (snapshot, paging, delete) re-probed here |
| D51 | Attribute type cannot be changed in place | [export](https://turbopuffer.com/docs/export) | done | Message wording differs from the one on the schema page |
| D52 | Attribute cannot be deleted in place | [export](https://turbopuffer.com/docs/export) | done | Schema {s:null} -> 400 'Invalid schema settings for s' |
| D53 | Most index settings cannot be changed in place | [export](https://turbopuffer.com/docs/export) | done | Other settings belong to the schema area |
| D54 | Upsert into a new namespace that sets the new schema on its first write | [export](https://turbopuffer.com/docs/export) | done | S2 {upsert_rows,schema:{num:{type:string,full_text_search:true}}} -> 200 |
| D55 | schema embed: "\<model>" (string form) | [embedding](https://turbopuffer.com/docs/embedding) | partial | No model out of the box except the lexical local/hash-v1. Each registered model can have its own address and token |
| D56 | embed.model (object form) | [embedding](https://turbopuffer.com/docs/embedding) | done | Embed {model,dims:1024} -> 200 (configured server) |
| D57 | embed.dims | [embedding](https://turbopuffer.com/docs/embedding) | done | Every documented size of all 26 models -> 200 for f16 and f32, embedding query on each -> 200 (configured server). A provider that ignores dimensions works with "truncate": true in the entry of the model |
| D58 | embed.dtype, the choice among a model's data types | [embedding](https://turbopuffer.com/docs/embedding) | partial | I8 refused |
| D59 | embed.attribute naming a new vector attribute | [embedding](https://turbopuffer.com/docs/embedding) | done | The write that creates the namespace also creates the vector attribute, with the requested dimensions and type or the defaults of the model. An existing namespace gets 400 |
| D60 | embed.attribute naming an existing vector attribute | [embedding](https://turbopuffer.com/docs/embedding) | done | Schema-only write {model,attribute:vector} on text plus a 1024 vector -> 200, dims inferred, rows_affected 0 |
| D61 | Default target attribute embed_\<attribute> | [embedding](https://turbopuffer.com/docs/embedding) | done | Schema also lists \$embed_text; that is the name the SDK's own docstring uses, not the page |
| D62 | Vectors generated on upsert_rows | [embedding](https://turbopuffer.com/docs/embedding) | done | Provider got both texts, rows searchable |
| D63 | Vectors generated on upsert_columns | [embedding](https://turbopuffer.com/docs/embedding) | done | upsert_columns {id,text} -> 200, embedding_tokens 2 |
| D64 | Later writes need neither schema nor embed_text | [embedding](https://turbopuffer.com/docs/embedding) | done | Upsert {id:7,8} without schema -> 200, embedded |
| D65 | rank_by \[attr,"ANN",\["Embed",text\]\] | [embedding](https://turbopuffer.com/docs/embedding) | done | \[text,ANN,\[Embed,'sleeping cat'\]\] -> 'A cat sleeping...' first, \$dist 0.499, next 0.997 |
| D66 | rank_by \[attr,"kNN",\["Embed",text\]\] | [embedding](https://turbopuffer.com/docs/embedding) | done | With filter id Gt 0 -> 200 |
| D67 | Embed option {model} on a vector attribute (query-only embedding) | [embedding](https://turbopuffer.com/docs/embedding) | done | Model must be configured by the operator. A model with longer vectors than the column needs "truncate": true |
| D68 | Generated vector can be read and exported | [embedding](https://turbopuffer.com/docs/embedding) | done | include_attributes true -> embed_text with 1024 numbers |
| D69 | Source text is always stored with the vector | [embedding](https://turbopuffer.com/docs/embedding) | done | Row returns text and embed_text |
| D70 | performance.embedding_tokens in write responses | [embedding](https://turbopuffer.com/docs/embedding) | partial | Counts only texts actually sent; repeated or remembered texts count 0 |
| D71 | performance.embedding_tokens in query responses | [embedding](https://turbopuffer.com/docs/embedding) | partial | Same cache effect |
| D72 | performance.embedding_ms in write responses | [embedding](https://turbopuffer.com/docs/embedding) | done | "embedding_ms":45 |
| D73 | performance.embedding_ms in query responses | [embedding](https://turbopuffer.com/docs/embedding) | done | "embedding_ms":43 |
| D74 | Conditional upsert still embeds a skipped row | [embedding](https://turbopuffer.com/docs/embedding) | done | rows_upserted 0, embedding_tokens 3, 1 provider call |
| D75 | Supplying the vector avoids embedding in a conditional upsert | [embedding](https://turbopuffer.com/docs/embedding) | done | Same with embed_text: 0 provider calls, no embedding fields |
| D76 | patch_rows on an embedded attribute -> 400 | [embedding](https://turbopuffer.com/docs/embedding) | partial | Status equal; the text is "cannot patch embedding source 'text': upsert the whole row so that it is embedded again", not the documented 'patching embedded attributes is currently unsupported' |
| D77 | patch_columns on an embedded attribute -> 400 | [embedding](https://turbopuffer.com/docs/embedding) | partial | Message text differs |
| D78 | patch_by_filter on an embedded attribute -> 400 | [embedding](https://turbopuffer.com/docs/embedding) | partial | Message text differs |
| D79 | Other non-vector attributes can be patched | [embedding](https://turbopuffer.com/docs/embedding) | done | patch_rows {id:1,category:z} -> 200 rows_patched 1 |
| D80 | Full upsert without vector re-embeds from the new text | [embedding](https://turbopuffer.com/docs/embedding) | done | First mapper: provider got the new text. Not repeated by me; upserts without a vector always went to the provider or its cache |
| D81 | Null source without vector fails, with vector succeeds | [embedding](https://turbopuffer.com/docs/embedding) | done | Text null -> 400 'Provide nonempty text or supply a vector'; with embed_text -> 200 |
| D82 | Empty source without vector fails, with vector succeeds | [embedding](https://turbopuffer.com/docs/embedding) | done | Text "" -> 400; with embed_text -> 200 |
| D83 | Changing embed to another model affects only later writes | [embedding](https://turbopuffer.com/docs/embedding) | done | embed: null, then another model on the same target: earlier vectors stay, later writes use the new model. A direct change gives 400 'Cannot change an existing embedding configuration', as the schema page describes |
| D84 | Setting embed does not re-embed existing documents | [embedding](https://turbopuffer.com/docs/embedding) | done | Enabling embed on existing text plus vector -> 200, rows_affected 0, 0 provider calls |
| D85 | Multimodal source stored as base64 string | [embedding](https://turbopuffer.com/docs/embedding) | done | The string goes to the endpoint as plain text; the page marks multimodal as work in progress, 'coming soon' |
| D86 | Contextual models that chunk are not supported | [embedding](https://turbopuffer.com/docs/embedding) | done | Same limitation |
| D87 | Rate limit 1024 requests/minute per model and organization | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | Hosted quota; the user's own provider limits apply |
| D88 | Rate limit 2M tokens/minute per model and organization | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | As above |
| D89 | HTTP 429 when the model provider limits the rate | [embedding](https://turbopuffer.com/docs/embedding) | partial | Message text differs from "We've been rate limited by our model provider, try again soon..." |
| D90 | HTTP 429 "You've reached your rate limit for this model" | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | Hosted quota |
| D91 | Retry-After header on 429 | [embedding](https://turbopuffer.com/docs/embedding) | done | Provider sent Retry-After: 7 -> response retry-after: 7, for writes, queries and reranking |
| D92 | A rate-limited request is refused in full | [embedding](https://turbopuffer.com/docs/embedding) | done | Two-row write with one limited text -> 429; query for both ids -> no rows |
| D93 | Region and inference location per model, BAA | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | Hosted multi-region property |
| D94 | Model baai/bge-m3 (1024) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; tested with a stand-in provider |
| D95 | Model google/embeddinggemma-2 (128, 256, 512, 768 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D96 | Model nvidia/nemotron-3-embed-1b (512, 1024, 2048 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D97 | Model nvidia/nemotron-3-embed-8b (512, 1024, 2048, 4096 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D98 | Model nvidia/nemotron-3.5-embed-1b (512, 1024, 2048 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D99 | Model nvidia/nemotron-3.5-embed-8b (512, 1024, 2048, 4096 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D100 | Model qwen/qwen3-embedding-0p6b (256, 384, 512, 768, 1024 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D101 | Model qwen/qwen3-embedding-4b (512, 1024 default, 1536, 2048, 2560) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D102 | Model qwen/qwen3-embedding-8b (512, 1024 default, 1536, 2048, 3072, 4096) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D103 | Model voyage/voyage-4-nano (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D104 | Model zeroentropy/zembed-1 (40 to 2560, 1280 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D105 | Model cohere/embed-v4.0 (256, 512, 1024, 1536 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint in the OpenAI request format |
| D106 | Model google/gemini-embedding-2 (768, 1536 default, 3072) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint in the OpenAI request format |
| D107 | Model openai/text-embedding-3-large (256 to 3072 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint and an alias for the upstream name |
| D108 | Model openai/text-embedding-3-small (256, 512, 768, 1024, 1536 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint and an alias for the upstream name |
| D109 | Model openai/text-embedding-ada-002 (1536) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint. Reef always sends the dimensions field and has no setting to leave it out; from memory, not tested, OpenAI refuses that field for this model |
| D110 | Model voyage/voyage-4 (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D111 | Model voyage/voyage-4-large (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D112 | Model voyage/voyage-4-lite (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D113 | Model voyage/voyage-code-3 (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D114 | Model voyage/voyage-code-4 (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D115 | Deprecated model google/gemini-embedding-001 (768, 1536 default, 3072) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D116 | Deprecated model google/text-embedding-005 (256, 512, 768 default) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint |
| D117 | Deprecated model voyage/voyage-3-large (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D118 | Deprecated model voyage/voyage-3.5 (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D119 | Deprecated model voyage/voyage-3.5-lite (256, 512, 1024 default, 2048) | [embedding](https://turbopuffer.com/docs/embedding) | partial | Needs an operator endpoint; i8 missing |
| D120 | Embedding changelog: cohere/embed-english-v3.0 (deprecated August 2026) | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | The linked changelog names it, but the current catalogue on the embedding page no longer lists it |
| D121 | Data type f16 for embeddings | [embedding](https://turbopuffer.com/docs/embedding) | done | 200 for all 26 models at every size (configured server) |
| D122 | Data type f32 for embeddings | [embedding](https://turbopuffer.com/docs/embedding) | done | 200 for all 26 models at every size (configured server) |
| D123 | Data type i8 for embeddings (12 listed models) | [embedding](https://turbopuffer.com/docs/embedding) | missing | I8 embeddings cannot be generated or used with Embed |
| D124 | Default output dimension per model | [embedding](https://turbopuffer.com/docs/embedding) | done | Embed "\<model>" gave the documented default for all 26, compared by script with the fetched page (configured server) |
| D125 | Input longer than the context length is truncated, not rejected | [embedding](https://turbopuffer.com/docs/embedding) | done | Cut at the context length of the model, counted as 4 bytes per token. A text that the endpoint still refuses as too long is cut further, to the token counts in the refusal or by half. With llama.cpp and qwen3-embedding-0.6b, 30 texts of 2 to 30 KB (prose, code, numbers, base64, hex, Chinese) were stored in one write |
| D126 | Long source text and the filterable limit | [embedding](https://turbopuffer.com/docs/embedding) | done | Follows the documented 4 KiB limit and the documented filterable default, which embed does not switch off. |
| D127 | Query and document prompts added per model | [embedding](https://turbopuffer.com/docs/embedding) | partial | Nothing is added unless the operator configures templates, so models that tell queries from documents may lose quality silently; an input type field cannot be sent at all |
| D128 | Pricing per million tokens and calculator | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | Billing |
| D129 | RTEB scores and model recommendations | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | Advice only |
| D130 | Supplied vectors stored as sent, never sent to the provider | [embedding](https://turbopuffer.com/docs/embedding) | done | Mixed write: provider got only 'theirs'; stored 0.0999755859375 for 0.1 in f16 |
| D131 | Mixing supplied and native vectors in one write | [embedding](https://turbopuffer.com/docs/embedding) | done | Id 30 with vector, 31 without -> 200 rows_upserted 2, 1 provider call |
| D132 | Supplied vector must match dimensions and type | [embedding](https://turbopuffer.com/docs/embedding) | done | 5 numbers for 1024 -> 400 'Expected vector with 1024 dimensions' |
| D133 | No check that a supplied vector fits the model or text | [embedding](https://turbopuffer.com/docs/embedding) | done | Constant vector accepted for any text -> 200 |
| D134 | Row with a vector may omit the source attribute | [embedding](https://turbopuffer.com/docs/embedding) | done | {id:21,embed_text:\[...\]} -> 200 |
| D135 | Migrate: enable embed in place on text plus existing vector | [embedding](https://turbopuffer.com/docs/embedding) | done | Page's migration example ran to the end in the SDK |
| D136 | Model must support the shape and type of the existing vector | [embedding](https://turbopuffer.com/docs/embedding) | done | Text-embedding-ada-002 on a 1024 vector -> 400 'does not support 1024 dimensions' |
| D137 | Disable with embed: null | [embedding](https://turbopuffer.com/docs/embedding) | done | Schema {text:{type:string,embed:null}} -> 200; page's example ran; leaving embed out keeps it |
| D138 | After disabling, writes need an explicit vector | [embedding](https://turbopuffer.com/docs/embedding) | done | Upsert without vector -> 400 "Upserts require indexed vector attribute 'embed_text'"; with it -> 200 |
| D139 | After disabling, ANN queries need a vector | [embedding](https://turbopuffer.com/docs/embedding) | done | \[text,ANN,\[Embed,x\]\] -> 400 'Embedding requires a dense float vector' |
| D140 | After disabling, embedded columns stay and can be queried | [embedding](https://turbopuffer.com/docs/embedding) | done | \[embed_text,ANN,\[Embed,text,{model}\]\] -> 200, row 1 first with the old \$dist |
| D141 | Security: partners, zero data retention, DPA | [embedding](https://turbopuffer.com/docs/embedding) | not applicable | Hosted contracts |
| D142 | rerank_by object on a single query | [reranking](https://turbopuffer.com/docs/reranking) | partial | No learned model out of the box; only word overlap |
| D143 | rerank_by.model (required) | [reranking](https://turbopuffer.com/docs/reranking) | done | Omitted -> 400 'Expected rerank_by with model, query and attribute' |
| D144 | rerank_by.attribute (required, stored string) | [reranking](https://turbopuffer.com/docs/reranking) | done | Omitted -> 400; int, unknown attribute or id -> 400 'Reranking requires a stored string field' |
| D145 | rerank_by.query (required) | [reranking](https://turbopuffer.com/docs/reranking) | done | Omitted -> 400; its text reached the provider as query |
| D146 | Attribute must be listed in include_attributes | [reranking](https://turbopuffer.com/docs/reranking) | partial | A query without include_attributes is accepted where the page requires it |
| D147 | Response rows: id, requested attributes, \$dist | [reranking](https://turbopuffer.com/docs/reranking) | done | {"rows":\[{"id":3,"text":"how to reset your password","\$dist":0.5},...\]} |
| D148 | \$dist is the reranking score, replacing the first-stage score | [reranking](https://turbopuffer.com/docs/reranking) | done | \$dist 0.5, 0.167, 0.167 as computed by the provider, while bm25_score is 2.08, 0.64, 0.64 |
| D149 | Sorted by score, highest first | [reranking](https://turbopuffer.com/docs/reranking) | done | rank_by \[n,desc\] order 6..1 became 3,6,1,5,4,2 by score |
| D150 | Scores comparable across namespaces and requests for one model and query | [reranking](https://turbopuffer.com/docs/reranking) | done | For an external model this rests on the endpoint; Reef passes scores through |
| D151 | limit of a single query sets the number of candidates | [reranking](https://turbopuffer.com/docs/reranking) | done | Limit 1 -> provider got 1 document, 1 row returned |
| D152 | Works over full-text search | [reranking](https://turbopuffer.com/docs/reranking) | done | rank_by \[text,BM25,q\] with rerank_by -> 200 |
| D153 | Works over vector search | [reranking](https://turbopuffer.com/docs/reranking) | done | rank_by \[text,ANN,\[Embed,q\]\] with rerank_by -> 200 |
| D154 | Works over another ranking function | [reranking](https://turbopuffer.com/docs/reranking) | done | rank_by \[n,desc\] and order_by \[n,desc\] with rerank_by -> 200; Sum of BM25 by the first mapper |
| D155 | Model chosen per query, several models side by side | [reranking](https://turbopuffer.com/docs/reranking) | done | `REEF_RERANK_MODELS` registers several models, each with its own address, token and alias |
| D156 | Model cohere/rerank-v3.5 (4,096 tokens) | [reranking](https://turbopuffer.com/docs/reranking) | partial | Needs an operator endpoint in Cohere style; `REEF_RERANK_MODELS` maps this name to the name the endpoint knows |
| D157 | Model typesafe/jev-1.13.0 (32,000 tokens) | [reranking](https://turbopuffer.com/docs/reranking) | partial | Needs an operator endpoint in Cohere style; `REEF_RERANK_MODELS` maps this name to the name the endpoint knows |
| D158 | Model typesafe/jev-1.16.0 (32,000 tokens) | [reranking](https://turbopuffer.com/docs/reranking) | partial | Needs an operator endpoint in Cohere style; `REEF_RERANK_MODELS` maps this name to the name the endpoint knows |
| D159 | Model voyage/rerank-3 (32,000 tokens) | [reranking](https://turbopuffer.com/docs/reranking) | partial | Needs an operator endpoint in Cohere style; `REEF_RERANK_MODELS` maps this name to the name the endpoint knows |
| D160 | Model voyage/rerank-3-lite (32,000 tokens) | [reranking](https://turbopuffer.com/docs/reranking) | partial | Needs an operator endpoint in Cohere style; `REEF_RERANK_MODELS` maps this name to the name the endpoint knows |
| D161 | Model zeroentropy/zerank-2 (32,768 tokens) | [reranking](https://turbopuffer.com/docs/reranking) | partial | Needs an operator endpoint in Cohere style; `REEF_RERANK_MODELS` maps this name to the name the endpoint knows |
| D162 | Context length caps the tokens considered per pair | [reranking](https://turbopuffer.com/docs/reranking) | done | A pair is cut at `max_input_bytes`, and further when the endpoint refuses it as too long. Passages and questions of up to five times the context of qwen3-reranker-0.6b were ranked |
| D163 | Keep the first-stage score with compute_attributes BM25 | [reranking](https://turbopuffer.com/docs/reranking) | done | compute_attributes {bm25_score:\[text,BM25,q\]} -> \$dist 0.5 and bm25_score 2.08; page's example ran |
| D164 | VectorDist computed attribute for vector search | [reranking](https://turbopuffer.com/docs/reranking) | done | {vd:\[text,VectorDist,\[Embed,q\]\]} -> vd 0.451 beside \$dist 0.5 |
| D165 | Same-named computed attribute needs one definition in all subqueries | [reranking](https://turbopuffer.com/docs/reranking) | done | Same definition -> 200; different -> 400 "Computed attribute 'b' must use the same definition in every subquery" |
| D166 | Retrieve on title, rerank on body with a longer query | [reranking](https://turbopuffer.com/docs/reranking) | done | Page's support-articles example ran; the first mapper saw the duplicate-charge article first |
| D167 | Multi-query with rerank_by on the outer request | [reranking](https://turbopuffer.com/docs/reranking) | done | Page's hybrid example -> 200, one combined list in results\[0\].rows; rerank_by inside a subquery -> 400 |
| D168 | Merged candidates deduplicated by ID, each scored once | [reranking](https://turbopuffer.com/docs/reranking) | done | Two overlapping subqueries -> provider got 4 distinct documents |
| D169 | Outer limit returns the best rows after reranking | [reranking](https://turbopuffer.com/docs/reranking) | done | Limit 2 -> 2 rows from 4 scored documents; without limit all 6; limit {total:1} -> 1 |
| D170 | Text attribute required in every subquery | [reranking](https://turbopuffer.com/docs/reranking) | done | include_attributes without the attribute in one subquery -> 400 'Reranking requires projecting the scoring attribute in every query'. A subquery that omits include_attributes is accepted |
| D171 | RRF as the alternative rerank_by | [reranking](https://turbopuffer.com/docs/reranking) | done | \["RRF"\] limit 2 -> \$dist 0.0328, 0.0323; with weights \[2,1\] and rank_constant 10 -> 0.273, 0.25 (= 2/11+1/11) |
| D172 | Other attributes can be returned beside the reranked one | [reranking](https://turbopuffer.com/docs/reranking) | done | include_attributes \[text,n,e\] -> all returned |
| D173 | Cannot rerank on a computed attribute | [reranking](https://turbopuffer.com/docs/reranking) | done | Attribute bm (computed) -> 400 'Reranking requires a stored string field' |
| D174 | Aggregation queries not supported with model reranking | [reranking](https://turbopuffer.com/docs/reranking) | done | aggregate_by with and without group_by plus rerank_by -> 400 'Reranking requires ranked candidates' |
| D175 | Missing or null attribute: not sent, score zero | [reranking](https://turbopuffer.com/docs/reranking) | done | An empty string is still sent; the page does not cover it |
| D176 | Rate limit 2,500 candidates/second, burst 10,000 | [reranking](https://turbopuffer.com/docs/reranking) | not applicable | Hosted quota |
| D177 | Rate-limited requests fail in full with HTTP 429 | [reranking](https://turbopuffer.com/docs/reranking) | done | Provider 429 -> Reef 429 with retry-after 7 |
| D178 | Only the query and the selected attribute are sent to the provider | [reranking](https://turbopuffer.com/docs/reranking) | done | Provider body held only model, query and the text values, with \[text,n\] requested |
| D179 | Pricing per million tokens, query counted per candidate | [reranking](https://turbopuffer.com/docs/reranking) | not applicable | Billing |
| D180 | Region availability, inference location, BAA | [reranking](https://turbopuffer.com/docs/reranking) | not applicable | Hosted multi-region property |
| D181 | Advice on evaluating and choosing a model | [reranking](https://turbopuffer.com/docs/reranking) | not applicable | Advice only; the per-query model choice has its own row |
| D182 | Store chunks as rows and search them by embedding | [chunking](https://turbopuffer.com/docs/chunking) | done | Stand-in model, so ranking quality says nothing |
| D183 | \~300-token chunks with two-sentence overlap (client-side sample) | [chunking](https://turbopuffer.com/docs/chunking) | not applicable | Runs in the client |
| D184 | Advice on chunk length and boundaries (tree-sitter, markdown splitters) | [chunking](https://turbopuffer.com/docs/chunking) | not applicable | Advice only, no API |
| D185 | Contextual embedding models (voyage-context-3, pplx-embed-context-v1) | [chunking](https://turbopuffer.com/docs/chunking) | not applicable | Own vectors can be upserted |
| D186 | Page through an export with string and UUID IDs: order_by \["id","asc"\] plus filters \["id","Gt",last_id\] | [export](https://turbopuffer.com/docs/export) | done | Full paging loop with limit 2: five uuid IDs (schema id: uuid), written in reverse, all came back once in sorted order; string IDs came back as Z, a, b, c10, c9, é without loss or repetition. SDK 3.5.0 with filters ('id','Gt','a') -> b, c. |
| D187 | A copy can be queried directly as a working namespace (backups: 'point your application to the namespace directly') | [backups](https://turbopuffer.com/docs/backups) | done | BM25 queries on the copies made by the page's backup script returned their rows. Another copy has the same /v1 schema answer as its source; an upsert into it -> 200, the new row is found by BM25, and the source is unchanged. |
| D188 | The encryption key of a copy must be available at the destination | [backups](https://turbopuffer.com/docs/backups) | done | Copy_from_namespace with customer-managed key_name 'arn:aws:kms:x', which is not in the key file -> 400 'Unconfigured local encryption key', over HTTP and in the SDK (ns.write(copy_from_namespace=..., encryption=...)). With configured key k2 -> 200, and the metadata shows k2. Keys are local only, see D26. |
| D189 | Page's backup and recovery scripts (Python) both run against one server setting | [backups](https://turbopuffer.com/docs/backups) | partial | SDK 3.5.0, only the clients' region= removed. REEF_REGION=aws-us-west-2: the backup script runs to the end (2 backups, backup-old-1000000000 deleted, name without a timestamp skipped), the recovery script stops with 400 'Copy source region must match the configured local region'. REEF_REGION=gcp-us-west1: the reverse. Unset: both stop with that 400. Same cause as D19. |
| D190 | embed and full_text_search on the same attribute | [reranking](https://turbopuffer.com/docs/reranking) | done | Schema text {full_text_search:true, embed:'baai/bge-m3'} -> 200. Multi-query BM25 'cat' and ANN Embed 'dog' -> \[1\] and \[2,1\]. The page's hybrid example with model reranking ran in SDK 3.5.0. Stand-in embedding endpoint. |
| D191 | Same-named computed attributes with different definitions in a multi-query are refused also without model reranking | [reranking](https://turbopuffer.com/docs/reranking) | partial | The page says 'In a multi-query, a computed attribute with the same name must have the same definition in every subquery'. b = BM25 'password' and b = BM25 'policy': with a reranking model -> 400, with rerank_by \["RRF"\] -> 200, without rerank_by -> 200. In the RRF answer one column b mixes both definitions (id 1 has 1.487 from 'policy', id 4 has 0.784 from 'password'). The sentence stands in the reranking page only; the query and hybrid pages do not repeat it, so the hosted behaviour without a model is not certain. |
| D192 | Query-only Embed: the model must support the dimensions of the stored vector | [embedding](https://turbopuffer.com/docs/embedding) | done | \[vector,ANN,\[Embed,x,{model:'baai/bge-m3'}\]\] on a 100-dimension vector -> 400 'Model baai/bge-m3 does not support 100 dimensions'; text-embedding-ada-002 on 1024 dimensions -> 400; nemotron-3-embed-8b on 1024 dimensions -> 200. |

<a id="a-rows"></a>

## Service: API basics, errors, limits, security, roadmap

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| A1 | Authorization: Bearer \<API_KEY> | [api-overview](https://turbopuffer.com/docs/api-overview) | done | The scheme word is case-sensitive: 'bearer \<key>' gets 401 |
| A2 | Create and expire API keys (dashboard) | [api-overview](https://turbopuffer.com/docs/api-overview) | partial | No API or UI. An entry added to or removed from the access file counts for new requests after 1 to 3 s, without a restart |
| A3 | A key has one or more roles | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Access file entry with permissions \[write, read\]: write and query 200, list 403 |
| A4 | Key without the role returns 403 | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Message text differs |
| A5 | Role admin calls every endpoint | [api-overview](https://turbopuffer.com/docs/api-overview) | done | All probed calls accepted with the admin key |
| A6 | Role write: write documents | [api-overview](https://turbopuffer.com/docs/api-overview) | partial | Deliberate difference: conditional, filter, ID-returning, copy and branch writes also need read, because their results would disclose document contents. The page gives the whole Write endpoint to write |
| A7 | Role write: delete namespace | [api-overview](https://turbopuffer.com/docs/api-overview) | done | DELETE /v2/namespaces/x with write key: 200 {"status":"OK"} |
| A8 | Role write: update namespace metadata | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Without read, only the sent fields are returned |
| A9 | Role write: warm cache | [api-overview](https://turbopuffer.com/docs/api-overview) | done | GET hint_cache_warm with write key: 202 ACCEPTED |
| A10 | Role read: query | [api-overview](https://turbopuffer.com/docs/api-overview) | done | POST /query with read key: 200 rows |
| A11 | Role read: explain query | [api-overview](https://turbopuffer.com/docs/api-overview) | done | POST /explain_query with read key: 200 {"plan_text":...} |
| A12 | Role read: get metadata | [api-overview](https://turbopuffer.com/docs/api-overview) | done | GET /v1 and /v2 metadata with read key: 200 |
| A13 | Role read: recall | [api-overview](https://turbopuffer.com/docs/api-overview) | done | POST _debug/recall with read key: 200 {avg_ann_count, avg_exhaustive_count, avg_recall} |
| A14 | Role read: warm cache | [api-overview](https://turbopuffer.com/docs/api-overview) | done | GET hint_cache_warm with read key: 202 |
| A15 | Role read: poll an asynchronous request | [api-overview](https://turbopuffer.com/docs/api-overview) | done | GET operations/\<token>: read key 200 finished, write key 403 |
| A16 | Role list: list namespaces | [api-overview](https://turbopuffer.com/docs/api-overview) | done | GET /v1/namespaces with list key: 200 {"namespaces":\[{"id":"x"}\],"next_cursor":null} |
| A17 | Roles do not include each other (read lacks list, write cannot query) | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Read key on list 403; write key on read routes 403 |
| A18 | JSON request and response encoding | [api-overview](https://turbopuffer.com/docs/api-overview) | done | All data routes answer application/json; text/plain body: 415 |
| A19 | Request compression (Content-Encoding) | [api-overview](https://turbopuffer.com/docs/api-overview) | partial | Gzip only |
| A20 | Response compression (Accept-Encoding) | [api-overview](https://turbopuffer.com/docs/api-overview) | partial | Gzip only; others fall back to uncompressed. 'gzip;q=0' still gets gzip. |
| A21 | All endpoints return {status:error, error} on failure | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Unknown routes, wrong methods, names with a slash and unexpected errors use the same body |
| A22 | Async support for copy_from_namespace | [api-overview](https://turbopuffer.com/docs/api-overview) | done | POST with Prefer: respond-async: 202 {"token":...}; poll running, then finished with result.success |
| A23 | Async support for recall | [api-overview](https://turbopuffer.com/docs/api-overview) | done | 202, then result.success with avg_recall 1.0 |
| A24 | Prefer: respond-async request header | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Honoured for copy and recall, also as 'respond-async, wait=10'; an ordinary upsert is answered 200 synchronously, as the page allows |
| A25 | 202 Accepted with Location header | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Location: /v1/namespaces/cpa/operations/\<token> |
| A26 | Preference-Applied: respond-async response header | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Present on both the copy and the recall 202 |
| A27 | 202 body {token} | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Token has no tpuf- prefix |
| A28 | GET /v1/namespaces/:ns/operations/:token | [api-overview](https://turbopuffer.com/docs/api-overview) | done | 200 while running and when finished; token under another namespace 404 |
| A29 | Poll status running | [api-overview](https://turbopuffer.com/docs/api-overview) | done | {"status":"running","start_time":...,"progress":"copy: queued"} |
| A30 | Poll status finished with result.success | [api-overview](https://turbopuffer.com/docs/api-overview) | done | {"status":"finished","result":{"success":{"status":"OK","message":"namespace cloned successfully",...}},"finish_time":...} |
| A31 | Failed operation: result.error.status_code and detail | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Message text differs |
| A32 | progress field | [api-overview](https://turbopuffer.com/docs/api-overview) | done | 'copy: queued', 'copy: cloning documents' while running |
| A33 | progress_percent field (0 to 100) | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Copy of 60,000 docs reported 0, 1, 3, 4 ... 99 |
| A34 | Result kept one hour, then 404 | [api-overview](https://turbopuffer.com/docs/api-overview) | done | README line 501 says 'one hour after it was requested', which is not what the code does |
| A35 | Client timeout does not stop the operation server-side | [api-overview](https://turbopuffer.com/docs/api-overview) | done | Async copy continued with no connection open between polls and finished |
| A36 | SDK runs long operations transparently (copy_from with timeout) | [api-overview](https://turbopuffer.com/docs/api-overview) | done | SDK 3.5.0 namespace('sdk2').copy_from(source_namespace='sdk', timeout=60) returned status OK, rows_affected 1 |
| A37 | Client libraries turn off compression by default | [api-overview](https://turbopuffer.com/docs/api-overview) | not applicable | Client behaviour; the Python SDK works with Reef unchanged |
| A38 | Public OpenAPI specification | [api-overview](https://turbopuffer.com/docs/api-overview) | missing | Reef does not serve one; the turbopuffer specification is on GitHub, not at the API |
| A39 | Error body fields status and error | [errors](https://turbopuffer.com/docs/errors) | done | 19 malformed writes and 19 malformed queries all answered 4xx with status and error; no 5xx |
| A40 | Error message starts with an emoji | [errors](https://turbopuffer.com/docs/errors) | partial | The page tells clients not to parse it |
| A41 | Error body field help_url | [errors](https://turbopuffer.com/docs/errors) | partial | Absent by default; the operator must publish the README |
| A42 | Retry-After header on retryable errors | [errors](https://turbopuffer.com/docs/errors) | done | Also on every 502 and on 503 'Storage unavailable'. The 503 answers that a retry cannot help carry x-should-retry: false (A43) |
| A43 | SDK retries 408/409/429/5xx | [errors](https://turbopuffer.com/docs/errors) | partial | By default Reef sends x-should-retry: false with the 503 for query timeouts, the memory limit and missing keys, and SDKs then do not retry. With REEF_REFERENCE_STATUS=1 the 408 of a query timeout is retried (A60, A79) |
| A44 | 400 malformed body | [errors](https://turbopuffer.com/docs/errors) | done | Body '{': 400 'Expecting property name enclosed in double quotes...' |
| A45 | 400 wrong query dimensions | [errors](https://turbopuffer.com/docs/errors) | done | 400 'Invalid query dimensions! Query has dimensions=3, but index has dimensions=2' |
| A46 | 400 value does not match the schema | [errors](https://turbopuffer.com/docs/errors) | done | T:4 on a string: 400 'Invalid value for t: Expected string value' |
| A47 | 400 write to a read-only namespace | [errors](https://turbopuffer.com/docs/errors) | done | DELETE of the whole read-only namespace is accepted (200) |
| A48 | 400 schema change on a read-only namespace | [errors](https://turbopuffer.com/docs/errors) | done | POST /v1/.../schema: 400 with the same message |
| A49 | Turn read-only mode off again | [errors](https://turbopuffer.com/docs/errors) | done | PATCH read_only false 200, then upsert 200 |
| A50 | 400 namespace size limit exceeded | [errors](https://turbopuffer.com/docs/errors) | missing | No per-namespace size limit |
| A51 | 401 unknown or inactive key | [errors](https://turbopuffer.com/docs/errors) | done | 401 with the documented sentence |
| A52 | 401 source IP not allowed by the network policy | [errors](https://turbopuffer.com/docs/errors) | missing | Must be done by a firewall or reverse proxy |
| A53 | 402 organization deactivated (unpaid invoices) | [errors](https://turbopuffer.com/docs/errors) | not applicable | Billing of the hosted service |
| A54 | 403 missing role | [errors](https://turbopuffer.com/docs/errors) | done | 403 with the documented sentence and the missing permission in parentheses |
| A55 | 403 read key lists namespaces | [errors](https://turbopuffer.com/docs/errors) | done | 403 with the documented sentence |
| A56 | 404 query of a missing namespace | [errors](https://turbopuffer.com/docs/errors) | done | 404 "namespace 'nope' was not found"; SDK raises NotFoundError |
| A57 | 404 delete of a missing namespace | [errors](https://turbopuffer.com/docs/errors) | done | 404 with namespace '\<name>' was not found |
| A58 | 404 metadata request of a missing namespace | [errors](https://turbopuffer.com/docs/errors) | done | GET and PATCH metadata, schema, warm hint and recall: 404 "namespace 'nope' was not found" |
| A59 | Namespace is created by its first write | [errors](https://turbopuffer.com/docs/errors) | done | First upsert 200; metadata 200 afterwards |
| A60 | 408 Request Timeout | [errors](https://turbopuffer.com/docs/errors) | partial | 503 by default, and SDKs are told not to retry it, while the page says to retry. REEF_REFERENCE_STATUS=1 answers 408, which SDKs retry |
| A61 | 409 conflict with a concurrent write | [errors](https://turbopuffer.com/docs/errors) | not applicable | Writes are serialized in one process, so the commit conflict does not arise |
| A62 | 409 request needs a newer index version | [errors](https://turbopuffer.com/docs/errors) | not applicable | Reef scans until the index is ready instead of refusing |
| A63 | 413 Content Too Large | [errors](https://turbopuffer.com/docs/errors) | done | 413 always |
| A64 | 429 indexing backlog | [errors](https://turbopuffer.com/docs/errors) | partial | Triggered by an optional bytes-per-second window (off by default), not by unindexed data |
| A65 | disable_backpressure on a write | [errors](https://turbopuffer.com/docs/errors) | done | disable_backpressure:true while the window was exceeded: 200 |
| A66 | 429 backlog too large for strongly consistent requests | [errors](https://turbopuffer.com/docs/errors) | not applicable | Reef keeps no unindexed backlog |
| A67 | 429 too many concurrent queries | [errors](https://turbopuffer.com/docs/errors) | done | 40 slow queries at once: 32 x 429, 'Namespace query concurrency limit reached' or 'Server query concurrency limit reached', retry-after 1 |
| A68 | kNN query takes 2 slots | [errors](https://turbopuffer.com/docs/errors) | done | Multi-query of 9 kNN 400 '... a kNN query counts twice'; 8 kNN 200 |
| A69 | Full node queues a query up to 800 ms, then 429 | [errors](https://turbopuffer.com/docs/errors) | partial | A second, server-wide cap (8 executing, 16 waiting) also applies and refuses at once when its queue is full. A namespace with fewer queries then takes the place of a waiting query of the one with the most, which gets the 429 |
| A70 | Multi-query over the slot limit returns 400 | [errors](https://turbopuffer.com/docs/errors) | done | 17 subqueries: 400 'Query requires more than 16 slots' |
| A71 | Pin the namespace to lift the query limit | [errors](https://turbopuffer.com/docs/errors) | partial | Pinning skips the namespace gate but not the server cap; no added capacity |
| A72 | 429 too many concurrent writes | [errors](https://turbopuffer.com/docs/errors) | partial | 503 instead of 429, with Retry-After, retry-after-ms and x-should-retry: true; SDKs retry both |
| A73 | 429 concurrent conditional writes and patches (off by default) | [errors](https://turbopuffer.com/docs/errors) | missing | No such limit; also off by default in the reference |
| A74 | 429 server busy | [errors](https://turbopuffer.com/docs/errors) | partial | No server-wide 429 for writes |
| A75 | 500 Internal Server Error | [errors](https://turbopuffer.com/docs/errors) | done | 500 with the documented body; the traceback goes to the log only |
| A76 | 502 embedding or reranking provider error | [errors](https://turbopuffer.com/docs/errors) | done | Fake provider answering 500: query and write 502 with the documented sentence, then the cause. A provider answering 429 gives 429 with its Retry-After. An answer that would be wrong again, such as a vector of another length, says what is wrong and carries x-should-retry: false |
| A77 | 502 provider error includes Retry-After | [errors](https://turbopuffer.com/docs/errors) | done | Every 502 has Retry-After |
| A78 | 503 no server available | [errors](https://turbopuffer.com/docs/errors) | done | Write lock held by others: 503 that names the write queue, with Retry-After, retry-after-ms and x-should-retry: true, after 15 s (REEF_WRITE_WAIT_SECONDS) |
| A79 | 503 external key manager unavailable | [errors](https://turbopuffer.com/docs/errors) | partial | Encrypted namespace whose key was taken out of the key file: query and write get 503 'Namespace key unavailable' with x-should-retry: false. SDK 3.5.0 obeys that and raises InternalServerError after 0.04 s with no retry, while the page says to retry with backoff. A60 is already partial for the same difference. |
| A80 | 504 provider timed out, with Retry-After | [errors](https://turbopuffer.com/docs/errors) | done | Slow fake provider, 2 s limit: 504 'did not answer in time', retry-after 1 |
| A81 | 504 no server answered in time | [errors](https://turbopuffer.com/docs/errors) | not applicable | Comes from the hosted router; one process has none in front |
| A82 | Max documents (global): unlimited | [limits](https://turbopuffer.com/docs/limits) | partial | Bound by one disk and one process |
| A83 | Max documents per namespace 128B @ 256TB | [limits](https://turbopuffer.com/docs/limits) | partial | One SQLite file on one host |
| A84 | Max shards per namespace 256 | [limits](https://turbopuffer.com/docs/limits) | done | All shards are on the same host; a partition, not extra capacity |
| A85 | Max documents per shard 500M @ 1TB | [limits](https://turbopuffer.com/docs/limits) | partial | Practical size on one host is far below, not measured |
| A86 | Shard count cannot be changed in place; copy to change it | [limits](https://turbopuffer.com/docs/limits) | done | Sharding 8 on an existing ns: 400; copy_from_namespace with num_shards 4: 200 |
| A87 | Max number of namespaces: unlimited | [limits](https://turbopuffer.com/docs/limits) | done | 300 namespaces created in 3 s, no limit met |
| A88 | Max pinned namespaces 256 | [limits](https://turbopuffer.com/docs/limits) | done | With one already pinned, 255 more 200, the next 400 'At most 256 namespaces can be pinned' |
| A89 | Max vector columns per namespace 8 | [limits](https://turbopuffer.com/docs/limits) | done | 8: 200; 9: 400 'A namespace can have at most 8 vector attributes' |
| A90 | Vector columns fixed at namespace creation | [limits](https://turbopuffer.com/docs/limits) | done | V2 added later: 400 'Vector attributes must be configured at namespace creation' |
| A91 | Max embedded attributes per namespace 4 | [limits](https://turbopuffer.com/docs/limits) | done | 4: 200; 5: 400 'at most 4 embedded attributes' |
| A92 | Max dense dimensions 10,752 | [limits](https://turbopuffer.com/docs/limits) | done | 10752: write 200; 10753: 400 'Unsupported vector type: \[10753\]f32' |
| A93 | Total sparse dimensions unlimited | [limits](https://turbopuffer.com/docs/limits) | done | 10 documents with 40,960 different dimensions: 200 |
| A94 | Max dimensions per sparse vector 4,096 | [limits](https://turbopuffer.com/docs/limits) | done | 4096: 200; 4097: 400 |
| A95 | Max inactive time in cache: hours | [limits](https://turbopuffer.com/docs/limits) | not applicable | Cache tier over object storage; Reef keeps data on local disk |
| A96 | Max write throughput (global) | [limits](https://turbopuffer.com/docs/limits) | partial | One writer for the whole server |
| A97 | Max write throughput per namespace 10k writes/s @ 32 MB/s | [limits](https://turbopuffer.com/docs/limits) | partial | Lower with vectors and text |
| A98 | Max namespace copy throughput 72 MB/s | [limits](https://turbopuffer.com/docs/limits) | partial | About a third of the documented rate: 402 MB copied at 22 MB/s |
| A99 | Number of branches unlimited (children) | [limits](https://turbopuffer.com/docs/limits) | done | 50 branches of b0: all 200 |
| A100 | Length of branch chains unlimited | [limits](https://turbopuffer.com/docs/limits) | done | Chain of 5 re-probed: metadata branching {"parent":"b4","depth":5}; chain of 50 in the first mapping |
| A101 | Max upsert batch request size 512 MiB | [limits](https://turbopuffer.com/docs/limits) | partial | Default is 512 MB, 25 MB below 512 MiB; REEF_MAX_WRITE_BODY_BYTES changes it |
| A102 | Max upsert batch of embedded attributes 256 rows | [limits](https://turbopuffer.com/docs/limits) | done | 256: 200; 257: 400 'At most 256 automatic embeddings per attribute per write' |
| A103 | Max rows of patch by filter 50k | [limits](https://turbopuffer.com/docs/limits) | done | 50,100 matches: 400 without partial; with it rows_patched 50000 |
| A104 | rows_remaining after a limited patch_by_filter | [limits](https://turbopuffer.com/docs/limits) | done | rows_remaining true; repeated request patched the rest and gave false |
| A105 | Max rows of delete by filter 5M | [limits](https://turbopuffer.com/docs/limits) | done | 5,010,000 matches: 400 without partial; with it rows_deleted 5000000 in 87 s |
| A106 | rows_remaining after a limited delete_by_filter | [limits](https://turbopuffer.com/docs/limits) | done | rows_remaining true, repeat deleted 10000 and gave false |
| A107 | Max ingested, unindexed data 2 GB, then 429 | [limits](https://turbopuffer.com/docs/limits) | not applicable | No asynchronous backlog to limit |
| A108 | exhaustive_search_count shows the number of unindexed documents | [limits](https://turbopuffer.com/docs/limits) | partial | Does not count unindexed documents: an indexed namespace can report all its rows |
| A109 | Max queries (global): unlimited | [limits](https://turbopuffer.com/docs/limits) | partial | No horizontal scaling |
| A110 | Max queries per namespace 5k+ queries/s | [limits](https://turbopuffer.com/docs/limits) | partial | 198 to 243 trivial queries/s, far below 5,000 |
| A111 | Max queries in a multi-query request 16 | [limits](https://turbopuffer.com/docs/limits) | done | 16: 200; 17: 400 |
| A112 | Max concurrent queries per unpinned namespace 16 | [limits](https://turbopuffer.com/docs/limits) | partial | The limit of 16 per namespace matches the page. Reef's own guard for the whole server runs 8 at once by default (REEF_MAX_CONCURRENT_QUERIES). While several namespaces have queries, one gets a quarter of these places unless REEF_QUERY_SHARE=off. Parallel scans slow each other far more than linearly on 4 cores |
| A113 | Max read replicas unlimited | [limits](https://turbopuffer.com/docs/limits) | partial | Workers in the same process, at most 8 |
| A114 | Vector search recall@10 90-100% | [limits](https://turbopuffer.com/docs/limits) | done | 1.0 on 100,001 random vectors x 64 with the default settings, also if the column does not fit the memory. See V5 and F106 |
| A115 | Max attribute value size 8 MiB | [limits](https://turbopuffer.com/docs/limits) | done | 8 MiB string: 200; one byte more: 400 |
| A116 | Array value: 8 MiB in total, any number of elements | [limits](https://turbopuffer.com/docs/limits) | done | 8,192 x 1 KiB: 200; 9,216 x 1 KiB: 400 'Attribute value exceeds 8 MiB' |
| A117 | Max filterable value size 4 KiB | [limits](https://turbopuffer.com/docs/limits) | done | 4097 bytes: 400; the same not filterable: 200 |
| A118 | Filterable array: 4 KiB per element | [limits](https://turbopuffer.com/docs/limits) | done | 3 elements of 4096: 200; one of 4097: 400 |
| A119 | Max document size 64 MiB | [limits](https://turbopuffer.com/docs/limits) | done | 63 MiB: 200; 65 MiB: 400 'Document exceeds 64 MiB' |
| A120 | Max id size 64 bytes | [limits](https://turbopuffer.com/docs/limits) | done | 64: 200; 65: 400; 33 two-byte letters: 400 |
| A121 | Max attribute name length 128 bytes | [limits](https://turbopuffer.com/docs/limits) | done | 128: 200; 129: 400; 65 two-byte letters: 400 |
| A122 | Attribute names cannot start with \$ | [limits](https://turbopuffer.com/docs/limits) | done | \$x: 400 "Invalid attribute name: '\$x'" |
| A123 | Max attribute names per namespace 1,024 | [limits](https://turbopuffer.com/docs/limits) | done | Id counts as one of them, and so does an attribute with nothing but empty arrays |
| A124 | Max namespace name length 128 bytes | [limits](https://turbopuffer.com/docs/limits) | done | 128: 200; 129: 400 'Invalid namespace name' |
| A125 | Namespace name must match \[A-Za-z0-9-_.\]{1,128} | [limits](https://turbopuffer.com/docs/limits) | done | A-_.9 and '...': 200; a\$b and 'a b': 400 |
| A126 | Max full-text query length 8,192 | [limits](https://turbopuffer.com/docs/limits) | done | 8192: 200; 8193: 400 'Full-text query exceeds 8192 characters' |
| A127 | Max limit.total 10k | [limits](https://turbopuffer.com/docs/limits) | done | 10000: 200; 10001: 400 |
| A128 | Max aggregation groups per query 10k | [limits](https://turbopuffer.com/docs/limits) | done | 10,001 distinct groups, limit 10000: 10,000 groups; limit 10001: 400 (400 re-probed) |
| A129 | Max allocated bytes per query 64 MiB | [limits](https://turbopuffer.com/docs/limits) | partial | Off by default (32 MiB in compose.yaml); counts decoded documents, not allocated memory |
| A130 | Max computed attributes per query 256 | [limits](https://turbopuffer.com/docs/limits) | done | 256 Highlight: 200; 257: 400 |
| A131 | Max fragments per highlight 1024 | [limits](https://turbopuffer.com/docs/limits) | done | fragment_limit 1024: 200; 1025: 400 |
| A132 | Durable writes | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Durable on one local disk, not replicated object storage; power loss not tested |
| A133 | Queries return the latest data by default | [guarantees](https://turbopuffer.com/docs/guarantees) | done | 100 write-then-query pairs: 0 missing |
| A134 | Consistency configurable: eventual | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Always as fresh as strong; no speed gain |
| A135 | Staleness bounds (about 100 ms on failover, up to an hour above 128 MiB of outstanding writes) | [guarantees](https://turbopuffer.com/docs/guarantees) | not applicable | One process with no outstanding write log; results are always current |
| A136 | Atomic conditional writes | [guarantees](https://turbopuffer.com/docs/guarantees) | done | 8 threads, 120 compare-and-set increments with upsert_condition: final n 120 |
| A137 | Atomic batches: all or nothing | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Batch with one bad row: 400, and the namespace does not exist (404) |
| A138 | Atomic batches: applied simultaneously | [guarantees](https://turbopuffer.com/docs/guarantees) | done | 59 rewrites of 200 rows with 3 readers: 498 reads, 0 mixed |
| A139 | Sharding preserves atomicity and one snapshot | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Same test with num_shards 8: 652 reads, 0 mixed |
| A140 | Branch isolation: writes | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Branch max id 1000, source max id 2000 after separate writes |
| A141 | Branch isolation: deleting one namespace | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Root of a 5-deep chain deleted, last branch still Count 5 |
| A142 | Any node can serve any namespace (HA) | [guarantees](https://turbopuffer.com/docs/guarantees) | not applicable | One process; the database file takes a lock for a single server |
| A143 | Object storage is the only stateful dependency | [guarantees](https://turbopuffer.com/docs/guarantees) | not applicable | One SQLite file instead |
| A144 | Compute-compute separation (indexing nodes) | [guarantees](https://turbopuffer.com/docs/guarantees) | not applicable | Index work shares the process with queries |
| A145 | Smart caching and cache warming hint | [guarantees](https://turbopuffer.com/docs/guarantees) | done | GET hint_cache_warm: 202 {"status":"ACCEPTED","message":"cache warm hint accepted"}; after a restart the first query was faster with a hint (0.34 and 0.11 s against 0.74 and 0.78 s). The reported cache_temperature stays cold unless the namespace is pinned (Q134) |
| A146 | Autoscaling of query and indexing nodes | [guarantees](https://turbopuffer.com/docs/guarantees) | not applicable | Hosted infrastructure |
| A147 | Conditional writes act as Serializable (no lost updates) | [guarantees](https://turbopuffer.com/docs/guarantees) | done | 120 of 120 increments kept |
| A148 | patch_by_filter re-evaluates its filter (Read Committed) | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Rows changed while a patch of 20,000 ran: rows_patched 19967, changed rows skipped |
| A149 | delete_by_filter re-evaluates its filter (Read Committed) | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Raced now: delete of 30,000 rows while patches moved 6 out of the filter: rows_deleted 29994, exactly 6 left |
| A150 | Consistency over availability when storage is unreachable | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Write lock blocked: write 503, query 200 with committed data |
| A151 | Permission ids on documents plus a filter per query | [permissions](https://turbopuffer.com/docs/permissions) | done | Example write and query verbatim: rows 3 and 4 in that order |
| A152 | \$dist values shown in the permissions example | [permissions](https://turbopuffer.com/docs/permissions) | partial | Same order, other BM25 scores; the hosted value was not checked, so the page may come from another corpus state |
| A153 | Array of numeric user ids with Contains | [permissions](https://turbopuffer.com/docs/permissions) | done | \["user_ids","Contains",96\] matched doc 3; type inferred as \[\]int |
| A154 | Array of group names with Contains | [permissions](https://turbopuffer.com/docs/permissions) | done | \["groups","Contains","design"\] accepted inside Or |
| A155 | Or of permission filters | [permissions](https://turbopuffer.com/docs/permissions) | done | Or of three conditions returned docs 3 and 4 |
| A156 | Permission arrays up to 8 MiB | [permissions](https://turbopuffer.com/docs/permissions) | done | \[\]string of 8 MiB, not filterable: 200; 9 MiB: 400 |
| A157 | Filter with tens of thousands of ids | [permissions](https://turbopuffer.com/docs/permissions) | done | ContainsAny with 20,000 ids: 200 in 0.13 s; id In with 100,000 ids on 60,000 docs: 200 in 0.53 s (second one new) |
| A158 | Permissions stored as uuid (\[\]uuid in the schema) | [permissions](https://turbopuffer.com/docs/permissions) | done | Schema p \[\]uuid, ContainsAny of two uuids: row 1 |
| A159 | uuid not declared is inferred as string | [permissions](https://turbopuffer.com/docs/permissions) | done | Metadata: p {"type":"\[\]string"} |
| A160 | Public documents by \["is_public","Eq",true\] | [permissions](https://turbopuffer.com/docs/permissions) | done | Row 4 |
| A161 | Filter on an empty array \["groups","Eq",\[\]\] | [permissions](https://turbopuffer.com/docs/permissions) | done | Finds the documents written with \[\], also when no row has given the attribute a type |
| A162 | Writing an empty array to an undeclared attribute (permissions example data) | [permissions](https://turbopuffer.com/docs/permissions) | done | The written \[\] is kept and returned; it gives the attribute no type. A type other than an array, given later, turns it into null |
| A163 | Data at rest encrypted with AES-256 by default | [encryption](https://turbopuffer.com/docs/encryption) | missing | Default namespaces are plaintext; use an encrypted disk or customer-managed mode |
| A164 | encryption {mode: customer-managed, key_name} | [encryption](https://turbopuffer.com/docs/encryption) | done | Keys come from REEF_KEYS_FILE; the key name, and per the first mapping IDs and schema, stay readable |
| A165 | key_name is a GCP resource id or AWS ARN | [encryption](https://turbopuffer.com/docs/encryption) | partial | The name is accepted if the local key file has it; no cloud KMS call |
| A166 | encryption {mode: default} | [encryption](https://turbopuffer.com/docs/encryption) | done | First write 200, metadata {"mode":"default"} |
| A167 | Later writes use the stored key without sending it | [encryption](https://turbopuffer.com/docs/encryption) | done | Second write without encryption: 200, key unchanged |
| A168 | Sending the same encryption again on later writes | [encryption](https://turbopuffer.com/docs/encryption) | done | The same setting is accepted with every later write; the key is checked first, so a missing or wrong key gives 503 |
| A169 | Key cannot be changed after the first upsert | [encryption](https://turbopuffer.com/docs/encryption) | done | Other key_name: 400 |
| A170 | Queries need no key name | [encryption](https://turbopuffer.com/docs/encryption) | done | Query of the encrypted ns returned the document |
| A171 | Customer-managed keys do not affect performance | [encryption](https://turbopuffer.com/docs/encryption) | partial | Every query of an encrypted namespace reads all documents. 20,000 documents: a filter took 379 ms instead of 49, ANN 1,614 ms instead of 20. |
| A172 | Key revocation blocks access | [encryption](https://turbopuffer.com/docs/encryption) | done | The keys are local, not in a cloud KMS. When a key is taken out of the key file, a running server drops what it held in clear text, and the namespaces of that key answer 503 'Namespace key unavailable' after a few seconds, without a restart; with the key back they work again |
| A173 | Key rotation: new writes use the latest key version | [encryption](https://turbopuffer.com/docs/encryption) | missing | Rotate by copying into a namespace with a new key name |
| A174 | Re-encrypt by export and upsert | [encryption](https://turbopuffer.com/docs/encryption) | done | Encrypted documents readable by query, and upsert into another encrypted ns: 200 |
| A175 | copy_from_namespace with a different encryption key | [encryption](https://turbopuffer.com/docs/encryption) | done | Copy with key-2: metadata key_name key-2 |
| A176 | Copy from default to customer-managed | [encryption](https://turbopuffer.com/docs/encryption) | done | Copy with encryption key-1: metadata customer-managed |
| A177 | Copy from customer-managed to {mode: default} | [encryption](https://turbopuffer.com/docs/encryption) | done | Metadata {"mode":"default"} |
| A178 | Branch inherits the encryption of its source | [encryption](https://turbopuffer.com/docs/encryption) | done | Branch metadata: customer-managed, key-1 |
| A179 | Branch with a different key is not supported | [encryption](https://turbopuffer.com/docs/encryption) | done | 400 'Copy or branch must be a standalone operation' |
| A180 | Provider grants and KMS policy steps | [encryption](https://turbopuffer.com/docs/encryption) | not applicable | Set-up in a cloud console for the hosted service |
| A181 | Encryption on BYOC clusters | [encryption](https://turbopuffer.com/docs/encryption) | not applicable | BYOC |
| A182 | Data stays in the selected region | [security](https://turbopuffer.com/docs/security) | not applicable | Data stays in the operator's own database file |
| A183 | Encryption in transit with TLS 1.2+ | [security](https://turbopuffer.com/docs/security) | missing | Plain HTTP; the README says to terminate TLS at a reverse proxy |
| A184 | Encryption at rest with AES-256 | [security](https://turbopuffer.com/docs/security) | partial | Opt in per namespace |
| A185 | Encryption key defined per namespace | [security](https://turbopuffer.com/docs/security) | done | Key-1 and key-2 used by different namespaces |
| A186 | BYOC hosting | [security](https://turbopuffer.com/docs/security) | not applicable | Hosted offer |
| A187 | SOC 2, penetration test report | [security](https://turbopuffer.com/docs/security) | not applicable | Company certification |
| A188 | DPA (GDPR and CCPA) | [security](https://turbopuffer.com/docs/security) | not applicable | Contract of the hosted service |
| A189 | BAA (HIPAA) | [security](https://turbopuffer.com/docs/security) | not applicable | Contract of the hosted service |
| A190 | Vulnerability disclosure policy | [security](https://turbopuffer.com/docs/security) | not applicable | Company policy |
| A191 | SDK security advisory (Python SDK before 3.2.2) | [security](https://turbopuffer.com/docs/security) | not applicable | Concerns the client; the installed SDK 3.5.0 is newer than the fix |
| A192 | Tenant isolation by API key | [security](https://turbopuffer.com/docs/security) | partial | Isolation by exact name or name prefix in one shared database file, not a separate file per tenant |
| A193 | Single-tenant cluster | [security](https://turbopuffer.com/docs/security) | not applicable | A Reef server is already single-tenant |
| A194 | Private networking (PrivateLink, Private Service Connect) | [security](https://turbopuffer.com/docs/security) | not applicable | Hosted networking |
| A195 | IP allowlisting | [security](https://turbopuffer.com/docs/security) | missing | Use a firewall or proxy |
| A196 | Single sign-on for the dashboard | [security](https://turbopuffer.com/docs/security) | not applicable | No dashboard |
| A197 | Privileged access management | [security](https://turbopuffer.com/docs/security) | not applicable | Concerns turbopuffer staff |
| A198 | Subprocessors list | [security](https://turbopuffer.com/docs/security) | not applicable | Hosted service |
| A199 | Audit logs | [audit-logs](https://turbopuffer.com/docs/audit-logs) | partial | Since round U4 `REEF_AUDIT_LOG=1` writes a line of JSON for each request that reads or changes data, with a hash of the key, to a file beside the database; off by default. It does not record events of an organisation, and GET /v1/audit_logs gives 404 |
| A200 | 30-day audit log retention | [audit-logs](https://turbopuffer.com/docs/audit-logs) | partial | Kept by size and not by time: ten older files of 100 MB, both numbers can be set |
| A201 | Audit log streams (Datadog, Splunk, Sentinel, S3, GCS, HTTPS) | [audit-logs](https://turbopuffer.com/docs/audit-logs) | missing | Reef sends nothing. The operator's log shipper can read the file |
| A202 | Event invitation-created | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No users or invitations |
| A203 | Event invitation-accepted | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No users or invitations |
| A204 | Event invitation-revoked | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No users or invitations |
| A205 | Event user-added | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No users |
| A206 | Event user-removed | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No users |
| A207 | Event api-key-created | [audit-logs](https://turbopuffer.com/docs/audit-logs) | missing | Keys are entries of a file; the audit log has no event for a change of it |
| A208 | Event api-key-marked-as-expired | [audit-logs](https://turbopuffer.com/docs/audit-logs) | missing | Keys do not expire; no event |
| A209 | Event session-created | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No dashboard sessions |
| A210 | Event session-revoked | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No dashboard sessions |
| A211 | Audit event field action | [audit-logs](https://turbopuffer.com/docs/audit-logs) | partial | Own form: `method`, `route` and `status` instead of the name of an action |
| A212 | Audit event field occurred_at | [audit-logs](https://turbopuffer.com/docs/audit-logs) | partial | Own name `time`, in UTC with milliseconds: when the answer was ready |
| A213 | Audit event field actor | [audit-logs](https://turbopuffer.com/docs/audit-logs) | partial | Own form: `key`, the first 16 digits of the SHA-256 of the key; no name or id |
| A214 | Audit event field targets | [audit-logs](https://turbopuffer.com/docs/audit-logs) | partial | Own form: `namespace`, and `source` for copies and branches; no document ids |
| A215 | Audit event field context.location (client IP) | [audit-logs](https://turbopuffer.com/docs/audit-logs) | missing | The audit log has no client address; only uvicorn's access log shows it |
| A216 | Audit event metadata: session_id, impersonator, impersonation_reason | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | Dashboard sessions and hosted staff access |
| A217 | Audit type User (type, id, name) | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No users |
| A218 | Audit type ApiKey (type, id, name, metadata.suffix) | [audit-logs](https://turbopuffer.com/docs/audit-logs) | missing | Keys have no id or display name; the audit log names a key by a hash |
| A219 | Audit type Invitation | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No invitations |
| A220 | Audit type Session | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | No sessions |
| A221 | Audit type System | [audit-logs](https://turbopuffer.com/docs/audit-logs) | not applicable | Actor of automatic user changes |
| A222 | Client connects by base URL instead of region URL | [regions](https://turbopuffer.com/docs/regions) | done | SDK Turbopuffer(api_key, base_url=...): write, query, copy, list work, also AsyncTurbopuffer |
| A223 | Region example write (upsert_rows with cosine_distance) | [regions](https://turbopuffer.com/docs/regions) | done | Same request shape: 200 rows_upserted 2 |
| A224 | copy_from_namespace with a cross-region source | [regions](https://turbopuffer.com/docs/regions) | not applicable | source_region aws-us-east-1: 400 'Copy source region must match the configured local region' |
| A225 | Move data by export and write with two clients | [regions](https://turbopuffer.com/docs/regions) | done | Documents readable by query (order by id) and upserted elsewhere with ordinary writes |
| A226 | Single-tenant and BYOC clusters | [regions](https://turbopuffer.com/docs/regions) | not applicable | Hosted offer |
| A227 | Cross-cloud latency and egress fees | [regions](https://turbopuffer.com/docs/regions) | not applicable | Hosted networking |
| A228 | 21 public region URLs (11 AWS, 9 GCP, 1 Azure preview) | [regions](https://turbopuffer.com/docs/regions) | not applicable | Host names of the hosted service; count checked against the page |
| A229 | Roadmap: smarter cache warming | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Plan, no API described; the existing hint works |
| A230 | Roadmap: dashboard | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | No web interface; GET /docs and /dashboard 404 |
| A231 | Roadmap: Distinct aggregate | [roadmap](https://turbopuffer.com/docs/roadmap) | done | The query page documents Distinct and CountDistinct, and Reef answers so: \['blue','red'\] and 2; bytes -> 400. Only the roadmap still lists it as open |
| A232 | Roadmap: manual or automatic resharding in place | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | Not released in turbopuffer either |
| A233 | Roadmap: easy embedding model migrations | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | Not released in turbopuffer either |
| A234 | Roadmap: nested attributes | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | Not released in turbopuffer either |
| A235 | Managed BYOC (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Hosted offer |
| A236 | Positional index: tokens within a distance (Nov 2026, opt-in beta) | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | The full-text page publishes no request syntax; ContainsTokenSequence with an options object: 400 'Invalid token filter options'. Exact phrases work with ContainsTokenSequence |
| A237 | ApproxPercentile (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | P50 20.0, p99 40.0 over 0,10,20,30,40 |
| A238 | Avg aggregate (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Avg n: 20.0; Avg of \[Sub, e, s\] on datetimes: 86400000.0 |
| A239 | Min aggregate (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Min d: 2026-02-01T00:00:00.000000000Z |
| A240 | Max aggregate (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Max n: 40 |
| A241 | offset in grouped aggregation (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | group_by n, limit 2, offset 2: groups 20 and 30 |
| A242 | Fuzzy highlighting (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Fuzzy 'turbopufer', fragment_by word: text turbopuffer, match_ranges \[\[0,11\]\] |
| A243 | google/embeddinggemma-2 (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Works only when the operator runs an endpoint and registers the name |
| A244 | whitespace tokenizer (Nov 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Write 200; BM25 'write-ahead' matched |
| A245 | Native reranking (Oct 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Hosted models need an own configured endpoint |
| A246 | CJK tokenizer smartcn (Oct 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Schema 200, but Reef keeps longer words, so parts of a compound are not found. '我在北京大学学习计算机科学': BM25 '计算机', '科学', '北京', '大学' give no row; only '计算机科学' and '北京大学' match. '两台计算机网络': neither '计算机' nor '网络' matches. This agrees with row T98 (partial: jieba instead of the vendor's analyzer) and K59. Not compared with the hosted service. The vendor's published analyzer keeps 北京大学 whole too, but it splits 上海浦东国际机场 and finds 机场; Reef does not. |
| A247 | CJK tokenizer kuromoji (Oct 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Schema 200 and base forms work ('食べる' finds '寿司を食べました'), but compounds are not split. '関西国際空港に行きました': BM25 '関西', '国際', '空港' give no row; only '関西国際空港' matches. This agrees with row T99 (partial: janome without compound splitting) and K59. Not compared with the hosted service. |
| A248 | CJK tokenizer nori (Oct 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Compounds are split: 서울, 특별시 and 서울특별시 all match. See T100 for the comparison with the vendor's analyzer |
| A249 | create_namespace (Oct 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | True with schema.id: 200 and an empty ns; false on a missing ns: 404 |
| A250 | max_staleness_seconds (Oct 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | No effect on freshness, results are always current |
| A251 | nvidia/nemotron-3.5-embed models (Oct 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Only with an own registered endpoint |
| A252 | Rust client (Oct 2026), C# client (May 2026), Java, Go, Ruby, TypeScript clients | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Client libraries; only the Python SDK was run against Reef in this check |
| A253 | Pinning on BYOC, marketplaces, new regions, pricing changes, merchandise (all months) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Hosted service and company news; one row for all such changelog lines |
| A254 | Sharding generally available (Sep 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Does not scale capacity on one host |
| A255 | Sending the same sharding again on later writes | [roadmap](https://turbopuffer.com/docs/roadmap) | done | The same value -> 200. The page does not state the hosted answer; the sharding guide allows it |
| A256 | offset in queries (Sep 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Offset 3 of 5: ids 3, 4 |
| A257 | Monitor a copy: POST /v2/namespaces/:ns/async (Sep 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 202 with token and Location; poll has start_time, progress, progress_percent, finish_time |
| A258 | Native embedding (Aug 2026; beta Jul 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Built-in model is hashed word counts; real models need an own endpoint |
| A259 | Browse documents and metadata in the dashboard (Aug and May 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | No web interface |
| A260 | bytes data type (Aug 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | X "AAEC" written and read back |
| A261 | read_only namespaces (Aug 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | PATCH read_only true, then write 400 and query 200 |
| A262 | Order by up to 8 attributes (Aug 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 8 keys: 200; 9: 400 'A query can sort by at most 8 attributes'; \[\[c,asc\],\[n,desc\],...\]: ids 3,1,4,2,0 (limit probed now) |
| A263 | limit.per for full-text search (Aug 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Per c limit 1: one red and one blue row |
| A264 | Several aggregations in one query (Aug 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 7 labels answered together |
| A265 | Highlighting (Jul 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 'A dolphin swims.' fragment_range \[23,39\], match_ranges \[\[25,32\]\] |
| A266 | RRF weight per subquery (Jul 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | \["RRF",{rank_constant:10,weights:\[2,1\]}\]: 200, scores 0.2576 and 0.2372 |
| A267 | compute_attributes (Jul 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | VectorDist as v: {"id":0,"v":0.0} |
| A268 | i8 vector type (Jun 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | \[2\]i8 write and query, vector \[1,2\] returned |
| A269 | Late interaction (Jun 2026, private beta) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | \[\]\[2\]f32 with ann.late_interaction: query 200, row 1 |
| A270 | IP allowlisting (Jun 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | No setting |
| A271 | rerank_by for multi-queries (Jun 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Two subqueries fused into one result list |
| A272 | limit.per on ANN queries (Jun 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Per c limit 1: ids 0 and 1 |
| A273 | Case-insensitive fuzzy matching (Jun 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | TURBOPUFER with case_sensitive false: row 2; without: none |
| A274 | Namespace branching (May 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | branch_from_namespace: 200 'namespace branch successful', rows_affected 0 |
| A275 | Fuzzy filter (May 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Turbopufer with distance 1: row 2 |
| A276 | word_v4 tokenizer (May 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Default in the schema answer; v0 to v3 also accepted |
| A277 | list key permission (May 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | List key 200, read key 403 |
| A278 | Pin a namespace (Apr 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Workers of the same process, no reserved hardware |
| A279 | Sparse vector search (Apr 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | SparseKNN {a:2.0}: row 1, \$dist 2.0 |
| A280 | GCP to AWS copies (Apr 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Cross-region |
| A281 | Several vectors per document (Mar 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 8 vector columns in one document: 200 |
| A282 | Audit logs with SIEM (Mar 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | A file for the operator's log shipper (A199); GET /v1/audit_logs: 404 |
| A283 | BM25 k3 (Mar 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Accepted, and it has the documented effect: query 'cat cat cat' scores 0.836 with k3 0.001, 1.504 with 2.0, 2.051 with 8.0; k3 0 -> 400 |
| A284 | Regex index (Feb 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Regex wal(rus\|nut)\$: rows 1, 4; without regex:true: 400 't requires regex' |
| A285 | Rank by attribute (Feb 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | BM25 plus Attribute clicks: 400.64; Saturate with midpoint 100: 1.997 |
| A286 | Rank by distance (Feb 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Decay(Dist(d, date), midpoint 6h): 200, 0.780 |
| A287 | ContainsAnyToken (Jan 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 'fox dolphin': rows 1, 3 |
| A288 | remove_stopwords defaults to false (Jan 2026) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Schema answer remove_stopwords false |
| A289 | kNN exact search (Dec 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | More permissive than the documented 'requires filters' |
| A290 | Link several organizations to one account (Dec 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Hosted accounts and billing |
| A291 | Copy across organizations with source_api_key (Nov 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | partial | Only keys of the same server |
| A292 | copy_from_namespace with a different key (Nov 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | See the encryption rows |
| A293 | Sum aggregate (Nov 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Sum n: 100; Sum f: 15.0 |
| A294 | ContainsTokenSequence (Nov 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 'walrus is lazy': row 0 only |
| A295 | word_v3 tokenizer (Nov 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Schema accepted and BM25 query answered; segmentation not compared |
| A296 | ascii_folding (Nov 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | With ascii_folding true, BM25 'cafe' found 'café au lait' (probed now) |
| A297 | Rank by filter (Oct 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | BM25 plus \[c,Eq,red\]: 1.6367 = 0.6367 + 1 |
| A298 | patch_by_filter (Oct 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 50,000 rows patched |
| A299 | \[\]bool type (Oct 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Bools \[true\] inferred as \[\]bool and returned |
| A300 | Indexing state in metadata (Oct 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Index {"status":"up-to-date"}. 'updating' with unindexed_bytes and unindexed_rows was seen while a full-text index was built on 150,000 rows. |
| A301 | Prefix queries (Sep 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 'lazy wal' with last_as_prefix: rows 0, 1, 4 |
| A302 | disable_backpressure (Sep 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 200 where the same write without it gets 429 |
| A303 | Org-level option to enforce private networking (Sep 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Hosted networking |
| A304 | Eq on arrays (Aug 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Also for an undeclared \[\]; see the permissions rows |
| A305 | group_by (Aug 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | By c and b: two groups; DateTrunc and ForEachUnique also 200 |
| A306 | AnyLt (Aug 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | AnyLt 2: rows 0, 1 |
| A307 | AnyLte (Aug 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | AnyLte 2: rows 0, 1, 2 |
| A308 | AnyGt (Aug 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | AnyGt 2: rows 2, 3, 4 |
| A309 | AnyGte (Aug 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | AnyGte 2: rows 1 to 4 |
| A310 | float type (Jul 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Fl 1.5 returned |
| A311 | exclude_attributes (Jul 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Vector and t left out, the rest returned |
| A312 | Regex filter operator (Jul 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | See the regex index row |
| A313 | Listing namespaces is consistent (Jul 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | A list right after creating t1-a contains it (probed now) |
| A314 | Conditional writes (Jun 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | upsert_condition \[n,Lt,{"\$ref_new":"n"}\]: 200, rows_affected 1 |
| A315 | Multi-query API (Jun 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | BM25 and ANN subqueries: results with two row lists |
| A316 | Contains (Jun 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Tags Contains y: rows 1, 3 |
| A317 | ContainsAny (Jun 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Tags ContainsAny \[y,z\]: rows 1, 3 |
| A318 | Python async client (Jun 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | AsyncTurbopuffer query against Reef returned the row (probed now) |
| A319 | v2 query API and Count (May 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Count: 5 |
| A320 | v2 write API with patches (Apr 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | patch_columns rows_patched 2; patch_rows 1 |
| A321 | Max operator for full-text search (Apr 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Max of BM25 and a filter: 1.2577 |
| A322 | Not filter (Apr 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Not c Eq red: rows 1, 3 |
| A323 | Warm cache endpoint (Apr 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 202 ACCEPTED |
| A324 | f16 vector type (Mar 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | \[2\]f16 write and query 200 |
| A325 | Signed integers (Mar 2025, called i64 there) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Type int with -5 returned; the name 'i64' is refused with 400, the schema page names it int |
| A326 | datetime type (Mar 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 2015-01-20T12:34:56-04:00 returned as 2015-01-20T16:34:56.000000000Z |
| A327 | Custom tokenizers (Mar 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | word_v0 to v4, whitespace, pre_tokenized_array and the CJK names accepted |
| A328 | ContainsAllTokens (Mar 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 'lazy walrus': rows 0, 4 |
| A329 | base64 vectors (Mar 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | upsert_columns with 20,000 base64 vectors: 200, searchable |
| A330 | delete_by_filter (Feb 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | rows_deleted 29994 in the race probe |
| A331 | Product operator (Feb 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Product 2 of BM25: 2.5153 = 2 x 1.2577 |
| A332 | Full-text index on an existing attribute (Feb 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Schema change then BM25 'hi': row 1 |
| A333 | Type checking of filters (Jan 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | N Eq 'str': 400 "Expected int value for attribute 'n'" |
| A334 | Configurable consistency (Jan 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Strong and eventual: 200 |
| A335 | Per-namespace customer-managed keys (Jan 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | The same encryption sent again -> 200, another key name -> 400; a branch inherits the key. For speed see A171 |
| A336 | Order by attributes (Dec 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | order_by n desc: row 4; order_by with rank_by: 422 'duplicate field rank_by' |
| A337 | /v1/vectors routes (deprecated Dec 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | Only the /v1/namespaces forms exist |
| A338 | Eq null (Nov 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Zz Eq null on an unknown attribute: all 5 rows |
| A339 | NotEq null (Nov 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | C NotEq null: all 5 rows |
| A340 | Filters with 10,000 to 100,000 ids (Nov 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | The changelog states 50 ms |
| A341 | Schema changes in an upsert (Oct 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Write with only schema {t: full_text_search} on existing data: 200, then BM25 finds the row |
| A342 | copy_from_namespace (Sep 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 200 'namespace cloned successfully' |
| A343 | uuid type (Sep 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Schema id uuid: write 200, id returned, id 'zz' 400 'Expected id type uuid', metadata type uuid (probed now) |
| A344 | bool type (Sep 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | B true stored as bool, returned true (probed now) |
| A345 | 8 MiB attribute value limit (Sep 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | 8 MiB 200, one byte more 400 (probed now) |
| A346 | SOC 2 Type 2 (Sep 2024), SOC 2 Type 1 (Apr 2024), BAAs (Jul 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Company certification and contracts |
| A347 | Range operators Lt, Lte, Gt, Gte (Aug 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | D Gte 2026-02-03: rows 2, 3, 4; n Lte 3: row 1 (probed now) |
| A348 | Schema endpoint (Aug 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | GET /v1/namespaces/a/schema: 200 with every attribute; POST changes it (probed now) |
| A349 | Mark an attribute non-filterable (Aug and Jul 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | POST schema {t:{type:string,filterable:false}}: 200, then a filter on t: 400 't is not filterable' (probed now) |
| A350 | Document export (Jul 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | GET /v1/namespaces/a: ids, vectors, attributes; order by id over /v2 also works (probed now) |
| A351 | BM25 and hybrid search (May 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | BM25 and ANN in one multi-query: two ranked lists (probed now) |
| A352 | Prefix filtering of namespaces (May 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | GET /v1/namespaces?prefix=s&page_size=1: one id and next_cursor; SDK namespaces(prefix='pin25') lists 8 (probed now) |
| A353 | Named API keys (May 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | Keys have no display name |
| A354 | And, Or, range queries (Mar and Feb 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | And of an Or on id and n Lt 20: row 1 (probed now) |
| A355 | Number and array attribute types (Mar 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | An undeclared empty array is kept, without a type |
| A356 | API key read/write permissions (Mar 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | See the role rows |
| A357 | Recall measurement (Mar 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | _debug/recall num 10 top_k 10: avg_recall 1.0 (probed now) |
| A358 | Row-based upsert (Feb 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | upsert_rows 200 (probed now) |
| A359 | Namespace list (Feb 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | GET /v1/namespaces 200 (probed now) |
| A360 | Web dashboard (Feb 2024), time series in it (Oct 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | missing | No web interface; GET /metrics offers Prometheus figures instead (README, not probed) |
| A361 | String ids (Jan 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Id 'abc' written and found with id Eq (probed now) |
| A362 | Case-insensitive globs IGlob (Jan 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Needs glob:true in the schema, else 400 't requires glob' |
| A363 | Glob filter (Nov 2023) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Glob \*walrus: rows 3, 4 (probed now) |
| A364 | Filter by id (Dec 2023) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Id Eq and id NotIn \[1,2\]: right rows (probed now) |
| A365 | String attributes and mutable namespaces (Nov 2023) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Second upsert of the same ids 200; strings returned |
| A366 | Performance items without an API (faster cold queries, indexing queue, ANN v3, FTS v2 and similar) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Speed announcements of the hosted service; one row for all |
| A367 | An invalid request is answered with 400, not another status | [errors](https://turbopuffer.com/docs/errors) | partial | Malformed writes and queries get 400 with the documented body. Exception that counts as the difference: a copy_from_namespace or branch_from_namespace source that is not text (5, {}, \[\], source_namespace 3 or null) gives 403 'Source namespace access denied', even with the admin key. An unknown filter or rank_by operator gives 422 'Unknown operator: Foo' (SDK: UnprocessableEntityError). The errors page does not list 422, but a recorded hosted answer to an unknown filter operator (fixture error_filter, named in COMPATIBILITY.md) is also 422, so for filters that is not a gap; only the message text differs. |
| A368 | Vector columns made by embedded attributes count toward the limit of 8 vector columns | [limits](https://turbopuffer.com/docs/limits) | done | 4 embedded attributes plus 4 vector columns: 200, and the schema shows 8 vector columns. 4 plus 5: 400 'A namespace can have at most 8 vector attributes'. |
| A369 | Eventually consistent query on a sharded namespace (shards may answer from different points in time) | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Num_shards 8, consistency {level: eventual}: 200, Count 100 of 100, by HTTP and by SDK 3.5.0. 244 eventual reads by 3 readers during 39 rewrites of 100 rows: none mixed two versions. Reef reads one snapshot, which is stricter than the page. |
| A370 | Rows that begin to match a patch_by_filter between its two phases are missed | [guarantees](https://turbopuffer.com/docs/guarantees) | done | Patch_by_filter over 40,000 rows while 170 matching rows were inserted and 170 moved out of the filter: 200, all 170 new rows left unpatched, none of the moved rows patched. |
| A371 | CAP: favor availability over consistency through the query configuration when object storage is unreachable | [guarantees](https://turbopuffer.com/docs/guarantees) | not applicable | There is no separate object storage. With the database write lock held from outside, strong and eventual queries both answered 200 from the same local file. |
| A372 | An empty permission array means no access | [permissions](https://turbopuffer.com/docs/permissions) | done | Page data: \["groups","Contains","design"\] returns nothing, \["user_ids","Contains",123\] returns 1 and 2, \["groups","ContainsAny",\["design","eng"\]\] returns 3. Documents with \[\] never match; the public one is found through is_public. |
| A373 | uuid permission ids take less storage than string ids | [permissions](https://turbopuffer.com/docs/permissions) | partial | The bills and approx_logical_bytes count a uuid with 16 bytes: 56000 against 116000 bytes written for 1,000 documents with 3 ids each. Storage is not smaller: uuids are kept as text, and 5,000 documents give a database file of 3,051,520 bytes with either type. |
| A374 | Official SDKs retry up to 4 times (writes up to 6), back off from 250 ms, and have a maximum retries option | [errors](https://turbopuffer.com/docs/errors) | not applicable | Client behaviour. Against a stub that always answers 503, SDK 3.5.0 sent 5 attempts for a query and also for a write (so 4 retries, not 6), with gaps from about 0.2 to 1.9 s; max_retries=1 gave 2 attempts. How Reef's retry headers act on it is in A43 and K61. |
| A375 | With a customer-managed key, ALL namespace objects are encrypted with that key | [encryption](https://turbopuffer.com/docs/encryption) | partial | Namespace written with key-1, then the raw SQLite and WAL files searched: the attribute value and the text of a full-text attribute are not found, but the document id, the attribute name and the namespace name are readable in clear text. The README states this; row A164 (done) mentions it only in its note. |
| A376 | Data written before a key rotation stays readable while the previous key versions are kept active under the same key name | [encryption](https://turbopuffer.com/docs/encryption) | missing | After the bytes of key-1 were replaced and Reef restarted, a query and a write of the existing namespace give 503 'Incorrect namespace key'. A list of two versions under one name in the key file stops the server at startup, so old and new versions cannot be active together. Closely related to A173, which covers only new writes. |
| A377 | All filter operators work in filter-only search (Nov 2024) | [roadmap](https://turbopuffer.com/docs/roadmap) | done | Order by id with Eq, NotEq, In, NotIn, Lt, Lte, Gt, Gte, Glob, NotGlob, IGlob, NotIGlob, Regex, Contains, NotContains, ContainsAny, NotContainsAny, AnyLt, AnyLte, AnyGt, AnyGte, ContainsAllTokens, ContainsAnyToken, ContainsTokenSequence, Fuzzy, And and Not each return the right rows of a 4-row namespace; Or was checked inside an And. |
| A378 | Notice that gcp-us-central1 is compute-constrained; choose another region for new workloads | [regions](https://turbopuffer.com/docs/regions) | not applicable | Advice about hosted capacity; the page text was read, no probe. |
| A379 | FIPS-compliant AWS endpoints for BYOC and cross-region PrivateLink (Oct 2025) | [roadmap](https://turbopuffer.com/docs/roadmap) | not applicable | Hosted networking and BYOC; the page text was read, no probe. Could be merged into row A253. |

<a id="k-rows"></a>

## Official SDKs (Python 3.5.0, TypeScript 2.16.0)

| No. | Feature | Documentation | Status | Difference or evidence |
| --- | --- | --- | --- | --- |
| K1 | client.namespaces(prefix, page_size, cursor) with auto-paging | Python SDK: _client.py Turbopuffer.namespaces | done | Prefix 'cj', page_size 2 gave pages \[cjkuromoji, cjnori\] and \[cjsmartcn\]; page_size=1000 accepted. |
| K2 | namespace.write() | Python SDK: resources/namespaces.py write | done | Status, message, rows_affected, rows_upserted/patched/deleted, billing (with query part for conditional and filter writes) and performance are present. |
| K3 | write: upsert_rows, upsert_columns (lists, packed list, base64, numpy), patch_rows, patch_columns, deletes | Python SDK: types/namespace_write_params.py | done | Rechecked by reading back: a packed list and a 2-D numpy array both gave \[\[1,2\],\[3,4\]\]. Patching a vector or an embedding source gives 400, as documented. |
| K4 | write: upsert_condition, patch_condition, delete_condition, \$ref_new | Python SDK: types/namespace_write_params.py | done | upsert_condition ('k','Lt',{'\$ref_new':'k'}) that does not hold gave rows_upserted 0 and no upserted_ids. The passing cases are from the first mapping. |
| K5 | write: delete_by_filter, patch_by_filter, and \*_allow_partial | Python SDK: types/namespace_write_params.py | done | rows_remaining=true was now reached for patch_by_filter: 60,000 matching rows gave 400 without allow_partial |
| K6 | write: return_affected_ids, distance_metric (both values), schema, create_namespace true/false, disable_backpressure | Python SDK: types/namespace_write_params.py | done | Id lists are right and absent when empty; create_namespace=True needs an id type (400 otherwise); False on a missing namespace gives 404 |
| K7 | write: copy_from_namespace (string or {source_namespace}) | Python SDK: types/copy_from_namespace_params.py | done | 200 'namespace cloned successfully', rows_affected 6, from a plain request and from the SDK. |
| K8 | copy source_region with another region (write, copy_from, start_copy_from) | Python SDK: types/copy_from_namespace_params.py source_region | not applicable | No copy between regions. |
| K9 | copy source_api_key of another organization (write, copy_from, start_copy_from) | Python SDK: types/copy_from_namespace_params.py source_api_key | not applicable | Only keys known to this server work. |
| K10 | write: branch_from_namespace (string or {source_namespace}) | Python SDK: types/branch_from_namespace_params.py | done | 200 'namespace branch successful'; a missing source gives 404, an existing destination 400; the branch inherits read_only, as documented. |
| K11 | write: encryption {mode: default} and {mode: customer-managed, key_name} on a new namespace | Python SDK: types/encryption_param.py CustomerManaged, Default | partial | key_name names an entry of the local keyring; no KMS is called. |
| K12 | write: encryption on an existing namespace | Python SDK: types/namespace_write_params.py encryption, [write#param-encryption](https://turbopuffer.com/docs/write#param-encryption) | done | The unchanged field is accepted with every write. A different one gives 400, as the encryption guide says that the key cannot be changed |
| K13 | encryption.encryption_context | Python SDK: types/encryption_param.py CustomerManaged.encryption_context | not applicable | Refused. The field only has meaning with AWS KMS. |
| K14 | write: sharding {num_shards} on the first write or with a copy | Python SDK: types/sharding_config_param.py | done | 8 and 256 shards accepted; 257 gives 400 'num_shards must be between 1 and 256', which equals the documented upper limit (hosted default is 8). |
| K15 | write: the same sharding repeated on a later write | Python SDK: types/namespace_write_params.py sharding | done | The same value -> 200, another one -> 400, as the sharding guide says |
| K16 | namespace.branch_from(source_namespace) | Python SDK: resources/namespaces.py branch_from | done | 200 OK, sync and async client. |
| K17 | namespace.copy_from(source_namespace, dest_encryption, source_api_key, source_region) | Python SDK: resources/namespaces.py copy_from | done | rows_affected 6. Through the SDK this runs as 202 plus polling, and the polled result has no performance field (optional in the type). |
| K18 | namespace.start_copy_from(all parameters) | Python SDK: resources/namespaces.py start_copy_from | done | 202 with {token} and a Location header to /v1/namespaces/\<name>/operations/\<token>. |
| K19 | namespace.poll_copy_from(token) | Python SDK: resources/namespaces.py poll_copy_from | done | Finished with result.success rechecked in the TypeScript SDK; an unknown token gives 404 'Operation not found'; a copy of a missing source ends in a 404 error. |
| K20 | Prefer: respond-async, 202 and transparent polling (used by default for copy_from and recall) | Python SDK: lib/respond_async.py, [api-overview#asynchronous-requests](https://turbopuffer.com/docs/api-overview#asynchronous-requests) | done | The wire log shows POST 202 with preference-applied: respond-async, then GET /operations/\<token>, for copy_from() and recall(). |
| K21 | namespace.delete_all() | Python SDK: resources/namespaces.py delete_all | done | {status: OK}; exists() is False afterwards. |
| K22 | delete_all() of a namespace that does not exist | TypeScript SDK: CHANGELOG.md 'the delete 404', [delete-namespace](https://turbopuffer.com/docs/delete-namespace) | done | NotFoundError is raised, as documented |
| K23 | namespace.exists() | Python SDK: resources/namespaces.py exists | done | True for an existing namespace, False for a missing one. |
| K24 | namespace.metadata() | Python SDK: resources/namespaces.py metadata | done | All required fields present. index 'updating' with unindexed_bytes and unindexed_rows was now produced: after adding full-text search to 60,000 rows it counted down ... |
| K25 | metadata branching {parent} | Python SDK: docs/metadata branching (not in the SDK type, [metadata](https://turbopuffer.com/docs/metadata) | done | A branch shows {parent: 'a', depth: 1}; metadata().branching works in Python. depth is an extra field of Reef. |
| K26 | metadata pinning.status.updated_at | Python SDK: types/namespace_metadata.py PinningStatus.updated_at | partial | The field is absent and reads as None. With _strict_response_validation=True, metadata() of a pinned namespace therefore raises APIResponseValidationError. |
| K27 | namespace.update_metadata(read_only, pinning) | Python SDK: resources/namespaces.py update_metadata | done | read_only=True makes writes and update_schema fail with 400 'Writes not permitted. This namespace is read-only.'; False allows them. |
| K28 | update_metadata() response: encryption | Python SDK: docs/update-metadata, [update-metadata](https://turbopuffer.com/docs/update-metadata) | partial | Only the value for default encryption differs (false instead of true). The SDK type does not fit the hosted form either. |
| K29 | pinning.replicas | Python SDK: types/pinning_config_param.py replicas | partial | Replicas are local read workers, at most 8, not separate machines. |
| K30 | namespace.schema() | Python SDK: resources/namespaces.py schema | done | Types and options returned and parsed. It adds full_text_search null, and filterable null on id and vector. The distance metric is left out |
| K31 | sparse_knn in the answers of schema() and update_schema() | Python SDK: types/attribute_schema_config.py sparse_knn | done | Both answers contain it, and a copied schema keeps it. The recording of the hosted service in the SDK comparison (Blowfish fixture m7_schema) leaves it out of schema(), so that comparison runs with REEF_LEGACY_SCHEMA=1, which leaves it out |
| K32 | ann.distance_metric in the answer of schema() | Python SDK: types/attribute_schema_config.py AnnAnnConfig.distance_metric | partial | The metric can be read from schema() only if it was written out when the namespace was created; otherwise ann is true. The SDK type allows both forms and the docs point to metadata(), so the hosted form of this v1 route is unconfirmed. |
| K33 | namespace.update_schema(schema) | Python SDK: resources/namespaces.py update_schema | done | {drop: true} removed attribute f, embed null removed the embedding, full_text_search was added to 60,000 existing rows. |
| K34 | namespace.hint_cache_warm() | Python SDK: resources/namespaces.py hint_cache_warm | done | HTTP 202 with {status: ACCEPTED, message: 'cache warm hint accepted'}, exactly as documented; a missing namespace gives 404. |
| K35 | namespace.query() | Python SDK: resources/namespaces.py query | done | Rows, aggregations and aggregation_groups have the documented shape; every documented billing and performance field is present, last_included_write_at included. |
| K36 | query: limit (int, {total, per}), top_k, offset, order_by, filters, include_attributes, exclude_attributes, distance_metric, vector_encoding, compute_attributes | Python SDK: types/namespace_query_params.py | done | Rechecked against computed answers: \$dist equals the calculated euclidean_squared values, and distance_metric overrides it to cosine; limit.per gave one row per cat |
| K37 | query: consistency strong and eventual with max_staleness_seconds | Python SDK: types/namespace_query_params.py ConsistencyStrong, ConsistencyEventual | done | Strong rechecked in Python, eventual with 9 seconds in TypeScript; bounds 1 to 3600 are from the first mapping. |
| K38 | decode_vector / decode_vector_numpy / decodeVector with dtype f16 or i8 on base64 answers | Python SDK: lib/vector.py decode_vector, [query#param-vector_encoding](https://turbopuffer.com/docs/query#param-vector_encoding) | done | Reef sends little-endian float32 for every element type, as the query page says. Called with dtype f16 or i8, both SDK helpers contradict that page and misread the numbers, without an error; without dtype they are right. |
| K39 | rank_by ANN, kNN, late-interaction ANN and kNN, SparseKNN | Python SDK: types/custom.py RankByAnn, RankByAnnMulti, RankByKnn, RankByKnnMulti, RankBySparseKnn | done | ANN distances rechecked against calculated values, also with a numpy query vector. The kNN, late-interaction and working SparseKNN queries are from the first mapping. |
| K40 | rank_by ANN or kNN with Embed, and EmbedParams.model | Python SDK: types/custom.py RankByAnnExpr, RankByKnnExpr | done | ('t','ANN',('Embed','coral')) rechecked on a namespace embedded by a provider; the kNN and explicit model forms are from the first mapping. |
| K41 | Hosted model names for embed, Embed and rerank_by | Python SDK: types/attribute_embed_config_param.py model | partial | The names work only after the operator registers a provider; otherwise only local/hash-v1 and local/lexical-v1 exist. |
| K42 | rank_by BM25 (string, list, last_as_prefix), Sum, Max, Product, Filter, Attribute, Saturate, Decay, Dist, attribute order | Python SDK: types/custom.py RankByText, RankByAttributes | done | Rechecked by value: Sum of Product 2 x BM25, a filter clause and Saturate(Attribute n, midpoint 3) gave the exact expected parts (n=3 scores 0.5, n=5 scores 0.625). |
| K43 | All filter operators, FuzzyParams, last_as_prefix | Python SDK: types/custom.py Filter | done | 17 forms sampled again on different data, among them null tests, AnyGte, IGlob, Regex, Fuzzy, token sequence, last_as_prefix and nested Not/Or: all returned exactly the ... |
| K44 | aggregate_by, group_by and aggregate expressions | Python SDK: types/custom.py AggregateBy, AggregateExpr, DateUnit, NumericType, GroupBy | done | All 8 functions in one request gave the right values; nine give 400, which is the documented maximum of 8. Mul, Least, DatePart and Cast are right |
| K45 | Highlight and HighlightConfigParams | Python SDK: types/highlight_config_params.py | done | Sentence fragments with fragment_range \[0,20\] and match_ranges \[\[10,13\]\] point at 'fox'. The other fragment and offset values are from the first mapping. |
| K46 | compute_attributes: VectorDist, BM25, Attribute, kNN with Embed | Python SDK: types/custom.py Expr, ExprVectorDist | done | The gap of the first mapping is closed: a computed BM25 score came back beside an ANN ranking (0.518 and 1.015), together with an Attribute and a Highlight. A bare Attribute needs a uint attribute; int gives 400 (T29). |
| K47 | query rerank_by (model, attribute, query) | Python SDK: types/rerank_model_params.py | done | Local/lexical-v1 put id 2 first for 'reef 2' with the rerank score in \$dist; cohere/rerank-v3.5 through a stub provider also gave 200. |
| K48 | namespace.multi_query(queries, consistency, limit, offset, rerank_by, vector_encoding) | Python SDK: resources/namespaces.py multi_query | done | Results keep the order of the queries (rows, then aggregations). RRF works. offset without rerank_by gives 400 and 17 queries give 400, both as documented. |
| K49 | namespace.explain_query() | Python SDK: resources/namespaces.py explain_query, [explain-query](https://turbopuffer.com/docs/explain-query) | done | plan_text returned for vector with filter, attribute order and aggregates. The wording is Reef's own; the docs call the format unstable. |
| K50 | namespace.recall(num, top_k, filters, rank_by, include_ground_truth) | Python SDK: resources/namespaces.py recall | done | ground_truth has one entry per search with query_vector and nearest_neighbors including vector and \$dist, as documented. num=2 with rank_by gives 400. |
| K51 | Attribute types: scalars, arrays, \[N\]f32, \[N\]f16, \[N\]i8, {}f16, \[\]\[N\]f32 | Python SDK: types/attribute_schema_config_param.py type | done | Rechecked by round trip: uint, float, bool, uuid, datetime and their arrays; a -04:00 time came back as the right UTC time. Dates return with 9 fractional digits |
| K52 | Schema: filterable, glob, regex, fuzzy, sparse_knn, embed (string, config with attribute and dims, null) | Python SDK: types/attribute_schema_config_param.py | done | Accepted together on write and used by filters; embed null works. The attribute and dims form is from the first mapping |
| K53 | Schema: ann true, or {distance_metric}, or {late_interaction: true} | Python SDK: types/attribute_schema_config_param.py Ann, AnnAnnConfig | done | {distance_metric, late_interaction: true} on \[\]\[2\]f32 accepted. ann=false on a dense vector gives 400 'Dense vectors require ann=true', in line with 'required true for ... |
| K54 | ann {distance_metric, late_interaction: false} on a dense vector | Python SDK: types/attribute_schema_config_param.py AnnAnnConfig.late_interaction | partial | Writing out the documented default value is refused. The hosted answer is unconfirmed. |
| K55 | full_text_search: boolean and the 9 typed config fields | Python SDK: types/full_text_search_config_param.py, [schema#param-full_text_search](https://turbopuffer.com/docs/schema#param-full_text_search) | done | True gives all defaults of the schema page, also k3 8.0, which the SDK type lacks. remove_stopwords defaults to false, as the schema page says |
| K56 | full_text_search: case_sensitive true with stemming or remove_stopwords | Python SDK: types/full_text_search_config_param.py case_sensitive | partial | Refused, although no page names this limit; the hosted behaviour is unconfirmed. |
| K57 | language: all 18 values | Python SDK: types/language.py Language | done | Sampled: French, Russian and Turkish stemming joined related word forms; German did not join laufen and laufende. Turkish refuses remove_stopwords with 400 |
| K58 | tokenizer: pre_tokenized_array, word_v0 to word_v4, whitespace | Python SDK: types/tokenizer.py Tokenizer, [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | done | Now compared by behaviour, and it fits the page: word_v0 drops emoji, word_v1 keeps ideographs joined, word_v2 splits them, word_v3 and v4 keep foo.bar whole, whitespace ... |
| K59 | tokenizer: smartcn, kuromoji, nori | Python SDK: types/tokenizer.py Tokenizer, [fts#tokenizers](https://turbopuffer.com/docs/fts#tokenizers) | partial | Local dictionaries approximate the hosted analyzers, so word boundaries can differ; no hosted comparison was possible. |
| K60 | Client options: compression, telemetry, raw and streaming responses, error classes | Python SDK: _client.py Turbopuffer.__init__ | done | With compression on, a 300-row write was accepted and the answer came back as content-encoding gzip; telemetry did no harm; a wrong key raised AuthenticationError. |
| K61 | Client options: max_retries and server retry headers | Python SDK: _base_client.py _should_retry, [errors#retries](https://turbopuffer.com/docs/errors#retries) | done | With REEF_WRITE_BYTES_PER_SECOND=2000 a write got 429 with retry-after-ms 987 and Retry-After 1; the SDK waited and succeeded after about 1 s. |
| K62 | Client options: environment variables, default_namespace, with_options, timeout | Python SDK: _client.py Turbopuffer.__init__, copy | done | TURBOPUFFER_API_KEY and TURBOPUFFER_BASE_URL alone reach Reef; with_options works; a tiny timeout raised APITimeoutError. |
| K63 | Client option: region | Python SDK: _client.py Turbopuffer.__init__ region | not applicable | The SDK itself refuses region with a base_url that has no {region} placeholder. Use base_url alone for Reef, or a base_url such as http://{region}:8787 for an adapter that always sends a region. |
| K64 | AsyncTurbopuffer: all methods, with the default client and DefaultAioHttpClient | Python SDK: resources/namespaces.py AsyncNamespacesResource | done | Every method and async paging ran with both clients and gave the expected values. |
| K65 | TypeScript client.namespaces() and namespace.exists() | TypeScript SDK: client.d.ts namespaces | done | SDK 2.16.0 rerun: auto-paging with page_size 2 returned 8 names; exists gave true and false. |
| K66 | TypeScript namespace.write() | TypeScript SDK: resources/namespaces.d.ts write, NamespaceWriteParams | done | Rerun over 11 calls, all 200: rows, Float32Array columns, patches, patch_condition, upsert_condition with \$ref_new, delete_condition, both filter writes with ... |
| K67 | TypeScript namespace.query() | TypeScript SDK: resources/namespaces.d.ts query, NamespaceQueryParams | done | Rerun over 4 calls: rows, computed attributes, groups and rerank order were right. |
| K68 | TypeScript namespace.multiQuery() | TypeScript SDK: resources/namespaces.d.ts multiQuery | done | Rerun: RRF with rank_constant 20, weights \[1,2\], limit {total: 2} and offset 1 gave 2 rows; the scores 3/22 and 3/23 fit the formula. |
| K69 | TypeScript namespace.explainQuery() | TypeScript SDK: resources/namespaces.d.ts explainQuery | done | plan_text 'vector-exact (6 documents) -> Exact ranking -> Project'. |
| K70 | TypeScript namespace.recall() | TypeScript SDK: resources/namespaces.d.ts recall | done | {avg_ann_count: 2, avg_exhaustive_count: 2, avg_recall: 1}. |
| K71 | TypeScript namespace.schema() | TypeScript SDK: resources/namespaces.d.ts schema | done | Returned every attribute. |
| K72 | TypeScript namespace.updateSchema() | TypeScript SDK: resources/namespaces.d.ts updateSchema | done | Added attribute z. |
| K73 | TypeScript namespace.metadata() | TypeScript SDK: resources/namespaces.d.ts metadata | done | Row count 6, index up-to-date, encryption {mode: default}, last_write_at present. |
| K74 | TypeScript namespace.updateMetadata() | TypeScript SDK: resources/namespaces.d.ts updateMetadata | partial | read_only false and pinning null accepted. The answer has encryption {sse: false}, because Reef does not encrypt by default (S194). |
| K75 | TypeScript namespace.hintCacheWarm() | TypeScript SDK: resources/namespaces.d.ts hintCacheWarm | done | {status: ACCEPTED, message: 'cache warm hint accepted'}. |
| K76 | TypeScript namespace.copyFrom() | TypeScript SDK: resources/namespaces.d.ts copyFrom | done | rows_affected 6 with dest_encryption key k1. |
| K77 | TypeScript namespace.branchFrom() | TypeScript SDK: resources/namespaces.d.ts branchFrom | done | 200 'namespace branch successful'. |
| K78 | TypeScript namespace.startCopyFrom() | TypeScript SDK: resources/namespaces.d.ts startCopyFrom | done | Returned a token. |
| K79 | TypeScript namespace.pollCopyFrom() | TypeScript SDK: resources/namespaces.d.ts pollCopyFrom | done | Finished with result.success, rows_affected 6. |
| K80 | TypeScript namespace.deleteAll() | TypeScript SDK: resources/namespaces.d.ts deleteAll | done | {status: OK}. 404 for a missing namespace. |
| K81 | write: upsert_columns.vector as one flat list of numbers in the JSON body | TypeScript SDK: resources/namespaces.d.ts Columns.vector (Array<Vector> \| Array<number> \| string); Python SDK: types/columns_param.py vector (VectorParam) | done | {"id":\[9,10\],"vector":\[9,1,10,1\]} -> 200 and the same rows as a list of lists, over plain HTTP and through the TypeScript SDK 2.16.0. Only the SDK types name this form; the hosted answer is unconfirmed. |
| K82 | write: packed vector column (one base64 string or flat list) for a vector attribute that is not named vector | Python SDK: _utils/_transform.py _encode_write_vectors; TypeScript SDK: resources/namespaces.d.ts Columns index signature | done | A flat list, a 1-D NumPy array or one base64 string for x: {type: \[2\]f32} -> 200, on a new and on an existing namespace, through both SDKs. Any attribute with a declared dense vector type takes the packed form. No page describes it; the hosted answer is unconfirmed. |
| K83 | Failed operation: OperationError with status_code and detail {status, error, help_url} | Python SDK: types/operation_error.py OperationError, Detail | done | Polling a copy from a missing source -> finished with result.error {status_code: 404, detail: {error: 'Namespace zz not found', status: 'error'}}, parsed as OperationError. copy_from() raises NotFoundError with the same body. help_url is absent, which the type allows (optional, 'Only present on some errors'). |
| K84 | Client telemetry: X-turbopuffer-Client-Telemetry, X-Request-Id and the answer header X-turbopuffer-Client-Telemetry-Sample-Rate | Python SDK: lib/telemetry.py; TypeScript SDK: client.d.ts telemetry | not applicable | With telemetry=True all 20 queries carried X-Request-Id and 19 carried the telemetry header (the first has nothing to report yet); all got 200. Reef does not use them and sends no sample rate. The headers only feed the vendor's own traces. |
| K85 | Per-request options extra_headers, extra_query, extra_body and timeout on every method | Python SDK: resources/namespaces.py (all methods), _client.py namespaces | done | Extra_query {'prefix':'pa'} listed only pa1 and pa2, and an unknown query parameter is ignored; extra_body {'limit':3} overrode limit 1 and gave 3 rows; an unknown body field -> 400 "Unsupported query option 'nonsense'"; extra_headers accepted; a tiny timeout -> APITimeoutError. |
| K86 | Opting out of asynchronous mode with a prefer header of your own | Python SDK: lib/respond_async.py prepare_options | done | Extra_headers={'prefer':'wait=1'} on copy_from() and recall() -> one POST answered 200, no polling, with performance in the copy answer. The SDK looks only at the headers of the request: 'prefer' (lower case) in default_headers is replaced by respond-async -> 202 and polling. 'Prefer' (capital) sends both values, and Reef then answers 200. |
| K87 | Timeout during transparent polling | Python SDK: lib/respond_async.py _Timeout | done | Copy_from of 60,000 documents with timeout=0.8 -> POST 202, one GET, APITimeoutError after 0.82 s; the copy went on and the namespace then had 60,000 rows. |
| K88 | CopyFromNamespaceOperation Running: status, start_time, progress, progress_percent | Python SDK: types/copy_from_namespace_operation.py Running | done | Polling a copy of 60,000 documents: running with 'copy: queued' (no percent yet), then 'copy: cloning documents' with progress_percent 1.0, 6.0, 9.0 up to 98.0, then finished with finish_time and result.success. |
| K89 | namespace argument of the resource methods (overrides the client's default namespace) | Python SDK: resources/namespaces.py namespace parameter; types/\*_params.py namespace | done | On the resource of namespace f, query(namespace='pa1') returned the 5 rows of pa1 and metadata(namespace='pa1') gave approx_row_count 5. |
| K90 | Client options default_headers, default_query, set_default_headers and TURBOPUFFER_CUSTOM_HEADERS | Python SDK: _client.py Turbopuffer.__init__ (default_headers, default_query), copy (set_default_headers) | done | Default_query {'prefix':'pb'} filtered the list; headers from default_headers and from the environment variable were on the wire, and copy(set_default_headers=...) replaced the earlier ones; Reef answered 200 each time. |
| K91 | Client-side performance fields (client_total_ms, client_response_ms, client_body_read_ms, client_deserialize_ms, client_compress_ms) | Python SDK: lib/performance.py ClientPerformance, types/query_performance.py | done | All five were present beside the server fields after a query and a multi_query. In TypeScript they are also on write answers. An answer that ran as 202 plus polling (copy_from) has no performance, see K17. |
| K92 | raw_rows on query answers | Python SDK: lib/rows.py RowsResponse.raw_rows | done | Raw_rows gave \[{'id': 0, 'a': 0}\], equal to rows; row\['a'\] and row.a both worked. |
| K93 | TypeScript client options: compression, telemetry, timeout, connectTimeout, idleTimeout | TypeScript SDK: client.d.ts ClientOptions | done | SDK 2.16.0: 300 rows written with compression, telemetry, connectTimeout 500 and idleTimeout 500 -> 200, rows_affected 300; timeout 1 -> APIConnectionTimeoutError. |

<a id="gaps"></a>

## What is missing or partial, by value

All 246 partial and missing rows are here, grouped by cause. The value is the highest one that a reviewer gave to a row of the group. The row numbers point to the tables above.

### High value

* **No hosted embedding models** (partial). The documented model names work only after the operator sets up an endpoint. The built-in `local/hash-v1` only compares words. All external models share one address and token. (D55, D94 to D119, S90, V8, T157, Q18 to Q20, Q193, W106, A243, A251, A258, K41)
* **No hosted reranking models** (partial). Without an endpoint there is only `local/lexical-v1`, which counts shared words. With one, a server can use only one external reranker at a time. (D142, D155 to D161, T156, Q98 to Q99, Q217, A245)
* **No query and document prompts by default** (partial). Reef sends the text unchanged unless the operator sets templates. Models that treat queries and documents differently can lose quality without a warning. (D127)
* **Fewer queries at the same time** (partial). The limit of 16 per namespace matches the documentation. Reef also has its own guard for the whole server, which runs 8 at once by default; `REEF_MAX_CONCURRENT_QUERIES` changes it. Several namespaces with queries share these places. With slow vector queries, 16 clients got half of their answers as 429. Parallel scans slow each other down a lot. (A112, A69, A71, Q95)

### Medium value

* **`encryption` cannot be changed on a later write** (missing). Reef accepts the unchanged setting and answers 400 to another one. The pages contradict each other about changing it. (W117)
* **Default storage is not encrypted** (missing and partial). The documentation promises AES-256 by default. Reef encrypts only namespaces with a customer-managed key. (A163, A184)
* **Encrypted namespaces have no index** (partial). Every query reads all documents. On 20,000 documents a filter took 379 ms instead of 49 ms, and a vector search 1,614 ms instead of 20 ms. (A171)
* **Slow phrase filter for common words** (partial). `ContainsTokenSequence` uses the index only when one of the words is rare. (F98)
* **Formulas around sparse vectors read every document** (partial). A plain SparseKNN ranking uses an index. (S87)
* **No index for late interaction** (partial). ANN on `[][N]f32` is an exact scan, so the time grows with the namespace. About 6,000 documents of 100 token vectors reach the 30 s limit. (S49, V26)
* **Vector recall can fall below 90 %** (partial). This concerns columns that do not fit `REEF_VECTOR_CACHE_BYTES`, under a filter that keeps more than a quarter of the documents but leaves out those nearest to the query: 0.88 to 0.90 in a test. Everything else is ranked exactly or tested before it is probed. With real embeddings of 1,536 dimensions, most of them synthetic copies, the mean at 100,001 rows was 0.97, but one of 60 questions found none of its ten rows ([measurement](PLAN-USE-CASES.md#real-embeddings)). (F106)
* **Branches are not made in constant time** (partial). The time grows with the number of documents: 5.5 s for 200,000. Other writes wait meanwhile, and one failed with 503 after 15 s. (W89, Q206, V95, D3)
* **A write-only key can do less** (partial, kept on purpose). Conditional writes, filter writes, returned IDs, copies and branches also need the read role, because their results would disclose document contents. (A6, W5, W159)
* **Too many stopwords outside English** (partial). In 12 languages Reef removes ordinary words that the vendor keeps. A search for such a word finds nothing. (T135)
* **Chinese and Japanese words are split differently** (partial). Reef uses other dictionaries, so some searches miss documents that the vendor's analyzer finds. (T98 to T99, K59, A246 to A247)
* **No i8 embeddings** (missing and partial). Twelve listed models offer them. Reef answers 400. (D123, D58)
* **Long texts are cut by estimated tokens** (partial). Reef counts 4 bytes per token. A text with more tokens per byte can still exceed the context of the model, which may refuse it. (D125)
* **Recall works only for a column named `vector`** (missing and partial). Other columns need your own query vector. The `Embed` form is refused. (V38, V52)
* **`explain_query` shows little** (partial). It names the path in one line. It does not show which conditions run before or after the ranking. (Q185, Q184)
* **Lower speed and throughput** (partial). There is one process and one writer. A namespace answered about 200 small queries per second. The documentation says more than 5,000. (A97, A110, A96, A98, Q3 to Q4, Q209, W204)
* **Replicas are workers of one process** (partial). They help vector queries up to the CPU limit. They do not add machines and do not speed up scans. (S246, S184, Q213)
* **Copy from another region is refused** (partial). Only the name set in `REEF_REGION` is accepted. The backup and the recovery example need different values of it. (D19, D189)
* **API keys are managed in a file** (partial). There is no page or API for them. The server reads the file again when it changes. (A2)
* **No MCP server** (missing). The documentation offers it only through the Parallel connector. The same queries work over HTTP. (Q163 to Q167)

### Low value

* **Pinning status is unsteady** (missing and partial). The replica numbers are 0 until the first query and again after each write. `updated_at` is absent. Pinning does not load the namespace by itself, also not one with shards. (S168 to S169, S171, S238, V85, K26)
* **Cache and search counters mean less** (partial). `cache_hit_ratio` is 0 and the temperature is `cold` unless the namespace is pinned. `exhaustive_search_count` counts documents read, not documents without an index. (Q133 to Q134, Q137, A108)
* **Other status codes and retry headers** (missing and partial). Examples are 503 instead of 408 and 403 for a copy source that is not text. For a query over its time limit and for a missing encryption key Reef tells the SDKs not to retry. (A79, A367, A60, A43, A64, A72, A74, A50)
* **Dutch stemming differs** (partial). Reef uses a newer algorithm than the vendor's library. About 9 % of the tested words miss a word form that the vendor finds. (T119)
* **Rare Latin letters are not folded** (partial). `ascii_folding` handles the usual European letters, but 360 of 1,128 tested letters fold differently from the vendor. (T137)
* **Empty word highlights** (partial). `fragment_by: word` finds nothing for tokens such as `max_tokens` or `3.14`. (T77)
* **No proximity filter** (missing). Tokens within a distance cannot be searched. This is a private or opt-in beta at turbopuffer. (T51, A236)
* **Deeply nested filters** (partial). `And`, `Or` and `Not` stop at 64 levels. (F13)
* **`$ref_new` inside a list is refused** (partial). The hosted behaviour is not known. (W42)
* **Copies between servers or organizations** (partial). `source_api_key` accepts only keys of the same server. The export command can move data instead. (W76, V99, D21, A291)
* **No cloud key service** (missing and partial). Key names point to a local key file. There are no key versions, so old data cannot be read after a key is replaced. (W113 to W114, D26, A165, A173, A376, K11)
* **Names and ids stay readable in an encrypted namespace** (partial). The values are encrypted. Document ids, attribute names and the namespace name are not. (A375)
* **No TLS in Reef** (missing). A reverse proxy must provide it. (A183)
* **The audit log is a local file in Reef's own form** (missing and partial). With `REEF_AUDIT_LOG=1` it records which key read or changed which namespace. It has no route, no stream, no events for keys and no client address, and it is kept by size. (A199 to A201, A207 to A208, A211 to A215, A218, A282)
* **No IP allow list** (missing). A firewall or proxy must do it. (A52, A195, A270)
* **No dashboard and no key names** (missing). There is no web page to browse data, and keys have no display name. (A230, A259, A353, A360)
* **Tenants share one database file** (partial). Keys can be limited to a name prefix. (A192)
* **Request size limit** (partial). The limit is 512,000,000 bytes. Two pages say 512 MiB, which is about 5 % more. It can be changed. (W6, A101)
* **Only gzip compression** (partial). Other methods are not used. (A19 to A20)
* **No OpenAPI file and no `help_url` by default** (missing and partial). The operator can switch on `help_url`. (A38, A41)
* **Capacity of one computer** (partial). One disk and one process set the limits for documents and queries. (A82 to A83, A85, A109)
* **At most 8 replicas** (partial). The documentation names no limit. (A113)
* **Memory limit per query is off by default** (partial). The documentation says 64 MiB. (A129)
* **Other BM25 scores in one example** (partial). The order is the same. (A152)
* **Roadmap items and old routes** (missing). Nested attributes and model migration are not released at turbopuffer either. The old `/v1/vectors` routes do not exist in Reef. (A233 to A234, A337)
* **Embedding requests of different queries are not joined** (partial). The texts of one request go out together, but six queries at once make six calls. (Q269)
* **Embedding token counts** (partial). Repeated or remembered texts count as 0. (Q140, D70 to D71)
* **Small reranking differences** (partial). Reef does not require the attribute in `include_attributes`. It does not cut long texts. It refuses two definitions of one computed attribute only when a model reranks. (D146, D162, D191, Q101)
* **Byte counts** (partial). f16 and i8 vectors count at their real size, not at 4 bytes per dimension. UUIDs are stored as text. (W137, W180, A373)
* **No `performance` in the result of an asynchronous copy** (partial). The SDK shows `None`. (W172)
* **Limits and errors of recall** (partial). Large evaluations hit the 30 s limit, `num` stops at 100, and other rankings are refused. (V42 to V43, V46, V53, V60)
* **Small differences in metadata answers** (partial). The default encryption reads `{"sse": false}`. A key without the read role gets a shorter answer. (S193 to S194, S196, K28, K74)
* **`next_cursor` is null at the end** (partial). The documentation leaves it out. The SDKs stop correctly. (S208)
* **Other wording of messages** (partial). Status codes are the same. The documentation tells clients not to read the text. (S139, S226, D76 to D78, D89)
* **Sorting by an attribute that is not filterable** (partial). Reef sorts. The documentation says that it is not possible. (S105)
* **Metric missing in `schema()`** (partial). `ann` reads `true`, unless the metric was written out in the schema that created the namespace. The metadata shows the metric. (K32)
* **Some schema settings are refused** (partial). These are `late_interaction: false`, on dense vectors and on arrays of vectors, and stemming or stopword removal with `case_sensitive: true`. (K54, S257, K56)
* **f16 is not faster than f32** (partial). f32, f16 and i8 were equally fast in the test. (Q204)
* **Branches use some space at once** (partial). About 430 to 660 bytes per row. The documents themselves are shared. (D5)

### No practical value

* **Shards do not add capacity** (missing and partial). They are parts of one database file. Changing the number in place is not released at turbopuffer either. (W109, Q201, V78, A254, A232, S245)
* **No limit for data without an index** (missing and partial). Reef indexes ordinary writes at once. A backlog arises only after a schema change, and queries then search everything instead of failing. (W122 to W123, W194, W200, A73)
* **Reef accepts more than documented** (partial). Examples are kNN without filters, explaining multi-queries, branching a sharded namespace and ANN with `ann: false`. (Q9, Q182, Q187 to Q188, V88, S46, S50, S114, S137)
* **No 409 while an index is built** (missing and partial). Reef answers the query instead. (S140 to S141)
* **Eventual consistency is not faster** (partial). It reads the same data as strong consistency. (Q212)
* **Estimated query bytes** (partial). There is no minimum and no second query in the count. (W138, W183)
* **`encryption_context`** (missing). It has a meaning only with a real cloud key service. (W116)
* **Unicode versions of old tokenizers** (partial). `word_v1` and `word_v2` also know newer characters. (T91, T93)
* **Pinning reserves no hardware** (partial). Replicas are local workers. (A278, K29)
* **No emoji at the start of error messages** (partial). The documentation tells clients not to parse messages. (A40)

<a id="compatibility"></a>

## Where COMPATIBILITY.md disagrees

[COMPATIBILITY.md](../COMPATIBILITY.md) counted 253 of 266 rows as "verified". There, "verified" means that a test covers the feature. It does not mean that every documented detail holds. The points below have since been corrected there, and 22 rows are now "partial". The list stays as the record of what was wrong. Line numbers are those of commit `6aaa0bc`, on which the map was first measured. Round 1 has since fixed five of the gaps themselves: `Eq` on an array, `sparse_knn` in the schema answers, the same `sharding` sent again, a new target for `embed`, and the 404 for deleting a missing namespace. Round 2 fixed three more: nested `{...}` and classes in `Glob`, the same `encryption` sent again, and comparisons that did not use the index. Round 3 added the indexes behind `regex`, `glob`, `Fuzzy` and a plain `SparseKNN`; late interaction still has none. The recheck of 2026-12-27 did not go through this list again.

**Statements that are no longer true**

Most of them stand in the list "Historical findings". That list marks some points as "Since fixed", but not these.

* **Copy with `source_api_key` or `source_region` (lines 126 and 175).** They say that both are always refused. A key of the same server and the configured region are accepted. Lines 301 and 302 are right.
* **Limits that are "not enforced" (line 128).** A ninth sort key, sorting by an array, a text query over 8,192 characters and `max_staleness_seconds: 0` now give 400. kNN without filters and `group_by` without `limit` are still accepted.
* **`["Count", "attr"]` (line 132).** It says that this is refused. It works, as line 401 says.
* **`Dist` with a missing date (line 124).** It says that the query fails. The missing date now counts as 1970, as line 359 says.
* **Pinning status (line 133).** It says that the metadata has no `status`. It has one, as line 447 says.
* **"Not checked" (lines 504 and 505).** Encryption with a key file was probed now and works. The tokenizers and stemmers were compared with the analyzer that turbopuffer publishes, but not with the hosted service.

**"Verified" rows that have a gap**

* **`Eq` on an array (line 374).** `Eq []` misses documents whose empty array was lost at write time.
* **`GET` and `POST` schema (lines 160 and 161).** The answers leave out `sparse_knn`.
* **`regex`, `glob`, `sparse_knn`, late interaction and `Fuzzy` (lines 231, 232, 249, 250 and 383).** The rows do not say that there is no index behind them. The documentation describes one.
* **`Glob` (line 380).** Nested `{...}` is refused, and classes such as `[[:digit:]]` give wrong rows.
* **Sharding (line 281) and encryption (line 283).** The rows do not say that sending the same value again gives 400.
* **Default encryption (lines 283 and 444).** The mode reads `default`, but the data is stored as plain text.
* **`remove_stopwords` and `ascii_folding` (lines 243 and 244).** Reef removes too many words in 12 languages and leaves rare letters unfolded.
* **`Highlight` by word (line 407).** Tokens with an underscore, a dot or an emoji give an empty highlight.
* **`embed` (line 251).** The row names the 400 for a new target attribute, but still counts as verified. An official example fails because of it. i8 is refused too.
* **Recall (the rows "Recall `num`" and "Recall `rank_by`" in area 14).** Sampling works only for a column named `vector`. The `Embed` form is refused, and `num` stops at 100.
* **Pinning status (line 447).** The replica numbers are 0 until the first query and after each write.
* **`explain_query` (line 155).** Multi-queries are explained, although the documentation says 400.
* **Unknown routes (line 167).** The row describes the other error body itself, but counts as verified. The same is true for a wrong method and for an unexpected error.
* **Branches (line 304).** The row says that the time is linear, but counts as verified. The documentation promises constant time.

**Points that could mislead**

* **Concurrency (line 129).** It names 16 queries per namespace. The server limit of 8 takes effect first.
* **Rows that do not exist there.** Audit logs, the IP allow list, the MCP server and the default encryption promise have no row. The `/v1/vectors` routes are listed as not probed. They do not exist in Reef.

The [README](../README.md) had one wrong statement, also corrected. It said that the index tests equality, lists, ranges and word filters. For rows, this did not hold for string and UUID ranges, for equality on floats and for the `Any...` comparisons. Since round 2 it does.
