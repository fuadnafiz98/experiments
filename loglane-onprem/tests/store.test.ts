import { afterEach, beforeEach, expect, test } from "bun:test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Store } from "../src/store.ts";

let store: Store;
const options = { path: ":memory:", memoryLimit: "256MB", checkpointThreshold: "128MB", threads: 2, readers: 2, queryTimeoutMs: 1_000 };
beforeEach(async () => {
  store = await Store.open(options);
});
afterEach(() => store.close());

const event = (values: object = {}) => ({
  workspaceId: "ws_a", dataset: "prod", type: "http", timestamp: "2026-12-28T07:00:00.123Z", isError: false, sampleInterval: 1, truncated: false,
  attrNames: ["user.id"], attrValues: ["u1"], numAttrNames: ["value"], numAttrValues: [1.5], ...values,
});
const insert = (...events: object[]) => store.insertEvents(JSON.stringify(events));

test("keeps an event's text, times, lists and missing values", async () => {
  await insert(event({ message: "it's \"ok\" \\ ünï\n", durationMs: 12.5 }));
  const { rows } = await store.queryLake(`SELECT message, "timestamp", "durationMs", "statusCode", "attrValues", "attrValues"[CAST(array_position("attrNames", 'none') AS BIGINT)] AS none FROM loglane.events`);
  expect(rows).toEqual([{ message: "it's \"ok\" \\ ünï\n", timestamp: "2026-12-28T07:00:00.123Z", durationMs: 12.5, statusCode: null, attrValues: ["u1"], none: null }]);
});

test("a batch that fails does not take the others with it", async () => {
  const results = await Promise.allSettled([insert(event()), store.insertEvents("not json"), insert(event(), event())]);
  expect(results.map(({ status }) => status)).toEqual(["fulfilled", "rejected", "fulfilled"]);
  expect((await store.queryLake("SELECT count(*) AS n FROM loglane.events")).rows).toEqual([{ n: 3 }]);
});

test("shows events in the layout of Analytics Engine, with its values for what is absent", async () => {
  await insert(event({ service: "api", statusCode: 503, isError: true }));
  const { rows } = await store.queryPoints("SELECT index1, blob1, blob3, blob4, double1, double2, double3, double4, double5, double8, _sample_interval AS s FROM \"loglane_telemetry_events\" FORMAT JSON");
  expect(rows).toEqual([{ index1: "ws_a", blob1: "prod", blob3: "api", blob4: "", double1: 1798441200123, double2: -1, double3: 503, double4: 1, double5: 1, double8: 1.5, s: 1 }]);
});

test("stores points and refuses a table that is not one of theirs", async () => {
  await store.insertPoints("loglane_ai_spans", [{ indexes: ["ws_a"], blobs: ["x", null], doubles: [2] }]);
  expect((await store.queryPoints("SELECT index1, blob1, blob2, double1, double2 FROM loglane_ai_spans")).rows).toEqual([{ index1: "ws_a", blob1: "x", blob2: "", double1: 2, double2: 0 }]);
  expect(store.insertPoints("loglane.events", [{}])).rejects.toThrow("Unknown dataset");
});

test("divides whole numbers as each engine does", async () => {
  expect((await store.queryLake("SELECT 7 / 2 AS n, 7.0 / 2 AS d")).rows).toEqual([{ n: 3, d: 3.5 }]);
  expect((await store.queryPoints("SELECT 7 / 2 AS n")).rows).toEqual([{ n: 3.5 }]);
});

test("runs one SELECT and nothing else", async () => {
  for (const sql of ["DELETE FROM loglane.events", "SELECT 1; SELECT 2", "ATTACH '/tmp/x.db'", "SET threads = 1", "SELECT * FROM read_text('/etc/passwd')", "COPY (SELECT 1) TO '/tmp/x'", "INSTALL httpfs"])
    expect(store.queryLake(sql)).rejects.toThrow();
});

test("stops a query that takes too long, and the connection still works", async () => {
  expect(store.queryLake("SELECT count(*) FROM range(100000000) a, range(100000) b WHERE a.range * b.range % 7 = 1")).rejects.toMatchObject({ status: 504 });
  await Bun.sleep(1_200);
  await Promise.all([1, 2, 3, 4].map(async () => expect((await store.queryLake("SELECT 1 AS n")).rows).toEqual([{ n: 1 }])));
});

test("answers the health check while slow queries hold every reader", async () => {
  const slow = [1, 2].map(() => store.queryLake("SELECT count(*) FROM range(100000000) a, range(100000) b WHERE a.range * b.range % 7 = 1").catch(() => "stopped"));
  const start = Date.now();
  await store.check();
  expect(Date.now() - start).toBeLessThan(500);
  expect(await Promise.all(slow)).toEqual(["stopped", "stopped"]);
});

test("refuses events when the disk is almost full, and still answers queries", async () => {
  const dir = mkdtempSync(join(tmpdir(), "loglane-full-"));
  const full = await Store.open({ ...options, path: join(dir, "events.duckdb"), minFreeBytes: Number.MAX_SAFE_INTEGER });
  expect(full.insertEvents(JSON.stringify([event()]))).rejects.toThrow("almost full");
  expect((await full.queryLake("SELECT count(*) AS n FROM loglane.events")).rows).toEqual([{ n: 0 }]);
  await full.close();
  rmSync(dir, { recursive: true });
});

test("writes an event sent the moment the last one was acknowledged", async () => {
  for (let i = 0; i < 20; i++) await insert(event());
  expect((await store.queryLake("SELECT count(*) AS n FROM loglane.events")).rows).toEqual([{ n: 20 }]);
}, 5_000);

test("writes requests that wait together without mixing them up", async () => {
  await Promise.all([
    ...Array.from({ length: 30 }, (_, i) => insert(event({ message: `],[{ "${i}` }), event({ message: "second" }))),
    store.insertEvents("[]"),
    store.insertEvents(` ${JSON.stringify([event({ message: "spaced" })])} \n`),
    store.insertPoints("loglane_ai_spans", [{ indexes: ["a"] }]),
    store.insertPoints("loglane_ai_spans", [{ indexes: ["b"] }]),
    store.insertPoints("loglane_receptor_metrics", [{ indexes: ["c"] }]),
  ]);
  const { rows } = await store.queryLake("SELECT count(*) AS n, count(DISTINCT message) AS messages FROM loglane.events");
  expect(rows).toEqual([{ n: 61, messages: 32 }]);
  expect((await store.queryPoints("SELECT index1 FROM loglane_ai_spans ORDER BY 1")).rows).toEqual([{ index1: "a" }, { index1: "b" }]);
  expect((await store.queryPoints("SELECT index1 FROM loglane_receptor_metrics")).rows).toEqual([{ index1: "c" }]);
});

test("a point that stands for several counts as several", async () => {
  await store.insertPoints("loglane_receptor_metrics", [{ indexes: ["ws_a"], blobs: ["incoming"], doubles: [10], count: 3 }, { indexes: ["ws_a"], blobs: ["incoming"], doubles: [4] }]);
  expect((await store.queryPoints("SELECT sumIf(_sample_interval, blob1 = 'incoming') AS requests, SUM(double1 * _sample_interval) AS events FROM loglane_receptor_metrics")).rows).toEqual([{ requests: 4, events: 34 }]);
});
