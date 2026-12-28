"use client";

import { Badge } from "@workspace/ui/components/badge";
import type { AgentAnswer } from "../../lib/contract";
import { useWorkspace } from "../workspace-provider";

/** Says whether a model is writing the answers. The name of the model is only known once it has answered. */
export function AgentMode({ answer }: { answer: AgentAnswer | undefined }) {
  const { session } = useWorkspace();
  const mode = answer?.mode ?? session?.mode;
  if (!mode) return null;
  if (mode === "demo") return <Badge variant="secondary" title="Answers follow scripted rules. Set OPENROUTER_API_KEY or SHOAL_CHAT_URL to use a model.">Demo mode, no model</Badge>;
  return <Badge variant="secondary" className="max-w-56"><span className="truncate">{answer?.model ? `Live, ${answer.model}` : "Live mode"}</span></Badge>;
}
