import { categories } from "./company/generate";
import type { Evaluation, QuestionResult, Retrieval } from "./evaluate";
import { share, table } from "./grading";

const searchModes = ["hybrid", "text", "semantic"] as const;

const atRank = (items: Retrieval[], rank: number, field: "exactRank" | "rank" = "exactRank") => share(items.filter(item => item[field] !== null && item[field] <= rank).length, items.length);

export function report({ date, messages, embedding, latency, storage, questions }: Evaluation): string {
  const answerable = questions.filter(question => question.category !== "private fact");
  const retrievalOf = (items: QuestionResult[], scope: Retrieval["scope"], searchMode: Retrieval["mode"]) =>
    items.flatMap(item => item.retrieval.filter(entry => entry.scope === scope && entry.mode === searchMode));
  const byCategory = categories.map(category => {
    const items = questions.filter(question => question.category === category);
    const scope = category === "document" ? "documents" : "messages";
    const found = category === "private fact" ? [] : retrievalOf(items, scope, "hybrid");
    const cited = items.filter(item => item.sourceCited !== null);
    return [
      category, String(items.length), atRank(found, 1), atRank(found, 5), atRank(found, 5, "rank"), share(items.filter(item => item.answerCorrect).length, items.length),
      share(cited.filter(item => item.sourceCited).length, cited.length), String(items.filter(item => item.leaked).length),
    ];
  });
  const comparison = (["messages", "memory", "documents"] as const).flatMap(scope => searchModes.map(searchMode => {
    const items = retrievalOf(answerable, scope, searchMode);
    return [scope, searchMode, String(items.length), atRank(items, 1), atRank(items, 5), atRank(items, 10), atRank(items, 5, "rank")];
  }));
  const categoryModes = categories.filter(category => category !== "count" && category !== "private fact").map(category => {
    const items = questions.filter(question => question.category === category);
    const scope = category === "document" ? "documents" : "messages";
    return [category, ...searchModes.flatMap(searchMode => [1, 5].map(rank => atRank(retrievalOf(items, scope, searchMode), rank)))];
  });
  const members = questions.filter(question => question.memberCorrect !== null);
  const privateFacts = questions.filter(question => question.category === "private fact");
  const megabytes = (bytes: number) => `${Math.round(bytes / 1e6)} MB`;
  const wrong = questions.filter(question => !question.answerCorrect || question.leaked);

  return `# Evaluation results

Run on ${date} with ${messages.toLocaleString("en-US")} messages. Agent: scripted planner (demo mode). Embeddings: ${embedding}, ${embedding === "local/hash-v1" ? "which only counts words" : "a neural model"}.
The questions and their answers come from the generator, so these numbers describe this synthetic company and not chat in general.
${embedding === "local/hash-v1" ? "\"Semantic\" is therefore not a neural model here: it does not understand paraphrases and only reorders text matches. That changes once Reef embeds through OpenRouter." : ""}

${share(questions.filter(item => item.answerCorrect).length, questions.length)} of the answers are correct. ${share(privateFacts.filter(item => !item.leaked).length, privateFacts.length)} of the private facts did not show up for one person outside their channel, in message and memory search with every mode and in the agent. That is a sample, not a proof.
The rules of the scripted planner were adjusted after reading wrong answers to these same questions, so its score is optimistic. There is no held-out set.

## By category

Retrieval is hybrid search over messages, or over documents for document questions. Hit counts the source itself or the record made from it. Thread@5 also counts any other message of its thread.
An answer is correct if it gives every expected value as what holds today, a replaced value or an earlier owner only as replaced, and cites the very source that holds the fact. Counts have no source. Somebody outside the channel who asks for a private fact must be told that nothing was found and get nothing in its place.

${table(["Category", "Questions", "Hit@1", "Hit@5", "Thread@5", "Answer correct", "Source cited", "Leaks"], byCategory)}

Asked by a member of the private channel instead, ${share(members.filter(item => item.memberCorrect).length, members.length)} of the private facts are answered.

## Search modes

${table(["Scope", "Mode", "Questions", "Hit@1", "Hit@5", "Hit@10", "Thread@5"], comparison)}

## Categories in each mode

${table(["Category", ...searchModes.flatMap(searchMode => [`${searchMode} hit@1`, `${searchMode} hit@5`])], categoryModes)}

## Latency

${table(["Measured", "Samples", "p50 ms", "p95 ms"], Object.entries(latency).filter(([, item]) => item.count).map(([name, item]) => [name, String(item.count), String(item.p50), String(item.p95)]))}

## Index

${table(["Measured", "Value"], [
  ...(storage.indexSeconds ? [["Documents indexed", storage.documents.toLocaleString("en-US")], ["Indexing speed", `${Math.round(storage.documents / storage.indexSeconds).toLocaleString("en-US")} documents/s`]] : []),
  ["App database", megabytes(storage.appBytes)], ...(storage.reefBytes ? [["Reef database", megabytes(storage.reefBytes)]] : []),
])}

## Wrong answers

${wrong.length ? wrong.map(item => `- ${item.category}: ${item.question} The answer ${item.problems.join(", ")}.`).join("\n") : "None."}
`;
}
