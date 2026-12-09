import type { Metadata } from "next";
import { CodingWorkspace } from "./workspace";

export const metadata: Metadata = { title: "Workspace | WAG Coding Workspace" };

export default function WorkspacePage() {
  return <CodingWorkspace />;
}
