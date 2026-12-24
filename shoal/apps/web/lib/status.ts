import type { Id, IndexStatus, NamespaceStatus } from "./contract";
import { database } from "./db";
import { localReef, namespaceStatus } from "./index-admin";
import { modelConfig } from "./model";
import { embeddingModel } from "./namespaces";
import { lastFinished } from "./operations";
import { queueStatus } from "./queue";
import { recentCalls, reef, reefUrl } from "./reef";
import { routes } from "./routing";

/** For administrators. It covers the whole index, but of the recent requests only those of the person who asks. */
export async function indexStatus(personId: Id, db = database()): Promise<IndexStatus> {
  const status = {
    reefUrl: reefUrl(), mode: modelConfig().mode, embedModel: embeddingModel(), recent: recentCalls(personId), queue: queueStatus(db),
    warmedMs: lastFinished(db, "warm"), lastBackupMs: lastFinished(db, "backup"), canBackUp: localReef() !== null,
  };
  try {
    // Copies and what a rebuild left are in the list of all namespaces. This is what searches read.
    const live = routes(db).flatMap(({ name, open, sealed }) => name === "shoal-sandbox" ? [] : [open, ...sealed ? [sealed] : []]);
    const names: string[] = [];
    for await (const namespace of reef().namespaces({ prefix: "shoal-" }, { maxRetries: 0 })) if (!live.length || live.includes(namespace.id)) names.push(namespace.id);
    const namespaces = await Promise.all(names.sort().map(async (namespace): Promise<NamespaceStatus> => namespaceStatus(namespace, await reef().namespace(namespace).metadata({}, { maxRetries: 0 }))));
    return { ...status, reachable: true, namespaces };
  } catch (error) {
    console.error("Reef status check failed", error);
    return { ...status, reachable: false, namespaces: [] };
  }
}
