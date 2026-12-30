import { useEffect, useRef, useState } from "react"
import { Card, CardDescription, CardHeader, CardTitle } from "@workspace/ui/components/card"
import type { SceneInfo } from "../scenes/catalog"
import { PAGES, pathOf } from "../scenes/pages"
import { loadClip, mayPlay } from "./clip"

const WAIT = 80

type Props = { scene: SceneInfo; early: boolean; playing: boolean; onPlay: (id: string | null) => void }

/** A link to a scene. Its picture turns into a short clip while the card plays. */
export function Preview({ scene, early, playing, onPlay }: Props) {
  const [source, setSource] = useState<string>()
  const [moving, setMoving] = useState(false)
  const video = useRef<HTMLVideoElement>(null)
  const timer = useRef(0)

  useEffect(() => {
    if (!playing || !mayPlay()) return
    let current = true
    loadClip(scene.id).then((address) => { if (current) setSource(address) }, () => {})
    return () => { current = false }
  }, [playing, scene.id])

  useEffect(() => {
    const element = video.current
    if (!element || !source) return
    if (playing) void element.play().catch(() => {})
    else {
      element.pause()
      setMoving(false)
    }
  }, [playing, source])

  useEffect(() => () => clearTimeout(timer.current), [])
  const enter = () => {
    clearTimeout(timer.current)
    timer.current = window.setTimeout(() => onPlay(scene.id), WAIT)
  }
  const leave = () => {
    clearTimeout(timer.current)
    onPlay(null)
  }
  const picture = "absolute inset-0 size-full object-cover"
  return (
    <a
      href={pathOf(scene.id)}
      data-scene={scene.id}
      className="group/preview block h-full rounded-xl outline-none focus-visible:ring-2 focus-visible:ring-ring/25"
      onPointerEnter={(event) => event.pointerType === "mouse" && enter()}
      onPointerLeave={(event) => event.pointerType === "mouse" && leave()}
      onFocus={(event) => event.currentTarget.matches(":focus-visible") && enter()}
      onBlur={leave}
    >
      <Card size="sm" className="h-full pt-0 group-hover/preview:bg-muted group-focus-visible/preview:ring-ring">
        <div className="relative aspect-4/3 overflow-hidden bg-background">
          <img src={`/clips/${scene.id}.webp`} alt="" width={640} height={480} loading={early ? "eager" : "lazy"} decoding="async" className={picture} />
          {source && (
            <video
              ref={video}
              src={source}
              muted
              loop
              playsInline
              preload="auto"
              aria-hidden
              tabIndex={-1}
              onTimeUpdate={() => playing && setMoving(true)}
              className={`${picture} transition-opacity duration-200 ease-out ${moving ? "opacity-100" : "opacity-0"}`}
            />
          )}
        </div>
        <CardHeader>
          <CardTitle>{scene.name}</CardTitle>
          <CardDescription className="text-pretty">{PAGES[scene.id].title}</CardDescription>
        </CardHeader>
      </Card>
    </a>
  )
}
