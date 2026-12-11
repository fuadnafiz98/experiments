import { useCallback, useEffect, useState } from "react"
import { getSettings, onSettingsChanged, updateSettings, type Settings } from "../shared/settings"

export function useSettings(): [Settings | null, (patch: Partial<Settings>) => Promise<void>] {
  const [settings, setSettings] = useState<Settings | null>(null)
  useEffect(() => {
    void getSettings().then(setSettings)
    return onSettingsChanged(setSettings)
  }, [])
  const update = useCallback(async (patch: Partial<Settings>) => {
    setSettings((current) => (current ? { ...current, ...patch } : current))
    await updateSettings(patch)
  }, [])
  return [settings, update]
}
