import type { Metadata } from "next";
import { ButtonDefs } from "@workspace/ui/components/button";
import "./globals.css";

export const metadata: Metadata = {
  title: "mcpfs Playground",
  description: "Mount about 2,000 MCP tools as a filesystem with mcpfs and compare an agent's context use with MCP gateways.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}<ButtonDefs /></body></html>;
}
