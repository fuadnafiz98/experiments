"use client";

import { useCallback, useEffect, useState } from "react";

export type Model = { id: string; label: string; provider: "offline" | "openrouter" | "ollama" };
export type MountState = { driverReady: boolean; mounted: boolean; scale: number | null; starting: boolean; error: string; path: string };

export function useHealth() {
  const [mount, setMount] = useState<MountState>();
  const [models, setModels] = useState<Model[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const response = await fetch("/api/health", { cache: "no-store" });
      const data = await response.json() as { mount: MountState; models: Model[] };
      setMount(data.mount);
      setModels(data.models);
    } catch {
      setError("Could not reach the playground server.");
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const mountCatalog = useCallback(async (scale: number) => {
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/mount", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ scale }) });
      const data = await response.json() as { mount: MountState; error?: string };
      setMount(data.mount);
      if (!response.ok) setError(data.error ?? "Could not mount the catalog.");
    } catch {
      setError("Could not mount the catalog.");
    } finally {
      setBusy(false);
    }
  }, []);

  return { mount, models, error, busy, refresh, mountCatalog };
}
