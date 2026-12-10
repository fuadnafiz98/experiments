import * as React from "react"

import { withDataSet } from "@/lib/data-switch"

/*
  The History API router from the design system's docs app: a handful of routes don't need a
  library. navigate() pushes a URL and tells every subscriber; Link turns plain left clicks into
  navigate() calls and leaves modified clicks (new tab, etc.) to the browser.
*/
type Location = { pathname: string; search: string }

const listeners = new Set<() => void>()
let current: Location = read()

function read(): Location {
  return { pathname: window.location.pathname, search: window.location.search }
}

function emit() {
  current = read()
  listeners.forEach((listener) => listener())
}

window.addEventListener("popstate", emit)

function subscribe(listener: () => void) {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

export function useLocation() {
  return React.useSyncExternalStore(subscribe, () => current)
}

export function useSearchParam(name: string) {
  const { search } = useLocation()
  return new URLSearchParams(search).get(name)
}

export function navigate(to: string) {
  const url = withDataSet(new URL(to, window.location.href))
  if (url.pathname + url.search === window.location.pathname + window.location.search) {
    emit()
    return
  }
  window.history.pushState(null, "", url.pathname + url.search + url.hash)
  emit()
  document.getElementById("page")?.scrollTo({ top: 0 })
}

export function Link({ href, onClick, ...props }: React.ComponentProps<"a"> & { href: string }) {
  return (
    <a
      href={href}
      onClick={(event) => {
        onClick?.(event)
        if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
          return
        }
        event.preventDefault()
        navigate(href)
      }}
      {...props}
    />
  )
}
