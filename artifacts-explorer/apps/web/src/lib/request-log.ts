import { useSyncExternalStore } from "react";

export interface LoggedRequest {
  id: number;
  source: "Browser mock" | "Worker";
  method: string;
  path: string;
  /** HTTP status, or `null` when the request failed before an answer (aborted or offline). */
  status: number | null;
  message?: string;
  durationMs: number;
  at: number;
}

const MAX_ENTRIES = 200;
let entries: readonly LoggedRequest[] = [];
let nextId = 1;
const listeners = new Set<() => void>();

function emit() {
  for (const listener of listeners) listener();
}

export function recordRequest(entry: Omit<LoggedRequest, "id" | "at">) {
  entries = [{ ...entry, id: nextId++, at: Date.now() }, ...entries].slice(0, MAX_ENTRIES);
  emit();
}

export function clearRequests() {
  entries = [];
  emit();
}

export function useRequestLog(): readonly LoggedRequest[] {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => entries,
  );
}

/** The message in an Artifacts envelope (`{ errors: [{ message }] }`), if any. */
async function envelopeMessage(response: Response): Promise<string | undefined> {
  if (response.ok || !response.headers.get("content-type")?.includes("json")) return undefined;
  const body = (await response.clone().json().catch(() => null)) as { errors?: Array<{ message?: string }> } | null;
  return body?.errors?.[0]?.message;
}

/** A `fetch` for the SDK's proxy client that records each request it sends. */
export const loggingFetch: typeof fetch = async (input, init) => {
  const request = new Request(input, init);
  const url = new URL(request.url);
  const started = performance.now();
  try {
    const response = await fetch(request);
    recordRequest({
      source: "Worker",
      method: request.method,
      path: `${url.pathname}${url.search}`,
      status: response.status,
      message: await envelopeMessage(response),
      durationMs: performance.now() - started,
    });
    return response;
  } catch (error) {
    recordRequest({
      source: "Worker",
      method: request.method,
      path: `${url.pathname}${url.search}`,
      status: null,
      message: error instanceof Error ? error.message : String(error),
      durationMs: performance.now() - started,
    });
    throw error;
  }
};
