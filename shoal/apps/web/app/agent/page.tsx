import type { Metadata } from "next";
import { Suspense } from "react";
import { AgentView } from "../../components/agent/agent-view";

export const metadata: Metadata = { title: "Agent" };

export default function Page() {
  return <Suspense><AgentView /></Suspense>;
}
