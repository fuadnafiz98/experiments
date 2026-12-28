import { expect, test } from "bun:test";
import { loadConfig } from "../src/config.ts";
import { isBlockedAddress, refusal } from "../src/outbound.ts";
import { untilDaily } from "../src/schedule.ts";
import { clientIp, isIngest } from "../workers/gateway.ts";

test("starts with no settings and refuses bad ones", () => {
  expect(loadConfig({})).toMatchObject({ port: 8080, publicUrl: "http://localhost:8080", retentionDays: 30, outboundHosts: null });
  for (const env of [{ PORT: "x" }, { PUBLIC_URL: "loglane.example.com" }, { PUBLIC_URL: "https://x.test/path" }, { RETENTION_DAYS: "1" }, { SMTP_URL: "smtp://x" }, { DUCKDB_MEMORY_LIMIT: "lots" }])
    expect(() => loadConfig(env)).toThrow();
});

test("an empty OUTBOUND_HOSTS allows none", async () => {
  expect(loadConfig({ OUTBOUND_HOSTS: "" }).outboundHosts).toEqual([]);
  expect(await refusal(new URL("https://hooks.slack.com/x"), { hosts: [] })).toContain("OUTBOUND_HOSTS");
  expect(await refusal(new URL("https://hooks.slack.com/x"), { hosts: ["hooks.slack.com"] })).toBeNull();
});

test("keeps webhooks away from this machine and cloud metadata", async () => {
  for (const address of ["127.0.0.1", "169.254.169.254", "0.0.0.0", "::1", "::", "fe80::1", "::ffff:127.0.0.1", "::ffff:7f00:1", "nonsense"]) expect(isBlockedAddress(address)).toBe(true);
  for (const address of ["10.0.0.5", "192.168.1.9", "1.1.1.1", "2606:4700::1111"]) expect(isBlockedAddress(address)).toBe(false);
  for (const url of ["http://127.0.0.1:8080/", "http://2130706433/", "http://[::1]/", "http://localhost/", "http://[::ffff:127.0.0.1]/"]) expect(await refusal(new URL(url), { hosts: null })).not.toBeNull();
});

test("sends ingest paths and hosts to the ingest worker, and the rest to the app", () => {
  for (const url of ["http://x/otel/v1/logs", "http://x/events/v1/prod", "http://x/hb/abc", "http://otel.x/v1/logs", "http://events.x/v1/prod"]) expect(isIngest(new URL(url), "")).toBe(true);
  for (const url of ["http://x/", "http://x/api/v1/events/ws", "http://x/acme/explore"]) expect(isIngest(new URL(url), "")).toBe(false);
});

test("believes a client's address only behind a proxy, and only the proxy's own entry", () => {
  const headers = new Headers({ "x-forwarded-for": "6.6.6.6, 10.1.1.1", "cf-connecting-ip": "6.6.6.6" });
  expect(clientIp(headers, false)).toBeNull();
  expect(clientIp(headers, true)).toBe("10.1.1.1");
});

test("waits for the next 04:17 UTC", () => {
  expect(untilDaily(new Date("2026-12-28T04:16:00Z"))).toBe(60_000);
  expect(untilDaily(new Date("2026-12-28T04:17:00Z"))).toBe(24 * 60 * 60 * 1000);
});
