import { APIConnectionError, Turbopuffer } from "@turbopuffer/turbopuffer";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { test } from "node:test";
import { queryBackoff, withBackoff } from "./reef";

const failing = (status: number, failures: number) => {
  let calls = 0;
  return { run: async () => { calls += 1; if (calls <= failures) throw Object.assign(new Error("no"), { status }); return "done"; }, calls: () => calls };
};
const fast = { ...queryBackoff, baseMs: 1 };

test("a busy Reef is asked again", async () => {
  const work = failing(429, 2);
  assert.equal(await withBackoff(work.run, fast), "done");
  assert.equal(work.calls(), 3);
});

test("a query that timed out or is invalid is not repeated", async () => {
  for (const status of [503, 400]) {
    const work = failing(status, 1);
    await assert.rejects(withBackoff(work.run, fast));
    assert.equal(work.calls(), 1);
  }
});

test("retries end", async () => {
  const work = failing(429, 99);
  await assert.rejects(withBackoff(work.run, fast));
  assert.equal(work.calls(), fast.attempts);
});

test("a query goes out again when the server closes the connection under it", async () => {
  let requests = 0;
  const server = createServer((request, response) => {
    if (++requests === 1) return void request.socket.destroy();
    response.setHeader("Content-Type", "application/json").end(JSON.stringify({ rows: [{ id: "a" }] }));
  });
  await new Promise<void>(resolve => server.listen(0, "127.0.0.1", resolve));
  try {
    const client = new Turbopuffer({ baseURL: `http://127.0.0.1:${(server.address() as AddressInfo).port}`, apiKey: "test", maxRetries: 0 });
    const { rows } = await withBackoff(() => client.namespace("n").query({ rank_by: ["id", "asc"], limit: 1 }), fast);
    assert.equal(rows?.[0]?.id, "a");
    assert.equal(requests, 2);
  } finally { server.closeAllConnections(); server.close(); }
});

test("a Reef that is away is reported at once", async () => {
  let calls = 0;
  const refused = new APIConnectionError({ cause: Object.assign(new Error("refused"), { code: "ECONNREFUSED" }) });
  await assert.rejects(withBackoff(async () => { calls += 1; throw refused; }, fast));
  assert.equal(calls, 1);
});
