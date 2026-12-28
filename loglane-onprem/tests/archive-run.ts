import { DuckDBInstance } from "@duckdb/node-api";
import { join } from "node:path";
import { Archive } from "../src/archive.ts";
import { Store } from "../src/store.ts";
import { folderTarget, type Target } from "../src/targets.ts";

export const DAYS = ["2026-01-01", "2026-01-02", "2026-01-03"];
const NOW = Date.parse("2026-01-04T05:00:00Z");
export const storeOptions = (dir: string) => ({ path: join(dir, "events.duckdb"), memoryLimit: "256MB", checkpointThreshold: "128MB", threads: 2, readers: 1, queryTimeoutMs: 10_000, stagingDir: join(dir, "staging") });
export const openArchive = (store: Store, dir: string, target: Target | null, restoreDays: string[] = []) => new Archive(store, target, { stagingDir: join(dir, "staging"), loglane: "test", restoreDays });

/** Makes a store with events and AI spans that were received on each of DAYS. */
export async function seed(dir: string): Promise<void> {
  const store = await Store.open(storeOptions(dir));
  const events = DAYS.flatMap((day, d) =>
    Array.from({ length: 300 + d }, (_, i) => ({
      workspaceId: "w", dataset: "prod", type: "http", insertId: `${d}-${i}`, message: i % 5 ? `it's "ü" ${i}` : null, timestamp: `${day}T10:00:00.${String(i).padStart(3, "0")}Z`,
      durationMs: i / 3, isError: i % 2 === 0, sampleInterval: 1, truncated: false, attrNames: ["a"], attrValues: [`v${i}`], numAttrNames: ["n"], numAttrValues: [i / 7],
    })),
  );
  await store.insertEvents(JSON.stringify(events));
  await store.insertPoints("loglane_ai_spans", DAYS.map((day) => ({ indexes: ["w"], blobs: [day], doubles: [0.1] })));
  await store.close();
  const connection = await (await DuckDBInstance.create(join(dir, "events.duckdb"))).connect();
  await connection.run(`UPDATE loglane.events SET __ingest_ts = "timestamp" + INTERVAL 1 SECOND`);
  await connection.run(`UPDATE loglane_ai_spans SET "timestamp" = CAST(blob1 AS TIMESTAMP)`);
  connection.closeSync();
}

/** A digest of every row, whatever its order. */
export async function digest(store: Store): Promise<unknown> {
  const { rows } = await store.queryLake("SELECT (SELECT count(*) || ':' || sum(CAST(hash(e) AS HUGEINT)) FROM loglane.events e) AS events, (SELECT count(*) || ':' || sum(CAST(hash(s) AS HUGEINT)) FROM loglane_ai_spans s) AS spans");
  return rows[0];
}

if (import.meta.main) {
  const [dir = "", folder = "", work = "", killAt = "0"] = process.argv.slice(2);
  let operations = 0;
  const step = () => {
    if (++operations === Number(killAt)) process.kill(process.pid, "SIGKILL");
  };
  const real = folderTarget(folder);
  const dying = Object.fromEntries(
    Object.entries(real).map(([name, call]) => [
      name,
      async (...args: unknown[]) => {
        step();
        const result = await (call as (...args: unknown[]) => Promise<unknown>)(...args);
        step();
        return result;
      },
    ]),
  ) as Target;
  const store = await Store.open(storeOptions(dir));
  const archive = openArchive(store, dir, dying, work === "restore" ? DAYS : []);
  if (work === "restore") await archive.restoreDays();
  else {
    await archive.archiveDays(NOW);
    const { errors } = await archive.expire("2026-01-04");
    if (errors.length) throw new Error(errors.join());
  }
  await store.close();
  process.exit(0);
}
