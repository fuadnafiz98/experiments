# Loglane on-prem

Runs [Loglane](https://github.com/coreplanelabs/loglane) in one container with one disk, without a Cloudflare account. Logs, traces, alerts, the web app and the MCP server all come from unmodified upstream code. This is a proof of concept.

![The service map with two services and a database](../docs/screenshots/loglane-service-map.png)

## Start it

```sh
docker compose up --build
```

Open http://localhost:8080 and sign up. Without an SMTP server, the sign-in code is in the log:

```sh
docker compose logs | grep '"code"'
```

The build needs access to GitHub, npm, Docker Hub and gcr.io. The running container needs no internet access. If your network inspects TLS, pass its certificate with `docker build --secret id=trust,src=your-ca-bundle.crt .`.

For Kubernetes, push the image to your registry, set the image and `PUBLIC_URL` in [deploy/kubernetes.yaml](deploy/kubernetes.yaml), and apply it. Add an ingress with TLS. The manifest has not been tried on a cluster.

To run it without Docker, use Bun 1.4 for `bun run build && bun install && bun start`. The build also needs git and Node 22. Run the server under a service manager that stops the whole process group, because killing only the launcher leaves `workerd` running.

## Send data

Create a token in Settings, then send OpenTelemetry over HTTP, or JSON:

```sh
curl http://localhost:8080/events/v1/prod/my-service \
  -H "x-loglane-token: $TOKEN" -H "content-type: application/json" \
  -d '[{"level":"info","message":"hello"}]'
```

The OTLP endpoint is `http://localhost:8080/otel`, with the headers `x-loglane-token` and `x-loglane-dataset`.

Current OpenTelemetry releases for Python export logs once `opentelemetry-instrumentation-logging` is installed. Do not set `OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED`, which Loglane's own guide still suggests: it now turns log export off.

## Try the sample app

[sample-app](sample-app/) is a small shop: a Node.js storefront that calls a Python payment service with a SQLite database. Both use the standard OpenTelemetry SDKs, with no Loglane code. [Watch the walkthrough](demo/sample-app.mp4).

With Loglane running from this folder:

```sh
export LOGLANE_TOKEN=lli_...
docker compose -f sample-app/compose.yaml up -d --build
bun sample-app/traffic.ts
```

Some cards are declined, and an order of zero items makes the payment service divide by zero, so there is something to find.

`bun sample-app/check.ts` makes its own account and token, sends 200 orders, and compares Loglane's counts, traces, logs, metrics, issues and alert webhook with what the app recorded.

## Settings

Copy `.env.example` to `.env`.

| Name | Default | Meaning |
|---|---|---|
| `PUBLIC_URL` | `http://localhost:8080` | The address people open. Must match exactly |
| `TRUST_PROXY` | `false` | Set to `true` only behind a proxy that sets `X-Forwarded-For`. The last entry is used for rate limits. Without it, all clients share one limit |
| `RETENTION_DAYS` | `30` | Events older than this are deleted daily at 04:17 UTC |
| `ARCHIVE_URL` | none | Where finished days are copied: a bucket such as `s3://logs/loglane`, or a folder such as `/archive` that is mounted into the container. See [Archive](#archive) |
| `ARCHIVE_S3_ENDPOINT` | AWS | The address of another S3-type server, such as `https://minio.example.com` |
| `ARCHIVE_S3_REGION` | `us-east-1` | The bucket's region |
| `ARCHIVE_ACCESS_KEY_ID`, `ARCHIVE_SECRET_ACCESS_KEY` | none | Needed for a bucket. The key must be able to read, write and list the bucket |
| `RESTORE_DAYS` | none | Archived days to bring back, for example `2026-10-01..2026-10-03, 2026-11-05` |
| `MIN_FREE_DISK` | `1GB` | With less free space than this, new events are refused with status 503 so that senders can retry, and the rest keeps working |
| `LOGLANE_SESSION_SECRET` | none | Encrypts stored webhook addresses and share tokens. If unset, Loglane keeps a key in `/data`. Choose before first use and do not change it |
| `SMTP_URL`, `EMAIL_FROM` | none | Set both to send email, for example `smtp://user:password@mail.example.com:587` |
| `OUTBOUND_HOSTS` | not set | Comma-separated hosts that webhooks and sign-in providers may reach. An empty value allows none. If not set, any host is allowed except this machine and link-local addresses |
| `DUCKDB_MEMORY_LIMIT` | `256MB` | Memory for the event store |
| `DUCKDB_CHECKPOINT_THRESHOLD` | `128MB` | Recent events kept in the write-ahead log before they are packed into the main file. Larger is faster to write and slower to restart after a crash |
| `DUCKDB_THREADS` | `2` | Threads for the event store |
| `QUERY_CONCURRENCY` | `2` | Queries that run at once, for each of the two query dialects |
| `WORKERD_V8_FLAGS` | `--max-semi-space-size=4` | V8 flags for `workerd`. The default lowers its peak memory by about 80 MB. An empty value uses V8's own defaults |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | none | Sign-in with GitHub or Google |
| `BIND_ADDRESS` | `127.0.0.1` | Compose only. Set to `0.0.0.0` to accept other machines |

## Size

Measured in the container with 2 CPUs and 1 million events already stored, for 22 to 25 seconds:

| Load | Memory limit | Idle | Peak |
|---|---|---|---|
| 3,800 events a second and a query every 0.4 s | 1,536 MB | 185 MB | 535 MB |
| The same | 768 MB | 184 MB | 537 MB |
| Senders at full speed and four heavy SQL queries at once | 768 MB | 184 MB | 656 MB |

Nothing was killed and no request failed. These are short runs, so start with a 384 MB request and a 1 GB limit, and measure with your own data before lowering them. The image is 136 MB to download. It has no shell; use `docker exec <container> bun -e '...'` to look inside.

A million small events take about 95 MB of disk, an eighth of their JSON. Sorting them or using stronger compression did not make them smaller, so `RETENTION_DAYS` is what decides the disk size. The same events take about 22 MB in the archive.

### Speed

Measured without Docker, with the server pinned to 2 cores and 1 million events already stored. The first tuning grouped writes. The second put all of Loglane in one worker, grouped events before they leave it, and rewrote two slow query shapes:

| | Before | First tuning | Now |
|---|---|---|---|
| Requests of 10 events, 16 senders | 55/s, 288 ms | 254/s, 61 ms | 343/s, 45 ms |
| CPU for 100,000 events in those requests | not measured | 65 s | 29 s |
| CPU for 100,000 events in requests of 500 | not measured | 13 s | 13 s |
| Start | not measured | 1.7 s | 1.0 s |
| Newest events | 0.2 s | 0.20 s | 0.06 s |
| Patterns | 0.5 s | 0.49 s | 0.14 s |
| Text search | 0.5 s | 0.52 s | 0.43 s |
| Chart | 0.2 s | 0.17 s | 0.17 s |

These settings were also tried and are not worth changing: Bun's `--smol`, a bundled launcher, fewer malloc arenas, more DuckDB threads than cores, DuckDB's allocator options, and a 128 MB `DUCKDB_MEMORY_LIMIT`, which saves about 20 to 60 MB and makes heavy queries fail or wait. Larger requests cost less per event. OpenTelemetry sends logs every second by default; `OTEL_BLRP_SCHEDULE_DELAY=5000` in a service makes that every five seconds.

## Archive

With `ARCHIVE_URL` set, the daily job copies every finished day (in UTC, by the time events were received) to a bucket or folder as compressed Parquet files. So the archive is also a copy of your events outside this server, at most about a day behind.

- **Copy.** The files are read back and compared with the stored rows before they are uploaded. A `manifest.json` with the size and SHA-256 of each file is written last, so a day without one does not count as archived.
- **Delete.** After `RETENTION_DAYS`, a day is deleted here only if its manifest and all its files are in the archive with the same number of rows. If the archive cannot be reached, nothing is deleted, the log says why, and the retention run in Settings shows as failed. The disk then keeps growing until the archive is back.
- **Bring back.** Set `RESTORE_DAYS` and restart. The days load in the background while Loglane works, and the log says `Restored 2026-10-01`. They appear in search, charts and SQL at their original dates and are not deleted while `RESTORE_DAYS` names them. Remove the setting and restart to let the next daily job delete them again.

To archive now instead of at 04:17 UTC, send the server `SIGUSR2`: `docker compose kill -s SIGUSR2 loglane`. This also deletes what is past the retention.

For a folder, mount it and let user 10001 write to it:

```yaml
services:
  loglane:
    environment:
      ARCHIVE_URL: /archive
    volumes:
      - /mnt/backup/loglane:/archive
```

Nothing is ever deleted from the archive. Use the bucket's own lifecycle rules for that. The files are not encrypted by Loglane, so restrict who can read them. Any tool that reads Parquet can open them.

Loglane shows at most 90 days at once, but can look at any 90 days. The text of AI prompts and replies is stored apart from events and is not archived, so restored AI traces come back without it. Accounts, dashboards and alerts are not in the archive either; see [Back up](#back-up).

On 2 CPUs with the default memory limit, a day of 4 million small events became 107 MB, took 10 seconds to archive and 11 seconds to bring back, and new events kept arriving. Bucket and server were on the same machine.

## How it works

```mermaid
flowchart LR
  client[Browsers and OpenTelemetry] --> workerd
  subgraph container
    launcher[Bun launcher] --> workerd[workerd: Loglane in one worker]
    workerd --> launcher
    launcher --> duckdb[(DuckDB: events)]
    workerd --> state[(SQLite and files: everything else)]
  end
```

| Cloudflare service | Here |
|---|---|
| Workers, Durable Objects, D1, KV, R2, Queues | `workerd`, set up by Miniflare |
| Pipelines, R2 SQL, Analytics Engine | DuckDB, inside the launcher |
| Rate limits | Counters in the worker's memory |
| Web worker and its assets | One saved page and compressed files, sent by the launcher |
| Email Service | SMTP |
| Retention jobs | A daily job in the launcher, which also archives |

Event writes are acknowledged after DuckDB commits them. Request counts for the ingestion statistics are written once a second, so a crash can lose the last second of them.

Loglane renders every page in the browser, so its web server sends the same page for every address. The build saves that page and stops if it ever differs between addresses. Before a query runs, `src/optimize.ts` rewrites two shapes that DuckDB runs slowly into ones that return the same rows. Loglane's log line for each ingest request is left out.

## Back up

Stop the container and copy the whole `/data` volume. `events.duckdb` holds events and `state/` holds accounts, dashboards, alerts and AI prompt text. The archive holds events only.

## Update Loglane

Change `commit` and `version` in `upstream.json`, then run:

```sh
bun run build && bun run typecheck && bun run test && bun run test:e2e
E2E_RUNTIME=node bun run test:e2e
```

The end-to-end test signs up, sends logs and traces, queries them, checks that workspaces are separate, kills the server during ingest, crashes `workerd`, waits for an alert to arrive, and archives, deletes and restores a day. It archives to a folder unless the `ARCHIVE_` settings name a bucket. The unit tests also kill the process at every read and write of the archive and check that no event is lost.

## Limits

- **One replica.** There is no failover. Never run two containers on one volume.
- **Miniflare is a development tool, and this version is a beta.** Keep the server on an internal network.
- **Open sign-up.** Anyone who can reach the server can create an account.
- **Text search reads every event in the period.** Searching a million small events takes about 0.4 seconds, and a query is stopped after 25 seconds. We estimate that searching 30 days at once works up to about 1 GB of logs a day. With more, search shorter periods.
- **Queues are in memory.** A crash can lose a queued alert check or audit event. Alert schedules survive and the next check runs on time.
- **No OTLP over gRPC.** Use HTTP, or an OpenTelemetry Collector to convert.
- **Percentiles of sampled events are not weighted in quick charts.** Counts are. If your clients sample and send the rate, percentiles can differ from Cloudflare's.
- **Lake percentiles can differ slightly from Cloudflare's,** which are approximate.
- **`/api/reference` loads its viewer from jsdelivr.net,** so it does not work offline. `/api/openapi.json` does.
- **Webhooks may reach your private network.** Set `OUTBOUND_HOSTS` to restrict them. The default block of this machine's addresses resolves the name before the request does, so a hostile DNS server could get around it.
