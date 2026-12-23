/** Demo mode: a scripted agent. It picks tools with rules and quotes what they return, it never invents text. */
import type { AgentRequest } from "../contract";
import type { MemoryKind } from "../extract";
import * as store from "../store";
import { bestSentence, coverage, orderByRelevance, type Plan, planQuestion, refersBack, splitQuestions } from "./plan";
import { type AgentContext, type FoundRecord, runTool, ToolInputError } from "./tools";

/** Below this share of matching words a result is treated as unrelated to the question. */
const relatedCoverage = 0.3;
/** Below this share the answer says that it may be about something else. */
const confidentCoverage = 0.5;
const memoryCandidates = 20;

const notFound = "I could not find an answer in the channels you can read. Try other words, or ask in the channel that covers the topic.";

export async function demoAnswer(context: AgentContext, { question, history = [] }: AgentRequest): Promise<string> {
  const answers: string[] = [];
  const earlier = history.findLast(turn => turn.role === "user")?.text;
  // A follow-up such as "And why was it changed?" gets its subject from the question before it.
  const questions = earlier && refersBack(question) ? [`${earlier} ${question}`] : splitQuestions(question);
  for (const one of questions) answers.push(await answerOne(context, one));
  return answers.join("\n\n");
}

async function answerOne(context: AgentContext, question: string): Promise<string> {
  const names = store.channelNames(context.db);
  const plan = planQuestion(question, store.people(context.db), context.viewer.channelIds.map(id => names.get(id)!));
  try {
    return await strategies[plan.intent](context, plan);
  } catch (error) {
    if (error instanceof ToolInputError) return error.message;
    throw error;
  }
}

const filtersOf = ({ channel, from, to }: Plan) => ({ channel, from, to });
const hedged = (score: number, answer: string) => score < confidentCoverage ? `I am not sure this answers your question. The closest match I found:\n${answer}` : answer;
const sentence = (text: string) => /[.!?]$/.test(text) ? text : `${text}.`;

/** A record together with what else was found on its topic, because a problem and its fix use different words. */
const topicText = (records: FoundRecord[], topic: string) => `${topic} ${records.filter(record => record.topic === topic).map(record => record.statement).join(" ")}`;

/** The best record and the share of the question it covers. */
function closest(plan: Plan, records: FoundRecord[]): { record: FoundRecord; score: number } | undefined {
  const [record] = orderByRelevance(plan.query, records, item => topicText(records, item.topic));
  return record && { record, score: coverage(plan.query, topicText(records, record.topic)) };
}

const latest = (records: FoundRecord[], record: FoundRecord) =>
  record.status === "superseded" ? records.find(other => other.topic === record.topic && other.kind === "decision" && other.status === "resolved") ?? record : record;

function describeDecision(records: FoundRecord[], current: FoundRecord): string {
  const replaced = records.filter(record => record.topic === current.topic && record.status === "superseded" && record.kind === "decision");
  const lines = [`${sentence(current.statement)} [${current.citation}]`, `Recorded in ${current.channel} on ${current.date}.`];
  for (const record of replaced) lines.push(`It replaced an earlier decision from ${record.date}: ${sentence(record.statement)} [${record.citation}]`);
  return lines.join("\n");
}

const strategies: Record<Plan["intent"], (context: AgentContext, plan: Plan) => Promise<string>> = {
  async lookup(context, plan) {
    const records = await runTool(context, "search_memory", { query: plan.query, ...filtersOf(plan), limit: memoryCandidates });
    const best = closest(plan, records);
    const recordScore = best?.score ?? 0;
    if (best && recordScore >= 0.75) return describeRecord(context, records, best.record);

    const documents = await runTool(context, "search_documents", { query: plan.query, ...filtersOf(plan), limit: 5 });
    const quotes = documents.map(item => ({ item, title: item.title!, quote: bestSentence(plan.query, item.text) }));
    const [passage] = orderByRelevance(plan.query, quotes, entry => `${entry.title} ${entry.quote}`);
    const passageScore = passage ? coverage(plan.query, `${passage.title} ${passage.quote}`) : 0;
    if (passage && passageScore > recordScore && passageScore >= relatedCoverage) {
      return hedged(passageScore, `"${passage.title}" says: ${sentence(passage.quote)} [${passage.item.citation}]`);
    }
    if (best && recordScore >= relatedCoverage) return hedged(recordScore, await describeRecord(context, records, best.record));

    const messages = await runTool(context, "search_messages", { query: plan.query, ...filtersOf(plan), limit: 5 });
    const related = messages.filter(message => coverage(plan.query, message.text) >= 0.6).slice(0, 3);
    if (!related.length) return notFound;
    return ["I found no recorded decision or document, but these messages are related:", ...related.map(message => `- ${message.author}, ${message.date}: ${message.text} [${message.citation}]`)].join("\n");
  },

  async owner(context, plan) {
    const records = await runTool(context, "search_memory", { query: `${plan.query} owner`, ...filtersOf(plan), limit: memoryCandidates });
    const best = closest(plan, records);
    if (!best || best.score < relatedCoverage) return notFound;
    const current = latest(records, best.record);
    // Only announcements about a person name an owner. Other decisions belong to whoever wrote them down.
    const named = current.owner && current.statement.includes(current.owner);
    return hedged(best.score, [...(named ? [`${current.owner}.`] : []), describeDecision(records, current)].join("\n"));
  },

  async problem(context, plan) {
    const matches = await runTool(context, "search_memory", { query: plan.query, ...filtersOf(plan), limit: memoryCandidates });
    const best = closest(plan, matches);
    if (!best || best.score < relatedCoverage) return strategies.lookup(context, plan);
    return hedged(best.score, await describeRecord(context, matches, best.record));
  },

  async timeline(context, plan) {
    const events = (await runTool(context, "timeline", { topic: plan.query.replace(/\b(timeline|history|over time|show me|give me|of|the)\b/gi, " ").replace(/\s+/g, " ").trim() || plan.query }));
    if (!events.length) return notFound;
    return [`${events.length} recorded events, oldest first:`, ...events.map(event => `- ${event.date}, ${event.channel}, ${event.kind}: ${sentence(event.statement)} [${event.citation}]`)].join("\n");
  },

  async recent(context, plan) {
    const subject = plan.query.replace(/\b(summari[sz]e|summary|recap|catch me up|what('s| is) new|what happened|latest|recently|discussions?|news|please|the|of|on|in|about|with|for|me|give)\b|[?.!]/gi, " ").replace(/\s+/g, " ").trim();
    const threads = await runTool(context, "search_threads", { query: subject, ...filtersOf(plan), sort: "newest", limit: 5 });
    if (!threads.length) return notFound;
    const newest = await runTool(context, "get_thread", { threadId: threads[0].id });
    return [
      `The latest conversations${subject ? ` about ${subject}` : ""}${plan.channel ? ` in ${plan.channel}` : ""}:`,
      ...threads.map(thread => `- ${thread.date}, ${thread.channel}: ${sentence(thread.text)} [${thread.citation}]`),
      `The newest one has ${newest.messages.length} messages and is ${newest.status}.`,
    ].join("\n");
  },

  async list(context, plan) {
    // A problem is only half the story, so its fixes are listed with it.
    const kinds: MemoryKind[] = plan.kind === "problem" && !plan.status ? ["problem", "solution"] : [plan.kind!];
    const records = await runTool(context, "search_memory", { query: plan.query, kinds, statuses: plan.status && [plan.status], ...filtersOf(plan), limit: 10 });
    const noun = `${plan.status ? `${plan.status} ` : ""}${kinds.map(kind => `${kind}s`).join(" and ")}${plan.query ? ` about ${plan.query}` : ""}${plan.channel ? ` in ${plan.channel}` : ""}`;
    if (!records.length) return `I found no ${noun} in the channels you can read.`;
    const label = (record: FoundRecord) => kinds.length > 1 ? `, ${record.kind}` : "";
    return [`The ${plan.query ? "closest" : "newest"} ${noun}:`, ...records.map(record => `- ${record.date}, ${record.channel}${label(record)}: ${sentence(record.statement)} [${record.citation}]`)].join("\n");
  },

  async experts(context, plan) {
    const topic = plan.query.replace(/\b(who|knows?|understands?|experts?|on|about|the|most|is|are|our|can|could|help|tell|me|with|best|a lot)\b|\?/gi, " ").replace(/\s+/g, " ").trim() || plan.query;
    const people = await runTool(context, "who_knows", { topic });
    if (!people.length) return notFound;
    return [`People who write most about ${topic}:`, ...people.map(person => `- ${person.name}, ${person.title}: ${person.messages} messages${person.example ? `, for example "${person.example.text}" [${person.example.citation}]` : ""}`)].join("\n");
  },

  async count(context, plan) {
    const { total, groups } = await runTool(context, "count_messages", {
      groupBy: plan.groupBy, channel: plan.channel, author: plan.author, from: plan.from, to: plan.to, query: plan.query || undefined, kinds: plan.kind ? [plan.kind] : undefined,
    });
    const scope = [plan.author && `by ${plan.author}`, plan.channel && `in ${plan.channel}`, plan.from && `from ${plan.from}`, plan.to && `to ${plan.to}`, plan.query && `about ${plan.query}`].filter(Boolean).join(" ");
    const noun = plan.kind ? `${plan.kind}s` : "messages";
    const lines = [`${total} ${noun}${scope ? ` ${scope}` : ""}, in the channels you can read.`];
    if (groups.length > 1) lines.push(`Split by ${plan.groupBy}:`, ...groups.slice(0, 12).map(group => `- ${group[plan.groupBy]}: ${group.count}`));
    return lines.join("\n");
  },
};

async function describeRecord(context: AgentContext, records: FoundRecord[], record: FoundRecord): Promise<string> {
  if (record.kind === "problem" || record.kind === "solution") return describeProblem(context, record);
  return describeDecision(records, latest(records, record));
}

/** The problem, its cause from the thread, and the fix, which may live in another channel. */
async function describeProblem(context: AgentContext, record: FoundRecord): Promise<string> {
  const related = await runTool(context, "search_memory", { query: `${record.topic} ${record.statement}`.slice(0, 500), relatedOnly: true });
  const problem = related.find(item => item.kind === "problem");
  const solution = related.find(item => item.kind === "solution");
  const lines: string[] = [];
  if (problem) {
    lines.push(`Problem, ${problem.channel}, ${problem.date}: ${sentence(problem.statement)} [${problem.citation}]`);
    if (problem.threadId) {
      const thread = await runTool(context, "get_thread", { threadId: problem.threadId });
      const cause = thread.messages.find(message => /\bcaused?\b|\bbecause\b/i.test(message.text));
      if (cause) lines.push(`${sentence(cause.text)} [${cause.citation}]`);
    }
  }
  if (solution) lines.push(`Fix, ${solution.channel}, ${solution.date}: ${sentence(solution.statement)} [${solution.citation}]`);
  else lines.push("I found no recorded fix.");
  return lines.join("\n");
}
