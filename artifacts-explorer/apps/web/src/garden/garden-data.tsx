import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { artifactsTags, useInvalidateArtifacts } from "@cloudflare/artifacts/react";
import type { HealthReport } from "../../shared/garden/health";
import type { MemoryIndex, MemoryReport, SearchHit, STRATEGIES } from "../../shared/garden/memory";
import type { GardenNamespace } from "../../shared/garden/users";
import { recordRequest } from "../lib/request-log";

export const GARDEN_BASE_URL = "/api/garden/artifacts";

export interface GardenSession {
  enabled: boolean;
  user: { id: string; name: string; summary: string; namespaces: GardenNamespace[]; grants: Array<{ namespace: string; repo: string; access: "read" | "write" }> } | null;
  users: Array<{ id: string; name: string; summary: string }>;
  namespaces: GardenNamespace[];
  claude: boolean;
  strategies: typeof STRATEGIES;
}

export interface ActivityEntry {
  seq: number;
  at: string;
  kind: "token.minted" | "token.revoked" | "job" | "push" | "denied" | "fork" | "experiment" | "seed";
  namespace: string;
  repo: string;
  user: string | null;
  summary: string;
  detail: Record<string, unknown>;
}

export interface Workspace {
  namespace: string;
  repo: string;
}

export interface IndexResponse {
  head: string;
  index: MemoryIndex;
  report: MemoryReport;
  builtAt: string;
}

export interface HealthResponse {
  head: string;
  health: HealthReport;
}

export interface ScoreResponse {
  head: string;
  report: MemoryReport;
  diff: { filesChanged: number; additions: number; deletions: number };
}

export interface SearchResponse {
  head: string;
  hits: SearchHit[];
}

export class GardenError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Calls a Memory Garden endpoint and records it in the request log. */
export async function gardenFetch<T>(path: string, init?: RequestInit & { body?: string }): Promise<T> {
  const started = performance.now();
  const method = init?.method ?? "GET";
  let response: Response;
  try {
    response = await fetch(path, { ...init, headers: { "content-type": "application/json", ...init?.headers } });
  } catch (error) {
    recordRequest({ source: "Worker", method, path, status: null, durationMs: performance.now() - started, message: String(error) });
    throw error;
  }
  const text = await response.text();
  const body = text ? (JSON.parse(text) as unknown) : null;
  const message =
    (body as { error?: string } | null)?.error ?? (body as { errors?: Array<{ message: string }> } | null)?.errors?.[0]?.message ?? response.statusText;
  recordRequest({ source: "Worker", method, path, status: response.status, durationMs: performance.now() - started, message: response.ok ? undefined : message });
  if (!response.ok) throw new GardenError(response.status, message);
  return body as T;
}

export function postAction<T>(workspace: Workspace, action: string, body: Record<string, unknown> = {}): Promise<T> {
  return gardenFetch<T>(`/api/garden/repos/${workspace.namespace}/${workspace.repo}/${action}`, { method: "POST", body: JSON.stringify(body) });
}

/* ------------------------------------------------------------------------ */
/* Session                                                                   */
/* ------------------------------------------------------------------------ */

export function useGardenSession() {
  const [session, setSession] = useState<GardenSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    try {
      setSession(await gardenFetch<GardenSession>("/api/garden/session"));
      setError(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }, []);
  useEffect(() => void refresh(), [refresh]);
  const signIn = useCallback(
    async (user: string | null) => {
      await gardenFetch("/api/garden/session", user ? { method: "POST", body: JSON.stringify({ user }) } : { method: "DELETE" });
      await refresh();
    },
    [refresh],
  );
  return { session, error, signIn };
}

/* ------------------------------------------------------------------------ */
/* Activity and live updates                                                 */
/* ------------------------------------------------------------------------ */

interface LiveState {
  entries: ActivityEntry[];
  /** Bumped whenever something wrote to a repository; panels that call Memory Garden endpoints refetch on it. */
  version: number;
  pushEvents: number;
  lastPush: ActivityEntry | null;
  /** A write finished but no push event arrived within ten seconds. */
  pushEventsMissing: boolean;
  /** Called after a write from this page: refreshes every view of the repository at once. */
  afterWrite: (workspace: Workspace) => void;
}

const LiveContext = createContext<LiveState | null>(null);

export function useLive(): LiveState {
  const value = useContext(LiveContext);
  if (!value) throw new Error("useLive needs <LiveUpdates>");
  return value;
}

/**
 * Polls the activity log every two seconds. Push events come from the
 * PushListener Workflow, which Artifacts starts on every push; each one
 * invalidates `artifactsTags.repo(ns, repo)` so every SDK hook re-reads.
 */
export function LiveUpdates({ signedIn, children }: { signedIn: boolean; children: ReactNode }) {
  const invalidate = useInvalidateArtifacts();
  const [entries, setEntries] = useState<ActivityEntry[]>([]);
  const [version, setVersion] = useState(0);
  const [pushEventsMissing, setPushEventsMissing] = useState(false);
  const lastSeq = useRef(0);
  const waiting = useRef<number | null>(null);

  const refreshRepo = useCallback(
    (namespace: string, repo: string) => {
      invalidate({ tags: [artifactsTags.repo(namespace, repo), artifactsTags.reposAcross, artifactsTags.repos(namespace)] });
      setVersion((value) => value + 1);
    },
    [invalidate],
  );

  useEffect(() => {
    lastSeq.current = 0;
    setEntries([]);
    if (!signedIn) return;
    let stopped = false;
    const poll = async () => {
      try {
        const { entries: fresh } = await fetch(`/api/garden/activity?after=${lastSeq.current}`).then((response) =>
          response.ok ? (response.json() as Promise<{ entries: ActivityEntry[] }>) : { entries: [] },
        );
        if (stopped || !fresh.length) return;
        const first = lastSeq.current === 0;
        lastSeq.current = fresh.at(-1)!.seq;
        setEntries((current) => [...current, ...fresh].slice(-400));
        if (first) return;
        const pushed = new Set(fresh.filter((entry) => entry.kind === "push").map((entry) => `${entry.namespace}/${entry.repo}`));
        for (const key of pushed) {
          const [namespace, repo] = key.split("/") as [string, string];
          refreshRepo(namespace, repo);
        }
        if (pushed.size && waiting.current) {
          window.clearTimeout(waiting.current);
          waiting.current = null;
          setPushEventsMissing(false);
        }
      } catch {
        // The next poll tries again.
      }
    };
    void poll();
    const timer = window.setInterval(poll, 2000);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [signedIn, refreshRepo]);

  const afterWrite = useCallback(
    (workspace: Workspace) => {
      refreshRepo(workspace.namespace, workspace.repo);
      if (waiting.current) window.clearTimeout(waiting.current);
      waiting.current = window.setTimeout(() => setPushEventsMissing(true), 10_000);
    },
    [refreshRepo],
  );

  const pushes = entries.filter((entry) => entry.kind === "push");
  return (
    <LiveContext.Provider value={{ entries, version, pushEvents: pushes.length, lastPush: pushes.at(-1) ?? null, pushEventsMissing, afterWrite }}>
      {children}
    </LiveContext.Provider>
  );
}

/** Fetches a Memory Garden endpoint, again whenever `version` changes. */
export function useGardenQuery<T>(path: string | null) {
  const { version } = useLive();
  const [state, setState] = useState<{ data: T | undefined; error: GardenError | null; loading: boolean }>({ data: undefined, error: null, loading: Boolean(path) });
  useEffect(() => {
    if (!path) return;
    let cancelled = false;
    setState((current) => ({ ...current, loading: true }));
    gardenFetch<T>(path)
      .then((data) => !cancelled && setState({ data, error: null, loading: false }))
      .catch((error: unknown) => !cancelled && setState({ data: undefined, error: error instanceof GardenError ? error : new GardenError(0, String(error)), loading: false }));
    return () => {
      cancelled = true;
    };
  }, [path, version]);
  return state;
}

export function shortHash(hash: string | undefined): string {
  return hash ? hash.slice(0, 7) : "";
}

export function subjectOf(message: string): string {
  return message.split("\n")[0] ?? "";
}

export function formatDate(value: string): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toISOString().slice(0, 10);
}
