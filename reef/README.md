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

The [example](examples/search.py) creates and removes a unique demo namespace. Existing SDK code can use the environment above and call `Turbopuffer()`.

![Official Python SDK output for vector, text and hybrid search](../docs/screenshots/reef.png)

### Run directly with Python 3.12

With the virtual environment active and `REEF_API_KEY` set, stop the Compose service before starting the Python server on the same port. The direct server defaults to `data/reef.sqlite3`, separate from the Docker volume.

```sh
python -m pip install -r requirements.txt
python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8787
```

## API coverage

Use the [write](https://turbopuffer.com/docs/write), [query](https://turbopuffer.com/docs/query) and [filter](https://turbopuffer.com/docs/filtering) references for request syntax. All routes except `GET /healthz` require a bearer token. Write requests accept up to 512 MB. Other JSON and gzip requests are limited to 64 MiB before and after decompression.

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
| `POST /v1/namespaces/{name}/_debug/recall` | Samples nearest neighbors and optionally returns ground truth. Compares search results with an exhaustive scan. Supports asynchronous polling. |
| `POST /v2/namespaces/{name}/explain_query` | Describes the local scan and query stages |
| `DELETE /v2/namespaces/{name}` | Removes the named namespace. Existing branches retain their documents. |
| `DELETE /v1/namespaces/{name}/index` | Admin only. Drops derived indexes for a writable namespace. Documents remain searchable by scan until startup backfill or a manual rebuild. |
| Legacy v1 | Column and row writes, query, metadata, HEAD, paginated export and deletion |

### Query and write contracts

Each application process allows 16 query slots per unpinned namespace. Exact kNN uses two slots. Other searches use one. Multi-query requests reserve all slots together, capped at the namespace's 16, so a multi-query of 9 to 16 kNN subqueries waits for the whole budget. A request that cannot acquire enough slots within 800 ms gets HTTP 429. Use one process when a single admission budget matters.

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

Reef stores term frequencies, document lengths and field totals transactionally for fields with `full_text_search`. Simple BM25 and combinations of BM25 leaves using Sum, Max and nonnegative Product weights can read postings directly. A selective attribute filter can reduce the documents fetched while scores still use term frequencies and average lengths across the whole namespace. Reef applies the complete filter before taking the requested page.

Simple BM25 can stream common terms beyond the posting budget, including broad scalar equality filters. Prefix search, computed attributes such as highlights, per-group limits and unsupported ranking expressions can fall back to a scan. See [the 100k measurements](benchmarks/results/single-instance.md). Pinned namespaces query decoded snapshots. Encrypted namespaces keep document contents out of the index tables. The current text index stores no token positions, so phrase matching still uses the analyzer.

See the [10k query and ingestion measurements](benchmarks/results/s4-10k-384.md) for the read and write tradeoff. Index format 3 adds text tables. The first restart after an upgrade rebuilds older derived indexes from document payloads before serving requests. Back up the database, retain any external keys and allow space for the larger database and its write-ahead log. For a rollback, restore a pre-upgrade backup into a separate volume. Avoid sharing a database between different writer versions.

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

For a separate model service, set the following environment variables before starting Reef. Only use trusted endpoints. Requests for the configured model send text to that endpoint, including when a later write condition skips the document. Provider calls during a write hold the SQLite write lock. Provider failures abort the batch.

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
* `REEF_QUERY_TIMEOUT_SECONDS` (default 30, `0` disables) bounds the work of one query: filter scans, ranking, aggregation, highlighting and pattern matching stop cooperatively and the request gets HTTP 503.
* Decoded request bodies are limited to `REEF_MAX_WRITE_BODY_BYTES` (default 512,000,000) on namespace writes and `REEF_MAX_QUERY_BODY_BYTES` (default 4 MiB) on every other route, where `REEF_MAX_QUERY_JSON_CONTAINERS` (default 100,000) also caps JSON arrays and objects before parsing.
* `/_debug/recall` accepts only `num`, `top_k`, `filters`, `rank_by` and `include_ground_truth`, with `num * top_k` up to `REEF_RECALL_MAX_ROWS` (default 10,000) and results up to `REEF_RECALL_MAX_RESULT_BYTES` (default 4 MiB); `REEF_MAX_PENDING_RECALLS` (default 4) caps queued asynchronous recalls per namespace.
* On creation, use `"sharding":{"num_shards":4}` for stable local hash partitions. Unpinned dense vector searches with simple numeric limits can scan one shard at a time and merge the nearest candidates. Other queries use the full snapshot. Copies can change shard count. All partitions share a host and database.
* Asynchronous copies enqueue local work in SQLite. Poll the returned Location for the result. Unfinished work resumes on server startup. A copy sees the source at execution time. Allow copies to finish before changing or deleting the source.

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

Asynchronous copy and recall requests accept `Prefer: respond-async`. Poll the Location header for stage progress and results. Completed results expire from the API after an hour and are cleaned up on subsequent submissions. Copies allocate independent payloads in the same database. Keep off-host backups.
