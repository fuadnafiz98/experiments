/** Runs one question in demo or live mode, either to completion or as a UI message stream. */
import { createUIMessageStream, type LanguageModel, type UIMessage } from "ai";
import type { DatabaseSync } from "node:sqlite";
import type { AgentAnswer, AgentRequest, ToolStep } from "../contract";
import { chatModel, modelConfig } from "../model";
import { describeError } from "../route";
import { viewerFor } from "../scoped";
import { person } from "../store";
import { demoAnswer } from "./demo";
import { Evidence, renumber } from "./evidence";
import { liveAnswer } from "./live";
import type { AgentContext } from "./tools";

export type AgentMessage = UIMessage<never, { step: ToolStep; answer: AgentAnswer }>;

/** The mode of a run. Tests pass their own model. */
export type AgentMode = { mode: "demo" } | { mode: "live"; model: LanguageModel; modelId: string };

export function configuredMode(): AgentMode {
  const config = modelConfig();
  return config.mode === "live" ? { mode: "live", model: chatModel(config), modelId: config.modelId } : config;
}

interface Listener { onStep?: (step: ToolStep) => void; onText?: (delta: string) => void; signal?: AbortSignal }

export async function runAgent(db: DatabaseSync, request: AgentRequest, mode: AgentMode, { onStep, onText, signal }: Listener = {}): Promise<AgentAnswer> {
  const started = performance.now();
  const context: AgentContext = { db, viewer: viewerFor(db, request.viewerId), evidence: new Evidence(), steps: [], onStep };
  const finish = (answer: string, citations: AgentAnswer["citations"], model: string | null): AgentAnswer =>
    ({ answer, citations, steps: context.steps, mode: mode.mode, model, tookMs: Math.round(performance.now() - started) });

  if (mode.mode === "demo") {
    const draft = await demoAnswer(context, request.question);
    const { answer, citations } = renumber(draft, context.evidence.citedIn(draft));
    onText?.(answer);
    return finish(answer, citations, null);
  }

  const viewer = person(db, request.viewerId);
  let answer = "";
  for await (const part of liveAnswer(context, mode.model, viewer?.name ?? "the reader", request, signal).fullStream) {
    if (part.type === "text-delta") {
      answer += part.text;
      onText?.(part.text);
    } else if (part.type === "start-step" && answer && !answer.endsWith("\n")) {
      // Text written before a tool call is a separate paragraph.
      answer += "\n\n";
      onText?.("\n\n");
    } else if (part.type === "error") {
      throw part.error;
    } else if (part.type === "abort") {
      throw new Error("The run was cancelled.");
    }
  }
  // The text was already streamed with these numbers, so they stay as they are.
  return finish(answer, context.evidence.citedIn(answer), mode.modelId);
}

/** `data-step` parts as tools finish, text parts for the answer, and one `data-answer` part at the end. */
export function streamAgent(db: DatabaseSync, request: AgentRequest, mode: AgentMode, signal?: AbortSignal) {
  return createUIMessageStream<AgentMessage>({
    onError: error => {
      console.error("Agent run failed", error);
      return describeError(error).message;
    },
    async execute({ writer }) {
      const id = "answer";
      let steps = 0;
      let writing = false;
      const answer = await runAgent(db, request, mode, {
        signal,
        onStep: step => writer.write({ type: "data-step", id: `step-${steps++}`, data: step }),
        onText: delta => {
          if (!writing) writer.write({ type: "text-start", id });
          writing = true;
          writer.write({ type: "text-delta", id, delta });
        },
      });
      if (writing) writer.write({ type: "text-end", id });
      writer.write({ type: "data-answer", id, data: answer });
    },
  });
}
