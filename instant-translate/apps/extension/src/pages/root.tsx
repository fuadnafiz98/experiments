import "@workspace/ui/globals.css"
import { StrictMode, type ReactNode } from "react"
import { createRoot } from "react-dom/client"
import { ButtonDefs } from "@workspace/ui/components/button"
import { Toaster } from "@workspace/ui/components/toast"
import { TooltipProvider } from "@workspace/ui/components/tooltip"

/** Follows the system colour scheme. Extension pages can't run inline scripts, so this runs before the first render. */
function applyTheme(): void {
  const query = matchMedia("(prefers-color-scheme: dark)")
  const update = () => {
    document.documentElement.classList.toggle("dark", query.matches)
    document.documentElement.classList.toggle("light", !query.matches)
  }
  update()
  query.addEventListener("change", update)
}

export function mount(app: ReactNode): void {
  applyTheme()
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <TooltipProvider>
        {app}
        <Toaster />
        <ButtonDefs />
      </TooltipProvider>
    </StrictMode>,
  )
}
