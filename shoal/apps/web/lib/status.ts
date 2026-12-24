import type { Id, IndexStatus, NamespaceStatus } from "./contract";
import { modelConfig } from "./model";
import { embeddingModel } from "./namespaces";
import { recentCalls, reef, reefUrl } from "./reef";

/** For administrators. It covers the whole index, but of the recent requests only those of the person who asks. */
export async function indexStatus(personId: Id): Promise<IndexStatus> {
  const status = { reefUrl: reefUrl(), mode: modelConfig().mode, embedModel: embeddingModel(), recent: recentCalls(personId) };
  try {
    const names: string[] = [];
    for await (const namespace of reef().namespaces({ prefix: "shoal-" })) names.push(namespace.id);
    const namespaces = await Promise.all(names.sort().map(async (namespace): Promise<NamespaceStatus> => {
      const metadata = await reef().namespace(namespace).metadata();
      return {
        namespace, documents: metadata.approx_row_count, bytes: metadata.approx_logical_bytes, indexStatus: metadata.index.status,
        lastWriteMs: metadata.last_write_at ? Date.parse(metadata.last_write_at) : null,
      };
    }));
    return { ...status, reachable: true, namespaces };
  } catch (error) {
    console.error("Reef status check failed", error);
    return { ...status, reachable: false, namespaces: [] };
  }
}
