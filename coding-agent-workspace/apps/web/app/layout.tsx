import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import "./style.css";

export const metadata: Metadata = {
  title: "Coding Agent Workspace",
  description: "A coding workspace with verifiable workload identity.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}</body></html>;
}
