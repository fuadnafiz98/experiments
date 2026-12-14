# Reef

Reef is a self-hosted search service that accepts turbopuffer HTTP requests. It works with the official Python SDK and stores documents, vectors and metadata on your own machine. No hosted account is needed.

| Choose | How it searches | Where it stores data |
| --- | --- | --- |
| **Reef** (this directory) | Exact vector distances, BM25 and hybrid ranking. A query loads the namespace into memory. | Local SQLite database with WAL |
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

Compose binds to loopback, runs the process as a non-root user and persists the database in the `reef_data` volume. Use `docker compose down` to stop it. Removing the volume deletes the database. Keep the service on a trusted network. Terminate TLS and enforce client access and request limits at a reverse proxy before allowing remote access. The SQLite file and backups are plaintext. Use an encrypted disk for data at rest.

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

Use the [write](https://turbopuffer.com/docs/write), [query](https://turbopuffer.com/docs/query) and [filter](https://turbopuffer.com/docs/filtering) references for request syntax. All routes except `GET /healthz` require a bearer token. JSON and gzip requests are limited to 64 MiB before and after decompression.

| Route | Local behavior |
| --- | --- |
| `POST /v2/namespaces/{name}` | Atomic row and column upserts, patches, deletes, filter writes, conditions including `$ref_new`, affected IDs, schema changes, local copies and branches |
| `POST /v2/namespaces/{name}/query` | ANN and kNN via exact scans, cosine and squared Euclidean distance, f32/f16/i8, sparse dot product, multi-vector late interaction, BM25, prefixes, fuzzy matching, boosts, RRF, highlighting, ordering, projections, pagination, group aggregations and multi-query |
| `GET /v1/namespaces` | Prefix filtering and cursor pagination |
| `GET /v2/namespaces/{name}/metadata` | Counts, schema, branch parent, index status and timestamps |
| `PATCH /v1/namespaces/{name}/metadata` | Read-only mode and local pinning |
| `GET` and `POST /v1/namespaces/{name}/schema` | Read and update schema, including scalar attribute drops |
| `POST /v2/namespaces/{name}/async` | Local copy completes during the request. The returned operation URL is pollable for 24 hours. |
| `GET /v1/namespaces/{name}/hint_cache_warm` | Reads namespace pages into the OS page cache |
| `POST /v1/namespaces/{name}/_debug/recall` | Samples nearest neighbors and optionally returns ground truth. Exact scans give recall 1 by construction. |
| `POST /v2/namespaces/{name}/explain_query` | Describes the local scan and query stages |
| `DELETE /v2/namespaces/{name}` | Removes the named namespace. Existing branches retain their documents. |
| Legacy v1 | Column and row writes, query, metadata, HEAD, paginated export and deletion |

### Operational limits

* SQLite serializes writers. Reads use a committed snapshot, including requests allowing eventual consistency. Multi-query runs against one snapshot. Branches copy document references in linear time and share immutable payloads until writes diverge.
* Pinning keeps decoded rows in memory after the first query. Each pinned namespace has a pool of 1–8 local read workers sharing that snapshot. Writes invalidate it. These workers share the host's CPU and memory. Run one server process per database.
* Filters and text tokenization run locally. Unicode segmentation, dictionaries, stemming, glob rules, highlights, numeric precision, limits and validation errors can differ from the hosted service. BM25 recomputes corpus statistics. Use your own workload to check rankings and latency.
* Billing fields are local byte estimates. The default encryption metadata describes the API mode only. Reef provides no application-level encryption, key management, tenant roles, managed embeddings, model reranking, sharding, cross-region replication or automated backups. Read-only mode blocks document and schema writes. An administrator with the key can still delete a namespace.
* Use a local filesystem with SQLite locking support. Size RAM for concurrent scans, decoded JSON, temporary vector matrices and any pinned namespaces. Monitor free space on the volume. The HTTP API is designed for trusted clients.

## Backup and recovery

The backup command uses SQLite's online backup API and checks the snapshot for integrity. Allow enough space for another database copy on the source volume. Keep the resulting file off the host.

```sh
umask 077
snapshot="reef-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
docker compose exec -T search python -m reef.backup > "$snapshot"
```

Check the command's exit status before using the file. On a direct Python install use `python -m reef.backup` with the server's `REEF_DB` path. To verify recovery without touching the live database, start a separate local process on a copy of the snapshot and query a known namespace.

```sh
restore_dir="$(mktemp -d)"
cp "$snapshot" "$restore_dir/reef.sqlite3"
REEF_DB="$restore_dir/reef.sqlite3" python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8788
```

## Verification and references

Run `python -m pytest -q` after installing the development dependencies. Tests cover storage, rollback, concurrent conditional writes, cache invalidation, backups, HTTP authentication and search behavior.

The local engine passed **121 of 121** default recorded [Blowfish compatibility scenarios](https://github.com/Endgame-Labs/blowfish/tree/937ca88c61a84ae0d119417823fb36e24d83bf42/compat) in Docker with the [official Python SDK](https://github.com/turbopuffer/turbopuffer-python) 3.2.2. The suite compares against stored responses. It excludes optional model and backpressure tests and does not measure production scalability. The separate indexed Compose configuration was validated, but its Rust build exceeded the test machine's disk capacity.

To repeat the comparison, use a disposable Reef instance and a throwaway key. The suite writes and deletes test namespaces. The following command uses local fixtures and makes no requests to a paid service.

```sh
reference="$(mktemp -d)"
git clone https://github.com/Endgame-Labs/blowfish.git "$reference"
git -C "$reference" checkout --detach 937ca88c61a84ae0d119417823fb36e24d83bf42
PYTHONPATH="$reference/compat/src" python -m compat.cli check --base-url http://127.0.0.1:8787 --api-key "$REEF_API_KEY"
```

Reef is an independent implementation based on the public API. [Blowfish](https://github.com/Endgame-Labs/blowfish) supplies the indexed alternative and external tests. [pgpuffer](https://github.com/GitbookIO/pgpuffer) is a useful reference for PostgreSQL and pgvector deployments.
