import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ButtonDefs } from "@workspace/ui/components/button";
import { Toaster } from "@workspace/ui/components/toast";
import { TooltipProvider } from "@workspace/ui/components/tooltip";
import { App } from "./App";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TooltipProvider>
      <App />
      <Toaster />
      <ButtonDefs />
    </TooltipProvider>
  </StrictMode>,
);
