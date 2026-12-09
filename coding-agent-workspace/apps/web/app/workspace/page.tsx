import type { Metadata } from "next";
import { CodingWorkspace, type Panel } from "./workspace";

export const metadata: Metadata = { title: "Workspace | Coding Agent Workspace" };

export default async function WorkspacePage({ searchParams }: {
  searchParams: Promise<{ panel?: string | string[] }>;
}) {
  const { panel } = await searchParams;
  const initialPanel: Panel = panel === "Files" || panel === "Changes" || panel === "Activity"
    ? panel
    : "Identity";
  return <CodingWorkspace initialPanel={initialPanel} />;
}
