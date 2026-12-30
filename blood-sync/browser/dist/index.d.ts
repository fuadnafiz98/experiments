export type Options<S, A> = {
    endpoint: string;
    room: string;
    key: string;
    initial: S;
    reduce: (state: S, action: A, id: string) => S;
    presence?: (value: unknown, source: string) => void;
    early?: boolean;
};
export type Status = 'connecting' | 'synced' | 'syncing' | 'offline' | 'resync' | 'denied' | 'error';
export type Snapshot<S> = {
    value: S;
    status: Status;
    cursor: string;
    pending: number;
    unsaved?: number;
};
export declare function createReplica<S, A>(options: Options<S, A>): {
    subscribe(listener: () => void): () => void;
    getSnapshot: () => Snapshot<S>;
    start(): Promise<void>;
    send(action: A): Promise<string>;
    discard(id: string): Promise<void>;
    live(value: unknown): boolean;
    pause(): void;
    resume(): void;
    stop(): void;
};
