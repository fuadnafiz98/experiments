import { afterEach, beforeEach, expect, test } from "bun:test";
import { cpSync, existsSync, mkdirSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { parseDays } from "../src/archive.ts";
import { Store } from "../src/store.ts";
import { folderTarget, type Target } from "../src/targets.ts";
import { chartDays } from "../workers/api-days.ts";
import { digest, openArchive, seed, storeOptions } from "./archive-run.ts";

const NOW = Date.parse("2026-01-03T05:00:00Z");
let root: string;
let dir: string;
let folder: string;
beforeEach(async () => {
  root = mkdtempSync(join(tmpdir(), "loglane-archive-"));
  dir = join(root, "data");
  folder = join(root, "archive");
  mkdirSync(folder);
  await seed(dir);
});
afterEach(() => rmSync(root, { recursive: true }));

const counts = async (store: Store) => [...(await store.days())].map(([day, rows]) => [day, rows.events, rows.loglane_ai_spans]);
const all = [["2026-01-01", 300, 1], ["2026-01-02", 301, 1], ["2026-01-03", 302, 1]];

function memory() {
  const files = new Map<string, Buffer>();
  const writes: string[] = [];
  const target: Target = {
    put: async (key, body) => {
      writes.push(key);
      files.set(key, body);
    },
    get: async (key) => files.get(key) ?? null,
    size: async (key) => files.get(key)?.length ?? null,
  };
  return { files, writes, target };
}

test("archives finished days once, and today only when it has ended", async () => {
  const store = await Store.open(storeOptions(dir));
  const { files, writes, target } = memory();
  await openArchive(store, dir, target).archiveDays(NOW);
  expect([...files.keys()].filter((key) => key.endsWith("manifest.json"))).toEqual(["day=2026-01-01/manifest.json", "day=2026-01-02/manifest.json"]);
  const first = writes.length;
  await openArchive(store, dir, target).archiveDays(NOW);
  expect(writes.length).toBe(first);
  expect(readdirSync(join(dir, "staging"))).toEqual([]);
  await store.close();
});

test("deletes only what the archive holds, and brings back every value of it", async () => {
  let store = await Store.open(storeOptions(dir));
  const before = await digest(store);
  const { files, target } = memory();
  const archive = openArchive(store, dir, target);
  const early = await archive.expire("2026-01-03");
  expect([early.deleted, early.errors.length, await counts(store)]).toEqual([0, 2, all]);
  await archive.archiveDays(NOW);
  const lost = [...files.keys()].find((key) => key.startsWith("day=2026-01-02/events")) as string;
  const body = files.get(lost) as Buffer;
  files.delete(lost);
  const partly = await archive.expire("2026-01-03");
  expect([partly.deleted, partly.errors.length, await counts(store)]).toEqual([300, 1, all.slice(1)]);
  files.set(lost, body);
  expect(await archive.expire("2026-01-03")).toEqual({ deleted: 301, errors: [] });
  await store.close();

  store = await Store.open(storeOptions(dir));
  const restoring = openArchive(store, dir, target, ["2026-01-01", "2026-01-02"]);
  await restoring.restoreDays();
  expect(await digest(store)).toEqual(before);
  expect(await restoring.expire("2026-01-03")).toEqual({ deleted: 0, errors: [] });
  await restoring.restoreDays();
  expect(await digest(store)).toEqual(before);
  expect(await openArchive(store, dir, target).expire("2026-01-03")).toEqual({ deleted: 601, errors: [] });
  await store.close();
});

test("restores nothing of a day whose files are damaged", async () => {
  const store = await Store.open(storeOptions(dir));
  const { files, target } = memory();
  const archive = openArchive(store, dir, target, []);
  await archive.archiveDays(NOW);
  await archive.expire("2026-01-03");
  const key = [...files.keys()].find((name) => name.startsWith("day=2026-01-01/loglane_ai_spans")) as string;
  files.set(key, Buffer.from("damaged"));
  await openArchive(store, dir, target, ["2025-01-01", "2026-01-01", "2026-01-02"]).restoreDays();
  expect(await counts(store)).toEqual(all.slice(1));
  await store.close();
});

test("archives a day again when it grew, and never replaces it with less", async () => {
  const store = await Store.open(storeOptions(dir));
  const { files, target } = memory();
  const archive = openArchive(store, dir, target);
  await archive.archiveDays(NOW);
  const key = "day=2026-01-01/manifest.json";
  const change = (rows: number) => {
    const manifest = JSON.parse((files.get(key) as Buffer).toString());
    manifest.tables.events.rows = rows;
    files.set(key, Buffer.from(JSON.stringify(manifest)));
  };
  change(10);
  await archive.archiveDays(NOW);
  expect(JSON.parse((files.get(key) as Buffer).toString()).tables.events.rows).toBe(300);
  change(1000);
  await archive.archiveDays(NOW);
  expect(JSON.parse((files.get(key) as Buffer).toString()).tables.events.rows).toBe(1000);
  expect((await archive.expire("2026-01-02")).errors.length).toBe(2);
  expect(await counts(store)).toEqual(all);
  await store.close();
});

test("keeps everything while the archive cannot be reached, and says so", async () => {
  const store = await Store.open(storeOptions(dir));
  const archive = openArchive(store, dir, folderTarget(join(root, "not-mounted")));
  await archive.archiveDays(NOW);
  const { deleted, errors } = await archive.expire("2026-01-03");
  expect([deleted, errors.length]).toEqual([0, 4]);
  expect(existsSync(join(root, "not-mounted"))).toBe(false);
  expect(await counts(store)).toEqual(all);
  await store.close();
});

test("without an archive, deletes old days as before", async () => {
  const store = await Store.open(storeOptions(dir));
  expect(await openArchive(store, dir, null).expire("2026-01-02")).toEqual({ deleted: 300, errors: [] });
  expect(await counts(store)).toEqual(all.slice(1));
  await store.close();
});

test("loses nothing when the process is killed at any step", async () => {
  const run = async (data: string, target: string, work: string, killAt: number) => {
    const child = Bun.spawn(["bun", join(import.meta.dirname, "archive-run.ts"), data, target, work, String(killAt)], { stdout: "ignore", stderr: "pipe" });
    await child.exited;
    if (child.signalCode !== "SIGKILL" && child.exitCode !== 0) throw new Error(await new Response(child.stderr).text());
    return child.signalCode === "SIGKILL";
  };
  const original = await Store.open(storeOptions(dir));
  const before = await digest(original);
  await original.close();
  const kills = { archive: 0, restore: 0 };
  const next = { archive: 1, restore: 1 };
  const done = { archive: false, restore: false };
  const worker = async (work: "archive" | "restore") => {
    while (!done[work]) {
      const killAt = next[work]++;
      const at = join(root, `${work}-${killAt}`);
      cpSync(dir, join(at, "data"), { recursive: true });
      mkdirSync(join(at, "archive"));
      const data = join(at, "data");
      const target = join(at, "archive");
      if (work === "restore") await run(data, target, "archive", 0);
      if (await run(data, target, work, killAt)) kills[work]++;
      else done[work] = true;
      await run(data, target, "archive", 0);
      await run(data, target, "restore", 0);
      const store = await Store.open(storeOptions(data));
      expect({ work, killAt, rows: await digest(store) }).toEqual({ work, killAt, rows: before });
      await store.close();
      rmSync(at, { recursive: true });
    }
  };
  await Promise.all([worker("archive"), worker("archive"), worker("restore")]);
  console.log(`killed ${kills.archive} times while archiving and ${kills.restore} times while restoring`);
  expect(Math.min(kills.archive, kills.restore)).toBeGreaterThan(10);
}, 120_000);

test("reads days and ranges, and refuses anything else", () => {
  expect(parseDays("")).toEqual([]);
  expect(parseDays("2026-03-01, 2026-02-27..2026-03-01")).toEqual(["2026-02-27", "2026-02-28", "2026-03-01"]);
  for (const text of ["yesterday", "2026-02-30", "2026-03-02..2026-03-01", "2020-01-01..2026-01-01", "2026-01-01..", "2026-01-01..2026-01-02..2026-01-03"]) expect(() => parseDays(text)).toThrow("RESTORE_DAYS");
});

test("lets charts reach the oldest restored day", () => {
  const now = Date.parse("2026-03-01T12:00:00Z");
  expect(chartDays("30", "", now)).toBe("30");
  expect(chartDays("30", "2026-02-20", now)).toBe("30");
  expect(chartDays("30", "2026-01-01", now)).toBe("62");
});
