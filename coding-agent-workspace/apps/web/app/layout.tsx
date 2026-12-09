import type { Metadata } from "next";
import { ButtonDefs } from "@workspace/ui/components/button";
import { TooltipProvider } from "@workspace/ui/components/tooltip";
import "@workspace/ui/globals.css";

export const metadata: Metadata = {
  title: "Coding Agent Workspace",
  description: "Inspect TypeScript files and review edits proposed by a coding agent.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <TooltipProvider>
          {children}
          <ButtonDefs />
        </TooltipProvider>
      </body>
    </html>
  );
}
