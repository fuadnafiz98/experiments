import { useEffect, useRef } from "react"
import { listen } from "../main"

/** Names and measurements that follow points of the scene. */
export function Labels() {
  const holder = useRef<HTMLDivElement>(null)
  useEffect(() => listen((report) => {
    if (report.type !== "labels" || !holder.current) return
    ;[...holder.current.children].forEach((element, i) => {
      const item = element as HTMLElement
      const label = report.labels[i]
      item.style.visibility = label ? "visible" : "hidden"
      if (!label) return
      if (item.textContent !== label.text) item.textContent = label.text
      item.style.transform = `translate(${label.x * innerWidth}px, ${label.y * innerHeight}px) translate(-50%, -50%)`
    })
  }), [])
  return (
    <div ref={holder} aria-hidden className="pointer-events-none fixed inset-0 overflow-hidden font-mono text-xs">
      {Array.from({ length: 10 }, (_, i) => (
        <span key={i} className="invisible absolute top-0 left-0 max-w-[92vw] rounded-md bg-popover/80 px-1.5 py-0.5 text-center whitespace-pre-line text-popover-foreground" />
      ))}
    </div>
  )
}
