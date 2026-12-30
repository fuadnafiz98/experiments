import { randomBytes } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { ARCHIVED_TABLES, type ArchivedTable, type Store } from "./store.ts";
import { sha256, type Target } from "./targets.ts";

const VERSION = 1;
const DAY_MS = 24 * 60 * 60 * 1000;

type FileRecord = { key: string; bytes: number; sha256: string };
type TableRecord = { rows: number; columns: string[]; files: FileRecord[] };
export type Manifest = { version: number; day: string; loglane: string; createdAt: string; tables: Record<ArchivedTable, TableRecord> };
export type Expiry = { deleted: number; errors: string[] };

export const dayOf = (time: number) => new Date(time).toISOString().slice(0, 10);
const reason = (error: unknown) => (error instanceof Error ? error.message : String(error));
const manifestKey = (day: string) => `day=${day}/manifest.json`;

/**
 * Moves telemetry to cheaper storage by the UTC day it was received. The day after a day ends, its rows are written as
 * Parquet files, compared with the table row by row, and uploaded. The manifest goes last, so a day without one is not
 * archived and is done again from the start. A day is deleted here only once its manifest and all its files are found
 * in the archive with the same number of rows.
 */
export class Archive {
  private readonly store: Store;
  private readonly target: Target | null;
  private readonly options: { stagingDir: string; loglane: string; restoreDays: string[] };
  private errors: string[] = [];
  private work: Promise<unknown> = Promise.resolve();

  constructor(store: Store, target: Target | null, options: { stagingDir: string; loglane: string; restoreDays: string[] }) {
    this.store = store;
    this.target = target;
    this.options = options;
  }

  /** Archives every finished day that the archive does not have yet. One day's failure does not stop the others. */
  archiveDays(now = Date.now()): Promise<void> {
    return this.alone(async (target) => {
      const errors: string[] = [];
      for (const [day, rows] of await this.store.days()) {
        if (day >= dayOf(now)) continue;
        try {
          const manifest = await this.manifest(target, day);
          if (manifest && ARCHIVED_TABLES.every((table) => manifest.tables[table].rows === rows[table])) continue;
          if (manifest && ARCHIVED_TABLES.some((table) => manifest.tables[table].rows > rows[table])) throw new Error("the archive has more rows than Loglane, so it was not replaced");
          await this.archiveDay(target, day, rows);
        } catch (error) {
          errors.push(`${day} was not archived: ${reason(error)}`);
          console.error(errors.at(-1));
        }
      }
      this.errors = errors;
    });
  }

  private async archiveDay(target: Target, day: string, rows: Record<ArchivedTable, number>): Promise<void> {
    const tables = {} as Manifest["tables"];
    let bytes = 0;
    for (const table of ARCHIVED_TABLES) {
      const dir = join(this.options.stagingDir, randomBytes(8).toString("hex"));
      try {
        const files: FileRecord[] = [];
        const columns = rows[table] ? await this.store.exportDay(table, day, rows[table], dir) : [];
        for (const name of rows[table] ? readdirSync(dir).sort() : []) {
          const body = readFileSync(join(dir, name));
          const file = { key: `day=${day}/${table}/rows-${rows[table]}/${name}`, bytes: body.length, sha256: sha256(body) };
          await target.put(file.key, body);
          files.push(file);
          bytes += body.length;
        }
        tables[table] = { rows: rows[table], columns, files };
      } finally {
        rmSync(dir, { recursive: true, force: true });
      }
    }
    const manifest: Manifest = { version: VERSION, day, loglane: this.options.loglane, createdAt: new Date().toISOString(), tables };
    if (!(await this.complete(target, manifest))) throw new Error("an uploaded file is missing or has another size");
    await target.put(manifestKey(day), Buffer.from(JSON.stringify(manifest, null, 2)));
    console.log(`Archived ${day}: ${rows.events} events, ${(bytes / 1e6).toFixed(1)} MB`);
  }

  /** Deletes the days received before `before`, except the restored ones. With an archive, only days it holds go. */
  async expire(before: string): Promise<Expiry> {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(before)) throw new Error("before must be a date");
    const errors = [...this.errors];
    let deleted = 0;
    for (const [day, rows] of await this.store.days()) {
      if (day >= before || this.options.restoreDays.includes(day)) continue;
      try {
        if (this.target) {
          const manifest = await this.manifest(this.target, day);
          if (!manifest) throw new Error("it is not in the archive");
          if (ARCHIVED_TABLES.some((table) => manifest.tables[table].rows !== rows[table])) throw new Error("the archive has another number of rows");
          if (!(await this.complete(this.target, manifest))) throw new Error("a file is missing from the archive or has another size");
        }
        deleted += await this.store.deleteDay(day, rows);
      } catch (error) {
        errors.push(`${day} was kept: ${reason(error)}`);
      }
    }
    await this.store.finishExpiry(before);
    return { deleted, errors };
  }

  /** Brings the chosen days back, each in one transaction. A day that is here already is left as it is. */
  restoreDays(): Promise<void> {
    if (!this.options.restoreDays.length) return Promise.resolve();
    return this.alone(async (target) => {
      const present = await this.store.days();
      for (const day of this.options.restoreDays) {
        if (present.has(day)) {
          console.log(`${day} is already here`);
          continue;
        }
        try {
          const manifest = await this.manifest(target, day);
          if (!manifest) throw new Error("it is not in the archive");
          await this.store.restoreDay(ARCHIVED_TABLES.map((table) => ({ table, ...manifest.tables[table], files: this.download(target, manifest.tables[table].files) })));
          console.log(`Restored ${day}: ${manifest.tables.events.rows} events`);
        } catch (error) {
          console.error(`${day} was not restored: ${reason(error)}`);
        }
      }
    });
  }

  private async *download(target: Target, files: FileRecord[]): AsyncGenerator<string> {
    for (const file of files) {
      const body = await target.get(file.key);
      if (!body) throw new Error(`${file.key} is missing from the archive`);
      if (sha256(body) !== file.sha256) throw new Error(`${file.key} is damaged`);
      this.store.requireSpace(body.length * 6);
      mkdirSync(this.options.stagingDir, { recursive: true });
      const path = join(this.options.stagingDir, `${randomBytes(8).toString("hex")}.parquet`);
      try {
        writeFileSync(path, body);
        yield path;
      } finally {
        rmSync(path, { force: true });
      }
    }
  }

  private async manifest(target: Target, day: string): Promise<Manifest | null> {
    const body = await target.get(manifestKey(day));
    if (!body) return null;
    const manifest = JSON.parse(body.toString()) as Manifest;
    if (manifest.version !== VERSION || manifest.day !== day || ARCHIVED_TABLES.some((table) => !manifest.tables?.[table])) throw new Error("its manifest cannot be read by this version");
    return manifest;
  }

  private async complete(target: Target, manifest: Manifest): Promise<boolean> {
    for (const table of ARCHIVED_TABLES) for (const file of manifest.tables[table].files) if ((await target.size(file.key)) !== file.bytes) return false;
    return true;
  }

  private alone(work: (target: Target) => Promise<void>): Promise<void> {
    const { target } = this;
    if (!target) return Promise.resolve();
    const result = this.work.then(() => work(target));
    this.work = result.catch(() => undefined);
    return result;
  }
}

/** `2026-10-01..2026-10-03, 2026-11-05` as a list of days. */
export function parseDays(text: string): string[] {
  const days = new Set<string>();
  for (const part of text.split(",").map((item) => item.trim()).filter(Boolean)) {
    const [first = "", last = first, ...rest] = part.split("..").map((item) => item.trim());
    const [from, to] = [first, last].map((day) => (/^\d{4}-\d{2}-\d{2}$/.test(day) && !Number.isNaN(Date.parse(day)) && dayOf(Date.parse(day)) === day ? Date.parse(day) : Number.NaN)) as [number, number];
    if (rest.length || Number.isNaN(from) || Number.isNaN(to) || to < from || (to - from) / DAY_MS > 366) throw new Error("RESTORE_DAYS must be days or ranges such as 2026-10-01..2026-10-03");
    for (let time = from; time <= to; time += DAY_MS) days.add(dayOf(time));
  }
  return [...days].sort();
}
