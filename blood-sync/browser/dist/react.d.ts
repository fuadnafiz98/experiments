import type { createReplica, Snapshot } from './index.js';
type ReplicaStore<S> = Pick<ReturnType<typeof createReplica<S, unknown>>, 'subscribe' | 'getSnapshot'>;
/** Subscribe to a replica owned by the caller. */
export declare function useReplica<S>(replica: ReplicaStore<S>): Snapshot<S>;
export {};
