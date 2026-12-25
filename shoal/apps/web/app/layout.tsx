import type { Metadata } from "next";
import { ButtonDefs } from "@workspace/ui/components/button";
import { TooltipProvider } from "@workspace/ui/components/tooltip";
import { AppShell } from "../components/app-shell";
import "@workspace/ui/globals.css";

export const metadata: Metadata = {
  title: { default: "Shoal", template: "%s | Shoal" },
  description: "Team chat with workspace search and a company memory agent.",
};

// Runs before the first paint so a dark system theme never flashes light. The design system switches on the .dark class.
const followSystemTheme = `(() => {
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const apply = () => document.documentElement.classList.toggle("dark", dark.matches);
  apply();
  dark.addEventListener("change", apply);
})()`;

export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head><script dangerouslySetInnerHTML={{ __html: followSystemTheme }} /></head>
      <body>
        <TooltipProvider>
          <AppShell>{children}</AppShell>
          <ButtonDefs />
        </TooltipProvider>
      </body>
    </html>
  );
}
