export type Options<S, A> = {
    endpoint: string;
    room: string;
    key: string;
    initial: S;
    reduce: (state: S, action: A, id: string) => S;
    presence?: (value: unknown, source: string) => void;
    early?: boolean;
    /** Names this reducer and its state. A server with the same name can send the state instead of a long history.
     * A state saved here under another name is dropped and read again. Edits waiting to be sent are kept. */
    schema?: string;
    /** Turns the state the server sent into the one this reducer uses. Without it, the state is used as it came. */
    unpack?: (state: unknown) => S;
    /** Ask the server who is in the room and for the live values it shows there. */
    stage?: boolean;
};
export type People = {
    connections: number;
    users: number;
    joined: number;
    left: number;
};
/** Not stored anywhere. `people` is undefined while disconnected. */
export type Stage = {
    people?: People;
    values: Record<string, unknown>;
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
    /** Who is here and what the server is showing. React apps can use `useStage`. */
    stage: {
        subscribe(listener: () => void): () => void;
        getSnapshot: () => Stage;
    };
    live(value: unknown): boolean;
    /** A piece that the state left behind on the server. It never changes, so the browser may keep it. */
    part(name: string): Promise<unknown>;
    pause(): void;
    resume(): void;
    stop(): void;
};
