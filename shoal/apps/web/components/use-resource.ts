"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface Loaded<T> { key: string | null; owner?: string; data?: T; error?: string }

export const errorText = (error: unknown) => error instanceof Error ? error.message : "Something went wrong.";

/**
 * Loads data for a key. A new key cancels the previous request; a null key loads nothing.
 * `previous` is the last data loaded for the same owner, so one person's results never stay on screen for another.
 */
export function useResource<T>(key: string | null, load: (signal: AbortSignal) => Promise<T>, owner?: string) {
  const [loaded, setLoaded] = useState<Loaded<T>>({ key: null });
  const [attempt, setAttempt] = useState(0);
  const latest = useRef(load);
  useEffect(() => { latest.current = load; });

  useEffect(() => {
    if (key === null) return;
    const controller = new AbortController();
    latest.current(controller.signal).then(
      (data) => { if (!controller.signal.aborted) setLoaded({ key, owner, data }); },
      (error: unknown) => { if (!controller.signal.aborted) setLoaded({ key, error: errorText(error) }); },
    );
    return () => controller.abort();
  }, [key, owner, attempt]);

  /** Loads the same key again. Data stays on screen meanwhile; an error gives way to the loading state. */
  const reload = useCallback(() => {
    setLoaded((current) => current.error ? { key: null } : current);
    setAttempt((current) => current + 1);
  }, []);

  const current = key !== null && loaded.key === key;
  return {
    data: current ? loaded.data : undefined,
    previous: loaded.owner === owner ? loaded.data : undefined,
    error: current ? loaded.error : undefined,
    loading: key !== null && !current,
    reload,
  };
}

export function useDebounced<T>(value: T, delay: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return settled;
}
