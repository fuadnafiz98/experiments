import type { Metadata } from "next";
import { ButtonDefs } from "@workspace/ui/components/button";
import "./globals.css";

export const metadata: Metadata = {
  title: "Freehand Playground",
  description: "Run Microsoft's Freehand harness on a sample Python project and inspect its commands, output, and changes.",
};

export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body>{children}<ButtonDefs /></body></html>;
}
