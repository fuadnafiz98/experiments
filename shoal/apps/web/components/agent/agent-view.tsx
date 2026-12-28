"use client";

import { PageHeader } from "../page-header";
import { AgentChat } from "./agent-chat";

export function AgentView() {
  return (
    <>
      <PageHeader title="Agent" description="Answers from the company's own conversations" />
      <AgentChat />
    </>
  );
}
