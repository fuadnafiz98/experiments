"use client";

import { createContext, useContext, useEffect, useMemo } from "react";
import { getSession } from "../lib/api";
import type { Channel, Id, Person, Session } from "../lib/contract";
import { useResource } from "./use-resource";

const CHANGED_KEY = "shoal.session-changed";
/** Tells all other tabs that somebody signed in or out. Browsers announce a change of local storage to every other tab. */
export const announceSessionChange = () => window.localStorage.setItem(CHANGED_KEY, String(Date.now()));

interface Workspace {
  session: Session | undefined;
  error: string | undefined;
  reload: () => void;
  person: (id: Id | null) => Person | undefined;
  channel: (id: Id) => Channel | undefined;
}

const WorkspaceContext = createContext<Workspace | null>(null);

/**
 * Provides the session to the app, and reloads the page when the person changes.
 * All tabs share one cookie, so a page of the last person must not stay open in another tab or in the history.
 */
export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  const { data: session, error, reload } = useResource("session", getSession);

  useEffect(() => {
    const onStorage = (event: StorageEvent) => { if (event.key === CHANGED_KEY) window.location.reload(); };
    const onShow = (event: PageTransitionEvent) => { if (event.persisted) window.location.reload(); };
    window.addEventListener("storage", onStorage);
    window.addEventListener("pageshow", onShow);
    return () => { window.removeEventListener("storage", onStorage); window.removeEventListener("pageshow", onShow); };
  }, []);

  const value = useMemo<Workspace>(() => {
    const people = new Map(session?.people.map((person) => [person.id, person]));
    const channels = new Map(session?.channels.map((channel) => [channel.id, channel]));
    return {
      session, error, reload,
      person: (id) => id === null ? undefined : people.get(id),
      channel: (id) => channels.get(id),
    };
  }, [session, error, reload]);

  return <WorkspaceContext value={value}>{children}</WorkspaceContext>;
}

export function useWorkspace(): Workspace {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("useWorkspace must be used inside WorkspaceProvider.");
  return workspace;
}
