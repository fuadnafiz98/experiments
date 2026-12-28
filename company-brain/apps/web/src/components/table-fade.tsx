import * as React from "react"

export function TableFade({ children }: { children: React.ReactNode }) {
  const ref = React.useRef<HTMLDivElement>(null)
  const [more, setMore] = React.useState(false)

  React.useEffect(() => {
    const scroller = ref.current?.querySelector<HTMLElement>('[data-slot="table-container"]')
    if (!scroller) return
    const update = () => setMore(scroller.scrollLeft + scroller.clientWidth < scroller.scrollWidth - 2)
    update()
    scroller.addEventListener("scroll", update, { passive: true })
    const observer = new ResizeObserver(update)
    observer.observe(scroller)
    if (scroller.firstElementChild) observer.observe(scroller.firstElementChild)
    return () => {
      scroller.removeEventListener("scroll", update)
      observer.disconnect()
    }
  }, [])

  return (
    <div ref={ref} data-more={more || undefined} className="min-w-0 data-more:mask-r-from-[calc(100%-4rem)]">
      {children}
    </div>
  )
}
