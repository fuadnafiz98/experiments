import { useState } from "react"
import { Button } from "@workspace/ui/components/button"
import { Drawer, DrawerContent, DrawerHeader, DrawerTitle, DrawerTrigger } from "@workspace/ui/components/drawer"
import { ChevronDownIcon, ChevronLeftIcon, ChevronRightIcon } from "@workspace/ui/components/icons"
import { command } from "../main"
import { SCENES } from "../scenes/catalog"
import { EXPLORE, pathOf } from "../scenes/pages"

const previews = import.meta.glob<string>("../previews/*.webp", { eager: true, query: "?url", import: "default" })

/** Steps through the scenes, or opens a gallery with a picture of each one. */
export function Gallery({ scene, onChoose }: { scene: string; onChoose: (id: string) => void }) {
  const [open, setOpen] = useState(false)
  const change = (next: boolean) => {
    setOpen(next)
    command({ type: "rest", resting: next })
  }
  const at = SCENES.findIndex((item) => item.id === scene)
  const step = (by: number) => onChoose(SCENES[(at + by + SCENES.length) % SCENES.length].id)
  return (
    <nav aria-label="Scenes" className="flex items-center">
      <Button variant="ghost" size="icon" aria-label="Previous scene" onClick={() => step(-1)}><ChevronLeftIcon /></Button>
      <Drawer open={open} onOpenChange={change} showSwipeHandle>
        <DrawerTrigger render={<Button variant="ghost" className="min-w-26" />}>
          {SCENES[at].name}
          <ChevronDownIcon data-icon="inline-end" />
        </DrawerTrigger>
        <DrawerContent>
          <DrawerHeader className="mx-auto w-full max-w-6xl flex-row items-center justify-between">
            <DrawerTitle>Choose a scene</DrawerTitle>
            <Button variant="outline" nativeButton={false} render={<a href={pathOf(EXPLORE.id)} />}>Explore with previews</Button>
          </DrawerHeader>
          <ul className="mx-auto grid w-full max-w-6xl grid-cols-3 gap-1 overflow-y-auto p-3 pb-5 md:grid-cols-4 lg:grid-cols-6">
            {SCENES.map((item) => (
              <li key={item.id}>
                <Button
                  variant={item.id === scene ? "secondary" : "ghost"}
                  aria-current={item.id === scene ? "page" : undefined}
                  className="h-auto w-full flex-col gap-1.5 p-1.5"
                  onClick={() => { onChoose(item.id); change(false) }}
                >
                  <img src={previews[`../previews/${item.id}.webp`]} alt="" width={320} height={240} className="aspect-4/3 w-full rounded-lg object-cover" />
                  {item.name}
                </Button>
              </li>
            ))}
          </ul>
        </DrawerContent>
      </Drawer>
      <Button variant="ghost" size="icon" aria-label="Next scene" onClick={() => step(1)}><ChevronRightIcon /></Button>
    </nav>
  )
}
