import * as React from "react"

import { api, setActingPerson, useActingPerson, type Dataset, type Person, type Status } from "@/lib/api"

type BrainState = {
  status?: Status
  people: Person[]
  datasets: Dataset[]
  me?: Person
  refresh: () => void
}

const BrainContext = React.createContext<BrainState>({ people: [], datasets: [], refresh: () => {} })

export function BrainProvider({ children }: { children: React.ReactNode }) {
  const person = useActingPerson()
  const [status, setStatus] = React.useState<Status>()
  const [people, setPeople] = React.useState<Person[]>([])
  const [datasets, setDatasets] = React.useState<Dataset[]>([])
  const [tick, setTick] = React.useState(0)

  React.useEffect(() => {
    let live = true
    const load = async () => {
      try {
        const s = await api<Status>("/api/status")
        if (!live) return
        setStatus(s)
        if (s.ready) {
          const p = await api<Person[]>("/api/people")
          if (!live) return
          setPeople(p)
          if (p.length && !p.some((x) => x.id === person)) {
            setActingPerson((p.find((x) => x.id !== "admin") ?? p[0]).id)
            return
          }
          const d = await api<Dataset[]>("/api/datasets")
          if (!live) return
          setDatasets(d)
        } else {
          setPeople([])
          setDatasets([])
        }
      } catch {
        if (live) setStatus(undefined)
      }
    }
    load()
    const timer = window.setInterval(load, 15000)
    return () => {
      live = false
      window.clearInterval(timer)
    }
  }, [person, tick])

  const refresh = React.useCallback(() => setTick((t) => t + 1), [])
  const me = people.find((p) => p.id === person)
  return <BrainContext.Provider value={{ status, people, datasets, me, refresh }}>{children}</BrainContext.Provider>
}

export function useBrain() {
  return React.useContext(BrainContext)
}
