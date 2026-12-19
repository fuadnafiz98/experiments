# Reef

[Engineering handoff and next steps](HANDOFF.md)

Reef is a self-hosted search service that accepts turbopuffer HTTP requests. It works with the official Python SDK and stores documents, vectors and metadata on your own machine. No hosted account is needed.

| Choose | How it searches | Where it stores data |
| --- | --- | --- |
| **Reef** (this directory) | IVF approximate vector search, exact kNN, BM25 and hybrid ranking. Scan fallbacks can load the namespace into memory. | Local SQLite database with WAL |
| **[Indexed deployment](indexed/)** | Standalone [Blowfish](https://github.com/Endgame-Labs/blowfish) with approximate vector and text indexes | Local volume or S3-compatible bucket |

Start with Reef if a namespace and its query working data fit comfortably in RAM. For a large collection, benchmark the indexed deployment on representative data. The engines use different storage formats and both default to port 8787. Choose one at a time. Export and reingest to move between them.

## Start with Docker Compose

From the repository root, run these commands. The generated key gives full access to every namespace. Keep it in a secret manager and export it again when running Compose from a new shell.

```sh
cd reef
export REEF_API_KEY="$(openssl rand -hex 32)"
docker compose up --build --wait
curl -fsS http://127.0.0.1:8787/healthz
```

Compose binds to loopback, runs the process as a non-root user and persists the database in the `reef_data` volume. Use `docker compose down` to stop it. Removing the volume deletes the database. Keep the service on a trusted network. Terminate TLS and enforce client access and request limits at a reverse proxy before allowing remote access. Default storage and backups are plaintext. Use an encrypted disk for data at rest.

## Try a search

The following example writes to a namespace called `field-notes`. Supply vectors from your own model in a real application.

```sh
url=http://127.0.0.1:8787/v2/namespaces/field-notes
auth="Authorization: Bearer $REEF_API_KEY"
curl --fail-with-body "$url" -H "$auth" --json '{
  "distance_metric": "cosine_distance",
  "schema": {"title": {"type": "string", "full_text_search": true}},
  "upsert_rows": [
    {"id": 1, "title": "Coral reefs after dark", "vector": [1, 0]},
    {"id": 2, "title": "Desert plants", "vector": [0, 1]}
  ]
}'
curl --fail-with-body "$url/query" -H "$auth" --json '{
  "queries": [
    {"rank_by": ["vector", "ANN", [1, 0]], "top_k": 2, "include_attributes": ["title"]},
    {"rank_by": ["title", "BM25", "coral"], "top_k": 2, "include_attributes": ["title"]}
  ],
  "rerank_by": ["RRF"], "limit": 1
}'
```

The first result in `results[0].rows` should be **Coral reefs after dark**. A lower vector distance is better. BM25 and reciprocal rank fusion (RRF) put higher scores first.

### Official client

Use a local key and URL. Unset the hosted region to avoid conflicts with custom endpoints.

```sh
unset TURBOPUFFER_REGION
export TURBOPUFFER_BASE_URL=http://127.0.0.1:8787
export TURBOPUFFER_API_KEY="$REEF_API_KEY"
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python examples/search.py
```

The [example](examples/search.py) creates and removes a unique demo namespace. It connects to `http://127.0.0.1:8787` with `REEF_API_KEY` and ignores the `TURBOPUFFER_*` variables. Existing SDK code can use the environment above and call `Turbopuffer()`.

![Official Python SDK output for vector, text and hybrid search](../docs/screenshots/reef.png)

### Run directly with Python 3.12

With the virtual environment active and `REEF_API_KEY` set, stop the Compose service before starting the Python server on the same port. The direct server defaults to `data/reef.sqlite3`, separate from the Docker volume.

```sh
python -m pip install -r requirements.txt
python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8787
```

## Running Reef in production (single instance)

Reef is one Python process serving one SQLite database on one host. Everything below applies to that shape. Measurements come from [benchmarks/results/single-instance.md](benchmarks/results/single-instance.md) (384-dimension vectors, 30-60 words of text per document, one seed, synthetic data); repeat them with your own data before you size a machine.

### Sizing

| Resource | Measured | Guidance |
| --- | --- | --- |
| Disk | 148 MB for 10,000 documents, 1.5 GB for 100,000, including the WAL | About 15 KB per document at 384 dimensions with short text. Keep free space for one more full copy (backups stage or write a copy) and for the index rebuild after an upgrade. |
| Memory | About 70 MB idle; peak 200 MB at 10k; 310 MB after ingest at 100k (exact kNN no longer raises it) | Each exact scan (kNN, and ANN by default) reads the vector column in batches of 8,192 rows, about 75 MB for the distance batches at 384 dimensions. Filters can add about 100 bytes per row. All candidates tied near the cutoff may be retained, so memory can still grow with the column size. Up to `REEF_MAX_CONCURRENT_QUERIES` queries run at once. Budget base + that many scans, plus decoded rows of pinned namespaces. |
| CPU | Python-heavy query loops mostly use one core | Measure throughput under a representative read/write mix. A second core leaves room for storage, native calls and health probes. The database lock requires a single serving process. |
| Ingest | About 1,000 documents/s inside the request (batches of 1,000) | Training runs after commit and can still delay the triggering response. |

ANN is exact for vector columns of at most `REEF_ANN_EXACT_BELOW` vectors (default 100,000): the query scans the float32 sidecar in bounded batches (about 0.4 s and 75 MB at 100k x 384). Above that, ANN probes the nearest IVF clusters, which is faster but approximate: recall depends on how clustered the data is (1.00 recall@10 on the clustered benchmark corpus, 0.31 on independent Gaussian vectors at 100k with the former probing default). If a probe set would load more than a quarter of the column, the exact scan is used because it is cheaper. `REEF_ANN_PROBES` forces probing with a fixed cluster count (or `all`), and `kNN` is always exact. Measure with the SDK's `recall()` on your own data.

### Settings

Every `REEF_*` variable the server and tools read. "Startup" means a malformed value stops startup; "per request" means it is read when used, so a malformed value makes those requests fail; "silent" means a malformed value falls back to the default.

| Variable | Default | Meaning | Checked |
| --- | --- | --- | --- |
| `REEF_API_KEY` | required | Admin bearer token, at least 16 characters | startup |
| `REEF_ALLOW_WEAK_KEY` | unset | `1` accepts a shorter `REEF_API_KEY` (local experiments only) | |
| `REEF_READ_KEY` | unset | Optional read-only bearer token for all namespaces | |
| `REEF_ACCESS_FILE` | unset | JSON file of scoped grants (key, prefix, permissions) | startup |
| `REEF_DB` | `data/reef.sqlite3` (`/data/reef.sqlite3` in the image) | Database path; also used by `reef.backup` and `reef.index` | |
| `REEF_KEYS_FILE` | unset | JSON keyring of base64 AES-256 keys for encrypted namespaces | startup |
| `REEF_REGION` | unset | Region name that `copy_from_namespace.source_region` must match | |
| `REEF_INDEX` | `1` | `0` disables the derived vector, attribute and text indexes (scans only) | |
| `REEF_ANN_PROBES` | unset (automatic) | IVF clusters probed per generation: an integer or `all`; when set, ANN always probes | silent |
| `REEF_ANN_EXACT_BELOW` | `100000` | ANN queries on a vector column of at most this many vectors use the exact scan; `0` disables; ignored while `REEF_ANN_PROBES` is set | per request |
| `REEF_INDEX_DRAIN_PAUSE_MS` | `20` | Longest pause between index migration chunks so other writers get the lock; `0` disables | startup |
| `REEF_ATTRIBUTE_POSTING_MAX_BYTES` | `256` | Longest encoded filterable value that gets a filter posting; changing it rebuilds indexes at startup | startup |
| `REEF_WAL_CHECKPOINT_BYTES` | `67108864` | WAL size that triggers a truncating checkpoint after a write; `0` disables | startup |
| `REEF_RECLAIM_PAGES` | `2048` | Free pages returned to the file system per incremental vacuum step after a namespace or index delete (databases created by this version or after `python -m reef.maintenance vacuum`) | startup |
| `REEF_WRITE_BYTES_PER_SECOND` | `0` (off) | Per-namespace write volume per one-second window before HTTP 429 | startup |
| `REEF_MAX_CONCURRENT_QUERIES` | `8` | Queries executing at once across all namespaces | startup |
| `REEF_MAX_QUEUED_QUERIES` | `16` | Queries waiting for an executing slot; more get HTTP 429 at once | startup |
| `REEF_QUERY_TIMEOUT_SECONDS` | `30` | Cooperative per-query time limit, then HTTP 503; `0` disables | startup |
| `REEF_MAX_WRITE_BODY_BYTES` | `512000000` | Decoded body limit for namespace writes | per request |
| `REEF_MAX_QUERY_BODY_BYTES` | `4194304` | Decoded body limit for every other route | per request |
| `REEF_MAX_QUERY_JSON_CONTAINERS` | `100000` | JSON arrays and objects allowed in a non-write body, counted before parsing | per request |
| `REEF_RECALL_MAX_ROWS` | `10000` | Largest `num * top_k` for `/_debug/recall` | per request |
| `REEF_RECALL_MAX_RESULT_BYTES` | `4194304` | Largest encoded recall result | per request |
| `REEF_MAX_PENDING_RECALLS` | `4` | Queued asynchronous recalls per namespace before HTTP 429 | per request |
| `REEF_REQUIRE_KNN_FILTERS` | unset | `1` rejects kNN queries without filters, as the reference does | |
| `REEF_LEGACY_I8` | unset | `1` returns i8 vectors as raw signed bytes in base64 (old convention) | |
| `REEF_EMBED_URL` | unset | OpenAI-compatible embedding endpoint | |
| `REEF_EMBED_MODEL` | unset | Model name served at `REEF_EMBED_URL` | |
| `REEF_EMBED_DIMS` | `512` | Output dimensions of `REEF_EMBED_MODEL` | per request |
| `REEF_EMBED_MODELS` | `{}` | JSON object of additional named models at the same endpoint | per request |
| `REEF_EMBED_TOKEN` | unset | Bearer token for the embedding endpoint | |
| `REEF_EMBED_MAX_BATCH_SIZE` | `256` | Automatic embeddings per attribute per write | per request |
| `REEF_EMBED_MAX_INPUTS` | `2048` | Provider inputs per HTTP request (at most 2,048) | per request |
| `REEF_EMBED_CONCURRENCY` | `10` | Concurrent provider requests per embedding batch | per request |
| `REEF_RERANK_URL` | unset | Cohere-style reranking endpoint | |
| `REEF_RERANK_MODEL` | unset | Model name served at `REEF_RERANK_URL` | |
| `REEF_RERANK_TOKEN` | unset | Bearer token for the reranking endpoint | |

The image also sets `OPENBLAS_NUM_THREADS=1`; keep it when running directly, because the server already runs queries in parallel threads.

### Upgrades

1. Take a backup (below) and keep it off the host, together with any `REEF_KEYS_FILE` keyring.
2. Stop the server, install the new version and start it again. Only one process may open the database (see below), so never run old and new side by side on one file.
3. Format 4 excludes postings for long attribute values. On upgrade, pending operations recover and affected indexes rebuild in the background. Queries can fall back to scans. Allow space for the database and WAL. Backfill holds a write transaction per namespace. Wait for `x-reef-startup: done` and check the server logs for errors before verifying indexes.
4. Afterwards run `python -m reef.index check --db "$REEF_DB"`. It opens the file read-only and can run beside the server.
5. To roll back, stop the server and restore the pre-upgrade backup into a fresh directory. Do not point an older build at a database the newer build has written.

### Backup and restore

```sh
umask 077
mkdir -p backups
python -m reef.backup --output "backups/reef-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
```

`reef.backup` uses SQLite's online backup API while the server runs, checks integrity, and with `--output` writes `PATH.partial` and renames it only on success, so a failed run leaves no plausible-looking file. It reads `REEF_DB`. In Compose, stream it out of the container as shown in [Backup and recovery](#backup-and-recovery). To restore, stop the server, then replace the database and remove its WAL and shared-memory files so they cannot be replayed onto the restored copy:

```sh
cp backups/reef-YYYYMMDDTHHMMSSZ.sqlite3 "$REEF_DB.restore"
rm -f "$REEF_DB-wal" "$REEF_DB-shm"
mv "$REEF_DB.restore" "$REEF_DB"
```

### Disk space and maintenance

Check `python -m reef.maintenance stats --db "$REEF_DB"` for free disk space, reusable pages and WAL size. New databases use incremental vacuum. Deleting a namespace triggers background reclamation in steps of `REEF_RECLAIM_PAGES`. Deleting individual rows can leave space available for reuse inside the file.

For an old database, back up first and stop the server. With enough room beside the database for a compact copy, run `python -m reef.maintenance vacuum --db "$REEF_DB"`. This checks the copy, enables incremental vacuum and replaces the database. Restart and verify the indexes. Stop other database clients too. Vacuum refuses to proceed if the server holds its lock, a reader prevents a complete WAL checkpoint, or SQLite sidecar files remain after closing the source. It stages the copy in a private directory on the same volume and leaves existing files named `<database>.vacuum` alone.

A detected SQLite full-disk error returns HTTP 507. Even a delete can need space for its transaction. Monitor `x-reef-disk-free-bytes` and keep headroom for writes and checkpoints. If the volume fills, stop new writes and expand it or free unrelated space first. Never remove the live database, WAL or shared-memory file to make room.

### Health check

`GET /healthz` needs no key. The same probe at `GET /` requires authentication and read access. It runs on the event loop with its own probe thread, so a saturated request pool does not delay it, and caches the probe result for one second.

* `200 {"status":"ok"}` with header `x-reef-writable: true`: a read succeeded and the write lock was free within 0.2 s.
* `200 {"status":"ok"}` with `x-reef-writable: false`: reads work, but a write transaction holds the lock (a long write, a schema reindex, an index rebuild) or the database cannot be written. The status stays 200 so a long write does not restart the container; alert on the header if you need write availability.
* `503 {"status":"error",...}`: the database cannot be read.

### One process per database

The server takes an exclusive advisory lock on `<database>.lock` before touching the schema; a second server process on the same file (including `uvicorn --workers 2`) fails at startup with "Another Reef process is using ...". The lock needs a local filesystem with `flock` support; it may not work on NFS. `reef.backup` and `reef.index check` do not take the lock and may run beside the server. `reef.index rebuild` also does not, but it holds the write lock per namespace, so run it in a quiet period.

### Monitoring and graceful shutdown

Scrape `GET /metrics` with an admin key or an empty-prefix grant with `metrics` or `read` permission. A dedicated metrics grant limits access to document data. Track query rejections, timeouts, storage-full events and startup state. Access logs include timestamps and durations.

Compose allows the server to drain requests, stop background work and attempt a final WAL checkpoint. Uvicorn can re-raise SIGTERM after shutdown, which a shell reports as 143. For a directly supervised service, systemd accepts SIGTERM for ordinary service types. If a wrapper converts that signal to an exit code, configure `SuccessExitStatus=143` only if appropriate for that wrapper. Confirm the application shutdown and checkpoint messages before treating an incident as a clean stop. A signal alone cannot establish that writes drained.

### Limits

* Queries: 16 slots per unpinned namespace (kNN costs two, a multi-query over 16 slots returns HTTP 400), at most 8 executing and 16 waiting in the process (`REEF_MAX_CONCURRENT_QUERIES`, `REEF_MAX_QUEUED_QUERIES`), then HTTP 429; a waiting query gives up after 0.8 s. After admission, each query has a cooperative 30 s limit (`REEF_QUERY_TIMEOUT_SECONDS`) and returns HTTP 503 when it expires. Individual SQLite, NumPy and model calls can run until they return. A client disconnect does not cancel a query. Writes have no time limit.
* Bodies: 512 MB decoded for writes, 4 MiB decoded and 100,000 JSON arrays and objects for everything else.
* `top_k`/`limit` at most 10,000, at most 16 subqueries, BM25 queries at most 8,192 characters; recall `num * top_k` at most 10,000.
* Startup recovery and backfill run after the port opens. The health header `x-reef-startup` changes from `running` to `done` when the task ends, including after a logged failure.
* Compose: `compose.yaml` sets `mem_limit: 4g`, `cpus: 2.0` and `pids_limit: 512`, and the image runs uvicorn with `--limit-concurrency 64` (more open connections get an immediate 503). Raise the memory limit for namespaces of more than about 100,000 384-dimension vectors or for concurrent exact kNN (see Sizing).

### Not provided

TLS (terminate it at a reverse proxy), replication or failover, multi-node or multi-process serving, automatic backup scheduling and per-client rate limits. Storage is plaintext unless you use encrypted namespaces or an encrypted disk. The database file is created with the process umask (0644 by default); set `umask 077` or restrict the data directory.

## API coverage

Use the [write](https://turbopuffer.com/docs/write), [query](https://turbopuffer.com/docs/query) and [filter](https://turbopuffer.com/docs/filtering) references for request syntax. All routes except `GET /healthz` require a bearer token. Write requests accept up to 512 MB after decompression. Other JSON and gzip requests are limited to 4 MiB after decompression and 100,000 JSON arrays and objects (see [Settings](#settings)).

| Route | Local behavior |
| --- | --- |
| `POST /v2/namespaces/{name}` | Atomic row and column upserts, patches, deletes, filter writes, conditions including `$ref_new`, affected IDs, schema changes, local copies and branches |
| `POST /v2/namespaces/{name}/query` | IVF ANN and exact kNN, cosine and squared Euclidean distance, f32/f16/i8, sparse dot product, multi-vector late interaction, BM25, prefixes, fuzzy matching, boosts, RRF, highlighting, ordering, projections, pagination, group aggregations and multi-query |
| `GET /v1/namespaces` | Prefix filtering and cursor pagination |
| `GET /v2/namespaces/{name}/metadata` | Counts, schema, branch parent, index status and timestamps |
| `PATCH /v1/namespaces/{name}/metadata` | Read-only mode and local pinning |
| `GET` and `POST /v1/namespaces/{name}/schema` | Read and update schema, including scalar attribute drops |
| `POST /v2/namespaces/{name}/async` | Durable background copy with polling for one hour after completion. |
| `GET /v1/namespaces/{name}/hint_cache_warm` | Reads namespace pages into the OS page cache |
| `POST /v1/namespaces/{name}/_debug/recall` (and `GET` with `num`, `top_k` for SDK 0.1.x) | Samples nearest neighbors and optionally returns ground truth. Compares search results with an exhaustive scan that decodes the whole namespace. Supports asynchronous polling. |
| `POST /v2/namespaces/{name}/explain_query` | Describes the local scan and query stages |
| `DELETE /v2/namespaces/{name}` | Removes the named namespace. Existing branches retain their documents. |
| `DELETE /v1/namespaces/{name}/index` | Admin only. Drops derived indexes for a writable namespace. Documents remain searchable by scan until startup backfill or a manual rebuild. |
| Legacy v1 | Column and row writes, query, metadata, HEAD, paginated export and deletion |

### Query and write contracts

Each application process allows 16 query slots per unpinned namespace. Exact kNN uses two slots. Other searches use one. Multi-query requests reserve all slots together. A request that needs more than 16 slots returns HTTP 400. A request that cannot acquire enough slots within 800 ms gets HTTP 429. A process-wide cap (`REEF_MAX_CONCURRENT_QUERIES`, `REEF_MAX_QUEUED_QUERIES`) applies on top; see [Limits](#limits).

`aggregate_by` supports sorted `Distinct`, `CountDistinct` and the older non-null `["Count", "field"]`. Numeric expressions support `Add`, `Sub`, `Mul`, `Div`, `Least`, `Greatest` and `Cast`. Use `DateTrunc` and `DatePart` for UTC grouping. Subtracting timestamps yields milliseconds. Each expression accepts at most 16 nodes. For example, to group by start hour and measure elapsed time, declare both fields as `datetime` and send

```json
{
  "group_by": [{"hour": ["DateTrunc", "hour", "started"]}],
  "aggregate_by": {
    "users": ["CountDistinct", "user_id"],
    "duration_ms": ["Avg", ["Sub", "finished", "started"]]
  }
}
```

A packed `upsert_columns.vector` is one base64 string of little-endian float32 coordinates in ID order, with equal dimensions for each ID. This is Reef's interpretation of the SDK union type. Hosted behavior has not been confirmed. Model reranking reports elapsed milliseconds and token usage. The local model counts words. External models use reported usage when present and a byte-based estimate otherwise.

See the [Python reference review](docs/PYTHON-CONTRACT.md) for the evidence and migration criteria.

On GET metadata, `pinning.status` describes local worker capacity. A cold or invalidated generation reports zero ready replicas. Once the snapshot is loaded, utilization is the number of actively executing tasks divided by configured worker capacity. A single database permits at most 256 pinned namespaces.

The default query API permits unfiltered exact kNN. Set `REEF_REQUIRE_KNN_FILTERS=1` to require filters on public kNN queries. The internal exhaustive recall comparison remains available. A positive offset requires the combined limit and offset to be below 10,000. The standalone maximum stays 10,000. BM25 accepts up to 8,192 query characters. Missing datetime values in `Dist` use the Unix epoch, an assumption without a hosted comparison.

### Selective filters

Reef stores a lookup table for filterable string, signed and unsigned integer, UUID and boolean attributes, including array elements. Equality, membership and containment can narrow the rows read for a query. An AND can use a selective subset of its predicates. An OR needs coverage of every alternative. The query engine checks the original filter again and scores all retained candidates. For example, an ANN search within a small tenant can rank every matching vector exactly.

The planner limits candidate sets to 1,024 keys and roughly one quarter of the namespace. Broad or unsupported filters keep the existing search path. Computed attributes and BM25 retain access to corpus statistics. [See the measured comparison](benchmarks/results/s3-10k-384.md). Index format changes require a startup backfill. Take an online backup before the first restart.

### Full-text index

Reef stores term frequencies, document lengths and field totals transactionally for fields with `full_text_search`. Simple BM25 and combinations of BM25 leaves using Sum, Max and nonnegative Product weights can read postings directly. A selective attribute filter can reduce the documents fetched while scores still use term frequencies and average lengths across the whole namespace. For other filters, rare terms can narrow the candidates through a bounded postings lookup. Reef applies the complete filter before taking the requested page.

Simple BM25 can stream common terms beyond the posting budget, including broad scalar equality filters. Prefix search, computed attributes such as highlights, per-group limits and unsupported ranking expressions can fall back to a scan. See [the 100k measurements](benchmarks/results/single-instance.md). Pinned namespaces query decoded snapshots. Encrypted namespaces keep document contents out of the index tables. The current text index stores no token positions, so phrase matching still uses the analyzer.

See the [10k query and ingestion measurements](benchmarks/results/s4-10k-384.md) for the read and write tradeoff. Index format 3 added text tables and format 4 (current) drops postings for long filterable values. The first restart after an upgrade rebuilds older derived indexes from document payloads before serving requests. Back up the database, retain any external keys and allow space for the larger database and its write-ahead log. For a rollback, restore a pre-upgrade backup into a separate volume. Avoid sharing a database between different writer versions.

### Index operation

Unpinned, unencrypted namespaces can use the persistent vector index. Set `REEF_ANN_PROBES=all` for exhaustive probes or use kNN when exact distance ranking is required. `REEF_INDEX=0` selects scans and writes in that mode can remove derived indexes. Startup rebuilds missing or outdated indexes when indexing is enabled. Allow time and disk space for backfill before sending traffic.

Use `python -m reef.index check --db PATH` on an existing database. To regenerate derived data after taking a backup, use `python -m reef.index rebuild --db PATH --namespace NAME`. Use the same key configuration as the service. Document bodies are authoritative. Training runs after commit and can increase the originating request's latency. `check` opens the file read-only and never migrates it. `rebuild` holds the write lock for each namespace it rebuilds, so run it in a quiet period.

* `REEF_INDEX_DRAIN_PAUSE_MS` (default 20, 0 disables) is the longest pause between index migration chunks so other writers can take the write lock.
* `REEF_ATTRIBUTE_POSTING_MAX_BYTES` (default 256) is the longest JSON-encoded filterable value that gets a filter posting. Filters on longer values scan, so declare large text `filterable: false`. Changing it rebuilds indexes at startup.
* `REEF_WAL_CHECKPOINT_BYTES` (default 67108864, 0 disables) is the write-ahead log size at which a write triggers a truncating checkpoint, holding off other writers for at most 0.1 s.

### Operational limits

* SQLite serializes writers. Reads use a committed snapshot, including requests allowing eventual consistency. Multi-query runs against one snapshot. Branches copy document references in linear time and share immutable payloads until writes diverge.
* Pinning keeps decoded rows in memory after the first query. Each pinned namespace has a pool of 1–8 local read workers sharing that snapshot. Writes invalidate it. These workers share the host's CPU and memory. Run one server process per database: the server holds a lock on `<database>.lock` and a second server process fails at startup.
* Filters and text tokenization run locally. Unicode segmentation, dictionaries, stemming, glob rules, highlights, numeric precision, limits and validation errors can differ from the hosted service. BM25 scan fallbacks recompute corpus statistics. Use your own workload to check rankings and latency.
* Billing fields are local byte estimates. The default encryption metadata describes the API mode only. Cloud KMS, per-tenant identity management, managed model hosting, distributed indexing, cross-region replication and automatic backup scheduling remain outside the local engine. Read-only mode blocks document and schema writes. An administrator with the key can still delete a namespace.
* Use a local filesystem with SQLite locking support. Size RAM for concurrent scans, decoded JSON, temporary vector matrices and any pinned namespaces. Monitor free space on the volume. The HTTP API is designed for trusted clients.

## Additional features

### Automatic embeddings and reranking

This SDK example runs offline. The built-in models use normalized hashed word counts and lexical overlap. They are deterministic baselines. For neural retrieval, configure an inference server you operate or supply your own vectors.

```python
from turbopuffer import Turbopuffer

ns = Turbopuffer().namespace("reef-model-demo")
ns.write(
    schema={"text": {"type": "string", "embed": "local/hash-v1", "full_text_search": True}},
    upsert_rows=[{"id": 1, "text": "Blue coral"}, {"id": 2, "text": "Kelp forests"}],
)
response = ns.query(
    rank_by=["text", "ANN", ["Embed", "coral"]],
    limit=2,
    include_attributes=["text"],
    rerank_by={"model": "local/lexical-v1", "attribute": "text", "query": "blue coral"},
)
print(response.rows)
```

The example requires the local SDK environment above. The generated column defaults to `embed_text`. To supply a vector directly, include it under that name in an upsert. Replace the whole row to change embedded text. Up to 256 automatic embeddings per attribute are allowed per write by default.

For a separate model service, set the following environment variables before starting Reef. Only use trusted endpoints. Requests for the configured model send text to that endpoint, including when a later write condition skips the document. Automatic write embeddings run before Reef takes the SQLite write lock. A concurrent change to the embedding schema can trigger another provider call. Provider failures abort the batch.

| Task | Required settings | Optional authorization |
| --- | --- | --- |
| OpenAI-compatible embedding endpoint | `REEF_EMBED_URL` (full endpoint), `REEF_EMBED_MODEL`, `REEF_EMBED_DIMS` | `REEF_EMBED_TOKEN` |
| Cohere-style reranking endpoint | `REEF_RERANK_URL` (full endpoint), `REEF_RERANK_MODEL` | `REEF_RERANK_TOKEN` |

With `REEF_EMBED_URL` set, `REEF_EMBED_MODELS` can register named models as a JSON object at the same endpoint. The settings below register `my-embedding-model` with two output sizes and an upstream model name. Use `dtypes` and `default_dtype` to configure the storage precision. Registered models default to `f16`. The single-model environment variables above use `f32`.

```json
{
  "my-embedding-model": {
    "alias": "upstream-model",
    "default_dims": 512,
    "dims": [256, 512],
    "query_template": {"prefix": "query: ", "tokens": 2},
    "document_template": {"prefix": "passage: ", "tokens": 2},
    "max_input_bytes": 32768,
    "max_batch_tokens": 100000
  }
}
```

`REEF_EMBED_MAX_BATCH_SIZE` caps automatic embeddings per attribute in a write. `REEF_EMBED_MAX_INPUTS` caps provider inputs per HTTP request and defaults to 2,048. `REEF_EMBED_CONCURRENCY` caps concurrent provider requests per embedding batch and defaults to 10. Reef sends `dimensions` and `encoding_format: "float"` to the embedding endpoint. A query is validated before any provider call, may embed at most 16 distinct texts with an external model, and sends them in one request per model.

### Storage and access

* Reef refuses to start when `REEF_API_KEY` is shorter than 16 characters; set `REEF_ALLOW_WEAK_KEY=1` to allow it (for local experiments only).
* Set `REEF_READ_KEY` to a separate bearer token for read access across all namespaces. Keep the admin key private. Both keys are service-wide.
* Set `REEF_WRITE_BYTES_PER_SECOND` to a positive integer to enable per-namespace backpressure. Once a one-second window reaches the limit, further ordinary writes get HTTP 429 with retry headers. The first request can exceed the limit. The setting is off by default. It controls request volume, independent of indexing.
* `REEF_MAX_CONCURRENT_QUERIES` (default 8) caps queries executing at once across all namespaces, and `REEF_MAX_QUEUED_QUERIES` (default 16) caps queries waiting for a slot; beyond that, or after the 0.8 s admission wait, queries get HTTP 429. Pinned namespaces and heavy legacy reads share this cap. `/healthz` answers from a storage probe cached for one second and reports a short write-lock check in the `x-reef-writable` header.
* `REEF_QUERY_TIMEOUT_SECONDS` (default 30, `0` disables) starts after admission and covers reading snapshots, index candidate selection, every shard of a search, ranking, aggregation and highlighting. Active work checks the deadline cooperatively and returns HTTP 503 on expiry.
* Decoded request bodies are limited to `REEF_MAX_WRITE_BODY_BYTES` (default 512,000,000) on namespace writes and `REEF_MAX_QUERY_BODY_BYTES` (default 4 MiB) on every other route, where `REEF_MAX_QUERY_JSON_CONTAINERS` (default 100,000) also caps JSON arrays and objects before parsing.
* `/_debug/recall` accepts only `num`, `top_k`, `filters`, `rank_by` and `include_ground_truth`, with `num * top_k` up to `REEF_RECALL_MAX_ROWS` (default 10,000) and results up to `REEF_RECALL_MAX_RESULT_BYTES` (default 4 MiB); `REEF_MAX_PENDING_RECALLS` (default 4) caps queued asynchronous recalls per namespace.
* On creation, use `"sharding":{"num_shards":4}` for stable local hash partitions. Unpinned dense vector searches with simple numeric limits can scan one shard at a time and merge the nearest candidates. Other queries use the full snapshot. Copies can change shard count. All partitions share a host and database.
* Asynchronous copies enqueue local work in SQLite. Poll the returned Location for the result. Unfinished work resumes on server startup. A copy sees writes made to the original source before execution. If its source or destination namespace lifetime changes, the operation reports a 409 result. A namespace deletion also removes operations addressed to that name.

### Optional encrypted payloads

Set `REEF_KEYS_FILE` to a file outside the repository containing a JSON mapping from key names to base64-encoded random 32-byte AES keys. Use a protected directory and grant the service user read access. For Compose the container runs as UID 10001. Retain the keyring separately from backups. Loss of the key makes the corresponding documents unrecoverable.

```sh
docker compose -f compose.yaml -f compose.keys.yaml up --build --wait
```

On the first write, include `"encryption":{"mode":"customer-managed","key_name":"catalog-v1"}` using an existing key name. AES-256-GCM protects document bodies, including vectors. IDs, namespace names, schema, sizes and operational metadata remain visible. Keys are read at startup. Copy into a fresh namespace with a new key name to rotate. Keep the old key for branches and backups. An explicit copy with `"encryption":{"mode":"default"}` writes plaintext. No cloud KMS calls occur.

## Backup and recovery

The backup command uses SQLite's online backup API and checks the snapshot for integrity. Allow enough space for another database copy on the source volume. Keep the resulting file off the host.

```sh
umask 077
snapshot="reef-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
docker compose exec -T search python -m reef.backup > "$snapshot"
```

Check the command's exit status before using the file. On a direct Python install use `python -m reef.backup` with the server's `REEF_DB` path, or `python -m reef.backup --output PATH` to write the file atomically without staging a copy beside the database. Interrupted backups leave `.reef-backup-*` staging directories that the next backup removes. To verify recovery without touching the live database, start a separate local process on a copy of the snapshot and query a known namespace.

```sh
restore_dir="$(mktemp -d)"
cp "$snapshot" "$restore_dir/reef.sqlite3"
REEF_DB="$restore_dir/reef.sqlite3" python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8788
```

## Verification and references

See [verification and reproducible tests](VERIFICATION.md) for the TigerBeetle-inspired simulation, crash recovery, HTTP fuzzing, Lean proofs and official SDK comparisons. With Python 3.12 development requirements, Ruff 0.17.7 and Lean 4.8.0 installed, run `scripts/verify.sh` from this directory. The script fetches a pinned external test checkout unless you supply one. See [SDK scripts](scripts/README.md) for Node requirements.

The separate Blowfish engine passed native smoke checks for authentication, writes, ANN, BM25 and restart persistence. The Docker build previously exceeded local disk capacity. Test that deployment independently before relying on it.

Reef is an independent implementation based on the public API. [Blowfish](https://github.com/Endgame-Labs/blowfish) supplies the indexed alternative and external tests. [pgpuffer](https://github.com/GitbookIO/pgpuffer) is a useful reference for PostgreSQL and pgvector deployments.

## Compatibility audit

The [API overview](https://turbopuffer.com/docs/api-overview), [schema](https://turbopuffer.com/docs/schema), [backups](https://turbopuffer.com/docs/backups) and [recall](https://turbopuffer.com/docs/recall) inform the wire format, independent copies and asynchronous jobs. The [CMU talk](https://turbopuffer.com/blog/video-andy-pavlo-cmu), [Notion talk](https://turbopuffer.com/blog/video-data-council-notion), [native filtering post](https://turbopuffer.com/blog/native-filtering) and [continuous recall post](https://turbopuffer.com/blog/continuous-recall) describe production architecture. Reef uses SQLite snapshots and on-demand recall measurements. It lacks continuous production sampling and object-store indexing. Local CJK dictionaries approximate the hosted analyzers.

Base64 vector output defaults to little-endian float32. The external Blowfish comparison sets `REEF_LEGACY_I8=1` for its older signed-byte output convention. The unit suite tests default float32 output.

For scoped access, point `REEF_ACCESS_FILE` at a private JSON file outside the repo and use `docker compose -f compose.yaml -f compose.access.yaml up --build --wait`. Replace the placeholder with a random secret. Keys load at startup. The caller needs write access to the destination and read access to the source. A copy can instead supply a separate local source credential as described below. Listing requires list or admin access. The existing read key no longer lists namespaces. A grant with `write` but not `read` cannot use write conditions, `patch_by_filter`, `delete_by_filter` or `return_affected_ids`, because their results reveal stored documents.

```json
[{"key":"REPLACE_WITH_RANDOM_SECRET","prefix":"team-","permissions":["list","read","write"]}]
```

For a copy between local scopes, pass `copy_from_namespace` as an object with `source_namespace` and `source_api_key`. The latter must be a locally configured token with read permission on the source. The destination still requires the caller's write permission. Supply secrets only over a trusted connection and keep request bodies out of logs. Reef removes the source key before it stores pending operations. Branches always use the caller's own source access. The optional `source_region` must match an explicitly configured `REEF_REGION`. All copies stay in the same SQLite database.

Asynchronous copy and recall requests accept `Prefer: respond-async`. Poll the Location header for stage progress and results. On upgrade, unfinished jobs queued before namespace lifetime tracking finish with a 409 result and can be resubmitted. Completed results expire from the API after an hour and are cleaned up on subsequent submissions. Copies allocate independent payloads in the same database. Keep off-host backups.
