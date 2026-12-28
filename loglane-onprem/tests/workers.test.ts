import { expect, test } from "bun:test";
import { pickIcons } from "../src/files.ts";
import { eventSender, pointWriter } from "../workers/batches.ts";
import { gateway, type HeaderRule, pageHeaders, type Services } from "../workers/gateway.ts";
import { rateLimiter } from "../workers/limits.ts";

const context = { waitUntil: () => {} };
function recorder(answer: (lines: string[]) => unknown) {
  const calls: Array<{ path: string; lines: string[] }> = [];
  const fetch = async (request: Request) => {
    const lines = (await request.text()).split("\n");
    calls.push({ path: new URL(request.url).pathname, lines });
    return Response.json(answer(lines));
  };
  return { calls, store: { fetch } };
}

test("sends the events of simultaneous requests together, and fails only the request whose events failed", async () => {
  const { calls, store } = recorder(() => ({ failed: [[1, "bad row"]] }));
  const send = eventSender();
  const results = await Promise.allSettled([send(store, context, [{ a: "1\n2" }]), send(store, context, [{ a: 2 }]), send(store, context, [{ a: 3 }])]);
  expect(calls).toEqual([{ path: "/events", lines: ['[{"a":"1\\n2"}]', '[{"a":2}]', '[{"a":3}]'] }]);
  expect(results.map((result) => (result.status === "rejected" ? result.reason.message : "ok"))).toEqual(["ok", "bad row", "ok"]);
});

test("fails every request of a group that the store refused", async () => {
  const send = eventSender();
  const store = { fetch: async () => new Response("full", { status: 503 }) };
  const results = await Promise.allSettled([send(store, context, [{}]), send(store, context, [{}])]);
  expect(results.map(({ status }) => status)).toEqual(["rejected", "rejected"]);
});

test("starts a new group once one is large, and after one has gone", async () => {
  const { calls, store } = recorder(() => ({ failed: [] }));
  const send = eventSender();
  await Promise.all([send(store, context, ["x".repeat(1_100_000)]), send(store, context, [1])]);
  await send(store, context, [2]);
  expect(calls.map(({ lines }) => lines.length)).toEqual([1, 1, 1]);
});

test("does not wait for a request that ended before it sent its group", async () => {
  const { calls, store } = recorder(() => ({ failed: [] }));
  const realTimeout = globalThis.setTimeout;
  const realNow = Date.now;
  const send = eventSender();
  const write = pointWriter("numbers", { delayMs: 5, merge: true });
  try {
    globalThis.setTimeout = (() => 0) as unknown as typeof setTimeout;
    void send(store, context, ["lost"]);
    write(store, context, { doubles: [1] });
    globalThis.setTimeout = realTimeout;
    Date.now = () => realNow() + 3_000;
    await send(store, context, ["next"]);
    write(store, context, { doubles: [1] });
    await Bun.sleep(30);
  } finally {
    globalThis.setTimeout = realTimeout;
    Date.now = realNow;
  }
  expect(calls).toEqual([{ path: "/events", lines: ['["next"]'] }, { path: "/points/numbers", lines: ['[{"doubles":[1],"count":2}]'] }]);
});

test("merges equal points when asked to, and never otherwise", async () => {
  for (const merge of [true, false]) {
    const { calls, store } = recorder(() => ({}));
    const write = pointWriter("numbers", { delayMs: 5, merge });
    for (const value of [1, 1, 2]) write(store, context, { doubles: [value] });
    await Bun.sleep(30);
    const counts = JSON.parse(calls[0]?.lines[0] ?? "[]").map((point: { count: number }) => point.count);
    expect(counts).toEqual(merge ? [2, 1] : [1, 1, 1]);
  }
});

test("limits each key by itself until the period ends", async () => {
  const limiter = rateLimiter(2, 40);
  const ask = async (key: string) => (await limiter.limit({ key })).success;
  expect([await ask("a"), await ask("a"), await ask("a"), await ask("b")]).toEqual([true, true, false, true]);
  await Bun.sleep(50);
  expect(await ask("a")).toBe(true);
});

const rules: HeaderRule[] = [
  { path: "/share/*", headers: { "content-security-policy": "frame-ancestors *", "referrer-policy": "no-referrer" } },
  { path: "/_nuxt/*", headers: { "cache-control": "immutable" } },
  { path: "/*", headers: { "content-security-policy": "frame-ancestors 'none'", "x-frame-options": "DENY" } },
];

test("lets only shared pages into another site's frame", () => {
  for (const path of ["/share", "/share/x"]) expect(pageHeaders(rules, path)).toEqual({ "content-security-policy": "frame-ancestors *", "referrer-policy": "no-referrer" });
  for (const path of ["/", "/shared", "/login"]) expect(pageHeaders(rules, path)).toEqual({ "content-security-policy": "frame-ancestors 'none'", "x-frame-options": "DENY" });
});

test("sends each request to its service, without headers that only Cloudflare may set", async () => {
  const seen: Array<[string, string, string | null]> = [];
  const service = (name: string) => async (request: Request) => {
    seen.push([name, request.url, request.headers.get("cf-connecting-ip")]);
    return new Response("ok");
  };
  const services: Services = { api: service("api"), ingest: service("ingest"), files: service("files"), health: async () => new Response("well") };
  const ask = (path: string, trustProxy = false) =>
    gateway(new Request(`http://inside${path}`, { headers: { "cf-connecting-ip": "6.6.6.6", "x-forwarded-for": "9.9.9.9, 1.2.3.4" } }), services, { publicUrl: "https://logs.test", trustProxy, headerRules: rules });
  await ask("/api/v1/x?y=1");
  await ask("/events/v1/prod", true);
  await ask("/mcp");
  const missing = await ask("/_nuxt/a.js");
  await ask("/api/_nuxt_icon/lucide.json");
  expect(seen).toEqual([
    ["api", "https://logs.test/api/v1/x?y=1", null],
    ["ingest", "http://inside/events/v1/prod", "1.2.3.4"],
    ["api", "https://logs.test/mcp", null],
    ["files", "http://inside/_nuxt/a.js", "6.6.6.6"],
    ["files", "http://inside/api/_nuxt_icon/lucide.json", "6.6.6.6"],
  ]);
  expect(missing.headers.get("cache-control")).toBe("immutable");
  const login = new Request("http://inside/api/login", { method: "POST", body: "secret", headers: { "CF-Connecting-IP": "6.6.6.6", "x-kept": "1" } });
  const echo: Services = { ...services, api: async (request) => Response.json([request.method, await request.text(), request.headers.get("x-kept"), request.headers.get("cf-connecting-ip")]) };
  expect(await (await gateway(login, echo, { publicUrl: "https://logs.test", trustProxy: false, headerRules: rules })).json()).toEqual(["POST", "secret", "1", null]);
  expect(await (await ask("/healthz")).text()).toBe("well");
});

test("picks icons and the icons their aliases stand for", () => {
  const set = { prefix: "p", width: 24, height: 24, icons: { a: { body: "A" }, b: { body: "B" } }, aliases: { c: { parent: "b" } } };
  expect(pickIcons(set, ["a", "c", "constructor"])).toEqual({ prefix: "p", width: 24, height: 24, icons: { a: { body: "A" }, b: { body: "B" } }, aliases: { c: { parent: "b" } }, not_found: ["constructor"] });
});
