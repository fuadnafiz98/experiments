import { useCallback, useEffect, useState } from "react";

export interface FixtureUser {
  id: string;
  name: string;
  role: string;
  repos: readonly string[];
}

export interface SessionInfo {
  live: {
    configured: boolean;
    namespace: string;
    viewer: { id: string; repos: readonly string[] | "*" } | null;
  };
  fixture: {
    namespace: string;
    viewer: FixtureUser | null;
    users: readonly FixtureUser[];
  };
}

export function useSession() {
  const [session, setSession] = useState<SessionInfo | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/session", { headers: { accept: "application/json" } });
      if (!response.ok) throw new Error(`Session check answered ${response.status}`);
      setSession((await response.json()) as SessionInfo);
      setError(null);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : String(cause));
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const signIn = useCallback(
    async (user: string | null) => {
      await fetch("/api/fixture/session", {
        method: user ? "POST" : "DELETE",
        headers: { "content-type": "application/json" },
        body: user ? JSON.stringify({ user }) : undefined,
      });
      await refresh();
    },
    [refresh],
  );

  return { session, error, refresh, signIn };
}
