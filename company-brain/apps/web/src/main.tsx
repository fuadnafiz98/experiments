import { StrictMode } from "react"
import { createRoot } from "react-dom/client"

import "@workspace/ui/globals.css"
import { ButtonDefs } from "@workspace/ui/components/button"
import { Toaster } from "@workspace/ui/components/toast"
import { TooltipProvider } from "@workspace/ui/components/tooltip"

import { App } from "./App.tsx"
import { ThemeProvider } from "@/components/theme-provider.tsx"
import { BrainProvider } from "@/lib/brain"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <TooltipProvider>
        <BrainProvider>
          <App />
        </BrainProvider>
        <Toaster />
        <ButtonDefs />
      </TooltipProvider>
    </ThemeProvider>
  </StrictMode>
)
