import { useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import { ToggleGroup, ToggleGroupItem } from "@workspace/ui/components/toggle-group"
import { SCENES } from "../scenes/catalog"
import { GROUPS } from "../scenes/groups"
import { Preview } from "./preview"
import "../style.css"

const ALL = "All"
const EARLY = 8
const sceneOf = (id: string) => SCENES.find((scene) => scene.id === id)!

/** Without a mouse, the card nearest to the middle of the screen plays. */
function usePlaying() {
  const [playing, setPlaying] = useState<string | null>(null)
  useEffect(() => {
    if (!matchMedia("(hover: none)").matches) return
    let timer = 0
    const choose = () => {
      const middle = innerHeight / 2
      let best: string | null = null
      let least = Infinity
      for (const card of document.querySelectorAll<HTMLElement>("[data-scene]")) {
        const { top, bottom } = card.getBoundingClientRect()
        const away = Math.abs((top + bottom) / 2 - middle)
        if (bottom > 0 && top < innerHeight && away < least - 1) [best, least] = [card.dataset.scene!, away]
      }
      setPlaying(best)
    }
    const later = () => {
      clearTimeout(timer)
      timer = window.setTimeout(choose, 180)
    }
    later()
    addEventListener("scroll", later, { passive: true })
    addEventListener("resize", later)
    addEventListener("click", later)
    return () => {
      clearTimeout(timer)
      removeEventListener("scroll", later)
      removeEventListener("resize", later)
      removeEventListener("click", later)
    }
  }, [])
  return [playing, setPlaying] as const
}

function Explore() {
  const [group, setGroup] = useState(ALL)
  const [playing, setPlaying] = usePlaying()
  const shown = GROUPS.filter(({ name }) => group === ALL || name === group)
  let place = 0
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-7xl flex-col gap-8 px-4 py-8 sm:px-6 sm:py-12">
      <header className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <h1 className="text-2xl font-semibold tracking-tight text-title">Explore all {SCENES.length} scenes</h1>
          <p className="max-w-prose text-base text-pretty text-muted-foreground sm:text-sm">Live 3D scenes you can pull, stir, heat and play with. They run in your browser.</p>
        </div>
        <ToggleGroup aria-label="Show scenes" variant="outline" spacing={1} className="flex-wrap" value={[group]} onValueChange={(next) => next[0] && setGroup(next[0])}>
          {[ALL, ...GROUPS.map(({ name }) => name)].map((name) => (
            <ToggleGroupItem key={name} value={name} className="aria-pressed:bg-primary aria-pressed:text-primary-foreground max-md:h-9">{name}</ToggleGroupItem>
          ))}
        </ToggleGroup>
      </header>
      {shown.map(({ name, ids }) => (
        <section key={name} aria-label={name} className="flex flex-col gap-3">
          <h2 className="text-lg font-semibold text-title">{name}</h2>
          <ul className="grid grid-cols-1 gap-3 min-[480px]:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            {ids.map((id) => <li key={id}><Preview scene={sceneOf(id)} early={place++ < EARLY} playing={playing === id} onPlay={setPlaying} /></li>)}
          </ul>
        </section>
      ))}
    </main>
  )
}

createRoot(document.getElementById("root")!).render(<Explore />)
