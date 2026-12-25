"use client";

import { useRouter } from "next/navigation";
import { Button } from "@workspace/ui/components/button";
import { ArrowRightIcon } from "@workspace/ui/components/icons";
import { startConversation } from "../agent/conversation";
import { useWorkspace } from "../workspace-provider";

/** Returns a function that opens the agent with a text that somebody already typed somewhere else. */
export function useAskAgent(): (question: string) => void {
  const router = useRouter();
  const { session } = useWorkspace();
  return (question) => {
    if (!session) return;
    startConversation(session.viewer.id, question);
    router.push("/agent");
  };
}

export function AskAgentButton({ question }: { question: string }) {
  const ask = useAskAgent();
  return <Button variant="outline" size="sm" onClick={() => ask(question)}>Ask the agent<ArrowRightIcon /></Button>;
}
