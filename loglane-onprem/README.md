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

The build needs access to GitHub, npm and Docker Hub. The running container needs no internet access. If your network inspects TLS, pass its certificate with `docker build --secret id=trust,src=your-ca-bundle.crt .`.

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

Measured in the container with 2 CPUs, sending about 4,700 small events a second (0.9 MB of JSON a second) for 25 seconds while running queries:

| Memory limit | Idle | Peak | Median query | Slowest query |
|---|---|---|---|---|
| 1,536 MB | 328 MB | 758 MB | 0.15 s | 0.42 s |
| 1,024 MB | 325 MB | 808 MB | 0.17 s | 0.56 s |

Neither was killed or lost an accepted request. These are short runs on a small database. Start with a 768 MB request and a 1.5 GB limit, and measure with your own data before lowering it. The image is 700 MB on disk.

### Speed

Measured without Docker, with the server pinned to 2 cores and 1 million events already stored:

| Load | Before tuning | Now |
|---|---|---|
| 16 senders, 10 events a request | 55 requests/s, 288 ms | 266 requests/s, 58 ms |
| 4 senders, 500 events a request | 6,200 events/s | 9,800 events/s |
| Peak memory during the large requests | 1,010 MB | 885 MB |

Queries over those million events take about 0.03 s for the service list, 0.2 s for a chart or the latest events, and 0.5 s for text search and patterns.

These settings were also tried and are not worth changing: Bun's `--smol`, fewer malloc arenas, more DuckDB threads than cores, and DuckDB's allocator options. `DUCKDB_MEMORY_LIMIT=128MB` saves about 60 MB, but one of four heavy queries running together then ran out of memory. Larger requests cost less per event. OpenTelemetry sends logs every second by default; `OTEL_BLRP_SCHEDULE_DELAY=5000` in a service makes that every five seconds.

## How it works

```mermaid
flowchart LR
  client[Browsers and OpenTelemetry] --> workerd
  subgraph container
    launcher[Bun launcher] --> workerd[workerd: Loglane's workers]
    workerd --> launcher
    launcher --> duckdb[(DuckDB: events)]
    workerd --> state[(SQLite and files: everything else)]
  end
```

| Cloudflare service | Here |
|---|---|
| Workers, Durable Objects, D1, KV, R2, Queues | `workerd`, set up by Miniflare |
| Pipelines, R2 SQL, Analytics Engine | DuckDB, inside the launcher |
| Email Service | SMTP |
| Retention jobs | A daily job in the launcher |

Event writes are acknowledged after DuckDB commits them.

## Back up

Stop the container and copy the whole `/data` volume. `events.duckdb` holds events and `state/` holds accounts, dashboards and alerts.

## Update Loglane

Change `commit` and `version` in `upstream.json`, then run:

```sh
bun run build && bun run typecheck && bun run test && bun run test:e2e
E2E_RUNTIME=node bun run test:e2e
```

The end-to-end test signs up, sends logs and traces, queries them, checks that workspaces are separate, kills the server during ingest, crashes `workerd`, and waits for an alert to arrive.

## Limits

- **One replica.** There is no failover. Never run two containers on one volume.
- **Miniflare is a development tool, and this version is a beta.** Keep the server on an internal network.
- **Open sign-up.** Anyone who can reach the server can create an account.
- **Queues are in memory.** A crash can lose a queued alert check or audit event. Alert schedules survive and the next check runs on time.
- **No OTLP over gRPC.** Use HTTP, or an OpenTelemetry Collector to convert.
- **Percentiles of sampled events are not weighted in quick charts.** Counts are. If your clients sample and send the rate, percentiles can differ from Cloudflare's.
- **Lake percentiles can differ slightly from Cloudflare's,** which are approximate.
- **`/api/reference` loads its viewer from jsdelivr.net,** so it does not work offline. `/api/openapi.json` does.
- **Webhooks may reach your private network.** Set `OUTBOUND_HOSTS` to restrict them. The default block of this machine's addresses resolves the name before the request does, so a hostile DNS server could get around it.
