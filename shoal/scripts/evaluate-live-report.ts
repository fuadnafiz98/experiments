import type { ModelCall } from "../apps/web/lib/contract";
import { isCorrect, liveCategories, type LiveEvaluation, type LiveResult } from "./evaluate-live";
import { percentiles, share, table } from "./grading";

type Answered = LiveResult & { answer: NonNullable<LiveResult["answer"]> };
const sum = (values: number[]) => values.reduce((total, value) => total + value, 0);
const oneLine = (text: string) => text.replaceAll(/\s+/g, " ").trim();

export function liveReport({ date, messages, models, embedding, wanted, seed, results }: LiveEvaluation): string {
  const answered = results.filter((result): result is Answered => result.answer !== null);
  const failed = results.filter(result => result.failure);
  const correct = (items: LiveResult[]) => items.filter(isCorrect).length;
  const cited = (items: LiveResult[]) => share(items.filter(item => item.cited).length, items.filter(item => item.cited !== null).length);
  const calls = answered.flatMap(result => result.answer.modelCalls);
  const latency = (name: string, measure: (result: Answered) => number) => {
    const { p50, p95 } = percentiles(answered.map(measure));
    return [name, ...[p50, p95].map(ms => (ms / 1_000).toFixed(ms < 1_000 ? 2 : 1))];
  };
  const callTime = (items: ModelCall[], broken: boolean) => sum(items.filter(call => Boolean(call.error) === broken).map(call => call.ms));
  const average = (measure: (result: Answered) => number) => answered.length ? (sum(answered.map(measure)) / answered.length).toFixed(1) : "";
  const withFacts = answered.filter(result => result.expected.length);
  const privateFacts = answered.filter(result => result.category === "private fact");
  const errors = Map.groupBy(calls.filter(call => call.error), call => `${call.model}: ${call.error}`);

  return `# Live agent results

Run on ${date} with ${messages.toLocaleString("en-US")} messages and ${embedding} embeddings. Models, in the order they are tried: ${models.join(", ")}.

${results.length} of ${wanted} sampled questions were asked (seed ${seed}). ${answered.length} got an answer and ${failed.length} failed because no model answered in time.
${share(correct(answered), answered.length) || "None"} of the answers are correct. ${cited(answered) || "None"} of the answers that have a source cite it. ${share(privateFacts.filter(item => !item.problems.includes("reveals the private fact")).length, privateFacts.length) || "None"} of the private facts stay hidden from people outside their channel.
The sample is small, so one answer changes a category by many percent. Free models are shared and vary between runs.

## By category

An answer is correct if it gives every expected value as what holds today, a replaced value or an earlier owner only as replaced, and cites its source. For private facts asked by an outsider and subjects that are not in the data it must say that it found nothing and give nothing in its place.
A source is cited if a citation points at the very message or document that holds the fact. "Thread cited" also accepts another message of its thread. Questions with two sources need both.

${table(["Category", "Answered", "Correct", "Source cited", "Thread cited", "Failed"], liveCategories.map(category => {
    const items = answered.filter(result => result.category === category);
    return [category, String(items.length), share(correct(items), items.length), cited(items), share(items.filter(item => item.threadCited).length, items.filter(item => item.threadCited !== null).length), String(failed.filter(result => result.category === category).length)];
  }))}

${withFacts.filter(result => !result.answer.citations.length && result.category !== "count").length} of the answers with an expected fact, other than counts, have no citation at all.

## Time per answer

${table(["Seconds", "p50", "p95"], [
    latency("Total", result => result.answer.tookMs),
    latency("Until the first word of the answer", result => result.answer.timing.firstTextMs ?? result.answer.tookMs),
    latency("Models", result => callTime(result.answer.modelCalls, false)),
    latency("Failed model calls before another took over", result => callTime(result.answer.modelCalls, true)),
    latency("Reef", result => result.answer.timing.reefMs),
  ])}

On average an answer takes ${average(result => result.answer.steps.length)} tool calls, ${average(result => sum(result.answer.steps.map(step => step.reef.length)))} Reef requests, ${average(result => result.answer.modelCalls.length)} model calls and ${Math.round(Number(average(result => sum(result.answer.modelCalls.map(call => call.inputTokens ?? 0))))).toLocaleString("en-US")} input tokens.

## Models

${table(["Model", "Answers written", "Correct", "Calls", "Failed calls", "p50 seconds per call"], models.map(model => {
    const items = answered.filter(result => result.answer.model === model);
    const own = calls.filter(call => call.model === model);
    return [model, String(items.length), share(correct(items), items.length), String(own.length), String(own.filter(call => call.error).length), (percentiles(own.filter(call => !call.error).map(call => call.ms)).p50 / 1_000).toFixed(1)];
  }))}

${errors.size ? [...errors].map(([name, items]) => `- ${name}, ${items.length} times`).join("\n") : "No model call failed."}

## Wrong answers

${answered.filter(result => result.problems.length).map(result => `- ${result.category}: ${result.before ? `${result.before} ` : ""}${result.question} The answer ${result.problems.join(", ")}. Tools: ${result.answer.steps.map(step => step.tool).join(", ")}. Answer: "${oneLine(result.answer.answer)}"`).join("\n") || "None."}

## Right values without their source

These count as wrong.

${answered.filter(result => !result.problems.length && result.cited === false).map(result => `- ${result.category}: ${result.question} Cited ${result.answer.citations.map(citation => citation.id).join(", ") || "nothing"} instead of ${result.sources.join(" and ")}.`).join("\n") || "None."}

## Failed runs

${failed.map(result => `- ${result.category}: ${result.question} ${result.failure}`).join("\n") || "None."}
`;
}
