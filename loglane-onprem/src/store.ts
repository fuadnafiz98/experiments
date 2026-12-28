import { mkdirSync, rmSync, statfsSync } from "node:fs";
import { dirname } from "node:path";
import { type DuckDBConnection, DuckDBInstance, DuckDBTypeId, StatementType } from "@duckdb/node-api";
import { clickhouseToDuckdb, MACROS } from "./dialect.ts";
import { optimize } from "./optimize.ts";

const TEXT_COLUMNS = [
  "workspaceId", "dataset", "type", "service", "level", "message", "error", "messageTemplate", "errorTemplate", "fingerprint", "issueId",
  "traceId", "spanId", "parentSpanId", "spanName", "transactionName", "requestId", "url", "path", "method", "metricName", "source", "insertId",
  "kind", "route", "spanMethod", "targetType", "target", "system", "environment", "version",
];
const EVENT_COLUMNS: Array<[name: string, type: string]> = [
  ...TEXT_COLUMNS.map((name): [string, string] => [name, "VARCHAR"]),
  ["timestamp", "TIMESTAMP"],
  ["startTime", "TIMESTAMP"],
  ["endTime", "TIMESTAMP"],
  ["statusCode", "BIGINT"],
  ["durationMs", "DOUBLE"],
  ["traceDurationMs", "DOUBLE"],
  ["isError", "BOOLEAN"],
  ["sampleInterval", "BIGINT"],
  ["truncated", "BOOLEAN"],
  ["attrNames", "VARCHAR[]"],
  ["attrValues", "VARCHAR[]"],
  ["numAttrNames", "VARCHAR[]"],
  ["numAttrValues", "DOUBLE[]"],
];
/** The columns of Analytics Engine's blobs, in the order of FAST_PATH_BLOBS in packages/receptors/processor/fast-path.ts. */
export const FAST_PATH_BLOBS = [
  "dataset", "type", "service", "level", "spanName", "kind", "error", "message", "traceId", "spanId", "parentSpanId", "metricName", "method",
  "path", "fingerprint", "system", "route", "targetType", "target", "spanMethod",
];
/** Analytics Engine's doubles, in the order of FAST_PATH_DOUBLES in the same file, with its values for an absent number. */
export const FAST_PATH_DOUBLES: Record<string, string> = {
  timestampMs: `CAST(epoch_ms("timestamp") AS DOUBLE)`,
  durationMs: `CASE WHEN "durationMs" >= 0 THEN "durationMs" ELSE -1 END`,
  statusCode: `CASE WHEN "statusCode" > 0 THEN CAST("statusCode" AS DOUBLE) ELSE -1 END`,
  weight: "CAST(1 AS DOUBLE)",
  isError: `CASE WHEN "isError" THEN 1.0::DOUBLE ELSE 0.0::DOUBLE END`,
  sampleInterval: `CAST(greatest("sampleInterval", 1) AS DOUBLE)`,
  traceDurationMs: `CASE WHEN "traceDurationMs" >= 0 THEN "traceDurationMs" ELSE -1 END`,
  metricValue: `coalesce("numAttrValues"[array_position("numAttrNames", 'value')], ${Number.MIN_SAFE_INTEGER}::DOUBLE)`,
};
const POINT_TABLES = ["loglane_ai_spans", "loglane_receptor_metrics"] as const;
export type PointTable = (typeof POINT_TABLES)[number];
/** What the archive keeps, with the column that holds when a row was received. */
const RECEIVED = { events: { name: "loglane.events", time: "__ingest_ts" }, loglane_ai_spans: { name: "loglane_ai_spans", time: `"timestamp"` } } as const;
export type ArchivedTable = keyof typeof RECEIVED;
export const ARCHIVED_TABLES = Object.keys(RECEIVED) as ArchivedTable[];
export type RestoredTable = { table: ArchivedTable; rows: number; columns: string[]; files: AsyncIterable<string> };
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const DISK_CHECK_MS = 2_000;
const POINT_WIDTH = 20;
const MAX_PENDING_BYTES = 64 * 1024 * 1024;
const FLUSH_BYTES = 8 * 1024 * 1024;

export type Row = Record<string, unknown>;
export type QueryResult = { columns: Array<{ name: string; type: string }>; rows: Row[] };
export type StoreOptions = { path: string; memoryLimit: string; checkpointThreshold: string; threads: number; readers: number; queryTimeoutMs: number; stagingDir?: string; minFreeBytes?: number };
export type Point = { indexes?: string[]; blobs?: Array<string | null>; doubles?: number[]; count?: number };

export class QueryError extends Error {
  readonly status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export class StoreBusyError extends Error {}

const quoteName = (name: string) => `"${name}"`;
const range = (count: number) => Array.from({ length: count }, (_, i) => i + 1);

const eventStruct = JSON.stringify([Object.fromEntries(EVENT_COLUMNS.map(([name, type]) => [name, type.endsWith("[]") ? [type.slice(0, -2)] : type]))]);
const eventNames = EVENT_COLUMNS.map(([name]) => quoteName(name)).join(", ");
const INSERT_EVENTS = `INSERT INTO loglane.events (${eventNames}, __ingest_ts)
  SELECT ${EVENT_COLUMNS.map(([name]) => `e.${quoteName(name)}`).join(", ")}, epoch_ms(CAST($2 AS BIGINT)) FROM (SELECT unnest(from_json($1, '${eventStruct}')) AS e)`;

const SCHEMA = [
  "CREATE SCHEMA IF NOT EXISTS loglane",
  `CREATE TABLE IF NOT EXISTS loglane.events (${EVENT_COLUMNS.map(([name, type]) => `${quoteName(name)} ${type}`).join(", ")}, __ingest_ts TIMESTAMP)`,
  ...POINT_TABLES.map(
    (table) =>
      `CREATE TABLE IF NOT EXISTS ${table} (index1 VARCHAR, ${range(POINT_WIDTH).map((i) => `blob${i} VARCHAR`).join(", ")}, ${range(POINT_WIDTH).map((i) => `double${i} DOUBLE`).join(", ")}, "timestamp" TIMESTAMP, _sample_interval BIGINT)`,
  ),
  `CREATE OR REPLACE VIEW loglane_telemetry_events AS SELECT "workspaceId" AS index1, ${[
    ...FAST_PATH_BLOBS.map((name, i) => `coalesce(${quoteName(name)}, '') AS blob${i + 1}`),
    ...Object.values(FAST_PATH_DOUBLES).map((sql, i) => `${sql} AS double${i + 1}`),
  ].join(", ")}, __ingest_ts AS "timestamp", CAST(1 AS BIGINT) AS _sample_interval FROM loglane.events`,
  ...MACROS.map((macro) => `CREATE OR REPLACE MACRO ${macro}`),
];

function toJson(value: unknown, typeId: DuckDBTypeId): unknown {
  if (value === null || value === undefined) return null;
  if (typeof value === "bigint") return Number(value);
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" || typeof value === "boolean") return value;
  if (typeof value === "object" && "items" in value && Array.isArray(value.items)) return value.items.map((item) => toJson(item, DuckDBTypeId.ANY));
  const text = String(value);
  if (typeId === DuckDBTypeId.TIMESTAMP) return `${text.replace(" ", "T")}Z`;
  if (typeId === DuckDBTypeId.DECIMAL) return Number(text);
  return text;
}

const pointColumns = [...range(POINT_WIDTH).map((i) => `e.blobs[${i}]`), ...range(POINT_WIDTH).map((i) => `e.doubles[${i}]`)].join(", ");
const insertPointsInto = (table: PointTable) => `INSERT INTO ${table}
  SELECT e.index1, ${pointColumns}, epoch_ms(CAST($2 AS BIGINT)), e.count FROM (SELECT unnest(from_json($1, '[{"count":"BIGINT","index1":"VARCHAR","blobs":["VARCHAR"],"doubles":["DOUBLE"]}]')) AS e)`;
const INSERTS = { events: INSERT_EVENTS, ...Object.fromEntries(POINT_TABLES.map((table) => [table, insertPointsInto(table)])) } as Record<"events" | PointTable, string>;

/** Joins JSON arrays into one, without parsing them. */
const joinArrays = (arrays: string[]) => `[${arrays.map((array) => array.trim().slice(1, -1)).filter((items) => items.trim()).join(",")}]`;

type Pending = { target: "events" | PointTable; json: string; resolve: () => void; reject: (error: unknown) => void };

/**
 * All telemetry, in one DuckDB file. An insert has a high fixed cost, so whatever waits is written with one
 * statement per table and one commit. `insertEvents` settles once its rows are on disk, so a sender that gets an
 * answer has not lost them. A group that fails is retried one request at a time.
 */
export class Store {
  private pending: Pending[] = [];
  private pendingBytes = 0;
  private flushing: Promise<void> | null = null;
  private writes: Promise<unknown> = Promise.resolve();
  private readonly idle: Record<"lake" | "points", DuckDBConnection[]>;
  private readonly waiting: Record<"lake" | "points", Array<(connection: DuckDBConnection) => void>> = { lake: [], points: [] };
  private readonly instance: DuckDBInstance;
  private readonly writer: DuckDBConnection;
  private readonly health: DuckDBConnection;
  private readonly maintenance: DuckDBConnection;
  private diskCheckedAt = 0;
  private diskFull = false;
  private readonly options: StoreOptions;

  private constructor(instance: DuckDBInstance, writer: DuckDBConnection, others: { lake: DuckDBConnection[]; points: DuckDBConnection[]; health: DuckDBConnection; maintenance: DuckDBConnection }, options: StoreOptions) {
    this.instance = instance;
    this.writer = writer;
    this.idle = { lake: others.lake, points: others.points };
    this.health = others.health;
    this.maintenance = others.maintenance;
    this.options = options;
  }

  static async open(options: StoreOptions): Promise<Store> {
    if (options.path !== ":memory:") mkdirSync(dirname(options.path), { recursive: true });
    const instance = await DuckDBInstance.create(options.path, {
      memory_limit: options.memoryLimit,
      threads: String(options.threads),
      preserve_insertion_order: "false",
      checkpoint_threshold: options.checkpointThreshold,
      ...(options.path === ":memory:" ? {} : { temp_directory: `${options.path}.tmp` }),
    });
    const writer = await instance.connect();
    await writer.run("SET TimeZone = 'UTC'");
    for (const statement of SCHEMA) await writer.run(statement);
    const connect = async (setup: string[]) => {
      const connection = await instance.connect();
      for (const statement of ["SET TimeZone = 'UTC'", ...setup]) await connection.run(statement);
      return connection;
    };
    const readers = { lake: [] as DuckDBConnection[], points: [] as DuckDBConnection[] };
    for (let i = 0; i < options.readers; i++) {
      readers.lake.push(await connect(["SET integer_division = true"]));
      readers.points.push(await connect([]));
    }
    const others = { ...readers, health: await connect([]), maintenance: await connect([]) };
    if (options.stagingDir) {
      rmSync(options.stagingDir, { recursive: true, force: true });
      await writer.run(`SET allowed_directories = ['${options.stagingDir.replaceAll("'", "''")}/']`);
    }
    for (const statement of ["SET autoinstall_known_extensions = false", "SET autoload_known_extensions = false", "SET enable_external_access = false", "SET lock_configuration = true"])
      await writer.run(statement);
    return new Store(instance, writer, others, options);
  }

  insertEvents(json: string): Promise<void> {
    if (this.outOfSpace()) return Promise.reject(new StoreBusyError("The disk is almost full, so new events are refused"));
    return this.enqueue("events", json);
  }

  private enqueue(target: Pending["target"], json: string): Promise<void> {
    if (this.pendingBytes + json.length > MAX_PENDING_BYTES) return Promise.reject(new StoreBusyError("Too many events are waiting to be written"));
    return new Promise((resolve, reject) => {
      this.pending.push({ target, json, resolve, reject });
      this.pendingBytes += json.length;
      this.flushing ??= this.flush();
    });
  }

  private async flush(): Promise<void> {
    await new Promise((resolve) => setTimeout(resolve, 5));
    while (this.pending.length) {
      let bytes = 0;
      let count = 0;
      while (count < this.pending.length && (count === 0 || bytes < FLUSH_BYTES)) bytes += this.pending[count++]?.json.length ?? 0;
      const group = this.pending.splice(0, count);
      try {
        await this.write(() => this.insertGroup(group));
        for (const entry of group) entry.resolve();
      } catch (error) {
        if (group.length === 1) group[0]?.reject(error);
        else for (const entry of group) await this.write(() => this.insertGroup([entry])).then(entry.resolve, entry.reject);
      }
      this.pendingBytes -= bytes;
    }
    this.flushing = null;
  }

  private async insertGroup(group: Pending[]): Promise<void> {
    await this.transaction(async () => {
      for (const target of new Set(group.map((entry) => entry.target))) {
        const arrays = group.filter((entry) => entry.target === target).map((entry) => entry.json);
        await this.writer.run(INSERTS[target], [arrays.length === 1 ? (arrays[0] as string) : joinArrays(arrays), BigInt(Date.now())]);
      }
    });
  }

  async insertPoints(table: string, points: Point[]): Promise<void> {
    if (!POINT_TABLES.includes(table as PointTable)) throw new Error(`Unknown dataset ${table}`);
    if (!points.length) return;
    const rows = points.map((point) => ({
      count: point.count ?? 1,
      index1: point.indexes?.[0] ?? "",
      blobs: range(POINT_WIDTH).map((i) => point.blobs?.[i - 1] ?? ""),
      doubles: range(POINT_WIDTH).map((i) => point.doubles?.[i - 1] ?? 0),
    }));
    await this.enqueue(table as PointTable, JSON.stringify(rows));
  }

  private write<T>(work: () => Promise<T>): Promise<T> {
    const result = this.writes.then(work);
    this.writes = result.catch(() => undefined);
    return result;
  }

  private async transaction(work: () => Promise<void>, connection = this.writer): Promise<void> {
    await connection.run("BEGIN");
    try {
      await work();
      await connection.run("COMMIT");
    } catch (error) {
      await connection.run("ROLLBACK").catch(() => undefined);
      throw error;
    }
  }

  /** Runs a query in the lake's dialect. */
  queryLake(sql: string): Promise<QueryResult> {
    return this.query("lake", optimize(sql));
  }

  /** Runs a query in Analytics Engine's dialect. */
  queryPoints(sql: string): Promise<QueryResult> {
    return this.query("points", clickhouseToDuckdb(sql));
  }

  private async query(kind: "lake" | "points", sql: string): Promise<QueryResult> {
    const connection = this.idle[kind].pop() ?? (await new Promise<DuckDBConnection>((resolve) => this.waiting[kind].push(resolve)));
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      connection.interrupt();
    }, this.options.queryTimeoutMs);
    try {
      const statements = await connection.extractStatements(sql);
      if (statements.count !== 1) throw new QueryError("Send one statement at a time", 400);
      const prepared = await statements.prepare(0);
      if (prepared.statementType !== StatementType.SELECT) throw new QueryError("Only SELECT is allowed", 400);
      const reader = await prepared.runAndReadAll();
      const names = reader.columnNames();
      const types = reader.columnTypes();
      const rows = reader.getRows().map((values) => Object.fromEntries(names.map((name, i) => [name, toJson(values[i], types[i]?.typeId ?? DuckDBTypeId.ANY)])));
      return { columns: names.map((name, i) => ({ name, type: String(types[i]) })), rows };
    } catch (error) {
      if (timedOut) throw new QueryError("The query took too long", 504);
      if (error instanceof QueryError) throw error;
      const message = error instanceof Error ? error.message : String(error);
      throw new QueryError(message, /^(Out of Memory|IO|INTERNAL|FATAL)/i.test(message) ? 500 : 400);
    } finally {
      clearTimeout(timer);
      const next = this.waiting[kind].shift();
      if (next) next(connection);
      else this.idle[kind].push(connection);
    }
  }

  private freeBytes(): number {
    if (this.options.path === ":memory:") return Number.POSITIVE_INFINITY;
    const { bavail, bsize } = statfsSync(dirname(this.options.path));
    return bavail * bsize;
  }

  private outOfSpace(): boolean {
    const now = Date.now();
    if (now - this.diskCheckedAt >= DISK_CHECK_MS) {
      const full = this.freeBytes() < (this.options.minFreeBytes ?? 0);
      if (full !== this.diskFull) console.error(full ? "The disk is almost full. New events are refused until there is space." : "The disk has space again");
      this.diskFull = full;
      this.diskCheckedAt = now;
    }
    return this.diskFull;
  }

  /** Fails unless `bytes` more fit on the disk with the reserve left over. */
  requireSpace(bytes: number): void {
    if (this.freeBytes() - bytes < (this.options.minFreeBytes ?? 0)) throw new Error("There is not enough disk space");
  }

  /** How many rows there are of each UTC day that something was received on. */
  async days(): Promise<Map<string, Record<ArchivedTable, number>>> {
    const found = new Map<string, Record<ArchivedTable, number>>();
    for (const table of ARCHIVED_TABLES) {
      const { name, time } = RECEIVED[table];
      const { rows } = await this.background(`SELECT CAST(received AS VARCHAR) AS day, n FROM (SELECT CAST(${time} AS DATE) AS received, count(*) AS n FROM ${name} GROUP BY received)`);
      for (const row of rows) {
        const counts = found.get(row.day as string) ?? { events: 0, loglane_ai_spans: 0 };
        counts[table] = row.n as number;
        found.set(row.day as string, counts);
      }
    }
    return new Map([...found].sort(([a], [b]) => (a < b ? -1 : 1)));
  }

  /** Writes a day's rows to Parquet files in `dir`, reads them back to compare every row, and returns the columns. */
  async exportDay(table: ArchivedTable, day: string, rows: number, dir: string): Promise<string[]> {
    this.requireSpace(rows * 100);
    mkdirSync(dirname(dir), { recursive: true });
    const { name } = RECEIVED[table];
    const columns = await this.columns(table);
    const list = columns.map(quoteName).join(", ");
    const source = `SELECT ${list} FROM ${name} WHERE ${this.onDay(table, day)}`;
    const files = `'${dir}'`;
    await this.maintenance.run(`COPY (${source}) TO ${files} (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000, ROW_GROUP_SIZE_BYTES '16MB', FILE_SIZE_BYTES '16MB')`);
    const digest = async (from: string) => JSON.stringify((await this.background(`SELECT count(*) AS n, CAST(sum(CAST(hash(e) AS HUGEINT)) AS VARCHAR) AS h FROM (${from}) AS e`)).rows[0]);
    const written = await digest(`SELECT ${list} FROM read_parquet('${dir}/*.parquet')`);
    if (written !== (await digest(source)) || JSON.parse(written).n !== rows) throw new Error("the files do not hold the same rows as the table");
    return columns;
  }

  /** Adds a day's rows from files, all or nothing. Columns that this version does not have are left out. */
  async restoreDay(tables: RestoredTable[]): Promise<void> {
    await this.transaction(async () => {
      for (const { table, rows, columns, files } of tables) {
        const known = await this.columns(table);
        const list = columns.filter((column) => known.includes(column)).map(quoteName).join(", ");
        let restored = 0;
        for await (const file of files) restored += Number((await this.maintenance.run(`INSERT INTO ${RECEIVED[table].name} BY NAME SELECT ${list} FROM read_parquet('${file}')`)).rowsChanged);
        if (restored !== rows) throw new Error(`${table} has ${restored} rows in the archive's files and ${rows} in its manifest`);
      }
    }, this.maintenance);
  }

  /** Deletes a day if it still has the given numbers of rows, and returns how many events went. */
  deleteDay(day: string, rows: Record<ArchivedTable, number>): Promise<number> {
    return this.write(async () => {
      await this.transaction(async () => {
        for (const table of ARCHIVED_TABLES) {
          const { rowsChanged } = await this.writer.run(`DELETE FROM ${RECEIVED[table].name} WHERE ${this.onDay(table, day)}`);
          if (Number(rowsChanged) !== rows[table]) throw new Error("its rows changed in the meantime");
        }
      });
      return rows.events;
    });
  }

  /** Deletes the old request counts, which are not archived, and gives the freed space back to the file. */
  async finishExpiry(before: string): Promise<void> {
    if (!DAY.test(before)) throw new Error("before must be a date");
    await this.write(() => this.writer.run(`DELETE FROM loglane_receptor_metrics WHERE "timestamp" < TIMESTAMP '${before}'`));
    await this.health.run("CHECKPOINT").catch((error) => console.log("The event store will be tidied later:", error instanceof Error ? error.message : error));
  }

  private onDay(table: ArchivedTable, day: string): string {
    if (!DAY.test(day)) throw new Error("day must be a date");
    const { time } = RECEIVED[table];
    return `${time} >= TIMESTAMP '${day}' AND ${time} < TIMESTAMP '${day}' + INTERVAL 1 DAY`;
  }

  private async columns(table: ArchivedTable): Promise<string[]> {
    return (await this.maintenance.runAndReadAll(`SELECT * FROM ${RECEIVED[table].name} LIMIT 0`)).columnNames();
  }

  private async background(sql: string): Promise<{ rows: Row[] }> {
    const reader = await this.maintenance.runAndReadAll(sql);
    const types = reader.columnTypes();
    const names = reader.columnNames();
    return { rows: reader.getRows().map((values) => Object.fromEntries(names.map((name, i) => [name, toJson(values[i], types[i]?.typeId ?? DuckDBTypeId.ANY)]))) };
  }

  /** Has a connection of its own, so slow queries cannot make a healthy server look down. */
  async check(): Promise<void> {
    await this.health.run("SELECT 1");
  }

  async close(): Promise<void> {
    while (this.flushing) await this.flushing;
    await this.writes;
    await this.writer.run("CHECKPOINT").catch(() => undefined);
    for (const connection of [...this.idle.lake, ...this.idle.points, this.health, this.maintenance, this.writer]) connection.closeSync();
    this.instance.closeSync();
  }
}
