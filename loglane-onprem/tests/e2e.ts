import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import assert from "node:assert/strict";
import { DuckDBInstance } from "@duckdb/node-api";

const root = resolve(import.meta.dirname, "..");
const runtime = process.env.E2E_RUNTIME ?? "bun";
const dataDir = mkdtempSync(join(tmpdir(), "loglane-e2e-"));
const port = 20_000 + Math.floor(Math.random() * 20_000);
const base = `http://localhost:${port}`;
const passed: string[] = [];
let server: ChildProcess | undefined;
let log = "";

const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms));
const hex = (bytes: number) => randomBytes(bytes).toString("hex");

async function until<T>(what: string, check: () => Promise<T | undefined | false> | T | undefined | false, timeoutMs = 20_000): Promise<T> {
  const end = Date.now() + timeoutMs;
  for (;;) {
    const value = await check();
    if (value) {
      if (Date.now() - end + timeoutMs > 1_000) console.log(`    waited ${Date.now() - end + timeoutMs} ms for ${what}`);
      return value;
    }
    if (Date.now() > end) throw new Error(`Timed out waiting for ${what}`);
    await sleep(200);
  }
}

async function step(name: string, work: () => Promise<void>) {
  const start = Date.now();
  await work();
  passed.push(name);
  console.log(`ok  ${name} (${Date.now() - start} ms)`);
}

async function start(extra: Record<string, string> = {}) {
  log = "";
  server = spawn(runtime, ["src/main.ts"], {
    cwd: root,
    env: { ...process.env, PORT: String(port), DATA_DIR: dataDir, PUBLIC_URL: base, OUTBOUND_HOSTS: "127.0.0.1", ...extra },
    stdio: ["ignore", "pipe", "pipe"],
    detached: true,
  });
  for (const stream of [server.stdout, server.stderr]) stream?.on("data", (chunk) => (log += chunk));
  await until("the server", () => log.includes("Loglane is ready"), 40_000);
}

function stop(signal: NodeJS.Signals): Promise<number | null> {
  const child = server as ChildProcess;
  return new Promise((done) => {
    child.once("exit", (code) => done(code));
    if (signal === "SIGKILL") process.kill(-(child.pid as number), signal);
    else child.kill(signal);
  });
}

class Person {
  cookie = "";
  workspace = "";
  token = "";
  readonly email: string;
  constructor(email: string) {
    this.email = email;
  }
  async call<T = Record<string, never>>(method: string, path: string, body?: unknown, expected = 200): Promise<T> {
    const response = await fetch(base + path, {
      method,
      headers: { origin: base, cookie: this.cookie, "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const set = response.headers.get("set-cookie");
    if (set) this.cookie = set.split(";")[0] as string;
    const text = await response.text();
    assert.ok(response.status === expected || (expected === 200 && response.ok), `${method} ${path} answered ${response.status}: ${text.slice(0, 600)}`);
    return JSON.parse(text) as T;
  }
  async join() {
    await this.call("POST", "/api/auth/signup", { email: this.email, password: "Correct-Horse-9", name: "Test" });
    const code = await until("the code", () => log.split("\n").find((line) => line.includes(`"${this.email}"`) && line.includes('"code"'))?.match(/"code":"([^"]+)"/)?.[1]);
    await this.call("POST", "/api/auth/verify-email", { email: this.email, code });
    const { workspaces } = await this.call<{ workspaces: Array<{ id: string }> }>("GET", "/api/v1/workspaces");
    this.workspace = workspaces[0]?.id as string;
    this.token = (await this.call<{ secret: string }>("POST", `/api/v1/telemetry-tokens/${this.workspace}`, { name: "e2e" })).secret;
    assert.ok(this.workspace && this.token);
  }
  async send(path: string, body: unknown): Promise<Response> {
    return fetch(base + path, {
      method: "POST",
      headers: { "x-loglane-token": this.token, "x-loglane-dataset": "prod", "content-type": "application/json" },
      body: JSON.stringify(body),
    });
  }
  timeframe() {
    return { from: Date.now() - 3_600_000, to: Date.now() + 60_000 };
  }
  sql(query: string, expected = 200) {
    return this.call<{ rows: Array<Record<string, unknown>>; message?: string }>("POST", `/api/v1/telemetry/${this.workspace}/sql`, { query, timeframe: this.timeframe() }, expected);
  }
  query(view: string, parameters: object = {}) {
    return this.call<Record<string, unknown>>("POST", `/api/v1/telemetry/${this.workspace}/query`, { view, timeframe: this.timeframe(), parameters });
  }
}

const attribute = (key: string, value: string | number) => ({ key, value: typeof value === "number" ? { intValue: String(value) } : { stringValue: value } });

const ada = new Person("ada@example.com");
const bob = new Person("bob@example.com");
const traceId = hex(16);
const hooks: string[] = [];
const receiver = createServer((request, response) => {
  let body = "";
  request.on("data", (chunk) => (body += chunk));
  request.on("end", () => {
    hooks.push(body);
    response.end("ok");
  });
});
await new Promise<void>((done) => receiver.listen(0, "127.0.0.1", done));
const hookPort = (receiver.address() as { port: number }).port;

try {
  await step("starts on an empty data folder", start);

  await step("keeps the runtime's own endpoints closed", async () => {
    for (const path of ["/cdn-cgi/local/explorer", "/cdn-cgi/local/scheduled", "/cdn-cgi/local/platform-proxy", "/cdn-cgi/local/r2/public/x", "/events", "/expire"]) {
      const response = await fetch(base + path, { headers: { "mf-route-override": "loglane-api", "mf-original-url": "http://x/api/health" }, redirect: "manual" });
      assert.ok(response.status === 404 || (await response.text()).includes("<!DOCTYPE html>"), `${path} answered ${response.status}`);
    }
  });

  await step("signs two people up, each with a workspace", async () => {
    await ada.join();
    await bob.join();
    assert.notEqual(ada.workspace, bob.workspace);
  });

  await step("serves the app and its assets", async () => {
    const page = await (await fetch(`${base}/login`)).text();
    const asset = page.match(/\/_nuxt\/[^"]+\.js/)?.[0];
    assert.equal((await fetch(base + asset)).status, 200);
  });

  await step("takes JSON events", async () => {
    const events = Array.from({ length: 1000 }, (_, i) => ({
      level: i % 10 ? "info" : "error",
      message: i % 10 ? `order ${i} placed` : "payment declined",
      "user.id": `u${i % 7}`,
      duration: i,
      count: i,
    }));
    const response = await ada.send("/events/v1/prod/checkout", events);
    assert.ok(response.ok, await response.text());
    assert.ok((await bob.send("/events/v1/prod/secret", [{ level: "info", message: "bob's secret" }])).ok);
    assert.equal((await fetch(`${base}/events/v1/prod/x`, { method: "POST", headers: { "x-loglane-token": "lli_wrong" }, body: "[]" })).status, 401);
  });

  await step("takes OpenTelemetry traces, with an AI call", async () => {
    const now = Date.now();
    const parent = hex(8);
    const nano = (ms: number) => `${ms}000000`;
    const span = (spanId: string, name: string, kind: number, parentSpanId: string, ms: number, attributes: unknown[]) => ({
      traceId, spanId, parentSpanId, name, kind, startTimeUnixNano: nano(now - ms), endTimeUnixNano: nano(now), attributes, status: {},
    });
    const response = await ada.send("/otel/v1/traces", {
      resourceSpans: [
        {
          resource: { attributes: [attribute("service.name", "assistant")] },
          scopeSpans: [
            {
              scope: { name: "e2e" },
              spans: [
                span(parent, "POST /chat", 2, "", 900, [attribute("http.request.method", "POST"), attribute("http.route", "/chat"), attribute("http.response.status_code", 200)]),
                span(hex(8), "chat claude", 3, parent, 700, [
                  attribute("gen_ai.operation.name", "chat"),
                  attribute("gen_ai.system", "anthropic"),
                  attribute("gen_ai.request.model", "claude-sonnet-4-5"),
                  attribute("gen_ai.conversation.id", "conversation-1"),
                  attribute("gen_ai.usage.input_tokens", 1200),
                  attribute("gen_ai.usage.output_tokens", 300),
                ]),
              ],
            },
          ],
        },
      ],
    });
    assert.ok(response.ok, await response.text());
  });

  await step("answers from the lake: events, full-text search, SQL", async () => {
    const { rows } = await ada.sql("SELECT level, COUNT(*) AS n, approx_percentile_cont(durationMs, 0.5) AS p50 FROM events WHERE service = 'checkout' GROUP BY level ORDER BY level");
    assert.deepEqual(rows.map((row) => [row.level, row.n]), [["error", 100], ["info", 900]]);
    const attributes = await ada.sql("SELECT attr('user.id') AS id, SUM(attr_num('count')) AS total FROM events WHERE service = 'checkout' GROUP BY 1 ORDER BY 1");
    assert.equal(attributes.rows.length, 7);
    assert.equal(attributes.rows.reduce((sum, row) => sum + Number(row.total), 0), 499_500);
    const found = JSON.stringify(await ada.query("events", { needle: { value: "DECLINED" }, limit: 5 }));
    assert.ok(found.includes("payment declined") && !found.includes("order 1 placed"));
    assert.ok(JSON.stringify(await ada.query("traces")).includes(traceId));
    assert.ok(JSON.stringify(await ada.query("patterns")).length > 10);
  });

  await step("answers from the fast path: counts, percentiles, services, AI", async () => {
    const calculated = JSON.stringify(
      await ada.query("calculations", { calculations: [{ operator: "count" }, { operator: "p95", key: "$metadata.duration" }], groupBys: [{ type: "string", value: "$metadata.service" }] }),
    );
    assert.ok(calculated.includes("checkout") && calculated.includes("1000"), calculated.slice(0, 800));
    const window = `from=${Date.now() - 3_600_000}&to=${Date.now() + 60_000}`;
    assert.ok(JSON.stringify(await ada.call("GET", `/api/v1/services/${ada.workspace}?${window}`)).includes("assistant"));
    await until("AI usage", async () => JSON.stringify(await ada.call("GET", `/api/v1/ai/${ada.workspace}/breakdown?${window}&by=model`)).includes("claude-sonnet-4-5"));
    let ingested: number | undefined;
    await until("ingest counts", async () => {
      const statistics = await ada.call<{ datasets: Array<{ dataset: string; ingested: number }> }>("GET", `/api/v1/ingestion/${ada.workspace}`);
      ingested = statistics.datasets.find(({ dataset }) => dataset === "prod")?.ingested;
      return ingested !== undefined && ingested >= 1002;
    }, 5_000);
    assert.equal(ingested, 1002);
    assert.ok(!log.includes("An analytics query failed"), log.split("\n").find((line) => line.includes("An analytics query failed")));
  });

  await step("keeps workspaces apart and the machine out of reach of SQL", async () => {
    assert.equal((await bob.sql("SELECT message FROM events WHERE dataset = 'prod'")).rows.length, 1);
    await bob.call("POST", `/api/v1/telemetry/${ada.workspace}/sql`, { query: "SELECT 1 AS n FROM events", timeframe: bob.timeframe() }, 404).catch(() =>
      bob.call("POST", `/api/v1/telemetry/${ada.workspace}/sql`, { query: "SELECT 1 AS n FROM events", timeframe: bob.timeframe() }, 403),
    );
    for (const query of [
      "SELECT * FROM loglane.events",
      "SELECT * FROM loglane_ai_spans",
      "SELECT * FROM read_text('/etc/passwd')",
      "SELECT * FROM '/etc/passwd'",
      "SELECT * FROM query('SELECT * FROM loglane.events')",
      "SELECT getenv('HOME') AS h FROM events",
      "SELECT current_setting('allowed_directories') AS d FROM events",
      "SELECT system.main.current_setting('allowed_directories') AS d FROM events",
    ])
      await bob.sql(query, 400);
  });

  await step("saves an alert rule with a webhook", async () => {
    const destination = await ada.call<Record<string, unknown>>("POST", `/api/v1/alerts/${ada.workspace}/destinations`, { type: "webhook", name: "hook", url: `http://127.0.0.1:${hookPort}/hook` });
    const destinationId = (destination.id ?? (destination.destination as { id: string }).id) as string;
    await ada.call("POST", `/api/v1/alerts/${ada.workspace}/rules`, {
      name: "Declined payments",
      query: { calculation: { operator: "count" }, filters: [{ key: "$metadata.level", operation: "eq", type: "string", value: "error" }] },
      comparator: "gt",
      threshold: 10,
      windowMinutes: 5,
      evaluationIntervalMinutes: 1,
      consecutiveBreaches: 1,
      destinationIds: [destinationId],
    });
    assert.equal(hooks.length, 0);
  });

  await step("keeps every acknowledged event through a kill during ingest", async () => {
    let acknowledged = 0;
    let running = true;
    const senders = Array.from({ length: 4 }, async (_, sender) => {
      for (let batch = 0; running; batch++) {
        const events = Array.from({ length: 100 }, (_, i) => ({ level: "info", message: `burst ${sender}-${batch}-${i}` }));
        const ok = await ada.send("/events/v1/prod/burst", events).then((response) => response.ok, () => false);
        if (ok) acknowledged += events.length;
        else await sleep(20);
      }
    });
    await sleep(2_000);
    await stop("SIGKILL");
    running = false;
    await Promise.all(senders);
    await start();
    const kept = Number((await ada.sql("SELECT COUNT(*) AS n FROM events WHERE service = 'burst'")).rows[0]?.n);
    console.log(`    ${acknowledged} acknowledged, ${kept} kept`);
    assert.ok(acknowledged > 0 && kept >= acknowledged);
    assert.ok(JSON.stringify(await ada.call("GET", `/api/v1/alerts/${ada.workspace}/rules`)).includes("Declined payments"));
  });

  await step("comes back after the workers' process crashes", async () => {
    const worker = spawnSync("pgrep", ["-P", String(server?.pid), "workerd"], { encoding: "utf8" }).stdout.trim();
    process.kill(Number(worker), "SIGKILL");
    await until("the health check", () => fetch(`${base}/healthz`).then((response) => response.ok, () => false));
    assert.equal((await ada.sql("SELECT COUNT(*) AS n FROM events WHERE service = 'checkout'")).rows[0]?.n, 1000);
  });

  await step("runs the daily job", async () => {
    server?.kill("SIGUSR2");
    await until("retention", () => log.includes("Retention expired old telemetry"));
    assert.equal((await ada.sql("SELECT COUNT(*) AS n FROM events WHERE service = 'checkout'")).rows[0]?.n, 1000);
  });

  if (process.env.E2E_SKIP_ALERT !== "true") await step("opens the incident on schedule after both crashes and calls the webhook", async () => {
    await until("the webhook", () => hooks.some((body) => body.includes("Declined payments")), 80_000);
  });

  await step("refuses to start on a port in use", async () => {
    const second = spawn(runtime, ["src/main.ts"], { cwd: root, env: { ...process.env, PORT: String(port), DATA_DIR: `${dataDir}-second` }, stdio: "ignore" });
    const code = await new Promise((done) => second.once("exit", done));
    rmSync(`${dataDir}-second`, { recursive: true, force: true });
    assert.equal(code, 1);
  });

  await step("stops cleanly", async () => {
    assert.equal(await stop("SIGTERM"), 0);
    assert.ok(!existsSync(join(dataDir, "events.duckdb.wal")), "The store was not closed");
  });

  const DAY = 86_400_000;
  const at = (days: number) => ({ from: Date.now() - days * DAY - DAY / 2, to: Date.now() - days * DAY + DAY / 2 });
  const old = at(45);
  const oldDay = new Date(Date.now() - 45 * DAY).toISOString().slice(0, 10);
  const archive: Record<string, string> = process.env.ARCHIVE_URL ? {} : { ARCHIVE_URL: join(dataDir, "archive") };
  const view = (name: string, timeframe: object, parameters: object = {}) =>
    ada.call<Record<string, unknown>>("POST", `/api/v1/telemetry/${ada.workspace}/query`, { view: name, timeframe, parameters }).then((answer) => JSON.stringify(answer));
  const checkouts = async (timeframe: object) => {
    const { rows } = await ada.call<{ rows: Array<{ n: number }> }>("POST", `/api/v1/telemetry/${ada.workspace}/sql`, { query: "SELECT COUNT(*) AS n FROM events WHERE service = 'checkout'", timeframe });
    return rows[0]?.n;
  };
  const daily = async () => {
    log = "";
    server?.kill("SIGUSR2");
    await until("the daily job", () => log.includes("The daily job ran"));
  };

  await step("deletes nothing while the archive cannot be reached, and shows the failure", async () => {
    const database = await DuckDBInstance.create(join(dataDir, "events.duckdb"));
    const connection = await database.connect();
    await connection.run(`UPDATE loglane.events SET __ingest_ts = __ingest_ts - INTERVAL 5 DAY, "timestamp" = "timestamp" - INTERVAL 5 DAY WHERE service = 'burst'`);
    await connection.run(`UPDATE loglane.events SET __ingest_ts = __ingest_ts - INTERVAL 45 DAY, "timestamp" = "timestamp" - INTERVAL 45 DAY WHERE service <> 'burst'`);
    await connection.run(`UPDATE loglane_ai_spans SET "timestamp" = "timestamp" - INTERVAL 45 DAY`);
    connection.closeSync();
    database.closeSync();
    await start({ ARCHIVE_URL: join(dataDir, "not-mounted") });
    await daily();
    assert.equal(await checkouts(old), 1000);
    const { retention } = await ada.call<{ retention: { runs: unknown[] } }>("GET", `/api/v1/settings/${ada.workspace}`);
    assert.ok(JSON.stringify(retention.runs).includes(`${oldDay} was kept`), JSON.stringify(retention.runs));
    assert.equal(await stop("SIGTERM"), 0);
  });

  await step("archives finished days, and deletes those past the retention", async () => {
    mkdirSync(join(dataDir, "archive"));
    await start(archive);
    await daily();
    assert.ok(log.includes(`Archived ${oldDay}: `) && log.includes("Retention expired old telemetry"), log);
    assert.equal(await checkouts(old), 0);
    assert.ok((await view("events", at(5), { limit: 5 })).includes("burst"));
  });

  await step("brings an old day back, for search, charts and SQL", async () => {
    assert.equal(await stop("SIGTERM"), 0);
    await start({ ...archive, RESTORE_DAYS: oldDay });
    await until("the restored day", () => log.includes(`Restored ${oldDay}`));
    assert.equal(await checkouts(old), 1000);
    assert.ok((await view("events", old, { needle: { value: "order" }, limit: 5 })).includes("checkout"));
    const chart = await view("calculations", old, { calculations: [{ operator: "count" }], groupBys: [{ type: "string", value: "$metadata.service" }] });
    assert.ok(chart.includes("checkout") && chart.includes("1000"), chart.slice(0, 800));
    const settings = await ada.call<{ retention: { days: number } }>("GET", `/api/v1/settings/${ada.workspace}`);
    assert.equal(settings.retention.days, 30);
    for (const query of ["SELECT * FROM duckdb_settings()", `SELECT * FROM read_parquet('${dataDir}/archive-*/*.parquet')`]) await ada.sql(query, 400);
  });

  await step("keeps the restored day until RESTORE_DAYS no longer names it", async () => {
    await daily();
    assert.equal(await checkouts(old), 1000);
    assert.equal(await stop("SIGTERM"), 0);
    await start(archive);
    await daily();
    assert.equal(await checkouts(old), 0);
    assert.equal(await stop("SIGTERM"), 0);
  });
  console.log(`\n${passed.length} steps passed on ${runtime}`);
} catch (error) {
  console.error(error);
  console.error(log.split("\n").filter((line) => !line.includes('"Request handled"')).slice(-25).join("\n").slice(-5000));
  process.exitCode = 1;
  if (server?.exitCode === null) await stop("SIGKILL");
} finally {
  receiver.close();
  rmSync(dataDir, { recursive: true, force: true });
}
