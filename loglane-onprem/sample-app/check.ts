import { spawnSync } from "node:child_process";
import { createServer } from "node:http";
import { join } from "node:path";
import { sendOrders } from "./traffic.ts";

/**
 * Runs the sample app against a Loglane that `docker compose up` started, and compares what Loglane
 * reports with what the app itself recorded.
 */
const loglane = process.env.LOGLANE ?? "http://localhost:8080";
const project = join(import.meta.dirname, "compose.yaml");
const results: Array<[string, unknown, unknown]> = [];
const sleep = (ms: number) => new Promise((done) => setTimeout(done, ms));
let cookie = "";

function run(command: string, args: string[], env: Record<string, string> = {}): string {
  const { status, stdout, stderr } = spawnSync(command, args, { encoding: "utf8", env: { ...process.env, ...env } });
  if (status !== 0) throw new Error(`${command} ${args.join(" ")}: ${stderr}`);
  return stdout;
}

async function call(method: string, path: string, body?: unknown) {
  const response = await fetch(loglane + path, { method, headers: { origin: loglane, cookie, "content-type": "application/json" }, body: body ? JSON.stringify(body) : undefined });
  const text = await response.text();
  if (!response.ok) throw new Error(`${method} ${path} answered ${response.status}: ${text.slice(0, 500)}`);
  cookie = response.headers.get("set-cookie")?.split(";")[0] ?? cookie;
  return JSON.parse(text);
}

async function until<T>(what: string, seconds: number, check: () => Promise<T | false | undefined>): Promise<T> {
  for (const end = Date.now() + seconds * 1000; Date.now() < end; await sleep(500)) {
    const value = await check().catch(() => undefined);
    if (value) return value;
  }
  throw new Error(`Timed out waiting for ${what}`);
}

function compare(what: string, expected: unknown, actual: unknown) {
  results.push([what, expected, actual]);
  console.log(`${JSON.stringify(expected) === JSON.stringify(actual) ? "ok  " : "FAIL"}  ${what}: expected ${JSON.stringify(expected)}, Loglane has ${JSON.stringify(actual)}`);
}

const hooks: string[] = [];
const receiver = createServer(async (request, response) => {
  hooks.push(await new Response(request as unknown as ReadableStream).text());
  response.end();
}).listen(0, "0.0.0.0");
await sleep(100);
const gateway = run("docker", ["network", "inspect", "loglane_default", "-f", "{{(index .IPAM.Config 0).Gateway}}"]).trim();

const email = `sample-${Date.now()}@example.com`;
await call("POST", "/api/auth/signup", { email, password: "Correct-Horse-9", name: "Sample" });
const code = await until("the sign-in code", 10, async () => run("docker", ["logs", "loglane-loglane-1"]).split("\n").find((line) => line.includes(email) && line.includes('"code"'))?.match(/"code":"([^"]+)"/)?.[1]);
await call("POST", "/api/auth/verify-email", { email, code });
const workspace = (await call("GET", "/api/v1/workspaces")).workspaces[0].id;
const token = (await call("POST", `/api/v1/telemetry-tokens/${workspace}`, { name: "sample app" })).secret;

const destination = await call("POST", `/api/v1/alerts/${workspace}/destinations`, { type: "webhook", name: "receiver", url: `http://${gateway}:${(receiver.address() as { port: number }).port}/` });
await call("POST", `/api/v1/alerts/${workspace}/rules`, {
  name: "Checkout is failing",
  query: { calculation: { operator: "count" }, filters: [{ key: "$metadata.level", operation: "eq", type: "string", value: "error" }] },
  comparator: "gt", threshold: 3, windowMinutes: 5, evaluationIntervalMinutes: 1, consecutiveBreaches: 1,
  destinationIds: [destination.id ?? destination.destination.id],
});

const compose = (...args: string[]) => run("docker", ["compose", "-f", project, ...args], { LOGLANE_TOKEN: token });
compose("up", "-d", "--force-recreate");
await until("the sample app", 40, async () => (await fetch("http://localhost:3000/healthz")).ok && (await fetch("http://localhost:8000/healthz")).ok);

const answers = await sendOrders(200, 100);
const total = (await (await fetch("http://localhost:8000/total")).json()) as { count: number; amount: number };
console.log("The storefront answered", answers, "and the payments database has", total);

const timeframe = () => ({ from: Date.now() - 3_600_000, to: Date.now() + 60_000 });
const sql = async (query: string) => (await call("POST", `/api/v1/telemetry/${workspace}/sql`, { query, timeframe: timeframe() })).rows as Array<Record<string, never>>;
const count = async (where: string) => Number((await sql(`SELECT COUNT(*) AS n FROM events WHERE ${where}`))[0]?.n);
const server = (service: string) => `service = '${service}' AND type = 'span' AND kind = 'server'`;
await until("the last spans", 30, async () => (await count(`${server("payments")} AND route = '/total'`)) > 0 && (await count(`${server("storefront")} AND route = '/checkout'`)) >= 200).catch(() => undefined);
await sleep(6_000);

const byStatus = await sql(`SELECT statusCode AS status, COUNT(*) AS n FROM events WHERE ${server("storefront")} AND route = '/checkout' GROUP BY 1 ORDER BY 1`);
compare("checkouts by status", answers, Object.fromEntries(byStatus.map(({ status, n }) => [status, n])));
compare("charges in the payments database", total.count, await count("service = 'payments' AND message LIKE 'Charged %'"));
compare("database calls from Python", total.count, await count("service = 'payments' AND type = 'span' AND spanName LIKE 'INSERT%'"));
compare("order logs from Node", total.count, await count("service = 'storefront' AND message = 'Order placed'"));
compare("orders whose trace holds both services", 200 - (answers[404] ?? 0), Number((await sql(`SELECT COUNT(DISTINCT traceId) AS n FROM events WHERE ${server("payments")} AND route = '/charge' AND traceId IN (SELECT traceId FROM events WHERE ${server("storefront")})`))[0]?.n));
compare("logs that carry their trace", 0, await count("message = 'Order placed' AND traceId IS NULL"));
const window = `from=${timeframe().from}&to=${timeframe().to}`;
const read = async (path: string) => JSON.stringify(await call("GET", path));
compare("both services are listed", [true, true], await read(`/api/v1/services/${workspace}?${window}`).then((text) => [text.includes("storefront"), text.includes("payments")]));
compare("the division by zero became an issue", true, await until("the issue", 20, async () => (await read(`/api/v1/issues/${workspace}?${window}`)).includes("ZeroDivisionError")).catch(String));
const revenue = async () => Number((await sql("SELECT MAX(attr_num('value')) AS n FROM events WHERE metricName = 'payments.revenue'"))[0]?.n);
await until("the revenue metric", 25, async () => (await revenue()) === total.amount).catch(() => undefined);
compare("revenue metric in EUR", total.amount, await revenue());
compare("the alert called the webhook", true, await until("the webhook", 75, async () => hooks.some((body) => body.includes("Checkout is failing"))).catch(String));

receiver.close();
if (!process.env.KEEP) compose("down");
const failed = results.filter(([, expected, actual]) => JSON.stringify(expected) !== JSON.stringify(actual));
console.log(`${results.length - failed.length} of ${results.length} checks passed`);
process.exit(failed.length ? 1 : 0);
