import { useSyncExternalStore } from 'react'
import type { createReplica, Snapshot, Stage } from './index.js'

type ReplicaStore<S> = Pick<ReturnType<typeof createReplica<S, unknown>>, 'subscribe' | 'getSnapshot'>

/** Subscribe to a replica owned by the caller. */
export function useReplica<S>(replica: ReplicaStore<S>): Snapshot<S> {
  return useSyncExternalStore(replica.subscribe, replica.getSnapshot)
}

/** Subscribe to who is in the room and the server's live values. */
export function useStage(replica: Pick<ReturnType<typeof createReplica>, 'stage'>): Stage {
  return useSyncExternalStore(replica.stage.subscribe, replica.stage.getSnapshot)
}
