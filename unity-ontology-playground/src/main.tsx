import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import { Toaster } from "@workspace/ui/components/toast"
import { TooltipProvider } from "@workspace/ui/components/tooltip"
import { App } from "./app/App.tsx"
import { PlaygroundProvider } from "./app/context.tsx"
import "./styles.css"

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Toaster>
      <TooltipProvider>
        <PlaygroundProvider>
          <App />
        </PlaygroundProvider>
      </TooltipProvider>
    </Toaster>
  </StrictMode>,
)
