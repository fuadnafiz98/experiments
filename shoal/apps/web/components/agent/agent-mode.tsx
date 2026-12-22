"use client";

import { Badge } from "@workspace/ui/components/badge";
import { getIndexStatus } from "../../lib/api";
import type { AgentAnswer } from "../../lib/contract";
import { useResource } from "../use-resource";

/** Says whether a model is writing the answers. The model's name is known once it has answered. */
export function AgentMode({ answer }: { answer: AgentAnswer | undefined }) {
  const { data } = useResource("mode", getIndexStatus);
  const mode = answer?.mode ?? data?.mode;
  if (!mode) return null;
  if (mode === "demo") return <Badge variant="secondary" title="Answers follow scripted rules. Set an OpenRouter key to use a model.">Demo mode, no model</Badge>;
  return <Badge variant="secondary" className="max-w-56"><span className="truncate">{answer?.model ? `Live, ${answer.model}` : "Live mode"}</span></Badge>;
}
