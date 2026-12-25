import type { Id, IndexStatus, NamespaceStatus, RecallMetrics } from "./contract";
import { database } from "./db";
import { canRun, localReef } from "./backups";
import { reefMetrics } from "./capabilities";
import { namespaceStatus } from "./index-admin";
import { modelConfig } from "./model";
import { embeddingModel } from "./namespaces";
import { lastFinished } from "./operations";
import { queueStatus } from "./queue";
import { recentCalls, reef, reefUrl } from "./reef";
import { routes } from "./routing";

/** What Reef measured about its own vector searches, or null when it did not. It only looks at searches that skip a part of the vectors. */
export function recallFrom(metrics: string): RecallMetrics | null {
  // A number can come once for each column.
  const values = (name: string) => metrics.split("\n").filter(line => line.startsWith(name) && /[{ ]/.test(line[name.length] ?? "")).map(line => Number(line.slice(line.lastIndexOf(" ") + 1)));
  const sum = (name: string) => values(name).reduce((total, value) => total + value, 0);
  const samples = sum("reef_ann_recall_count");
  return samples ? { samples, mean: sum("reef_ann_recall_sum") / samples, low: sum("reef_ann_recall_low_total"), scanned: sum("reef_ann_exact_by_recall") } : null;
}

/** For administrators. It covers the whole index, but of the recent requests only those of the person who asks. */
export async function indexStatus(personId: Id, db = database()): Promise<IndexStatus> {
  const status = {
    reefUrl: reefUrl(), mode: modelConfig().mode, embedModel: embeddingModel(), recent: recentCalls(personId), queue: queueStatus(db),
    warmedMs: lastFinished(db, "warm"), lastBackupMs: lastFinished(db, "backup"), canBackUp: localReef() !== null, canAddBackups: canRun("chunkstore"), canExport: canRun("export"),
  };
  try {
    // Copies and what a rebuild left are in the list of all namespaces. This is what searches read.
    const live = routes(db).flatMap(({ name, open, sealed }) => name === "shoal-sandbox" ? [] : [open, ...sealed ? [sealed] : []]);
    const names: string[] = [];
    for await (const namespace of reef().namespaces({ prefix: "shoal-" }, { maxRetries: 0 })) if (!live.length || live.includes(namespace.id)) names.push(namespace.id);
    const namespaces = await Promise.all(names.sort().map(async (namespace): Promise<NamespaceStatus> => namespaceStatus(namespace, await reef().namespace(namespace).metadata({}, { maxRetries: 0 }))));
    return { ...status, reachable: true, namespaces, recall: recallFrom(await reefMetrics().catch(() => null) ?? "") };
  } catch (error) {
    console.error("Reef status check failed", error);
    return { ...status, reachable: false, namespaces: [], recall: null };
  }
}
