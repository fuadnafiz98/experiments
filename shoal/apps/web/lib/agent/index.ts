/** Runs one question in demo or live mode, either to completion or as a UI message stream. */
import { createUIMessageStream, type UIMessage } from "ai";
import type { DatabaseSync } from "node:sqlite";
import type { AgentAnswer, AgentRequest, Citation, ModelCall, ToolStep } from "../contract";
import { type ChatModel, fallbackModel, ModelsUnavailableError } from "../fallback-model";
import { chatModels, modelConfig } from "../model";
import { describeError } from "../route";
import { readingForChatModel } from "../providers";
import { viewerFor } from "../scoped";
import { message, person, sharedDocument, threadsByIds } from "../store";
import { acceptedOffer, channelsNamed } from "./channels";
import { demoAnswer } from "./demo";
import { answerFilter, Evidence, renumber } from "./evidence";
import { liveAnswer } from "./live";
import { bestSentence, wholeQuestion } from "./plan";
import { states } from "./support";
import { type AgentContext, channelNamesOf, channelProblem } from "./tools";

export type AgentMessage = UIMessage<never, { step: ToolStep; answer: AgentAnswer }>;

/** The mode of a run. Tests pass their own models. */
export type AgentMode = { mode: "demo" } | { mode: "live"; models: ChatModel[]; budgetMs: number; demoFallback: boolean };

export function configuredMode(): AgentMode {
  const config = modelConfig();
  return config.mode === "live" ? { mode: "live", models: chatModels(config), budgetMs: config.budgetMs, demoFallback: config.demoFallback } : config;
}

interface Listener { onStep?: (step: ToolStep) => void; onText?: (delta: string) => void; signal?: AbortSignal }

export async function runAgent(db: DatabaseSync, asked: AgentRequest, mode: AgentMode, { onStep, onText, signal }: Listener = {}): Promise<AgentAnswer> {
  const started = performance.now();
  const modelCalls: ModelCall[] = [];
  let firstTextMs: number | null = null;
  const viewer = viewerFor(db, asked.viewerId, signal);
  // Everything a tool returns goes to the model. The scripted agent that may take over sees the same, because its answers become history.
  const context: AgentContext = { db, viewer: mode.mode === "live" ? readingForChatModel(viewer) : viewer, evidence: new Evidence(), steps: [], onStep };
  const readable = channelNamesOf(context);
  const accepted = acceptedOffer(asked, readable);
  const request = accepted ? { ...asked, question: accepted, history: asked.history!.slice(0, -2) } : asked;
  const write = (text: string) => {
    if (!text) return;
    firstTextMs ??= Math.round(performance.now() - started);
    onText?.(text);
  };
  const finish = (written: "demo" | "live", answer: string, citations: Citation[]): AgentAnswer => ({
    answer, citations: citations.map(citation => citation.scope === "documents" ? { ...citation, quote: documentQuote(db, citation, answer) } : citation), steps: context.steps, mode: written, model: written === "live" ? modelCalls.findLast(call => !call.error)?.model ?? null : null, modelCalls,
    timing: {
      modelMs: modelCalls.reduce((sum, call) => sum + call.ms, 0),
      reefMs: Math.round(context.steps.flatMap(step => step.reef).reduce((sum, call) => sum + call.clientMs, 0)),
      firstTextMs,
    },
    tookMs: Math.round(performance.now() - started),
  });
  const demo = async (notice = ""): Promise<AgentAnswer> => {
    const draft = await demoAnswer(context, request);
    const { answer, citations } = renumber(draft, context.evidence.citedIn(draft));
    write(notice + answer);
    return finish("demo", notice + answer, citations);
  };

  if (mode.mode === "demo") return demo();
  const own = channelsNamed(request.question, readable);
  context.named = own.length ? own : channelsNamed(wholeQuestion(request), readable);
  // No model is asked when no tool may answer, so the words are the same every time.
  if (context.named.length && context.named.every(({ channel }) => !channel)) {
    const answer = channelProblem(context, context.named[0].name);
    write(answer);
    return finish("live", answer, []);
  }
  try {
    const { answer, citations } = await askModels(context, request, mode, { write, onCall: call => modelCalls.push(call), signal });
    return finish("live", answer, citations);
  } catch (error) {
    if (!mode.demoFallback || !(error instanceof ModelsUnavailableError) || firstTextMs !== null) throw error;
    context.steps.length = 0;
    return demo("No chat model was available. This answer follows scripted rules.\n\n");
  }
}

/** The sentence of the document that comes closest to what the answer cites it for, so that opening the source shows the right place. */
function documentQuote(db: DatabaseSync, { id, n, quote }: Citation, answer: string): string {
  const claims = answer.split(/(?<=[.!?\]])\s+(?!\[\d)/).filter(sentence => sentence.includes(`[${n}]`)).join(" ");
  return bestSentence(claims, sharedDocument(db, id)?.body ?? "") || quote;
}

/** Everything that a source says, with who and when. */
function sourceText(db: DatabaseSync, { scope, id, label, ts, quote }: Citation): string {
  const text = scope === "documents" ? sharedDocument(db, id)?.body : scope === "threads" ? threadsByIds(db, [id]).get(id)?.summary : message(db, id)?.text;
  return `${label} ${ts.slice(0, 10).replaceAll("-", " ")} ${ts.slice(0, 10)} ${text ?? ""} ${quote}`;
}

interface Output { write: (text: string) => void; onCall: (call: ModelCall) => void; signal?: AbortSignal }

/** The text is passed on while it arrives, so it is final from the first word. */
async function askModels(context: AgentContext, request: AgentRequest, { models, budgetMs }: Extract<AgentMode, { mode: "live" }>, { write, onCall, signal }: Output): Promise<Pick<AgentAnswer, "answer" | "citations">> {
  const budget = AbortSignal.timeout(budgetMs);
  const { fullStream: stream } = await liveAnswer(context, request, {
    model: fallbackModel(models, { onCall }), viewerName: person(context.db, request.viewerId)?.name ?? "the reader", budgetMs,
    signal: AbortSignal.any([budget, ...(signal ? [signal] : [])]),
  });
  const filter = answerFilter(context.evidence, (source, claim) => states(sourceText(context.db, source), claim));
  let answer = "";
  const add = (text: string) => {
    answer += text;
    write(text);
  };
  const outOfTime = () => new ModelsUnavailableError(`The answer was not ready after ${Math.round(budgetMs / 1_000)} seconds. Try again, or ask a narrower question.`);
  for await (const part of stream) {
    if (part.type === "text-delta") {
      const text = filter.push(part.text);
      add(answer && !answer.endsWith("\n") ? text : text.trimStart());
    } else if (part.type === "start-step") {
      // Text written before a tool call is a separate paragraph.
      add(filter.end().trimEnd());
      if (answer && !answer.endsWith("\n")) add("\n\n");
    } else if (part.type === "error") {
      throw budget.aborted ? outOfTime() : part.error;
    } else if (part.type === "abort") {
      throw budget.aborted ? outOfTime() : new Error("The run was cancelled.");
    }
  }
  add(filter.end().trimEnd());
  return { answer, citations: filter.citations };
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
