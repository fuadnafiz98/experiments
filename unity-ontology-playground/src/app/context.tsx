import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react"
import { toast } from "@workspace/ui/components/toast"
import { initialState, type Result } from "../engine/store.ts"
import type { Persona, State } from "../engine/types.ts"
import { worlds } from "../worlds/index.ts"

export type View = "overview" | "domains" | "pages" | "knowledge" | "search" | "access" | "rdf" | "mcp" | "agent" | "catalog"

interface Playground {
  state: State
  persona: Persona
  personas: Persona[]
  setPersona: (id: string) => void
  setWorld: (id: string) => void
  reset: () => void
  /** Applies a store result: keeps its state and reports its message or error. */
  apply: (result: Result) => boolean
  update: (fn: (s: State) => State) => void
  view: View
  go: (view: View, focus?: string) => void
  focus?: string
}

const Ctx = createContext<Playground | null>(null)

export function PlaygroundProvider({ children }: { children: ReactNode }) {
  const [worldId, setWorldId] = useState(() => new URLSearchParams(location.search).get("world") ?? worlds[0].id)
  const world = worlds.find((w) => w.id === worldId) ?? worlds[0]
  const [state, setState] = useState<State>(() => initialState(world))
  const [personaId, setPersonaId] = useState("admin")
  const [view, setView] = useState<View>(() => (new URLSearchParams(location.search).get("view") as View) ?? "overview")
  const [focus, setFocus] = useState<string>()

  const setWorld = useCallback((id: string) => {
    const next = worlds.find((w) => w.id === id) ?? worlds[0]
    setWorldId(next.id)
    setState(initialState(next))
    setFocus(undefined)
    const url = new URL(location.href)
    url.searchParams.set("world", next.id)
    history.replaceState(null, "", url)
  }, [])

  const apply = useCallback((result: Result) => {
    setState(result.state)
    if (result.error) toast.add({ title: "Refused", description: result.error, type: "error" })
    else if (result.message) toast.add({ title: result.message, type: "success" })
    return !result.error
  }, [])

  const go = useCallback((next: View, f?: string) => {
    setView(next)
    setFocus(f)
    const url = new URL(location.href)
    url.searchParams.set("view", next)
    history.replaceState(null, "", url)
    window.scrollTo({ top: 0 })
  }, [])

  const value = useMemo<Playground>(
    () => ({
      state,
      persona: state.world.personas.find((p) => p.id === personaId) ?? state.world.personas[0],
      personas: state.world.personas,
      setPersona: setPersonaId,
      setWorld,
      reset: () => setState(initialState(state.world)),
      apply,
      update: (fn) => setState(fn),
      view,
      go,
      focus,
    }),
    [state, personaId, setWorld, apply, view, go, focus],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function usePlayground(): Playground {
  const ctx = useContext(Ctx)
  if (!ctx) throw new Error("usePlayground needs PlaygroundProvider")
  return ctx
}
