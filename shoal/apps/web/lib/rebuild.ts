import type { Row } from "@turbopuffer/turbopuffer/resources/namespaces";
import type { DatabaseSync } from "node:sqlite";
import { transaction } from "./db";
import { schemaFor } from "./index-options";
import { createParts, namespaceExists, upsertIntoBuild } from "./index-writes";
import { indexTargets, type IndexTarget } from "./indexer";
import { scopeOf, textAttribute } from "./namespaces";
import type { Progress } from "./operations";
import { enqueue, exclusively, removalLane } from "./queue";
import { bulkBackoff, reef, reefUrl, withBackoff } from "./reef";
import { type Build, buildOf, type Route, routeOf, saveRoute, sealedKeyName, sealedName } from "./routing";
import { publicChannelIds } from "./store";

const graceMs = 60_000;
const unfinishedMs = 3_600_000;
const write = { maxRetries: 0 } as const;

interface EmbeddedAs { model?: string; dtype?: string }

async function keepsVectors(db: DatabaseSync, name: string, route: Route): Promise<boolean> {
  if ((route.sealed !== null && sealedKeyName() === null) || !await namespaceExists(route.open)) return false;
  const attribute = textAttribute[scopeOf(name)];
  const { schema } = await reef().namespace(route.open).metadata();
  const [now, wanted] = [schema[attribute]?.embed, schemaFor(db, scopeOf(name))[attribute]!.embed] as (EmbeddedAs | undefined)[];
  const precision = /f16$/.test(String(schema[`embed_${attribute}`]?.type)) ? "f16" : "f32";
  return now?.model === wanted?.model && precision === (wanted?.dtype ?? "f32");
}

const partsOf = ({ open, sealed }: Route) => [open, ...sealed ? [sealed] : []];

async function startBuild(db: DatabaseSync, name: string): Promise<Build> {
  const unfinished = buildOf(db, name);
  if (unfinished && await namespaceExists(unfinished.open) && (unfinished.sealed !== null) === (sealedKeyName() !== null)) return unfinished;
  const present = routeOf(db, name);
  const open = `${name}-${Date.now().toString(36)}`;
  const build = { open, sealed: sealedKeyName() ? sealedName(open) : null };
  const branched = await keepsVectors(db, name, present);
  await exclusively(db, name, async () => {
    const cleanup = enqueue(db, [{ lane: removalLane, work: { type: "drop", namespaces: partsOf(build) }, background: true, notBefore: Date.now() + unfinishedMs }]);
    if (branched) {
      await reef().namespace(build.open).branchFrom({ source_namespace: present.open }, write);
      if (build.sealed && present.sealed) await reef().namespace(build.sealed).branchFrom({ source_namespace: present.sealed }, write);
      else if (build.sealed) await reef().namespace(build.sealed).copyFrom({ source_namespace: present.open, dest_encryption: { mode: "customer-managed", key_name: sealedKeyName()! } }, { ...write, timeout: 600_000 });
      for (const part of partsOf(build)) await reef().namespace(part).write({ schema: schemaFor(db, scopeOf(name)) }, write);
    } else await createParts(db, scopeOf(name), build);
    transaction(db, () => {
      db.prepare("INSERT OR REPLACE INTO index_builds (name, open, sealed, branched, position) VALUES (?, ?, ?, ?, 0)").run(name, build.open, build.sealed, Number(branched));
      db.prepare("DELETE FROM index_jobs WHERE id IN (SELECT value FROM json_each(?))").run(JSON.stringify(cleanup));
    });
  });
  return buildOf(db, name)!;
}

async function hashesIn(build: Build, ids: string[]): Promise<Map<string, unknown>> {
  const found = new Map<string, unknown>();
  for (const part of partsOf(build)) {
    const { rows = [] } = await reef().namespace(part).query({ rank_by: ["id", "asc"], filters: ["id", "In", ids], limit: ids.length, include_attributes: ["text_hash"] });
    for (const row of rows) found.set(String(row.id), row.text_hash);
  }
  return found;
}

async function writePage(db: DatabaseSync, target: IndexTarget, build: Build, rows: Row[]): Promise<number> {
  if (!rows.length) return 0;
  const known = build.branched ? await hashesIn(build, rows.map(({ id }) => String(id))) : new Map<string, unknown>();
  const same = rows.filter(row => known.get(String(row.id)) === row.text_hash);
  const changed = rows.filter(row => !same.includes(row));
  await upsertIntoBuild(db, target.namespace, build, changed);
  if (same.length) {
    const publicIds = publicChannelIds(db);
    const attribute = textAttribute[target.scope];
    for (const part of partsOf(build)) {
      const own = build.sealed ? same.filter(row => publicIds.has(String(row.channel_id)) === (part === build.open)) : same;
      if (own.length) await reef().namespace(part).write({ patch_rows: own.map(({ [attribute]: _text, ...row }) => row as Row), schema: schemaFor(db, target.scope) }, write);
    }
  }
  return same.length;
}

const sweptIds = 5_000;

async function sweep(db: DatabaseSync, target: IndexTarget, build: Build, expected: ReadonlyMap<string, boolean>): Promise<number> {
  let removed = 0;
  for (const part of partsOf(build)) {
    if (!await namespaceExists(part)) continue;
    const namespace = reef().namespace(part);
    for (let after: string | undefined; ;) {
      const { rows = [] } = await namespace.query({ rank_by: ["id", "asc"], limit: sweptIds, ...(after === undefined ? {} : { filters: ["id", "Gt", after] }), include_attributes: false });
      const extra = rows.map(({ id }) => String(id)).filter(id => expected.get(id) !== (build.sealed !== null && part === build.sealed));
      if (extra.length) await namespace.write({ deletes: extra }, write);
      removed += extra.filter(id => !expected.has(id)).length;
      if (rows.length < sweptIds) break;
      after = String(rows.at(-1)!.id);
    }
  }
  return removed;
}

export interface RebuildResult { rows: number; vectorsKept: number; removed: number; branched: number; namespaces: number }

/**
 * Rebuilds every namespace in a copy and then moves searches over to it.
 * After an interruption it goes on with the copies that exist, and new messages go to both meanwhile. A copy starts as a branch where it
 * can, so that unchanged texts keep their vectors. Another embedding model or precision, or a key that was taken away, needs an empty
 * namespace.
 */
export async function rebuildIndex(db: DatabaseSync, report: (progress: Progress) => void): Promise<RebuildResult> {
  const targets = indexTargets(db);
  const total = targets.reduce((sum, target) => sum + target.total, 0);
  const result: RebuildResult = { rows: 0, vectorsKept: 0, removed: 0, branched: 0, namespaces: targets.length };
  let done = 0;
  report({ total, done });
  const savePosition = db.prepare("UPDATE index_builds SET position = ? WHERE name = ?");
  for (const target of targets) {
    const name = target.namespace;
    report({ stage: `Copying ${name}` });
    const build = await startBuild(db, name);
    result.branched += build.branched;
    let position = build.position;
    for (let more = true; more;) {
      await exclusively(db, name, async () => {
        const page = target.page(position);
        const rows = page.flatMap(entry => entry.rows);
        result.vectorsKept += await withBackoff(() => writePage(db, target, build, rows), bulkBackoff);
        result.rows += rows.length;
        done += page.length;
        position = page.at(-1)?.position ?? position;
        savePosition.run(position, name);
        more = page.length > 0;
      });
      report({ done: Math.min(done, total) });
    }
    report({ stage: `Comparing ${name} with the app` });
    await exclusively(db, name, async () => {
      const publicIds = publicChannelIds(db);
      const expected = new Map<string, boolean>();
      for (let after = 0; ;) {
        const page = target.page(after);
        if (!page.length) break;
        for (const row of page.flatMap(entry => entry.rows)) expected.set(String(row.id), build.sealed !== null && !publicIds.has(String(row.channel_id)));
        after = page.at(-1)!.position;
      }
      result.removed += await sweep(db, target, build, expected);
    });
  }
  report({ stage: "Switching over", done: total });
  switchOver(db);
  return result;
}

function switchOver(db: DatabaseSync): void {
  const old: string[] = [];
  transaction(db, () => {
    for (const build of db.prepare("SELECT name, open, sealed, position FROM index_builds").all() as unknown as Build[]) {
      old.push(...partsOf(routeOf(db, build.name)));
      db.prepare("INSERT OR REPLACE INTO index_progress (target, last_position, rows) VALUES (?, ?, 0)").run(`${reefUrl()} ${build.open}`, build.position);
      saveRoute(db, build.name, build);
    }
    db.exec("DELETE FROM index_builds");
    if (old.length) enqueue(db, [{ lane: removalLane, work: { type: "drop", namespaces: old }, background: true, notBefore: Date.now() + graceMs }]);
  });
}
