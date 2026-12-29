# Reef

Reef is a self-hosted search service that accepts turbopuffer HTTP requests. It works with the official Python and TypeScript SDKs and stores documents, vectors and metadata on your own machine. No hosted account is needed.

| Choose | How it searches | Where it stores data |
| --- | --- | --- |
| **Reef** (this directory) | Exact kNN, ANN with automatic exact scans for smaller columns, BM25 and hybrid ranking. Scan fallbacks can load the namespace into memory. | Local SQLite database with WAL |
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

### Official Python SDK

With Reef listening on port 8787 and `REEF_API_KEY` exported, run the SDK example from `reef/`. It creates a temporary namespace, runs vector, text and hybrid searches, then deletes the namespace.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
python examples/search.py
```

For your own application, pass the local URL and key to the SDK constructor.

```python
import os

from turbopuffer import Turbopuffer

client = Turbopuffer(
    api_key=os.environ["REEF_API_KEY"],
    base_url="http://127.0.0.1:8787",
)
namespace = client.namespace("field-notes")
```

Reef has no regions, so leave out `region`: the SDK refuses it beside an address without `{region}`. An adapter that always sends a region works when the address contains the placeholder, since the SDK puts the region in its place. Give the host name as the region:

```python
client = Turbopuffer(
    api_key=os.environ["REEF_API_KEY"],
    region="127.0.0.1",
    base_url="http://{region}:8787",
)
```

![Official Python SDK output for vector, text and hybrid search](../docs/screenshots/reef.png)

### Run directly with Python 3.12

With the virtual environment active and `REEF_API_KEY` set, stop the Compose service before starting the Python server on the same port. The direct server defaults to `data/reef.sqlite3`, separate from the Docker volume.

```sh
python -m pip install -r requirements.txt
python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8787 --timeout-keep-alive 75
```

The SDKs reuse an idle connection for up to 60 seconds. `--timeout-keep-alive 75` keeps it open longer than that, so the server does not close it just as a client sends its next request; the default is 5 seconds.

## Running Reef in production (single instance)

Reef is one Python process serving one SQLite database on one host. Everything below applies to that shape. Unless a line says otherwise, the figures under Sizing come from [benchmarks/results/single-instance.md](benchmarks/results/single-instance.md) (384-dimension vectors, 30-60 words of text per document, one seed, synthetic data) and predate the improvement plan. Current query times are under [How fast is it](#how-fast-is-it). Repeat them with your own data before you size a machine.

Without Docker, start the server with the options of the image. Only the address differs: inside its container the image listens on `0.0.0.0`.

```sh
OPENBLAS_NUM_THREADS=1 python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8787 \
  --limit-concurrency 64 --no-access-log --timeout-graceful-shutdown 20
```

Without `--timeout-graceful-shutdown` a stop waits until every running request has finished. `--timeout-keep-alive 75` from the [first start](#run-directly-with-python-312) is left out because `--limit-concurrency` also counts idle connections: 64 of them would shut out new clients and the health check for up to 75 s. If you use both, raise the limit.

Run every `python -m reef...` command below in the `reef` directory with the virtual environment active.

### Sizing

| Resource | Measured | Guidance |
| --- | --- | --- |
| Disk | 148 MB for 10,000 documents, 1.5 GB for 100,000, including the WAL | About 15 KB per document at 384 dimensions with short text in body format 1; a new database uses format 2, which took about a third of that ([Smaller documents](#smaller-documents)). Keep free space for one more full copy (backups stage or write a copy) and for the index rebuild after an upgrade. |
| Memory | About 70 MB idle; peak 200 MB at 10k; 310 MB after ingest at 100k (exact kNN no longer raises it) | Vector columns that were scanned stay in memory: 4 bytes per dimension and about 110 bytes per vector (about 165 MB for 100,000 vectors of 384 dimensions), all columns together at most `REEF_VECTOR_CACHE_BYTES` (512 MB). Eight simultaneous searches with large ties added about 150 MB (P32's engineer, chat corpus of 67,764 documents, shared machine). Filters can add about 100 bytes per row. All candidates tied near the cutoff may be retained, so memory can still grow with the column size. Up to `REEF_MAX_CONCURRENT_QUERIES` queries run at once. Budget base + vector cache + working memory of that many queries, plus the decoded rows of pinned namespaces that have no index. A `kNN` query with a filter that the index cannot answer and a large limit keeps every document in memory: about 1.2 GB for 68,000 chat messages with 512-dimension vectors. Four at once took 5.1 to 5.7 GB. `REEF_QUERY_MEMORY_BYTES` limits what one query may decode; with 33554432, the value in `compose.yaml` for its 4 GB, eight at once took 1.6 GB. Set it yourself without Compose. While searches load columns, these can take as much again as the cache limit, for all searches together; a search beyond that reads its column without keeping it. |
| CPU | Python-heavy query loops mostly use one core | Measure throughput under a representative read/write mix. A second core leaves room for storage, native calls and health probes. The database lock requires a single serving process. |
| Ingest | About 1,000 documents/s inside the request (batches of 1,000) | Training and vector maintenance run on a background thread after the response. They share the processor with requests. |

ANN compares every vector of a column that has at most 10,000 vectors, or that fits the memory for vector columns (`REEF_VECTOR_CACHE_BYTES`) beside the columns in use, so the answer is exact. In memory that took 24 ms at 102,000 x 256 and 76 ms at 105,000 x 1,024 (median over HTTP, one client, shared machine). The first search after a start, or after the column left the memory, reads it from the database and is slower. A column counts as in use for 120 s after a search. One that was searched eight times in the meantime takes its place, so a busy column does not wait for a quiet one. A larger column that does not fit is probed: only the nearest IVF clusters are compared. That is approximate, and faster only than reading the column from the database: with 100,001 vectors of 1,536 dimensions probing took 341 ms and comparing all of them in memory 53 ms. A column needs its rows x dimensions x 4 bytes and about 110 bytes per vector; if the machine has the memory, raise `REEF_VECTOR_CACHE_BYTES` first. Before the first such search Reef tries the probes on some of the column's own vectors, for at most 5 s and half of the time the search has left. If they find less than 93 % of the nearest ones, as in data without clusters, every vector is compared from the database, which took about 0.3 s at 100,001 x 64. A trial that does not end in time leaves the column probed, and a search with twice the time repeats it. Set `REEF_ANN_EXACT_BELOW` to let that number of vectors alone decide. If a probe set would load more than a quarter of the column, the exact scan is used because it is cheaper. `REEF_ANN_PROBES` forces probing with a fixed cluster count (or `all`), and `kNN` is always exact. With a filter, or for a long page, it goes on probing until about 20 times the page passes the filter, and compares every vector if that would take more than a quarter of the column. A filter that the index can test, and that leaves at most a quarter of the column, is answered exactly from its matches. For a filter that the index cannot test it reads every document after 20,000 candidates and is then exact. On 200,000 vectors in topics, recall was at least 0.98 in seven of eight kinds of search, and 0.93 for a filter that keeps only topics far from the query ([measurements](PERF.md#compatibility-round-3-recall-above-the-exact-threshold)). Measure with the SDK's `recall()` on your own data. A server also samples its own searches; see [Recall monitoring](#recall-monitoring).

### Settings

Every `REEF_*` variable the server and tools read. "Startup" means a malformed value stops startup; "per request" means it is read when used, so a malformed value makes those requests fail; "silent" means a malformed value falls back to the default. An empty last column means that any text is accepted.

With Docker Compose, a variable reaches the server only if `compose.yaml` lists it. It lists every variable of this table except three: `REEF_DB`, which the image sets, and `REEF_KEYS_FILE` and `REEF_ACCESS_FILE`, for which [`compose.keys.yaml`](compose.keys.yaml) and [`compose.access.yaml`](compose.access.yaml) also mount the file. Set a variable in the shell or in an `.env` file beside `compose.yaml`, then run `docker compose up -d` again. Leave out what you do not want to set instead of setting it to an empty text.

| Variable | Default | Meaning | Checked |
| --- | --- | --- | --- |
| `REEF_API_KEY` | required | Admin bearer token, at least 16 characters | startup |
| `REEF_ALLOW_WEAK_KEY` | unset | `1` accepts a shorter `REEF_API_KEY` (local experiments only) | |
| `REEF_READ_KEY` | unset | Optional read-only bearer token for all namespaces | |
| `REEF_ACCESS_FILE` | unset | JSON file of [scoped grants](#api-compatibility-and-scoped-access) (key, names or prefixes, permissions), read again when it changes | startup, then logged |
| `REEF_DB` | `data/reef.sqlite3` (`/data/reef.sqlite3` in the image) | Database path; also used by `reef.backup`, `reef.chunkstore`, `reef.export` and `reef.index` | |
| `REEF_KEYS_FILE` | unset | JSON keyring of base64 AES-256 keys for encrypted namespaces, read again when it changes | startup, then logged |
| `REEF_REGION` | unset | Region name that `copy_from_namespace.source_region` must match | |
| `REEF_INDEX` | `1` | `0` disables the derived vector, attribute and text indexes (scans only) | |
| `REEF_DISABLE_PATHS` | unset | For emergencies: read paths to switch off for the whole server, separated by commas, from the [list of their names](#switching-a-read-path-off) | startup |
| `REEF_ANN_PROBES` | unset (automatic) | IVF clusters probed per generation: an integer or `all`; when set, ANN always probes | silent |
| `REEF_ANN_EXACT_BELOW` | unset | Unset: columns of at most 10,000 vectors, and larger ones that fit `REEF_VECTOR_CACHE_BYTES` beside those in use, are compared exactly; others are probed unless probing finds too little in them. Set: this number of vectors alone decides, wherever the column is, and `0` probes all. Ignored while `REEF_ANN_PROBES` is set | per request |
| `REEF_RECALL_SAMPLE` | `0.001` | Share (0 to 1) of the vector searches that probe clusters and are checked again against the exact answer; `0` turns [recall monitoring](#recall-monitoring) off | startup |
| `REEF_RECALL_FLOOR` | `0.9` | Recall (0 to 1) below which a warning names the column in the log | startup |
| `REEF_INDEX_DRAIN_PAUSE_MS` | `20` | Longest pause between index migration chunks so other writers get the lock; `0` disables | startup |
| `REEF_ATTRIBUTE_POSTING_MAX_BYTES` | `256` | Longest filterable string, in bytes of UTF-8, that the index finds by equality; changing it rebuilds indexes at startup | startup |
| `REEF_BODY_FORMAT` | unset: `2` for a new database, an existing one keeps its own | Form in which documents are stored when they are written: `1` is JSON text, `2` keeps vectors in binary and takes far less space. Both are always read. Older releases cannot open a database with `2`: see [Smaller documents](#smaller-documents) | startup |
| `REEF_WAL_CHECKPOINT_BYTES` | `67108864` | WAL size that triggers a truncating checkpoint after a write; `0` disables | startup |
| `REEF_RECLAIM_PAGES` | `2048` | Most free pages returned to the file system per incremental vacuum step, after a delete that leaves many (steps are sized to hold the write lock about 25 ms; databases created by this version or after `python -m reef.maintenance vacuum`) | startup |
| `REEF_WRITE_WAIT_SECONDS` | `15` | Longest wait of a write for the other writes of the server, then HTTP 503 with retry headers | startup |
| `REEF_FILTER_WRITES` | `snapshot` | `snapshot` finds the documents of filter writes before taking the write lock (Read Committed); `locked` evaluates the whole write under the lock (serializable) | startup |
| `REEF_WRITE_BYTES_PER_SECOND` | `0` (off) | Per-namespace write volume per one-second window before HTTP 429 | startup |
| `REEF_MAX_CONCURRENT_QUERIES` | `8` | Queries executing at once across all namespaces | startup |
| `REEF_MAX_QUEUED_QUERIES` | `16` | Queries waiting for an executing slot; more get HTTP 429 at once | startup |
| `REEF_QUERY_SHARE` | `namespace` | Who shares the places of the two rows above fairly while several have queries: `namespace`, `key` (each API key) or `off` (order of arrival); see [Limits](#limits) | startup |
| `REEF_QUERY_TIMEOUT_SECONDS` | `30` | Per-query time limit, then HTTP 503, or 504 while it waits for a model provider; `0` disables. It starts when a `/v2` query arrives; see [Limits](#limits) | startup |
| `REEF_QUERY_MEMORY_BYTES` | `0` (off); `33554432` in `compose.yaml` | Bytes of documents one query may decode, then HTTP 503. See [below](#memory-limit-of-a-query) for what it counts | per request |
| `REEF_VECTOR_CACHE_BYTES` | `536870912` | Memory for vector columns kept between exact scans, the least recently used dropped first (while columns are loaded, as much again). A column that was searched in the last 120 s is dropped only for one that was searched eight times since. A deleted namespace gives its memory back at once. `0` turns it off | per request |
| `REEF_MAX_WRITE_BODY_BYTES` | `512000000` | Decoded body limit for namespace writes | per request |
| `REEF_MAX_QUERY_BODY_BYTES` | `4194304` | Decoded body limit for every other route | per request |
| `REEF_MAX_QUERY_JSON_CONTAINERS` | `100000` | JSON arrays and objects allowed in a non-write body, counted before parsing | per request |
| `REEF_METRICS_NAMESPACES` | `0` | `1` names the busiest namespaces, the namespace of the longest write, and vector columns in the labels of `/metrics` | per request |
| `REEF_AUDIT_LOG` | `0` (off) | `1` writes a line for each request that reads or changes data to a file beside the database: see [Audit log](#audit-log). `required` also answers no request that is not in it | startup |
| `REEF_AUDIT_LOG_BYTES` | `100000000` | Size at which the file is renamed and a new one begins | startup |
| `REEF_AUDIT_LOG_FILES` | `10` | Renamed files that are kept; the oldest is deleted | startup |
| `REEF_REFERENCE_STATUS` | unset | `1` answers as the reference does where Reef differs by default: a query over its time limit gets HTTP 408, which the official SDKs repeat, instead of 503 with `x-should-retry: false`, which they do not repeat | startup |
| `REEF_EXTENSIONS` | unset | Comma-separated additions to the reference API to switch on: `strict-filters`, `max-distance`; see [Reef extensions](#reef-extensions) | startup |
| `REEF_HELP_URL` | unset | Address where you publish this README; errors about limits, access, disk space, encryption keys and model providers then carry a `help_url` to the section that explains them | per request |
| `REEF_RECALL_MAX_ROWS` | `10000` | Largest `num * top_k` for `/_debug/recall` | per request |
| `REEF_RECALL_MAX_RESULT_BYTES` | `4194304` | Largest encoded recall result | per request |
| `REEF_MAX_PENDING_RECALLS` | `4` | Queued asynchronous recalls per namespace before HTTP 429 | per request |
| `REEF_REQUIRE_KNN_FILTERS` | unset | `1` rejects kNN queries without filters, as the reference does | |
| `REEF_LEGACY_I8` | unset | `1` returns i8 vectors as raw signed bytes in base64 (old convention) | |
| `REEF_LEGACY_SCHEMA` | unset | `1` leaves `sparse_knn` out of the schema answer, as older recordings of the hosted service do | |
| `REEF_EMBED_URL` | unset | OpenAI-compatible embedding endpoint | |
| `REEF_EMBED_MODEL` | unset | Model name served at `REEF_EMBED_URL` | |
| `REEF_EMBED_DIMS` | `512` | Output dimensions of `REEF_EMBED_MODEL` | per request |
| `REEF_EMBED_MODELS` | `{}` | JSON object of additional named models, at the same endpoint or at their own; see [Automatic embeddings and reranking](#automatic-embeddings-and-reranking) | per request |
| `REEF_EMBED_TOKEN` | unset | Bearer token for the embedding endpoint | |
| `REEF_EMBED_MAX_BATCH_SIZE` | `256` | Automatic embeddings per attribute per write | per request |
| `REEF_EMBED_MAX_INPUTS` | `2048` | Provider inputs per HTTP request (at most 2,048) | per request |
| `REEF_EMBED_CONCURRENCY` | `10` | Concurrent provider requests per embedding batch | per request |
| `REEF_RERANK_URL` | unset | Cohere-style reranking endpoint | |
| `REEF_RERANK_MODEL` | unset | Model name served at `REEF_RERANK_URL` | |
| `REEF_RERANK_MODELS` | `{}` | JSON object of additional named reranking models, at the same endpoint or at their own | per request |
| `REEF_RERANK_TOKEN` | unset | Bearer token for the reranking endpoint | |
| `REEF_EMBED_TIMEOUT_SECONDS`, `REEF_RERANK_TIMEOUT_SECONDS` | `15` | Time limit of one provider request with its repeats; for a query also limited by the query's own time | startup |
| `REEF_MODEL_RETRIES` | `2` | Repeats of a provider request that failed with 429, a 5xx status or a connection error, within the time limit. The pauses before the repeats of a query's request are at most 0.7 s together | startup |
| `REEF_MODEL_PROXY` | unset (direct) | `env` uses the proxy variables of the environment; an `http://host:port` address uses that proxy | startup |
| `REEF_MODEL_ERROR_DETAIL` | `0` | `1` adds the first 300 characters of a provider's refusal to the HTTP 502 message; they are always logged | startup |
| `REEF_EMBED_CACHE_BYTES` | `67108864` | Memory for vectors received from the embedding endpoint, so that a repeated text is not sent again; `0` disables | startup |

The image also sets `OPENBLAS_NUM_THREADS=1`; keep it when running directly, because the server already runs queries in parallel threads. Reef logs a warning at the start if it is not set.

### Memory limit of a query

`REEF_QUERY_MEMORY_BYTES` counts the bytes of the documents that a query decodes, as they are stored, not the memory they take and not the logical bytes of the bill. Vectors that the query does not need are left out and not counted. Documents of body format 2 count with the length of their JSON text, not with their smaller stored size. In a rehearsal with 512-dimension vectors one stored byte took about 7 bytes of memory, so 32 MiB stands for roughly 230 MB per query. A query beyond the limit gets HTTP 503 with `x-should-retry: false`.

* A query that returns many large documents can reach it: at 32 MiB about 3,300 documents of 10 KB. Ask for smaller pages, or raise the value together with `mem_limit`.
* A query that reads every document is refused if the documents, without the vectors it does not need, are larger than the limit together. That includes the queries that need a scan while an index is being built, and those on encrypted namespaces.
* It has no effect with `REEF_INDEX=0`, on a pinned namespace without a usable index (encrypted, or not built yet), and on a single vector search of a namespace with several shards and no usable index, which reads one shard after the other. With an index, pinned and sharded namespaces are covered.

### Upgrades

1. Take a backup (below) and keep it off the host, together with any `REEF_KEYS_FILE` keyring. Record the answers of a few of your own queries and compare them after the upgrade. If some are slow, start the old release with `REEF_QUERY_TIMEOUT_SECONDS=300` for this.
2. Stop the server, install the new version and start it again. Only one process may open the database (see below), so never run old and new side by side on one file.
3. The index format is 9. On upgrade, pending operations recover in the background. Indexes of formats 4, 6 and 8 stay in use meanwhile; older ones are rebuilt. Formats 4 and 6 first get strings, UUIDs and array elements (and, from format 4, numbers and datetimes) in the attribute index in value order. Then, as from format 8, the second copy of these values is deleted. After that the trigrams of attributes with `regex`, `glob` or `fuzzy`, and the index of sparse vectors, are built from the documents; until then such queries scan and the metadata reports `updating`, also after `x-reef-startup: done`. The same holds for the words of attributes with the tokenizers `smartcn` or `kuromoji`, with `ascii_folding`, with `remove_stopwords` outside English or with Dutch `stemming`, whose rules changed: their text index is built again, and from the first start on their searches follow the new rules. An earlier release does not trust the index of such a namespace and builds all of it again. Queries can fall back to scans. Allow space for the database and WAL. The work is done in steps that hold the write lock for about 40 ms each, so writes go on. Wait for `x-reef-startup: done`, which `curl -si http://127.0.0.1:8787/healthz` shows, and check the server logs for errors before verifying indexes. Release `08db7a8` writes format 6. Adding the entries of format 8 to 100,000 documents (103 MB) took 22 s on a busy machine, and the file grew to 138 MB; the space that format 9 then gives back is reused. The trigrams of 30,000 documents took about 2 s, and the sparse vectors of 100,000 documents (51 dimensions each) about 60 s.
4. Afterwards run `python -m reef.index check --db "$REEF_DB"`. It opens the file read-only and can run beside the server.
5. To roll back, stop the server and restore the pre-upgrade backup into a fresh directory. This is the supported way back. An earlier release does not go on with the removal of a deleted namespace: its rows stay in the file, and a write to that name fails. Let the removals finish before you go back to one, or run `python -m reef.rewrite --body-format 1 --db "$REEF_DB"` on the stopped database, which finishes them. Never start an earlier release on a database that may have documents of body format 2. It does not refuse the file: many queries fail, and writes go through ([Smaller documents](#smaller-documents)). [Convert them](#smaller-documents) first, or restore the backup. Release `08db7a8` can open, write and read files of this version whose documents all have body format 1. In a rehearsal with 238,000 documents (2.8 GB) it answered 40 of 40 recorded queries the same, before and after a version with index format 6 had written to the file, and did not rebuild an index. It does not trust format 8 or 9, so after this version it rebuilds the indexes at its start. It leaves the tables of the trigrams and sparse vectors alone, and what it writes meanwhile makes the sparse index untrusted, so a later upgrade builds that again. On small test databases it was seen to rebuild indexes at its start. Only its deletes were tried on the large file, not its upserts and patches.

**Check your keys before you upgrade.** A key with the permission `write` may now delete the namespaces in its scope, patch their metadata and send a warm hint. Up to release `08db7a8` the first two needed `admin`. If a client must not be able to delete, give its key only `read`; there is no permission for writing without deleting. See [scoped access](#api-compatibility-and-scoped-access).

**If start-up never ends.** A namespace whose index cannot be built is tried again without end, after pauses of up to 60 s, and its queries scan meanwhile. `x-reef-startup` then stays at `running`, `reef_startup_running` at 1, and `reef_index_backfill_namespaces_left` does not fall to 0. The metrics do not name the namespace. Look in the server log for `index backfill of namespace NAME failed; will retry`, which comes with the cause as a traceback; `found the database busy` instead (an info line) means that something else holds the write lock for too long. Without the log, ask `GET /v2/namespaces/NAME/metadata` for each namespace: one that keeps `"index": {"status": "updating", ...}` with the same `unindexed_rows` is the one. `python -m reef.index check --db "$REEF_DB" --namespace NAME` examines it, and `python -m reef.index rebuild` with the same options tries the build at once and shows the error.

**If an index build fails later.** A build that a schema change asked for is tried again after 1 s and then after pauses that double, 8 times in all; vector maintenance 5 times. The log says `background job build NAME failed; will retry in N s` each time and `giving up` at the end. The next write that needs the build, or the next start, tries it again. Queries give complete answers meanwhile.

### Backup and restore

The backup command uses SQLite's online backup API and checks the resulting database for integrity. Keep the snapshot and any encryption keys off the host.

For a direct Python install, run the command with the server's `REEF_DB` path. The default is `data/reef.sqlite3`. Use a new destination name. The command stages the copy next to the destination and renames it after verification.

```sh
umask 077
mkdir -p backups
snapshot="backups/reef-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
python -m reef.backup --output "$snapshot"
```

For Compose, stream the backup to the host. The container needs space for a staged copy on the database volume. Keep the resulting file only if the command succeeds.

```sh
umask 077
mkdir -p backups
snapshot="backups/reef-$(date -u +%Y%m%dT%H%M%SZ).sqlite3"
docker compose exec -T search python -m reef.backup > "$snapshot"
```

A backup of 2.8 GB beside the running server took about a minute, and `python -m reef.index check` a little longer (shared machine).

To test recovery, start a separate local process with a copy of the snapshot and query a known namespace. Use the same keyring for encrypted namespaces.

```sh
restore_dir="$(mktemp -d)"
cp "$snapshot" "$restore_dir/reef.sqlite3"
REEF_DB="$restore_dir/reef.sqlite3" python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8788
```

For a production restore, stop the server and point it at the verified snapshot in a fresh data directory or volume. Give the service user write access to that directory. Restart and check a known namespace before sending traffic.

### Incremental and scheduled backups

`python -m reef.chunkstore backup DIR` takes the same checked snapshot, cuts it into pieces of 64 KiB and writes those that no earlier backup in `DIR` has written. Pieces never change and are named by their SHA-256, so any tool that copies new files ships only the difference to object storage or another machine. On a database of 2.1 GB a backup without writes since the last one stored no piece. After writes to 1% of its documents it stored 13% (new documents), 16% (one attribute changed) or 26% (whole documents replaced at random) of the file's bytes. Each backup needs space for a staged full copy on the database volume while it runs.

Run it on a schedule, for example every hour from cron, keep as many backups as you need, and copy the directory off the host. The time between two shipped backups is the most that can be lost if the disk dies.

```sh
#!/bin/sh
# Expects in the environment: REEF_DB, BACKUPS (a directory) and REMOTE (its copy, as host:path).
set -eu
nice -n 19 ionice -c 3 python -m reef.chunkstore backup "$BACKUPS"
python -m reef.chunkstore prune "$BACKUPS" --keep 48
# Any tool that copies files. Pieces first, so that no manifest arrives before its pieces.
rsync -a "$BACKUPS/chunks/" "$REMOTE/chunks/"
rsync -a "$BACKUPS/manifests/" "$REMOTE/manifests/"
```

Without `nice` and `ionice` a backup slows queries that run beside it more. Commands on one directory exclude each other: a second one fails at once. Give a manifest another name, such as `before-upgrade.json`, to exempt it from pruning. Prune the remote copy with the same command there, or let the tool delete what is gone locally (manifests first).

`python -m reef.chunkstore restore DIR/manifests/TIME.json --output NEW.sqlite3` checks every piece and the database's integrity and never writes over an existing file. The next backup reads the pieces that it reuses and writes a damaged one again; damage to pieces that only older backups use is found by restoring, so restore a backup now and then and run `python -m reef.index check --db NEW.sqlite3` on it. Then proceed as with a whole-file snapshot above.

### Export and import of a namespace

`python -m reef.export dump NAME` writes one namespace as newline-delimited JSON: first a line with its schema, metric, shard count, encryption key name and number of documents, then one document per line. The file is one consistent snapshot, whatever is written meanwhile. `load` writes such a file into a namespace that does not exist yet, or that has the same settings and no documents, and builds its indexes. A dump of the loaded namespace is byte-identical.

```sh
umask 077
python -m reef.export dump docs --output docs.ndjson
python -m reef.export load docs-copy --input docs.ndjson
# Compose
docker compose exec -T search python -m reef.export dump docs > docs.ndjson
docker compose exec -T search python -m reef.export load docs-copy < docs.ndjson
```

* Both may run beside the server. Readers see a namespace grow while it is loaded, so load into a new name and switch to it afterwards. A load that fails or is stopped takes back what it wrote: it deletes the namespace if it created it, and otherwise leaves it empty as before. If it cannot, because another client writes to the namespace or storage fails, its message says to delete the namespace. After `kill -9`, delete it yourself. The number of documents in the first line makes an incomplete file fail.
* The file holds the documents of an encrypted namespace in clear text. Loading it needs the same key name in `REEF_KEYS_FILE` and fails without it. A schema with an embedding model needs that model's settings, but stored vectors are not computed again.
* Creation time, read-only mode, pinning and the link of a branch to its parent are not in the file.
* While a dump runs, the write-ahead log cannot be shortened. Write to a file rather than through a slow connection.

### Disk space and maintenance

Check `python -m reef.maintenance stats --db "$REEF_DB"` for free disk space, reusable pages and WAL size. New databases use incremental vacuum. Deleting a namespace, or leaving more than 64 MB or a tenth of the file unused (and at least 1 MB) by any write, triggers background reclamation in steps of at most `REEF_RECLAIM_PAGES`. Smaller deletes leave space available for reuse inside the file. A delete itself needs a little free disk space for the write-ahead log.

For an old database, back up first and stop the server. With enough room beside the database for a compact copy, run `python -m reef.maintenance vacuum --db "$REEF_DB"`. This checks the copy, enables incremental vacuum and replaces the database. Restart and verify the indexes. Stop other database clients too. Vacuum refuses to proceed if the server holds its lock, a reader prevents a complete WAL checkpoint, or SQLite sidecar files remain after closing the source. It stages the copy in a private directory on the same volume and leaves existing files named `<database>.vacuum` alone.

A detected SQLite full-disk error returns HTTP 507. On a full disk reads go on, `x-reef-writable` is `false`, and every write is refused, deletes of documents and of whole namespaces included: they go through the write-ahead log first. In a trial, deleting a namespace of about 17 MB needed 22 MB of free space. Monitor `x-reef-disk-free-bytes` and keep headroom for writes and checkpoints.

If the volume fills, expand it or free unrelated space on it, and keep the server running until then. **Do not restart it on a full disk:** in a trial with no free byte the server did not start, so reads stopped too. `python -m reef.maintenance vacuum` does not help either, because it needs room for a whole copy. Once there is room, writes work again without a restart, and `x-reef-writable` returns to `true` with the first one that succeeds. Never remove the live database, WAL or shared-memory file to make room.

### Smaller documents

A new database stores documents in body format 2: a document keeps its dense vectors once, in binary and in their declared precision (`f32`, `f16` or `i8`), and the index refers to them. Multi-vector and sparse attributes stay text. In format 1 a document is JSON text, with every number of a vector written out, and the index keeps a copy of each vector. No answer differs, and neither do the reported sizes, which count logical bytes in both formats: 4 bytes for each `f32` value, 2 for `f16`, 1 for `i8`, 8 for a number and the UTF-8 length of a string.

**Older releases cannot open a database created with format 2.** Releases up to `08db7a8` do not even refuse it: many queries fail, and writes go through (see the warning below). If you may have to go back to such a release, set `REEF_BODY_FORMAT=1` before the first start with a new database. The database then stays in format 1, also when the setting is removed later.

**An existing database keeps its format.** An upgrade converts nothing: a database from before this default goes on writing format 1 until you convert it, and one with documents of format 2 goes on writing format 2. That holds for the server and for commands such as `python -m reef.export load`. `REEF_BODY_FORMAT` overrules that for new writes. Convert the documents that are already there with the next command; after the next start the server writes that format too.

```sh
python -m reef.rewrite --body-format 2 --db "$REEF_DB"
```

**The table changes even without the setting.** When this release opens an older database for writing, it adds a nullable column `size` to the table `payloads` and rewrites four triggers (`size_insert`, `size_delete`, `build_insert`, `build_delete`) to use it, whatever `REEF_BODY_FORMAT` says and before any write request. In format 1 the column stays NULL and documents are stored as before. Release `08db7a8` and commit `a43544c`, the last one before this change, still read and wrote such a file in a review with small test databases. Opening the file read-only does not change it.

**Warning: do not point an earlier release at a database with format 2.** A release without this setting cannot read these documents, and nothing stops it from opening the file. With release `08db7a8` on a fully converted test database, 274 of 500 queries answered 400 (`'utf-8' codec can't decode byte ...`), 173 answered 500, and 53 answered 200 with the right rows. Writes are not refused: 3 of 4 answered 200. So a health check or a few good answers do not show that the file is safe. What such writes leave behind for this release was not tested; if it happened, restore a backup from before. To go back to an earlier release, set `REEF_BODY_FORMAT=1`, restart, convert the documents to format 1, stop the server, and only then start the earlier release:

```sh
python -m reef.rewrite --body-format 1 --db "$REEF_DB"
```

That gives back the same text of every document, byte for byte. Take a backup before either direction. Backups made while documents have format 2 need a release that reads it, too; files of `reef.export` are the same in both.

* The command works in short steps and may run beside a server of this release. Stop it at any time and run it again: converted documents are skipped, and a database with both forms works like any other. `python -m reef.maintenance rewrite` is the same command.
* Encrypted namespaces are converted with the keys in `REEF_KEYS_FILE`. Without the right key a namespace is left as it is and named, and the exit code is 1.
* `unchanged` counts documents that stay text: those without a dense vector, and any whose text would not come back exactly.
* The space becomes free inside the file. A database with incremental vacuum gives most of it back at the end; `python -m reef.maintenance vacuum` on a stopped server gives back the rest.
* Upserts are a little slower than in format 1. Edits of pages with 256-dimension vectors beside 4 or 16 searching clients took 4 to 7 % longer at the median when they sent the stored vectors again (two runs each, shared machine), and 3 to 11 % with new vectors. With 40 searching clients the difference was 6 and 23 % in two runs of about 25 edits. A later run of `benchmarks/use_cases/notion.py`, which sends the stored vectors again, showed more: 11, 15 and 23 % beside 4, 16 and 40 searching clients (means of two runs). An upsert that sends a stored vector again leaves its index entries as they are, but Reef has to read the old document to see that.
* Filling the vector cache, by a search or the warm hint, reads documents instead of the index's own copies.

Measured once by P51's engineer on a shared four-core host (load average 3 to 7) with 50,000 documents of 384 `f32` dimensions and about 30 words, over HTTP. "Before" is the release without this setting, whose statements format 1 still uses.

| | Before | Format 2 |
| --- | --- | --- |
| Database file | 795 MB | 230 MB written new, 216 MB converted and vacuumed |
| Ingest, documents per second | 760 | 705 |
| First exact search after a start | 0.77 s | 0.72 s |
| Later exact searches, median | 217 ms | 175 ms |

Thirteen replays of published workloads (synthetic data, 27 December 2026) compared both formats in some cases:

| Replay | Format 1 | Format 2 |
| --- | --- | --- |
| Highlights, 1,536 dimensions `f16` | 44.8 KB per document | 10.9 KB |
| Memories, 512 dimensions | 46.1 KB | 12.8 KB |
| Chatbot chunks | 26.5 KB | 9.3 KB |
| Filings, 256 dimensions | 15.1 KB | 6.7 KB |
| Images, 768 dimensions | 33 KB | 15.8 KB |
| Issues and calls | 24.6 KB | 14.9 KB |
| Rows of a branch | 11 KB per row | 6.4 KB |
| Mails, whole file | 222 MB | 110 MB |

In the first table only the file size differs by more than the noise: the same converted database answered in 71 ms and in 163 ms in two runs a minute apart. Converting took 34 s, and 18 s back.

### Health check

`GET /healthz` needs no key. The same probe at `GET /` requires authentication and read access. It runs on the event loop with its own probe thread, so a saturated request pool does not delay it, and caches the probe result for one second.

* `200 {"status":"ok"}` with header `x-reef-writable: true`: a read succeeded and the write lock was free within 0.2 s.
* `200 {"status":"ok"}` with `x-reef-writable: false`: reads work, but a write transaction holds the lock (a long write, a schema reindex) or the database cannot be written. The status stays 200 so a long write does not restart the container; alert on the header if you need write availability.
* `503 {"status":"error",...}`: the database cannot be read.

### One process per database

The server takes an exclusive advisory lock on `<database>.lock` before touching the schema; a second server process on the same file (including `uvicorn --workers 2`) fails at startup with "Another Reef process is using ...". The lock needs a local filesystem with `flock` support; it may not work on NFS. `reef.backup`, `reef.chunkstore`, `reef.export` and `reef.index check` do not take the lock and may run beside the server. `reef.index rebuild` does not either. It writes in short steps, but queries on a namespace scan until its index is complete.

### Monitoring and graceful shutdown

Scrape `GET /metrics` with an admin key or an empty-prefix grant with `metrics` or `read` permission. A dedicated metrics grant gives no access to documents, namespace names or attribute names. With `REEF_METRICS_NAMESPACES=1` the gauges of the recall sampler (`reef_ann_recall_rolling` and `reef_ann_recall_lowest`) are reported for each vector column, labelled with its namespace and name; every key that may read `/metrics` then sees up to 100 of those names. By default they are one mean and one lowest value over all columns.

With the same setting `/metrics` also says who keeps the server busy, counted from the moment the setting is on: `reef_namespace_requests`, `reef_namespace_request_seconds` and `reef_namespace_requests_refused` (HTTP 429 and 503) of the last five minutes, for the 20 namespaces with the most seconds, waiting included, and `namespace="<other>"` for all others together. They are gauges and fall again when a namespace becomes quiet. When writes wait, `reef_write_lock_longest_seconds{kind,namespace}` is the write of the last minute that held up the others longest, or still does; without the setting it has only the `kind`, such as `write`, `copy` or `schema`. The number of series does not grow with the number of namespaces.

Track query rejections, timeouts, storage-full events, startup state and the time writes wait for and hold the write lock (`reef_write_lock_wait_seconds`, `reef_write_lock_held_seconds`). `reef_queries_unknown_attribute_total` counts queries whose filter names an attribute the namespace does not have, which is usually a misspelling. `reef_query_plans_total{path="..."}` counts the parts of answered `/v2` queries by [path](#query-plans); a growing `scan` count on a large namespace is worth a look with `explain_query`. Access logs include timestamps and durations, and the lines of `/v2` queries end with the plan, such as `plan=ordered-walk,scan`, or for a query that ran out of time while it read every document with `plan=scan` and the reason.

The metrics, by topic (all names start with `reef_`; those ending in `_seconds` and `ann_recall` are histograms):

| Topic | Metrics |
| --- | --- |
| Requests | `http_requests_total`, `http_request_duration_seconds`, `namespace_requests{namespace}`, `namespace_request_seconds{namespace}`, `namespace_requests_refused{namespace}` |
| Process | `process_resident_bytes` (Linux only) |
| Queries | `queries_executing`, `queries_waiting`, `queries_admitted_total`, `queries_rejected_total`, `queries_timed_out_total`, `queries_unknown_attribute_total`, `query_plans_total{path}` |
| Model provider | `embedding_tokens_sent_total` |
| Writes and space | `write_lock_wait_seconds`, `write_lock_held_seconds`, `write_lock_longest_seconds{kind}`, `storage_full_total`, `database_bytes`, `wal_bytes`, `freelist_bytes`, `disk_free_bytes` |
| Background work | `startup_running`, `index_backfill_namespaces_left`, `worker_jobs_waiting`, `worker_jobs_running`, `worker_step_seconds{kind}`, `index_rebuilds_total`, `index_maintenance_runs_total`, `warm_waiting`, `warm_runs_total`, `warm_failures_total`, `vector_cache_bytes` |
| Recall | `ann_recall`, `ann_recall_rolling`, `ann_recall_lowest`, `ann_recall_low_total`, `ann_recall_samples_total{result}` |

A counter with a label is reported from the start, as `0`, for each value that is known then, such as each `path` and `result`. `http_requests_total` appears with the first request of each kind.

Compose allows the server to drain requests, stop background work and attempt a final WAL checkpoint. Uvicorn can re-raise SIGTERM after shutdown, which a shell reports as 143. For a directly supervised service, systemd accepts SIGTERM for ordinary service types. If a wrapper converts that signal to an exit code, configure `SuccessExitStatus=143` only if appropriate for that wrapper. Confirm the application shutdown and checkpoint messages before treating an incident as a clean stop. A signal alone cannot establish that writes drained.

### Audit log

With `REEF_AUDIT_LOG=1` the server records which key read or changed which namespace. The file has the name of the database with `.audit.log` added (`/data/reef.sqlite3.audit.log` in the image) and only its owner can read it. Each request below `/v1/namespaces` and `/v2/namespaces` gives one line of JSON:

```json
{"time":"2026-12-28T09:15:02.417Z","key":"5e884898da280471","method":"POST","route":"/v2/namespaces/{name}","namespace":"matter-1","status":200,"rows":2}
```

| Field | Meaning |
| --- | --- |
| `time` | When the answer was ready, in UTC |
| `key` | The first 16 digits of the SHA-256 of the API key. `printf %s "$KEY" \| sha256sum \| cut -c1-16` gives them for a key you have. A short or guessable key can be found from them, so use random keys |
| `method`, `route` | The endpoint, with `{name}` in the place of the namespace |
| `namespace` | The namespace, or `null` for the list of namespaces and for a name that is not valid |
| `status` | The HTTP status. 403 is a key that asked for something it may not do |
| `rows` | The documents that a write changed (`rows_affected` of its answer); `null` for every other request, also for the deletion of a namespace |
| `source` | Only for copies and branches: the namespace that is read |

* The file never holds a key, the text of a document, a filter, a query or an unknown path. It does hold namespace names.
* Requests without a valid key are not in it, because anyone could fill it with them; the [access log](#monitoring-and-graceful-shutdown) shows them. `/healthz` and `/metrics` are left out too.
* A copy in the background has the line of the request that asked for it, with status 202, and none for its end.
* The line is written before the answer is sent. It is not flushed to the disk, so a power failure can lose the last lines. A server that is killed keeps the lines it wrote, but the write it was working on may be stored without one. A request that is cut off by a stop has status 500 and `rows` null or a number; its write may have been carried out.
* At `REEF_AUDIT_LOG_BYTES` the file is renamed to `.audit.log.1`, the former `.1` to `.2` and so on, and the oldest is deleted. Ship the files to another place if you must keep them longer. Another program may move or delete the file at any time; the next line starts a new one. If the file cannot be renamed, for example because it is a mount of its own, it goes on growing past the limit, no line is lost and the server log says so once.
* If a line cannot be written, for example on a full disk, the request is answered all the same and the server log says so once. The next line that can be written follows `{"time":...,"lost":12}`, the number of lines that are missing. The server keeps that number in memory only: if it stops before a line can be written, the number is in the server log and not in the file, and after a kill it is lost. With `REEF_AUDIT_LOG=required` such a request gets HTTP 503 instead of its answer, although a write may have been carried out, and further requests are refused before they start until the log can be written.
* In a replay with small searches, one client got about 9 % fewer answers per second with the log, and several clients 3 to 5 % fewer. A line takes about 170 bytes.
* Backups do not contain the file.

### Recall monitoring

`POST /v1/namespaces/{name}/_debug/recall` and the monitoring below measure different things. The endpoint takes stored vectors of the namespace as its queries (of the attribute `vector`, or else of the first vector attribute) and applies no filter, unless the request sends `filters` or a `rank_by` with your own query vector or `["Embed", text]`. A stored vector is its own nearest neighbour and lies where the clusters are dense, so the endpoint can answer 1.0 while real queries, which lie elsewhere or have a filter, find less: one replay measured 1.0 at the endpoint, 0.95 for its queries and 0.81 with a filter that kept 6% of the documents. Send the filters and vectors that your application uses, or read the figures of the monitoring, which replays real searches with their filters.

On a large column that does not fit the memory, a recall takes long: 10 s for the default 25 vectors at 150,000 x 1,024. Above the time limit of a query it answers 503. Then send a smaller `num`, or the header `Prefer: respond-async`, as an asynchronous recall has no time limit.

This concerns only vector columns that are searched by probing clusters: those too large for the memory or, if it is set, above `REEF_ANN_EXACT_BELOW`, or all with `REEF_ANN_PROBES` set. One of 1,000 such searches (`REEF_RECALL_SAMPLE`) is compared with the exact answer on a background thread, while no query waits. The client's answer is not touched.

The server keeps the last 200 results of each column. If their mean is below `REEF_RECALL_FLOOR`, once there are 20, the log has a warning at most every ten minutes. Nothing changes by itself. A search begins with 8% of the clusters, at least 32, and probes more for long pages and under filters. To find more, set `REEF_ANN_PROBES` to a larger number of clusters, which then holds for every search, or raise `REEF_VECTOR_CACHE_BYTES` until the column fits, so that all vectors are compared. Both hold for the whole server.

A check takes as long as several searches. On a machine that searched without a pause, 1% samples raised the p99 from 293 to 427 ms, and 0.1%, the default, from 274 to 285 ms (P73's engineer, 100,000 vectors of 384 dimensions, shared machine).

### Switching a read path off

Reef answers most queries by one of several faster ways than reading every document. If one of them gives a wrong answer or an error, name it in `REEF_DISABLE_PATHS` and restart, for example `REEF_DISABLE_PATHS=walk-predicate,vector-cache`. Queries of every namespace then take another way, which is usually slower: often the scan, as the [plan](#query-plans) shows, or an older form of the same plan, which then keeps its name. The rows are the same, except that an approximate search may find others; the billing fields can differ. An unknown name stops the start. Unlike `REEF_INDEX=0`, this leaves the other paths and the stored indexes as they are. Remove the setting once the fault is fixed.

These are the names, from `SWITCHES` in `reef/plan.py`:

| Name | What it does | Used by query parts answered by |
| --- | --- | --- |
| `array-ranges` | compares the elements of arrays in the ordered index | `candidates`, `ordered-walk`, `count-index`, `group-index`, `bm25-stream`, `bm25-filtered`, `bm25-combined`, `vector-exact`, `vector-probe`, `sparse-index`, `formula-index` |
| `bm25-filter` | ranks one text query under a filter from its postings | `bm25-filtered` |
| `bm25-filter-composite` | ranks several text queries together from their postings | `bm25-stream`, `bm25-filtered`, `bm25-combined` |
| `bm25-formula-stats` | takes the word statistics of a score formula from the index | `candidates`, `scan` |
| `bm25-prefix` | ranks a text query whose last word is a prefix from its postings | `bm25-stream`, `bm25-filtered`, `bm25-combined` |
| `bulk` | reads index entries as arrays instead of row by row | any path |
| `computed-page` | computes highlights and vector distances for the page only | `candidates`, `ordered-walk`, `count-index`, `group-index`, `bm25-stream`, `bm25-filtered`, `bm25-combined`, `vector-exact`, `vector-probe`, `sparse-index`, `formula-index` |
| `count-predicate` | counts the matches of a filter with one statement | `count-index` |
| `filter-memo` | evaluates a filter that several queries of a request share once | any path |
| `float-equality` | looks floats and datetimes up in the ordered index | `candidates`, `ordered-walk`, `count-index`, `group-index`, `bm25-stream`, `bm25-filtered`, `bm25-combined`, `vector-exact`, `vector-probe`, `sparse-index`, `formula-index` |
| `formula-columns` | scores attributes, distances and sparse vectors in a score formula from the index | `bm25-combined`, `formula-index` |
| `fuzzy-prefilter` | rules strings out before the edit distance is computed | any path |
| `fuzzy-grams` | finds the strings that a Fuzzy can match by their trigrams | `candidates`, `count-index`, `group-index`, `bm25-filtered`, `bm25-combined` |
| `glob-prefix` | reads only values that begin like a glob pattern | `candidates`, `count-index`, `group-index`, `bm25-filtered`, `bm25-combined` |
| `group-predicate` | counts groups and distinct values in the index | `count-index`, `group-index` |
| `in-set` | looks values up in the list of an In as a set | any path |
| `in-stream` | reads the matches of an In as one stream for a text ranking | `bm25-filtered` |
| `matching-predicate` | finds the few matches of words and negations in the index | `candidates` |
| `normalise` | plans And and Or without superfluous levels | any path |
| `pattern-grams` | finds the strings that a Regex, Glob or IGlob can match by their trigrams | `candidates`, `count-index`, `group-index`, `bm25-filtered`, `bm25-combined` |
| `per-deepen` | answers limit.per from longer and longer pages | `ordered-walk`, `bm25-stream`, `bm25-filtered`, `bm25-combined`, `vector-exact` |
| `phrase-prefilter` | rules texts out before they are split into words | any path |
| `pinned-index` | reads pinned namespaces through their index | any path |
| `rank-clause-candidates` | finds the matches of word conditions in a score formula in the index | `candidates`, `scan` |
| `sparse-index` | ranks sparse vector queries from their postings | `bm25-combined`, `sparse-index`, `formula-index` |
| `stem-cache` | remembers the stems of words | any path |
| `term-budget` | counts only postings that exist towards the limit | `bm25-filtered`, `bm25-combined` |
| `text-ranges` | compares strings and UUIDs in the ordered index | `candidates`, `ordered-walk`, `count-index`, `group-index`, `bm25-stream`, `bm25-filtered`, `bm25-combined`, `vector-exact`, `vector-probe`, `sparse-index`, `formula-index` |
| `vector-cache` | keeps scanned vector columns in memory | `candidates`, `vector-exact` |
| `vector-membership` | tests the filter of a vector search in the index | `vector-exact`, `vector-probe` |
| `vector-stubs` | reads documents of a vector search for the page only | `candidates`, `vector-exact`, `vector-probe` |
| `walk-documents` | tests what the index cannot answer of the filter of a sort on documents in order | `ordered-walk` |
| `walk-predicate` | tests the filter of a sort in the index | `ordered-walk` |
| `walk-two-keys` | reads a sort by two attributes in index order | `ordered-walk` |
| `wide-vector` | plans two rows for one of a very wide cosine column | `candidates`, `vector-exact`, `vector-probe` |

### Limits

* Queries: 16 slots per unpinned namespace (kNN costs two, a multi-query over 16 slots returns HTTP 400), at most 8 executing and 16 waiting in the process (`REEF_MAX_CONCURRENT_QUERIES`, `REEF_MAX_QUEUED_QUERIES`), then HTTP 429 with retry headers. A query waits at most 0.8 s for the slots of its namespace, in order of arrival, and 0.8 s for an executing slot. Each query has a limit of 30 s (`REEF_QUERY_TIMEOUT_SECONDS`) and returns HTTP 503 when it expires. For a `/v2` query the time starts when the request arrives, so it includes the wait for a slot and calls to a model provider. For `/v1` queries, recall and `explain_query` it starts after admission. A query also stops when its client disconnects. Its status is then 499, an empty response that nobody receives; the access log shows the request as `disconnected` instead of a status. Individual NumPy calls run until they return. Writes always finish once they have started; a write waits at most 15 s for others (`REEF_WRITE_WAIT_SECONDS`).
* Bodies: 512 MB decoded for writes, 4 MiB decoded and 100,000 JSON arrays and objects for everything else.
* `top_k`/`limit` at most 10,000, at most 16 subqueries, BM25 queries at most 8,192 characters; recall `num * top_k` at most 10,000.
* `patch_by_filter` and `delete_by_filter` read every document of the namespace, also when few match: 1.4 s for 87 matches among 73,533 documents, where a count with the same filter took 0.01 s (shared machine).
* After queries were stopped at a limit, the process can keep their memory until a later query. In a rehearsal it stayed at 5.6 GB while idle, after four queries that ran out of time, and fell to 0.4 GB with the next BM25 query. The cause was not examined.
* Startup recovery and backfill run after the port opens. The health header `x-reef-startup` changes from `running` to `done` when every namespace has been checked or indexed. What fails, also because another process holds the write lock, is logged and tried again after pauses of 1 to 60 s; `reef_index_backfill_namespaces_left` in `/metrics` is the number of namespaces that are left. Indexes are built in steps that hold the write lock for about 40 ms each, and a stopped server goes on after the last step at its next start. Until the index of a namespace is complete, its queries scan, and its metadata reports `updating`. Vector indexes may still be trained and drained after that; `/metrics` shows this work as `reef_worker_jobs_waiting` and `reef_worker_jobs_running`. An asynchronous copy or recall that storage errors hold up is tried again by the running server, after pauses that grow to 60 s, and shows `running` meanwhile.
* Compose: `compose.yaml` sets `mem_limit: 4g`, `cpus: 2.0`, `pids_limit: 512` and `REEF_QUERY_MEMORY_BYTES` to 32 MiB, and the image runs uvicorn with `--limit-concurrency 64` (more open connections get an immediate 503). Raise the memory limit for namespaces of more than about 100,000 384-dimension vectors or for concurrent exact kNN (see Sizing). Queries run mostly on one core; the second leaves room for SQLite and the health check. The process limit allows for the threads of the web framework (40), of the queries (24, and 24 more for those that call a model provider) and 1 to 8 readers per pinned namespace.
* Compose: keep `--timeout-graceful-shutdown` (20 s, in the `Dockerfile`) shorter than `stop_grace_period` (30 s, in `compose.yaml`), so that the last WAL checkpoint runs before Docker kills the server. The code in the image belongs to root; the service user can write only to `/data` and `/tmp`.

### Not provided

TLS (terminate it at a reverse proxy), replication or failover, multi-node or multi-process serving, automatic backup scheduling and per-client rate limits. Storage is plaintext unless you use encrypted namespaces or an encrypted disk. A new database file is readable by its owner only (0600). A file created by an earlier version keeps its mode: restrict it with `chmod 600` or restrict the data directory.

## How fast is it

All times are milliseconds for one request at a time unless a line says otherwise. Read them with care:

* **Corpus.** Synthetic chat messages with 512-dimension vectors: 67,764 messages ("full") in one namespace, 5 to 40 words each, a database of 2.1 GB. `in34` is a filter that admits 34 of 40 channels. The query shapes are in [`benchmarks/read_perf/shapes.py`](benchmarks/read_perf/shapes.py).
* **Before** is release `08db7a8` on an idle machine with 4 virtual cores, over HTTP, measured by the engineer of package P01 ([baseline](docs/reports/r10/baseline/README.md)).
* **After** was measured by the engineer of the package named in the last column, on the same kind of machine but **shared** with other work, mostly inside the process without a network connection. So the two columns were not measured in the same way. Large ratios mean something, small ones do not.
* The whole table has **not** been measured again on an idle machine with the final code.

| Request | Before | After | Package |
| --- | ---: | ---: | --- |
| Newest 20 with a broad filter (`newest_in34`) | 38.5 | 12.5 | P16, P22 |
| Newest 20 that contain a word (`word_newest_in34`) | 16,127 | 41 | P22 |
| Newest 20 that contain a phrase (`phrase_newest_in34`) | 16,084 | 42 | P22 |
| Count of messages with a word (`word_count_in34`) | 16,192 | 23 | P22 |
| Four counts and facets in one request (`multi_four_counts`) | over 30,000 (503) | 65 to 70 | P22, P44 |
| Messages per person (`group_person_in34`) | 383 | 102 | P22 |
| Messages per person and month (`group_person_month_in34`) | 478 | 274 to 291 | P22 |
| BM25, one word (`bm25_word`) | 18.4 | 25.9 | P31 |
| BM25, one word, broad filter (`bm25_word_in34`) | 19,069 | 18.0 | P31 |
| BM25, a sentence, no filter (`bm25_sentence`) | 47.1 | 66.7 | P31 |
| BM25, a sentence, broad filter (`bm25_sentence_in34`) | 19,017 | 57 to 71 | P12, P31 |
| BM25 with one equality inside `And` (`bm25_and_single_eq`) | 18,559 | 28 to 51 | P12, P31 |
| BM25 with a prefix (`bm25_prefix`) | 19,030 | 8.2 | P31 |
| BM25 with highlights (`bm25_highlight`) | 18,732 | 26 to 42 | P12 |
| BM25, best message per thread (`bm25_per_thread`) | 18,870 | 26 | P44 |
| BM25 with time decay (`bm25_decay_in34`) | 19,402 | 1,593 | P31 |
| BM25 with a phrase boost (`bm25_phrase_boost_in34`) | over 30,000 (503) | 1,098 to 1,399 | P31 |
| Fuzzy filter (`fuzzy_filter`) | 3,200 | 1,192 | P12 |
| Nearest 10 vectors, column in memory (`ann_10`) | 378 | 127 | P32 |
| Nearest 10 vectors, broad filter (`ann_10_in34`) | 431 | 135 | P32 |

`bm25_word` and `bm25_sentence` were fast before. Their higher figures were taken on a loaded machine; whether they became slower has not been verified.

Several clients, writes and restarts, on the full corpus and a shared machine; both columns by the package's engineer except where noted:

| What | Before | After | Package |
| --- | ---: | ---: | --- |
| `newest_in34`, 4 clients, answers per second | 0.66 (P01, idle) | 40.4 | P16 |
| `bm25_word`, 4 clients, answers per second | 3.9 (P01, idle) | 55.7 (a later sweep: 35.7) | P16, P45 |
| A search after 5 requests whose clients left | 2,718 (P01, idle) | 25.5 | P11 |
| Longest hold of the write lock by three large filter writes, no search beside | 10,500 / 13,100 / 15,000 | 1,300 / 3,700 / 5,300 | P15 |
| The write that makes training necessary | 4,400 | 430 | P24 |
| Change of a text option: the schema request | 40,300 | 4 | P42 |
| Writes beside that change | failed after 15 s | p99 73, longest 621 | P42 |
| Writes beside an index rebuild | failed after 15 s | p99 76, longest 98 | P41 |
| Duration of that index rebuild | 58,000 | 206,600 | P41 |
| First `ann_10` after a restart, with a warm hint | 740 | about 125 | P72 |

A rebuild takes longer than before because it now leaves the write lock free most of the time.

### Targets that were missed

The [improvement plan](docs/IMPROVEMENT-PLAN.md) gave each package numbers to reach. These were not reached. Full corpus and shared machine unless noted.

| Package | Target | Measured |
| --- | --- | --- |
| P11 | A request for 16 slots is admitted 20 of 20 times beside 8 clients | 0 of 20 beside `newest_in34`, 11 of 20 beside `bm25_word`; 20 of 20 on the small corpus (6,750 messages) |
| P11 | Order of arrival does not harm small queries | A query for one slot can wait up to 0.8 s behind a waiting request for 16 |
| P12 | `fuzzy_filter` at most 700 ms | 1,192 ms; reading every document costs 1,191 there |
| P12 | Many words with a selective filter not slower than a scan | 2,000 words: 1.26 s became 1.77 s |
| P16 | `newest_in34`, 4 clients: at most 20,000 context switches per 40 answers | 39,000 to 76,000 |
| P16 | `bm25_word`: 4 clients together at least the rate of one | 0.84 of one |
| P22 | `group_person_in34`, `group_person_month_in34` and `group_array_in34` at most 100 ms | 102 ms, 274 to 291 ms, and 1,598 ms because `group_array_in34` still reads every document |
| P22 | `newest_in34`: 4 clients together at least the rate of one | 0.60 to 1.08 in P45's sweeps |
| P23 | Batch writes beside a searching client: at least 500 rows per second (full), 600 (small) | 431 and 297; 492 and 377 after a later change of the tokenizer (one noisy run) |
| P24 | No background step holds the lock for more than 50 ms | Vector maintenance 0 of 39 and 3 of 49 steps longer, space reclaiming 8 of 96 and 14 of 87. P41 later lowered the longest reclaim step to 35 to 39 ms |
| P31 | A sentence with 10,000 results at most 400 ms | 485 ms |
| P31 | `bm25_decay_in34` at most 1,500 ms | 1,593 ms (reviewer: 1,664) |
| P32 | A filtered vector search at most 20% slower than one without | Small corpus 24 against 17 ms (41%); full 6% in one run, 29% in the reviewer's |
| P42 | No other write waits longer than one build step (50 ms) while a text option changes | p99 73 ms, longest 621 ms |
| P44 | `multi_four_counts` at most 1.3 times one of its parts | 65 to 70 against 32 ms (2.1 times) |
| P45 | Four clients get at least 1.5 times the rate of one, or several reader processes are built | 0.60 to 1.14 times for three of five shapes. The processes were tried but not built: four of them gave 2.45 to 2.58 times the rate of one client on four shapes and 1.83 times on `newest_in34`, against a target of 2.5; [the report](docs/reports/r10/round-4/reader-processes.md) leaves the decision to the owner |
| P72 | A warm hint answers within 5 ms (p99) | 3.8 to 7.1 ms idle, 36 ms beside two clients |
| P72 | The first sentence search after a hint takes at most 1.5 times a warm one | 1.4 to 2.3 times |
| P73 | Sampling 1% of searches does not slow the others | p99 293 became 427 ms, so the default is 0.1% (100,000 vectors of 384 dimensions) |
| P52 | The SDK comparison (`scripts.compat`) passes | Not run by this package. The last recorded run is that of the Round 1 gate, which passed; Rounds 2 to 5 have none |

Not measured: any of these on an idle machine, and P31's search with a whole passage as the query. The logs of P43 hold no measurement of its target, that the first query after a write on a pinned namespace costs at most 20% more than on an unpinned one.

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
| `POST /v2/namespaces/{name}/async` | Durable background copy. Answers 202 with a `Location` to poll |
| `GET /v1/namespaces/{name}/operations/{token}` | State and result of an asynchronous copy or recall, for one hour after it was requested or for as long as it runs. Then 404 |
| `GET /metrics` | Metrics in the Prometheus text format (see [Monitoring](#monitoring-and-graceful-shutdown)) |
| `GET /healthz`, `GET /` | [Health check](#health-check) |
| `GET /v1/namespaces/{name}/hint_cache_warm` | Answers at once, then loads scanned vector columns and index pages into memory in the background |
| `POST /v1/namespaces/{name}/_debug/recall` (and `GET` with `num`, `top_k` for SDK 0.1.x) | Samples nearest neighbors and optionally returns ground truth. Compares search results with all vectors, read from the vector index if there is one, otherwise from every document. Supports asynchronous polling. |
| `POST /v2/namespaces/{name}/explain_query` | Names the path that answers the query, and why if it reads every document (see [Query plans](#query-plans)). A multi-query gives 400 |
| `DELETE /v2/namespaces/{name}` | Removes the named namespace. It is missing from lists and gives 404 as soon as the request is answered; the rows of a large one are removed afterwards in short steps, between the writes of others. For 100,000 documents (882 MB) that took about four minutes beside a client of another namespace that wrote all the time, whose single writes waited up to 0.5 s (1 s in one shorter run), and about 70 s without other traffic. The name can be used again at once, though the first write to it may have to wait for the rest; if that takes longer than `REEF_WRITE_WAIT_SECONDS`, the write gets a 503 that says so and can be repeated. The space goes back to the file system in the background too. Existing branches retain their documents. A namespace that does not exist gives 404 and changes nothing; a pending copy into that name goes on. |
| `DELETE /v1/namespaces/{name}/index` | Admin only. Drops derived indexes for a writable namespace. Documents remain searchable by scan until startup backfill or a manual rebuild. |
| Legacy v1 | Column and row writes, query, metadata, HEAD, paginated export and deletion |

One example per route group, with `url`, `auth` and the namespace of [Try a search](#try-a-search):

```sh
v1=http://127.0.0.1:8787/v1/namespaces
curl -fsS "$v1?prefix=field&page_size=100" -H "$auth"                 # list
curl -fsS "$url/metadata" -H "$auth"                                  # counts, index status
curl -fsS "$v1/field-notes/schema" -H "$auth"                         # schema
curl -fsS -X PATCH "$v1/field-notes/metadata" -H "$auth" --json '{"read_only": false}'
curl -fsS "$v1/field-notes/hint_cache_warm" -H "$auth"                # warm hint
curl -fsS "$url/explain_query" -H "$auth" --json '{"rank_by": ["title", "BM25", "coral"], "limit": 2}'
curl -fsS "$v1/field-notes/_debug/recall" -H "$auth" --json '{"num": 2, "top_k": 1}'
# Copy in the background, then poll the operation
location=$(curl -fsS -D - -o /dev/null "http://127.0.0.1:8787/v2/namespaces/field-copy/async" \
  -H "$auth" --json '{"copy_from_namespace": "field-notes"}' | tr -d '\r' | sed -n 's/^location: //Ip')
curl -fsS "http://127.0.0.1:8787$location" -H "$auth"
curl -fsS "http://127.0.0.1:8787/metrics" -H "$auth"
curl -fsS -X DELETE "http://127.0.0.1:8787/v2/namespaces/field-copy" -H "$auth"
```

### Command line

Each command reads the database named by `REEF_DB` (default `data/reef.sqlite3`); all but `reef.backup` also take `--db PATH`. All can run beside the server except `maintenance vacuum`.

| Command | What it does |
| --- | --- |
| `python -m reef.backup --output copy.sqlite3` | A checked copy of the whole database ([Backup and restore](#backup-and-restore)) |
| `python -m reef.chunkstore backup DIR` | An incremental backup; also `restore MANIFEST --output NEW` and `prune DIR --keep N` ([Incremental and scheduled backups](#incremental-and-scheduled-backups)) |
| `python -m reef.export dump docs --output docs.ndjson` | One namespace as a file; `load NAME --input FILE` reads it ([Export and import](#export-and-import-of-a-namespace)) |
| `python -m reef.index check --db PATH` | Compares every index with its documents, read-only |
| `python -m reef.index rebuild --db PATH --namespace docs` | Builds the index of a namespace again ([Index operation](#index-operation)) |
| `python -m reef.rewrite --body-format 2 --db PATH` | Stores documents in the smaller form, or with `1` as text again, which earlier releases need ([Smaller documents](#smaller-documents)) |
| `python -m reef.maintenance stats --db PATH` | Sizes and free space; `vacuum` compacts a stopped database ([Disk space](#disk-space-and-maintenance)) |

### Query plans

A `/v2` query response names in the header `x-reef-plan` how each part of the query was answered, separated by commas in the order of the parts:

| Path | How the part is answered |
| --- | --- |
| `candidates` | The index finds the documents that can match the filter, and only those are read |
| `ordered-walk` | A sort by attributes follows the index and reads the documents of the page |
| `count-index`, `group-index` | Aggregates in total or per group, from the index |
| `bm25-stream`, `bm25-filtered` | Words ranked from the text index, without or with a filter |
| `bm25-combined` | A formula of text rankings, also with filters, sparse vectors and attributes, combined from the index |
| `formula-index` | A formula of attributes, distances, filters and sparse vectors without words, from the index |
| `vector-exact`, `vector-probe` | All vectors compared, or all that match the filter; or only those of the nearest clusters |
| `sparse-index` | One `SparseKNN` ranking from the index of sparse vectors |
| `scan` | Every document is read |

`explain_query` takes the body of a query, but no multi-query, reads no document and returns a line such as `scan (60000 documents; reads every one: the filter has a condition the index cannot answer: Glob) -> Filter -> Exact ranking -> Project`. It is admitted and limited in time like a query. The message of a query that ran out of time ends with the reason too, if it read every document.

### Query and write contracts

Each application process allows 16 query slots per unpinned namespace. Exact kNN uses two slots. Other searches use one. Multi-query requests reserve all slots together. A request that needs more than 16 slots returns HTTP 400. Requests are admitted in order of arrival, and one that cannot acquire enough slots within 800 ms gets HTTP 429 with `Retry-After`, `retry-after-ms` and `x-should-retry` headers. A process-wide cap (`REEF_MAX_CONCURRENT_QUERIES`, `REEF_MAX_QUEUED_QUERIES`) applies on top; see [Limits](#limits).

Concurrent `patch_by_filter` and `delete_by_filter` requests are isolated as turbopuffer documents it (Read Committed): Reef finds the matching documents on a snapshot, then takes the write lock and checks the filter again on exactly those documents. A document that another write changes in between so that it no longer matches is skipped, and one that begins to match is left for the next request. If one request has both filters, a document found for deletion that no longer matches that filter is patched instead, provided it matched the patch filter in the snapshot and still does. `REEF_FILTER_WRITES=locked` evaluates the filter under the lock instead, which makes every other write wait for the search. Every write is applied completely or not at all, and is flushed to disk before it is acknowledged.

A filter on an attribute that the namespace does not have is valid and treats the attribute as null in every document. The response to a `/v2` query then carries the header `x-reef-warnings: unknown-attribute=<name>` for up to five names, separated by commas. Characters other than letters, digits and `_.-~` are percent-encoded and names are cut at 128 bytes. The extension `strict-filters` answers such a query with an error instead; see [Reef extensions](#reef-extensions).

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

A packed vector column in `upsert_columns` is one flat list of numbers, or one base64 string of little-endian float32 values, in ID order and with equal dimensions for each ID. It works for `vector` and for every attribute whose declared type is a dense vector. This is Reef's interpretation of the SDK union type. Hosted behavior has not been confirmed.

A list of numbers in an attribute that the schema does not declare is stored as `[]float`, a filterable array of numbers, and not as a vector: the write answers 200, the attribute cannot be searched by distance, and its index costs space. Every vector column has to be declared in the write that creates the namespace; adding one later answers 400 ("Vector attributes must be configured at namespace creation"). To move to a second embedding, create a new namespace that declares both columns, and write the documents again with their new vectors:

```json
{
  "distance_metric": "cosine_distance",
  "schema": {"vector_v2": {"type": "[1024]f16", "ann": true}},
  "upsert_rows": [{"id": 1, "vector": [0.1, 0.2], "vector_v2": "BASE64_OR_LIST_OF_1024_NUMBERS"}]
}
```

Model reranking reports elapsed milliseconds and token usage. The local model counts words. External models use reported usage when present and a byte-based estimate otherwise. `performance.embedding_tokens` covers the texts that Reef actually sent for the request: a text that occurs twice counts once, and one whose vector Reef still remembers (`REEF_EMBED_CACHE_BYTES`) counts nothing.

See the [Python reference review](docs/PYTHON-CONTRACT.md) for the evidence and migration criteria.

A `/v2` query with neither `rank_by` nor `aggregate_by` returns rows in ascending order of `id`, as with `rank_by: ["id", "asc"]`. The documentation requires one of the two; the owner decided on 2026-12-29 to accept such a query.

On GET metadata, `pinning.status` describes the local workers at the moment `updated_at`. `ready_replicas` is the configured number, also right after a write or a start, when the first query still finds a cold cache; it is 0 while the encryption key of the namespace is missing or wrong, since no query can be answered then. `utilization` is the number of actively executing tasks for the current version of the namespace divided by the number of workers. A single database permits at most 256 pinned namespaces.

The default query API permits unfiltered exact kNN. Set `REEF_REQUIRE_KNN_FILTERS=1` to require filters on public kNN queries. The internal exhaustive recall comparison remains available. A positive offset requires the combined limit and offset to be below 10,000. The standalone maximum stays 10,000. BM25 accepts up to 8,192 query characters. Missing datetime values in `Dist` use the Unix epoch, an assumption without a hosted comparison.

### Selective filters

Reef stores a lookup table for filterable string, signed and unsigned integer, UUID and boolean attributes, including array elements. Equality, membership and containment can narrow the rows read for a query. An AND can use a selective subset of its predicates. An OR needs coverage of every alternative. The query engine checks the original filter again and scores all retained candidates. For example, an ANN search within a small tenant can rank every matching vector exactly.

A filter that leaves at most 1,024 documents, and at most a quarter of the namespace, is answered by reading those documents. A broader filter is tested on the index: text rankings, vector rankings, sorts, counts and groups then read only the documents of the page, or none. This holds for equality, lists, ranges and word filters on every filterable type, joined by `And`, `Or` and `Not`. `Glob` and `IGlob` read only the values that begin with the literal start of the pattern, such as `turbo` in `turbo*`. Other patterns, `Regex` and `Fuzzy` use [trigrams](#patterns-and-fuzzy-matching) if the attribute has them. A vector search uses neither yet and can read many documents if few match. What is left, and phrases, has to be checked on the documents themselves; joined by `And` with a condition that the index can test, only the documents that pass that condition are read. Whatever the index cannot answer is answered by reading every document, with the same result. `explain_query` names the reason. [See the measured comparison](benchmarks/results/s3-10k-384.md) of the first version. Index format changes require a startup backfill. Take an online backup before the first restart.

### Patterns and fuzzy matching

The schema options `regex`, `glob` and `fuzzy` of a string attribute each build an index of trigrams, which are three neighbouring characters without regard to case. They share one, and any of them serves `Regex`, `Glob`, `IGlob` and `Fuzzy`. An attribute without these options has none and costs nothing more. For example `{"schema": {"name": {"type": "string", "glob": true}}}`.

* A `Regex` or glob needs a run of three literal characters that every match contains, as in `*rbo*` or `(reef|kelp)-0012`. `Fuzzy` always has one, because its shortest query is long enough.
* Patterns without such a run, and those whose trigrams could be in more than half of the documents, are tested on every document. So are the patterns of a request for which finding this out, or looking them up, would take about as long as reading the documents, for example dozens of long alternations of common text.
* On 100,000 documents a rare `Regex` took 9 ms instead of 1,122, a `Glob` with 959 matches 24 ms instead of 1,026, and one that matched 20% of the documents 444 ms instead of 1,198. `Fuzzy` with distance 1 took 9 ms instead of 844; with distance 2 and a common piece it gained nothing.
* One short attribute with the option made writing 35 to 50% slower and added 27 MB per 100,000 documents.

### Sparse vectors

Attributes with `sparse_knn` have an index of their own. A `rank_by` that is one `SparseKNN` uses it, also with filters, an offset or `limit.per`, and returns exactly what reading every document returns. On 100,000 documents with 51 dimensions each, a query took 26 to 34 ms instead of 2,674, but writing them took 29 to 31 s instead of 14.5 and the file grew from 168 to 228 MB. A formula that contains a `SparseKNN`, such as `Sum` or `Product`, adds up the scores of the index and, on 40,000 documents, took 29 to 48 ms instead of 471 to 602. Encrypted namespaces have no such index, and neither has an attribute that holds a weight outside half precision.

### Full-text index

Reef stores term frequencies, document lengths and field totals transactionally for fields with `full_text_search`. Simple BM25 and formulas of Sum, Max and nonnegative Product weights over BM25 parts, filters and `Decay` on a date can read postings directly. A selective attribute filter can reduce the documents fetched while scores still use term frequencies and average lengths across the whole namespace. For other filters, rare terms can narrow the candidates through a bounded postings lookup. Reef applies the complete filter before taking the requested page.

Changing the full-text options of an attribute answers at once. New postings are then built beside the old ones, in steps that hold the write lock for about 40 ms each, and queries follow the old options until the new postings are complete. The schema shows the new options, and `index.status` in the metadata is `updating` until then. An attribute that becomes filterable or searchable for the first time can be used at once; queries that need its index scan until it is built. Such builds continue after a restart. An older release does not trust an index with a changed attribute and rebuilds it at its start.

BM25 with common words, a prefix, highlights, a limit per group or a broad filter is answered from the postings too. So are formulas, also without a BM25 part, that use filters, `SparseKNN`, and `Attribute`, `Dist`, `Saturate` or `Decay` over filterable numbers and dates. A document without any of the words counts with what the rest of the formula gives it. A formula still reads every document if one of its filters looks for words or cannot be answered from the index alone, if an attribute in it is not filterable, if it adds integers so large that their sum is not exact in floating point, or if the namespace has more than 500,000 documents. See [How fast is it](#how-fast-is-it). Encrypted namespaces keep document contents out of the index tables. The current text index stores no token positions, so phrase matching still uses the analyzer.

See the [10k query and ingestion measurements](benchmarks/results/s4-10k-384.md) for the read and write tradeoff. Index format 3 added text tables, format 4 dropped postings for long filterable values, format 6 added the attribute index in value order for numbers and datetimes, format 8 added strings, UUIDs and array elements to it, and format 9 (current) stores these values only there. Writing 100,000 documents took 14.6 to 15.4 s with format 6, 24.3 to 24.8 s with format 8 and 13.4 s with format 9, and the file had 103, 138 and 97 MB. Indexes older than format 4 rebuild from document payloads in the background. Queries can use scans while backfill runs. Follow the [upgrade procedure](#upgrades).

### Index operation

Unencrypted namespaces, pinned or not, can use the persistent vector index. ANN is exact by default for columns that fit the memory for vector columns; see [`REEF_ANN_EXACT_BELOW`](#settings). For others, use kNN when exact ranking is required. `REEF_ANN_PROBES` overrides automatic ANN selection. `REEF_INDEX=0` selects scans and writes in that mode can remove derived indexes. Startup rebuilds missing or outdated indexes when indexing is enabled. Allow time and disk space for backfill before sending traffic.

Use `python -m reef.index check --db PATH` on an existing database. To regenerate derived data after taking a backup, use `python -m reef.index rebuild --db PATH --namespace NAME`. Use the same key configuration as the service. Document bodies are authoritative. Training runs on a background thread after the commit. `check` opens the file read-only and never migrates it. `rebuild` works in short write transactions beside other writers. Queries on the namespace scan until it is done. If it is stopped, the next start of the server completes the index.

* `REEF_INDEX_DRAIN_PAUSE_MS` (default 20, 0 disables) is the longest pause between index migration chunks so other writers can take the write lock.
* `REEF_ATTRIBUTE_POSTING_MAX_BYTES` (default 256) is the longest filterable string, in bytes of UTF-8, that the index finds by equality. Range filters with a longer operand and globs with a longer literal prefix scan too. Filters on longer values scan, so declare large text `filterable: false`. Changing it rebuilds indexes at startup.
* `REEF_WAL_CHECKPOINT_BYTES` (default 67108864, 0 disables) is the write-ahead log size at which a write triggers a truncating checkpoint, holding off other writers for at most 0.1 s.

### Operational limits

* SQLite serializes writers. Reads use a committed snapshot, including requests allowing eventual consistency. Multi-query runs against one snapshot. Branches copy document references in linear time and share immutable payloads until writes diverge. A copy or branch of more than 200 documents is stored in steps of about 0.1 s, between which others write, and appears when it is complete; it has the documents that the source had when it began. A write to the new name waits for it, or gets 503 after `REEF_WRITE_WAIT_SECONDS`. The write-ahead log grows meanwhile, by 2.5 GB for a branch of 110,000 documents. Only a copy into a namespace that exists and is empty is still one transaction, for which all other writes wait.
* A pinned namespace is exempt from the 16 query slots and has 1–8 local read workers instead: that many queries read it at once, and others wait their turn within the query timeout. It is read through its index like any other namespace. The first query after a write reports a cold cache, later ones a hot one. A request that is rejected as invalid leaves the cache cold. A pinned namespace without an index (encrypted, `REEF_INDEX=0`, or not built yet) is decoded into memory by the first query after a write, and its workers share that snapshot. Since an indexed namespace keeps no decoded rows, a repeated query that reads documents or whole index columns, such as an order by two keys with a deep offset or an unfiltered `Sum`, costs the same as on an unpinned one. These workers share the host's CPU and memory. Run one server process per database: the server holds a lock on `<database>.lock` and a second server process fails at startup.
* Filters and text tokenization run locally. Unicode segmentation, dictionaries, stemming, glob rules, highlights, numeric precision, limits and validation errors can differ from the hosted service. BM25 scan fallbacks recompute corpus statistics. Use your own workload to check rankings and latency.
* Billing fields are local byte estimates. The default encryption metadata describes the API mode only. Cloud KMS, per-tenant identity management, managed model hosting, distributed indexing, cross-region replication and automatic backup scheduling remain outside the local engine. Read-only mode blocks document and schema writes. It guards against mistakes, not against a key: every key with `write` on the namespace can end it with `PATCH .../metadata`, and can delete a read-only namespace. Give keys that must not do so only `read`.
* Use a local filesystem with SQLite locking support. Size RAM for concurrent scans, decoded JSON, temporary vector matrices and any pinned namespaces. Monitor free space on the volume. The HTTP API is designed for trusted clients.

## Recipes

Requests that replace several calls or work in the client. `explain_query` tells which way a request is answered. The examples search messages with the attributes `text` (with `full_text_search`), `vector`, `channel` and `ts` (a datetime).

### Ranking, total and facets in one request

BM25 returns exactly the documents that contain at least one word of the query, and `ContainsAnyToken` with the same query matches the same documents. So one multi-query, on one snapshot, gives the page, the number of all hits and the hits per channel. *Counts and groups are answered from the index.*

```json
{
  "queries": [
    {
      "rank_by": ["text", "BM25", "coral reef"],
      "filters": ["channel", "In", ["c1", "c2"]],
      "limit": 20,
      "include_attributes": ["text"]
    },
    {
      "aggregate_by": {"n": ["Count"]},
      "filters": ["And", [["channel", "In", ["c1", "c2"]], ["text", "ContainsAnyToken", "coral reef"]]]
    },
    {
      "aggregate_by": {"n": ["Count"]},
      "group_by": ["channel"],
      "filters": ["And", [["channel", "In", ["c1", "c2"]], ["text", "ContainsAnyToken", "coral reef"]]]
    }
  ]
}
```

### Largest groups

Groups come in the order of the group value. For the largest ones, ask for all groups and sort them by their count in the client: one response holds up to 10,000 groups. If there are more, repeat the request with a filter for group values above the last one, such as `["channel", "Gt", <last channel>]`. *Answered from the index, except by float attributes and by arrays of strings, and with most filters: among the exceptions are phrases, `Glob`, `Regex` and `Fuzzy` where neither a literal start nor [trigrams](#patterns-and-fuzzy-matching) help, and `Eq` on a float or datetime (a pair of `Gte` and `Lte` is answered from the index).*

```json
{"aggregate_by": {"n": ["Count"]}, "group_by": ["channel"]}
```

### Reading past row 10,000

`offset` and `limit` reach the first 10,000 rows. To read further, order by an attribute, and start the next page after the last row of the previous one. The `id` decides between equal values, so that no row is skipped or repeated. The first page has no filter. *Answered from the index if both attributes are numbers or datetimes, though the filter is tested on every index entry, so a page takes longer the larger the namespace is; with string or UUID IDs, use `["id", "asc"]` and `["id", "Gt", ...]` instead, for which the filter still reads every document.*

```json
{
  "rank_by": [["ts", "desc"], ["id", "desc"]],
  "filters": ["Or", [
    ["ts", "Lt", "2026-01-31T00:00:00Z"],
    ["And", [["ts", "Lte", "2026-01-31T00:00:00Z"], ["id", "Lt", 4711]]]
  ]],
  "limit": 1000
}
```

A document whose `ts` is null sorts after all others here and matches `Lt`, so it is read last.

### Hybrid search fused in the server

A multi-query of a text and a vector ranking with `rerank_by` returns one fused page, instead of two long lists that the client has to fuse. `weights` has one positive number per query. The limits inside the queries say how many candidates of each ranking take part. *Answered from the index, also with a broad filter if the index can test it.*

```json
{
  "queries": [
    {"rank_by": ["text", "BM25", "coral reef"], "limit": 100, "include_attributes": ["text"]},
    {"rank_by": ["vector", "ANN", [1, 0]], "limit": 100, "include_attributes": ["text"]}
  ],
  "rerank_by": ["RRF", {"weights": [2, 1]}],
  "limit": 20
}
```

This works within one namespace. A search over several namespaces fuses their pages in the client.

## Additional features

### Reef extensions

`REEF_EXTENSIONS` switches on behavior that the reference API does not have. It is a comma-separated list, read at startup; an unknown name stops the start. Unset, it changes no answer. A client that relies on an extension does not work against turbopuffer, which may later add a feature of the same name with another meaning.

* `strict-filters` answers a query with a filter on an attribute that the namespace does not have with 400, for example `Unknown attribute 'chanel_id' in filters; known attributes: channel_id, id, text`. The first 50 names are listed. It covers the `filters` of queries, subqueries, `explain_query`, recall and the `/v1` query, not filters inside `rank_by`. Write conditions, `patch_by_filter` and `delete_by_filter` are not checked, because they may name an attribute that no document has yet. The price: in a namespace whose schema does not have the attribute yet, for example one without documents, every filter on it is an error.
* `max-distance` accepts `max_distance` in a query or subquery that ranks by `ANN` or `kNN`. Only rows whose `$dist` is at most that number are returned, so a search can have fewer rows than its limit, or none. The cut comes before `offset`, `limit` and `limit.per`, and before fusion or reranking. It does not make a search read less, and the billing is that of the same query without it. A useful value depends on the embedding model and the distance metric.

  ```json
  {"rank_by": ["vector", "ANN", [0.1, 0.2]], "limit": 20, "max_distance": 0.6}
  ```

  The types of the turbopuffer SDKs do not know the field; a TypeScript caller needs a cast.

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

The example requires the local SDK environment above. The generated column defaults to `embed_text`. `"embed": {"model": ..., "attribute": "vector"}` names another one, which the write that creates the namespace also creates. To supply a vector directly, include it under that name in an upsert. Replace the whole row to change embedded text. Up to 256 automatic embeddings per attribute are allowed per write by default.

For a separate model service, set the following environment variables before starting Reef. Only use trusted endpoints. Requests for the configured model send text to that endpoint, including when a later write condition skips the document. Automatic write embeddings run before Reef takes the SQLite write lock. A concurrent change to the embedding schema can trigger another provider call. Failures that may pass are repeated (`REEF_MODEL_RETRIES`); one that lasts aborts the batch, with HTTP 429 when the provider limited the rate, 504 when it did not answer in time and 502 otherwise. Texts that were embedded before the failure are not sent again when the write is repeated while Reef still remembers their vectors.

| Task | Required settings | Optional authorization |
| --- | --- | --- |
| OpenAI-compatible embedding endpoint | `REEF_EMBED_URL` (full endpoint), `REEF_EMBED_MODEL`, `REEF_EMBED_DIMS` | `REEF_EMBED_TOKEN` |
| Cohere-style reranking endpoint | `REEF_RERANK_URL` (full endpoint), `REEF_RERANK_MODEL` or `REEF_RERANK_MODELS` | `REEF_RERANK_TOKEN` |

OpenRouter works as an embedding endpoint. This was tried with `openai/text-embedding-3-small`; the token is your OpenRouter key:

```sh
REEF_EMBED_URL=https://openrouter.ai/api/v1/embeddings
REEF_EMBED_MODEL=openai/text-embedding-3-small
REEF_EMBED_DIMS=1536
REEF_EMBED_TOKEN=...
```

`REEF_EMBED_DIMS` has to be set, since its default is 512. If the server reaches the internet only through a proxy, also set `REEF_MODEL_PROXY=env`.

A local [llama.cpp](https://github.com/ggml-org/llama.cpp) server works for both tasks and needs no key. This was tried with `Qwen3-Embedding-0.6B` and `Qwen3-Reranker-0.6B`:

```sh
llama-server -m Qwen3-Embedding-0.6B-Q8_0.gguf --alias qwen3-embedding-0.6b --embeddings --pooling last \
  -ngl 99 -c 4096 -b 2048 -ub 2048 -np 4 --kv-unified --port 8091
llama-server -m qwen3-reranker-0.6b-q8_0.gguf --alias qwen3-reranker-0.6b --rerank \
  -ngl 99 -c 4096 -b 2048 -ub 2048 -np 4 --kv-unified --port 8092
```

```sh
REEF_EMBED_URL=http://127.0.0.1:8091/v1/embeddings
REEF_EMBED_MODELS='{"qwen3-embedding-0.6b": {"default_dims": 1024, "dtypes": ["f16", "f32"], "max_input_bytes": 16384, "query_template": {"prefix": "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:", "tokens": 19}}}'
REEF_EMBED_MAX_INPUTS=32
REEF_EMBED_CONCURRENCY=1
REEF_RERANK_URL=http://127.0.0.1:8092/v1/rerank
REEF_RERANK_MODELS='{"qwen3-reranker-0.6b": {"max_input_bytes": 16384}}'
```

`llama-server` ignores `dimensions` and always returns the full size, so `default_dims` has to be the model's own, or `truncate` has to be set. `tokens` is the length of the prompt, which Reef takes off the reported usage. A text of more tokens than `-c` is refused with HTTP 400; Reef then cuts it, as described below. With `--kv-unified` all requests share the tokens of `-c`, so long texts side by side can fail with HTTP 500 "Context size has been exceeded"; 256 texts of 6,000 bytes in one write failed with 8 requests at a time and took 77 s with `REEF_EMBED_CONCURRENCY=1`. On a server without a GPU, set `-t` to the number of cores it may use: with more threads than cores it was many times slower.

Keep the 1,024 dimensions and the prefix for questions, and store `f16`. Of 60 questions, the right passage was among the first five for 82 % with these settings, for 75 % with 512 dimensions, and for 62 % without the prefix. `f16` gave the same rows as `f32` and takes half the space.

`REEF_EMBED_MODELS` can register named models as a JSON object, at `REEF_EMBED_URL` or at an address of their own. The settings below register `my-embedding-model` with two output sizes and an upstream model name. Registered models store `f16` by default and also accept `f32`. `default_dtype` changes the default, and `dtypes` restricts the choice. A model registered under a name that turbopuffer documents, such as `voyage/voyage-4`, takes the documented dimensions unless the entry states its own; use `alias` for the name that your endpoint knows. A longer text than the model reads is cut at its end. The limit is `max_input_bytes`. Its default is the documented context length of the model at 4 bytes per token, or 131,072 bytes for other names. Text with more tokens per byte can still be too long. When the endpoint refuses a request for the length of its texts, Reef divides the request until it finds them, cuts each one to the token counts in the refusal or else to half, and sends it again, at most 10 times. Other texts are not touched, and the same text is always cut at the same place. A refused text costs a few short requests, so a limit near the context length saves time. Measured with `Qwen3-Embedding-0.6B` and its 4,096 tokens:

| Text | Bytes per token | Bytes that fit |
| --- | --- | --- |
| English words | 7 | 28,000 |
| Chinese | 3 to 8 | 12,000 to 32,000 |
| Source code | 4.2 | 17,000 |
| Base64 | 1.35 | 5,500 |
| Hexadecimal | 1.12 | 4,600 |
| Digits | 1 | 4,100 |

Reef asks the endpoint for vectors of the column's length. If the endpoint returns longer ones all the same, the request fails with HTTP 502, unless the entry has `"truncate": true`: then Reef keeps the first values and scales them to unit length. Set it only for models that were trained for shortened vectors (Matryoshka embeddings), since for others the shortened vectors rank badly. The single-model environment variables above use `f32`.

```json
{
  "my-embedding-model": {
    "alias": "upstream-model",
    "default_dims": 512,
    "dims": [256, 512],
    "query_template": {"prefix": "query: ", "tokens": 2},
    "document_template": {"prefix": "passage: ", "tokens": 2},
    "max_input_bytes": 32768,
    "max_batch_tokens": 100000,
    "truncate": false
  }
}
```

An entry with its own `url` (the full endpoint) uses that instead of `REEF_EMBED_URL`, which may then be unset. Its bearer token is `token`, or the value of the environment variable that `token_env` names; `REEF_EMBED_TOKEN` is not sent to it. Pass such a variable on to the container if you use Compose. To offer one model under several names, register each name with the same `alias`.

`REEF_RERANK_MODELS` registers reranking models in the same way, with `url`, `token`, `token_env`, `alias` and `max_input_bytes`, so that a query can choose among several. The names of the turbopuffer documentation work once they are registered:

```json
{
  "cohere/rerank-v3.5": {"url": "https://api.cohere.com/v2/rerank", "token_env": "COHERE_API_KEY", "alias": "rerank-v3.5"},
  "zeroentropy/zerank-2": {"url": "http://127.0.0.1:8092/v1/rerank", "alias": "qwen3-reranker-0.6b", "max_input_bytes": 16384}
}
```

A reranking model reads the query and one candidate together. `max_input_bytes` limits the two, by default to 131,072 bytes. A pair that is longer, or that the endpoint refuses for its length, loses the end of the candidate. The query is cut only if it takes more than half of the pair, and then equally for all candidates. The time grows with the tokens read: with `Qwen3-Reranker-0.6B`, 23 candidates, most of them longer than its context of 4,096 tokens, took 7 s. Set a lower `max_input_bytes` if long candidates take too much of the query's time.

`REEF_EMBED_MAX_BATCH_SIZE` caps automatic embeddings per attribute in a write. `REEF_EMBED_MAX_INPUTS` caps provider inputs per HTTP request and defaults to 2,048. `REEF_EMBED_CONCURRENCY` caps concurrent provider requests per embedding batch and defaults to 10. Reef sends `dimensions` and `encoding_format: "float"` to the embedding endpoint. A query is validated before any provider call, may embed at most 16 distinct texts with an external model, and sends them in one request per model.

### Storage and access

* Reef refuses to start when `REEF_API_KEY` is shorter than 16 characters; set `REEF_ALLOW_WEAK_KEY=1` to allow it (for local experiments only).
* Set `REEF_READ_KEY` to a separate bearer token for read access across all namespaces. Keep the admin key private. Both keys are service-wide.
* Set `REEF_WRITE_BYTES_PER_SECOND` to a positive integer to enable per-namespace backpressure. Once a one-second window reaches the limit, further ordinary writes get HTTP 429 with retry headers. The first request can exceed the limit. The setting is off by default. It controls request volume, independent of indexing.
* `REEF_MAX_CONCURRENT_QUERIES` (default 8) caps queries executing at once across all namespaces, and `REEF_MAX_QUEUED_QUERIES` (default 16) caps queries waiting for a slot; beyond that, or after the 0.8 s admission wait, queries get HTTP 429. A lower cap can answer more: vector searches on 400 small tenants with 8 clients on 4 cores gave 256, 205, 137 and 114 answers per second with a cap of 1, 2, 4 and 8. The default stays 8, because a lower cap refused more requests and, for small tenants with uploads, had a worse p99 (182 ms against 132); [the tables](docs/PLAN-USE-CASES.md#result-of-the-gate). Pinned namespaces and heavy legacy reads share this cap.
* While several namespaces have queries, they share these places (`REEF_QUERY_SHARE`): a free place goes to the namespace that runs the fewest queries, and one namespace runs at most a quarter of `REEF_MAX_CONCURRENT_QUERIES` until no other has had a query for a second. If every place is taken, a query of a namespace that holds fewer takes the place of the newest waiting query of the one that holds the most, which gets HTTP 429 and is repeated by the SDKs. A query is never refused while a place is free: one that has waited its 0.8 s behind the share starts in such a place. A namespace that is alone may use every place, so a single tenant notices nothing. The share has a price for the busiest namespace: in a mix of tenants of very different size with 16 clients the median answer took 160 ms instead of 260, but the slowest 5 % took 0.7 s instead of 0.3, at the same number of answers per second. `REEF_QUERY_SHARE=off` avoids that and gives up the protection. In one replay a search of a small workspace beside 16 busy clients of another took 38 ms instead of 325, and none was refused beside 32, where 63 of 74 were before.
* Queries that call a model provider hold no slot while they wait for it; they are limited to the same total by a count of their own, in order of arrival. `/healthz` answers from a storage probe cached for one second and reports a short write-lock check in the `x-reef-writable` header.
* `REEF_QUERY_TIMEOUT_SECONDS` (default 30, `0` disables) starts when a `/v2` query arrives (for the v1 API, recall and `explain_query` after admission) and covers the wait for a slot, calls to model providers, reading snapshots, index candidate selection, every shard of a search, ranking, aggregation and highlighting. Row loops check the deadline, and a watchdog interrupts the running SQL statement of a query that reads from the database on demand. The query then returns HTTP 503 with `x-should-retry: false`, because the same query would take as long again. A query whose time ends while it waits for a model provider returns HTTP 504 with `Retry-After` instead. A query that lost at least a tenth of the limit (and 0.05 seconds) waiting for other queries says so in its error and carries no such header.
* Decoded request bodies are limited to `REEF_MAX_WRITE_BODY_BYTES` (default 512,000,000) on namespace writes and `REEF_MAX_QUERY_BODY_BYTES` (default 4 MiB) on every other route, where `REEF_MAX_QUERY_JSON_CONTAINERS` (default 100,000) also caps JSON arrays and objects before parsing. A body over its byte limit gets HTTP 413.
* `/_debug/recall` accepts only `num`, `top_k`, `filters`, `rank_by` and `include_ground_truth`, with `num * top_k` up to `REEF_RECALL_MAX_ROWS` (default 10,000) and results up to `REEF_RECALL_MAX_RESULT_BYTES` (default 4 MiB); `REEF_MAX_PENDING_RECALLS` (default 4) caps queued asynchronous recalls per namespace.
* On creation, use `"sharding":{"num_shards":4}` for stable local hash partitions. Unpinned dense vector searches with simple numeric limits can scan one shard at a time and merge the nearest candidates. Other queries use the full snapshot. Copies can change shard count. All partitions share a host and database.
* Asynchronous copies enqueue local work in SQLite. Poll the returned Location for the result. Unfinished work resumes on server startup. A copy sees writes made to the original source before execution. If its source or destination namespace lifetime changes, the operation reports a 409 result. A namespace deletion also removes operations addressed to that name.

### Optional encrypted payloads

Set `REEF_KEYS_FILE` to a file outside the repository containing a JSON mapping from key names to base64-encoded random 32-byte AES keys. Use a protected directory and grant the service user read access. For Compose the container runs as UID 10001. Retain the keyring separately from backups. Loss of the key makes the corresponding documents unrecoverable.

```sh
docker compose -f compose.yaml -f compose.keys.yaml up --build --wait
```

On the first write, include `"encryption":{"mode":"customer-managed","key_name":"catalog-v1"}` using an existing key name. Later writes may send the same setting again; another one gets 400. AES-256-GCM protects document bodies, including vectors. IDs, namespace names, schema, sizes and operational metadata remain visible. The keyring is read again when it changes, in the same way as the [file of API keys](#api-compatibility-and-scoped-access). A namespace whose key is gone from it, or has another value, answers HTTP 503 "Namespace key unavailable" or "Incorrect namespace key", and what the server held of it in memory in clear text is dropped; with the key back it works again. Copy into a fresh namespace with a new key name to rotate. Keep the old key for branches and backups. An explicit copy with `"encryption":{"mode":"default"}` writes plaintext. No cloud KMS calls occur.

## Verification and references

The models are proven in Lean or checked exhaustively within stated bounds by the TLA+ model checker TLC, and the code is checked against the models on generated traces. This is not a machine-checked proof of the Python or TypeScript source.

See [verification and reproducible tests](VERIFICATION.md) for a table of what each module's model covers and leaves out, the TigerBeetle-inspired simulation, crash recovery, HTTP fuzzing and official SDK comparisons. With Python 3.12 development requirements, Ruff 0.17.7, Lean 4.8.0 and Java installed, and `TLA_TOOLS_JAR` set to the path of `tla2tools.jar` 1.8.0, run `scripts/verify.sh` from this directory. The script fetches a pinned external test checkout unless you supply one. See [SDK scripts](scripts/README.md) for Node requirements.

Reef is an independent implementation based on the public API. [Blowfish](https://github.com/Endgame-Labs/blowfish) supplies the indexed alternative and external tests. [pgpuffer](https://github.com/GitbookIO/pgpuffer) is a useful reference for PostgreSQL and pgvector deployments.

## API compatibility and scoped access

The [API overview](https://turbopuffer.com/docs/api-overview), [schema](https://turbopuffer.com/docs/schema), [backups](https://turbopuffer.com/docs/backups) and [recall](https://turbopuffer.com/docs/recall) inform the wire format, independent copies and asynchronous jobs. The [CMU talk](https://turbopuffer.com/blog/video-andy-pavlo-cmu), [Notion talk](https://turbopuffer.com/blog/video-data-council-notion), [native filtering post](https://turbopuffer.com/blog/native-filtering) and [continuous recall post](https://turbopuffer.com/blog/continuous-recall) describe production architecture. Reef uses SQLite snapshots, on-demand recall measurements and [continuous sampling](#recall-monitoring) of searches that probe clusters. It has no object-store indexing. Local CJK dictionaries approximate the hosted analyzers.

See the [compatibility matrix](COMPATIBILITY.md) for verified, partial and missing API behavior. The [compatibility suite](compatibility/README.md) replays recorded requests for documented features and known gaps: `python -m compatibility.runner`.

Base64 vector output defaults to little-endian float32. The external Blowfish comparison sets `REEF_LEGACY_I8=1` for its older signed-byte output convention. The unit suite tests default float32 output.

For scoped access, point `REEF_ACCESS_FILE` at a private JSON file outside the repo and use `docker compose -f compose.yaml -f compose.access.yaml up --build --wait`. Replace the placeholder with a random secret. The caller needs write access to the destination and read access to the source. A copy can instead supply a separate local source credential as described below. Listing requires list or admin access. The existing read key no longer lists namespaces. As in the reference, `write` also allows deleting a namespace, patching its metadata and sending a warm hint. This includes `read_only` and `pinning`: at most 256 namespaces can be pinned on a server, and all keys share that number. Without `read`, the answer to a metadata change holds only the settings that the request set. Dropping a namespace's index needs `admin`. A grant with `write` but not `read` cannot use write conditions, `patch_by_filter`, `delete_by_filter` or `return_affected_ids`, because their results reveal stored documents.

A grant says which namespaces its key may use in one of three forms: `names` lists exact names, `prefix` is one beginning of names, and `prefixes` lists several. Names and prefixes can stand in one grant, so that a key covers a public namespace and a private one:

```json
[
  {"key":"REPLACE_WITH_RANDOM_SECRET_1","names":["tenant-1"],"permissions":["read","write"]},
  {"key":"REPLACE_WITH_RANDOM_SECRET_2","prefix":"team-","permissions":["list","read","write"]},
  {"key":"REPLACE_WITH_RANDOM_SECRET_3","prefixes":["public-","docs-"],"names":["tenant-2"],"permissions":["read"]}
]
```

A prefix covers every name that starts with it: `"prefix":"tenant-1"` also opens `tenant-10`. Use `names` for a key of one tenant, or end the prefix with a separator that no name of another tenant has at that place. The empty prefix covers every namespace. At start Reef logs a warning for each prefix that also begins a longer prefix or a name of another grant:

```text
REEF_ACCESS_FILE: the prefix 'tenant-1' of one grant also covers 'tenant-10' of another grant; use names to cover a namespace alone
```

For a copy between local scopes, pass `copy_from_namespace` as an object with `source_namespace` and `source_api_key`. The latter must be a locally configured token with read permission on the source. The destination still requires the caller's write permission. Supply secrets only over a trusted connection and keep request bodies out of logs. Reef removes the source key before it stores pending operations. Branches always use the caller's own source access. The optional `source_region` must match an explicitly configured `REEF_REGION`. All copies stay in the same SQLite database.

To add, change or remove keys, change the file: a running server looks at it every two seconds and also reads it at once on the signal `SIGHUP`. It then uses the new set of keys as a whole. A file that cannot be read or is malformed changes nothing, and the log names the reason (`REEF_ACCESS_FILE was not read again and the former keys stay in use`), so look at the log after a change; at a start such a file stops the server. Write a new file beside the old one and rename it, so that the server never sees half of it. Compose mounts the file by itself, and a container does not see a renamed one: there, overwrite its content in place (`cat new.json > access.json`). The keys in `REEF_API_KEY` and `REEF_READ_KEY` still change only with a restart. The number of keys does not slow requests down.

Asynchronous copy and recall requests accept `Prefer: respond-async`. Poll the Location header for stage progress and results; a running copy also reports `progress_percent`. On upgrade, unfinished jobs queued before namespace lifetime tracking finish with a 409 result and can be resubmitted. Completed results expire from the API after an hour and are cleaned up on subsequent submissions. Copies allocate independent payloads in the same database. Keep off-host backups.
