import * as React from "react"

import { SidebarInset, SidebarProvider } from "@workspace/ui/components/sidebar"

import { AppSidebar } from "@/components/app-sidebar"
import { DataSwitch } from "@/components/data-switch"
import { useTheme } from "@/components/theme-provider"
import { useLocation } from "@/lib/router"
import { AccessPage } from "@/pages/access"
import { AskPage } from "@/pages/ask"
import { ComparePage } from "@/pages/compare"
import { ExpertsPage } from "@/pages/experts"
import { GraphPage } from "@/pages/graph"
import { HomePage } from "@/pages/home"
import { OntologyPage } from "@/pages/ontology"
import { SearchPage } from "@/pages/search"
import { SourcesPage } from "@/pages/sources"
import { TimelinePage } from "@/pages/timeline"

const pages: Record<string, React.ComponentType> = {
  "/": HomePage,
  "/ask": AskPage,
  "/experts": ExpertsPage,
  "/compare": ComparePage,
  "/graph": GraphPage,
  "/timeline": TimelinePage,
  "/search": SearchPage,
  "/sources": SourcesPage,
  "/ontology": OntologyPage,
  "/access": AccessPage,
}

/* The shell from the design system's docs app: inset sidebar and a clipped, scrolling page. */
export function App() {
  const { theme } = useTheme()
  const { pathname } = useLocation()
  const Current = pages[pathname] ?? HomePage
  return (
    <SidebarProvider className="isolate h-svh">
      <div key={theme} aria-hidden className="pointer-events-none fixed inset-x-0 -top-[7px] h-3 bg-sidebar" />
      <AppSidebar />
      <SidebarInset className="md:peer-data-[variant=inset]:rounded-lg md:peer-data-[variant=inset]:shadow-none md:peer-data-[variant=inset]:ring-1 md:peer-data-[variant=inset]:ring-border/70">
        <div className="corner-round flex min-h-0 flex-1 flex-col overflow-hidden rounded-[inherit]">
          <Current />
        </div>
      </SidebarInset>
      {import.meta.env.DEV && <DataSwitch />}
    </SidebarProvider>
  )
}
