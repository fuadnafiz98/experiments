import type { Metadata } from "next";
import { ButtonDefs } from "@workspace/ui/components/button";
import "./globals.css";

export const metadata: Metadata = {
  title: "Page Index Playground",
  description: "Compare PageIndex tree retrieval and vector search on a multi-document benchmark.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}<ButtonDefs /></body></html>;
}
