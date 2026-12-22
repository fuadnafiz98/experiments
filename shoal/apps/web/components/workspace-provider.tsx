"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { getSession, type Session } from "../lib/api";
import type { Channel, Id, Person } from "../lib/contract";
import { useResource } from "./use-resource";

const VIEWER_KEY = "shoal.viewer";

interface Workspace {
  session: Session | undefined;
  error: string | undefined;
  reload: () => void;
  setViewer: (id: Id) => void;
  person: (id: Id | null) => Person | undefined;
  channel: (id: Id) => Channel | undefined;
}

const WorkspaceContext = createContext<Workspace | null>(null);

export function WorkspaceProvider({ children }: { children: React.ReactNode }) {
  // undefined until the browser has read the saved choice, then null when there is none.
  const [viewerId, setViewerId] = useState<Id | null>();
  useEffect(() => setViewerId(window.localStorage.getItem(VIEWER_KEY)), []);

  const { data, previous, error, reload } = useResource(viewerId === undefined ? null : `viewer:${viewerId}`, (signal) => getSession(viewerId ?? null, signal));
  const session = data ?? (error ? undefined : previous);

  const setViewer = useCallback((id: Id) => {
    window.localStorage.setItem(VIEWER_KEY, id);
    setViewerId(id);
  }, []);

  const value = useMemo<Workspace>(() => {
    const people = new Map(session?.people.map((person) => [person.id, person]));
    const channels = new Map(session?.channels.map((channel) => [channel.id, channel]));
    return {
      session, error, reload, setViewer,
      person: (id) => id === null ? undefined : people.get(id),
      channel: (id) => channels.get(id),
    };
  }, [session, error, reload, setViewer]);

  return <WorkspaceContext value={value}>{children}</WorkspaceContext>;
}

export function useWorkspace(): Workspace {
  const workspace = useContext(WorkspaceContext);
  if (!workspace) throw new Error("useWorkspace must be used inside WorkspaceProvider.");
  return workspace;
}
