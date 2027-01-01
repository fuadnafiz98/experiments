import type { createReplica, Snapshot, Stage } from './index.js';
type ReplicaStore<S> = Pick<ReturnType<typeof createReplica<S, unknown>>, 'subscribe' | 'getSnapshot'>;
/** Subscribe to a replica owned by the caller. */
export declare function useReplica<S>(replica: ReplicaStore<S>): Snapshot<S>;
/** Subscribe to who is in the room and the server's live values. */
export declare function useStage(replica: Pick<ReturnType<typeof createReplica>, 'stage'>): Stage;
export {};
