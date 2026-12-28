# Dress rehearsal as the operator

Task 4 of `reef/docs/NEXT.md`, 25 December 2026. Final commit `f63121a`, release `08db7a8`. No Docker engine here, so the README's direct start command was used. Three other agents used the same four cores (load average 4 to 9): **no time below is a speed measurement**.

**Result.** Upgrade, restore and way back work at real size: no answer differed. The kill lost no acknowledged write. **The step "the worst query must not kill the server" fails with today's `compose.yaml`:** four clients with one query shape drove the process to 5.1 to 5.7 GB, and the container's limit is 4 GB. `REEF_QUERY_MEMORY_BYTES=33554432` cures that for indexed namespaces. Nothing was fixed here.

**Database.** Shoal's sample company with 200,003 messages, written over HTTP by the release: 238,497 documents in 6 namespaces (largest 67,764), 2.79 GB, built in 301 s. The vectors are `local/hash-v1` with 512 dimensions, mostly zeros. A document is therefore only about 2.6 KB as stored; with vectors of a neural model it is several times larger.

## Steps

| Step | Result | Numbers |
| --- | --- | --- |
| 1. Release: 40 queries recorded, backup | pass | All 40 answered 200. Release with `REEF_QUERY_TIMEOUT_SECONDS=300`, because five of them took 15 to 19 s. Backup of 2.79 GB beside the running server: 55 s |
| 2. Upgrade on the same file | pass, 0 of 40 differ | First answer 0.8 s after the start. `x-reef-startup: done` and an empty queue at the first look, also 0.8 s: the release already writes index format 6, so nothing is rebuilt. `reef.index check`: 6 namespaces, 0 problems, 74 s |
| 3. Backup restored into an empty directory, final commit | pass, 0 of 40 differ | First answer and `done` after 1.4 s |
| 4a. Way back, nothing written since the upgrade | pass, 0 of 40 differ | Release: first answer 0.7 s, `done` 1.7 s, no index rebuilt |
| 4b. Way back after about 1,100 write requests by the final commit, a SIGTERM and a kill | pass, 0 of 40 differ | Compared with the final commit's answers on that file |
| 4c. Release deletes 400 documents, then upgrade again | pass, 0 of 40 differ | `index check`: 0 problems. Only deletes were tested: the script's upsert was refused (over 256 embeddings), so its patch matched nothing |
| 5a. 10 minutes, 4 clients, 24% writes | pass | 2,959 queries and 940 writes, all 200. No 429, no 503. Table below |
| 5b. SIGTERM under that load | pass | Gone after 2.0 s, no request cut, no write-ahead log left. First answer 0.5 s after the restart |
| 5c. `kill -9` under load | pass | First answer 0.5 s after the restart, `done` at the same time. 9,160 written ids checked: 0 lost or wrong, 5 not judged because their last write was never acknowledged. `index check`: 0 problems |
| 5d. SIGTERM with two 15 s queries running | pass | Both answered 200; process gone after 15.2 s |
| 6. Worst query from 4 clients | **fail with the defaults** | Peak 5.1 to 5.7 GB, see below. The process survived only because this machine has 16 GB |
| 7. Disk full (private 150 MB tmpfs in a user namespace) | pass | Writes, also deletes, answer 507. Counts and searches go on. All 29,000 acknowledged documents there. After enlarging the volume writes work again without a restart; `index check`: 0 problems |

### Step 5, minute by minute

| Minute | RSS MB | Peak MB | Database MB | WAL MB | Jobs waiting / running |
| --- | --- | --- | --- | --- | --- |
| 0 | 71 | 71 | 2,793 | 0.0 | 0 / 0 |
| 1 | 710 | 715 | 2,801 | 0.4 | 0 / 0 |
| 2 | 744 | 842 | 2,807 | 12.2 | 0 / 0 |
| 3 | 769 | 968 | 2,815 | 10.6 | 0 / 0 |
| 4 | 777 | 968 | 2,821 | 13.9 | 0 / 0 |
| 5 | 786 | 968 | 2,827 | 38.8 | 0 / 0 |
| 6 | 946 | 968 | 2,838 | 8.8 | 0 / 0 |
| 7 | 823 | 1,100 | 2,849 | 4.1 | 0 / 0 |
| 8 | 803 | 1,100 | 2,861 | 0.1 | 0 / 0 |
| 9 | 800 | 1,100 | 2,868 | 18.3 | 0 / 0 |
| 10 | 817 | 1,100 | 2,880 | 15.4 | 0 / 0 |

* Memory: levels off at about 800 MB, of which 445 to 460 MB is the vector cache. Ten minutes cannot show a slow leak.
* WAL: levels off, always below the 64 MB checkpoint limit. Queue: empty at every sample, which is once a minute.
* Database: grows by about 9 MB a minute and does not level off, because the load adds documents (8,233 more at the end, 103 MB, about 12 KB each). Free pages stay at 0.

### Step 6, memory

Four clients at once on 67,764 messages. A small query beside them always answered 200, after at most 4.4 s without a limit.

| Query | Answer | Peak RSS |
| --- | --- | --- |
| Fuzzy or regex filter, `limit` 10,000, all attributes, sorted by an attribute | 200, 26 MB each | 1.7 GB |
| Regex filter, sorted, three attributes | 200 | 0.9 GB |
| Multi-query of 8 such scans with all attributes | two 200 (209 MB each), two 429 | 1.7 GB |
| **`kNN`, `limit` 10,000, fuzzy filter, all attributes** | four 503 after 30 s | **5.1 and 5.7 GB in two runs** |

The last one with `REEF_QUERY_MEMORY_BYTES`:

| Value | Four clients | Eight clients, two namespaces |
| --- | --- | --- |
| off | 5.1 to 5.7 GB, 503 (time) | not run |
| 2,650,000,000 (half of the peak) | 5.2 GB: **no effect** | not run |
| 256 MiB | 5.1 GB: no effect | not run |
| 128 MiB | 4.7 GB, three 503 (memory), one 503 (time) | not run |
| 64 MiB | 2.4 GB, 503 after 14 s | 3.4 GB |
| 32 MiB | 1.2 GB, 503 after 7 s | 1.6 GB |

Half of the peak does nothing, because the setting counts the bytes of the documents **as stored**, not memory. The whole namespace is 177 MB as stored. Here one stored byte cost 6 to 7 bytes of memory.

**Recommended for `compose.yaml` (`mem_limit: 4g`): `REEF_QUERY_MEMORY_BYTES: "${REEF_QUERY_MEMORY_BYTES:-33554432}"`.** Eight worst queries then took 1.6 GB, which leaves room for the vector cache (512 MB, and as much again while it loads). With 64 MiB they took 3.4 GB before the cache, too close to 4 GB. With 32 and with 64 MiB all 40 queries of the rehearsal gave the same answers. What it costs:

* A query that returns many large documents is refused. 10,000 of these small documents with vectors (26 MB) pass. With documents of 10 KB about 3,300 would.
* From the code, not tested: while an index is being built, queries that read every document of a namespace above 32 MiB answer 503. The same holds for encrypted namespaces.

## Defects

**D1. One query shape exceeds the container's memory (stops the operator; the setting above is the cure).** Send four at once to a namespace of about 68,000 documents with 512-dimension vectors, default settings:

```json
{"rank_by": ["text", "kNN", ["Embed", "gateway"]], "limit": 10000, "include_attributes": true,
 "filters": ["Not", ["text", "Fuzzy", "zzgatewayzz", {"max_edit_distance": [{"min_query_chars": 9, "distance": 2}]}]]}
```

Seen: RSS 5.1 to 5.7 GB. Two at once took 15 to 18 s and answered 200, so nobody needs bad intentions for it. That a 4 GB container is killed is a conclusion; no container ran here.

**D2. The memory of stopped queries stays taken.** After the four 503 of D1, RSS stayed at 5.6 GB for 30 idle seconds and after a count. It fell to 0.4 GB with the next BM25 query. In a small container this keeps the server near its limit while idle. Reproduction: D1, wait, read `VmRSS`. Cause not examined.

**D3. `REEF_QUERY_MEMORY_BYTES` is ignored with `REEF_INDEX=0`.** With 32 MiB and `REEF_INDEX=0`, D1 took 6.5 GB and the regex query 5.6 GB; both ended by time only. By the code, pinned namespaces without an index and sharded queries are not covered either (not run).

**D4 (small, slow, not wrong). A filter write reads every document even if the index knows the matches.** On 73,533 documents a `patch_by_filter` on `author_id` and `month` with 87 matches took 1.4 to 1.5 s with no load of ours, a `delete_by_filter` with no match 1.5 s, and the count with the same filter 0.01 s. Under the load of step 5 the slowest writes took 12.7 s, probably these. Other writes were not held up: the write lock was held at most 1 s, and nobody waited more than 0.5 s for it.

**D5 (text). The 507 message advises "delete namespaces".** On the full disk a delete of 200 documents was refused with 507 as well. Deleting a namespace was not tried.

## Gaps in the README, as sentences to add

1. *Running in production:* "Without Docker, start the server as the image does: `OPENBLAS_NUM_THREADS=1 python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8787 --timeout-keep-alive 75 --limit-concurrency 64 --no-access-log --timeout-graceful-shutdown 20`. Without the last option a stop waits for running queries, up to `REEF_QUERY_TIMEOUT_SECONDS`."
2. *Same place:* "Run every `python -m reef...` command in the `reef` directory with the virtual environment active."
3. *Upgrades, step 3:* "Read `x-reef-startup` with `curl -si http://127.0.0.1:8787/healthz`. From release `08db7a8` nothing is rebuilt, because it already writes index format 6: a database of 2.8 GB was ready within 2 s."
4. *Upgrades, step 1:* "Record the answers of a few of your own queries before the upgrade and compare them afterwards. For the slow ones start the old release with `REEF_QUERY_TIMEOUT_SECONDS=300`."
5. *Upgrades, step 5,* instead of "but that was tried on test databases only": "Release `08db7a8` was also tried on a database of 2.9 GB with 238,000 documents, before and after this version had written to it. 40 of 40 answers were the same, and no index was rebuilt. This holds for body format 1 only."
6. *Settings, `REEF_QUERY_MEMORY_BYTES`:* "Counts the bytes of the documents as stored, not memory: one stored byte can take about 7 bytes of memory. It has no effect with `REEF_INDEX=0`."
7. *Sizing, memory:* "A query with `kNN`, a filter that the index cannot answer and a large limit keeps every document in memory: about 1.2 GB for 68,000 chat messages. Set `REEF_QUERY_MEMORY_BYTES`, for example to 33554432 for a container of 4 GB."
8. *Backup:* "A backup of 2.8 GB took about a minute, and `reef.index check` a little longer."
9. *Disk space:* "On a full disk reads go on, `x-reef-writable` is `false`, and every write answers 507, deletes included. Once the volume has room, writes work again without a restart."
10. *Limits:* "`patch_by_filter` and `delete_by_filter` read every document of the namespace, also when few match."

No step was missing without which the operator would have been stuck. For 1 to 3 the answer had to be collected from other sections or from the Dockerfile.

## Commands

Server: the README's direct command with `REEF_DB`, `REEF_API_KEY` and `OPENBLAS_NUM_THREADS=1`; `--timeout-keep-alive 75` for the final commit only, as each README says. Backup: `python -m reef.backup --output FILE`. Check: `python -m reef.index check --db FILE`. Data: in `shoal/`, `npm run generate -- --scale full` and `npm run index -- --rebuild` with `SHOAL_DB` and `REEF_URL` set and no embedding provider. The queries, the load and the memory probes were throwaway scripts and are not kept. The 40 queries cover BM25 (filters, prefix, sums, one per thread), sorting, glob, regex, fuzzy, token filters, counts, groups, `ANN`, `kNN` and a multi-query. Rows, order, returned attributes and scores (to 1e-6) were compared.

## Not done

* The night under load. Ten minutes say nothing about a slow leak.
* Anything in a container: `mem_limit`, the health check, `docker compose exec` backups, volumes.
* Stopping during an index rebuild, and an upgrade that rebuilds indexes: this release's database needs none.
* Incremental backups (`reef.chunkstore`), `reef.export`, encryption and body format 2.
* Real embeddings; hash vectors are small as text, so the memory per stored byte will differ.
* Upserts and patches by the release after the way back, and `REEF_QUERY_MEMORY_BYTES` while an index is built.
* The small release database for the test suite (point 5 of task 4): no product or test file was changed.
