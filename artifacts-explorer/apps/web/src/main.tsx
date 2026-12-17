import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ButtonDefs } from "@workspace/ui/components/button";
import { Toaster } from "@workspace/ui/components/toast";
import { TooltipProvider } from "@workspace/ui/components/tooltip";
import { App } from "./App";
import { GardenApp } from "./garden/GardenApp";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TooltipProvider>
      {window.location.pathname.startsWith("/garden") ? <GardenApp /> : <App />}
      <Toaster />
      <ButtonDefs />
    </TooltipProvider>
  </StrictMode>,
);
