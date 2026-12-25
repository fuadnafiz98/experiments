/** Demo mode: a scripted agent. It picks tools with rules and quotes what they return, it never invents text. */
import type { AgentRequest, SearchScope } from "../contract";
import type { MemoryKind } from "../extract";
import * as store from "../store";
import { channelsNamed } from "./channels";
import { measuresMeaning, namesOfPeople } from "../search";
import { asksForEarlier, bestSentence, coverage, orderByRelevance, peopleIn, type Plan, planQuestion, refersBack, splitQuestions, wholeQuestion, yearsIn } from "./plan";
import { goesOn, isStatement, nextSearch, supportFor } from "./support";
import { type AgentContext, channelNamesOf, clip, type FoundItem, type FoundRecord, runTool, type Subject, ToolInputError } from "./tools";

/** Below this share the answer says that it may be about something else. */
const confidentCoverage = 0.5;
/** From this share on the words of the question settle it. Below, a neural model looks for the meaning. */
const certainCoverage = 0.75;
const memoryCandidates = 20;
/** Subjects whose distances differ by less than this are equally likely to be meant. */
const sameDistance = 0.03;
const mostReadings = 3;
/** Up to this much beyond the limit for "close", a thing is worth a mention as the nearest there is. */
const nearlyClose = 0.08;

const notFound = "I could not find an answer in the channels you can read. Try other words, or ask in the channel that covers the topic.";

export async function demoAnswer(context: AgentContext, request: AgentRequest): Promise<string> {
  const answers: string[] = [];
  // A follow-up such as "And why was it changed?" gets its subject from the question before it.
  if (request.history?.length && refersBack(request.question)) return answerOne(context, wholeQuestion(request), request.question);
  const questions = splitQuestions(request.question);
  for (const one of questions) answers.push(await answerOne(context, one));
  return answers.join("\n\n");
}

async function answerOne(context: AgentContext, question: string, latest = question): Promise<string> {
  const readable = channelNamesOf(context);
  // A question that names a channel itself does not mean the one of the question before it.
  const own = channelsNamed(latest, readable);
  context.named = own.length ? own : channelsNamed(question, readable);
  const plan = planQuestion(question, store.people(context.db), readable, context.named);
  try {
    const answer = await strategies[plan.intent](context, plan);
    return ["lookup", "owner", "problem"].includes(plan.intent) && !measuresMeaning() ? await withTheRest(context, plan, answer) : answer;
  } catch (error) {
    if (error instanceof ToolInputError) return error.message;
    throw error;
  }
}

/** Whether a text of this scope supports an answer to the question. What does not is neither told nor cited. */
const supports = (context: AgentContext, scope: SearchScope, question: string): (text: string, topic?: string) => boolean =>
  supportFor(question, context.rarity?.[scope] ?? { frequencies: new Map(), texts: 0 }, namesOfPeople(context.db));

/**
 * A first search often finds half of an answer: the part that failed, but not who supplies it. So the names in what was found are
 * searched for together with the words that nothing had so far.
 */
async function withTheRest(context: AgentContext, plan: Plan, answer: string): Promise<string> {
  if (answer === notFound) return answer;
  const cited = context.evidence.citedIn(answer);
  const found = [...cited.map(({ quote }) => ({ text: quote })), { text: answer }];
  const next = nextSearch(plan.query, found, context.rarity?.memory ?? context.rarity?.documents ?? { frequencies: new Map(), texts: 0 });
  if (!next) return answer;
  const messages = await runTool(context, "search_messages", { query: next.query, ...filtersOf(plan), limit: 8 });
  const known = new Set(cited.map(({ id }) => id));
  const rest = messages.find(({ id, text, kind, weak }) => !weak && !known.has(id) && kind !== "question" && isStatement(text) && goesOn(next, plan.query, text));
  return rest ? `${answer}\nOn ${next.missing.slice(0, 2).join(" and ")}: ${rest.author} wrote in ${rest.channel} on ${rest.date}: ${sentence(rest.text)} [${rest.citation}]` : answer;
}

const filtersOf = ({ channel, from, to }: Plan) => ({ channel, from, to });
const hedged = (score: number, answer: string) => score < confidentCoverage ? `I am not sure this answers your question. The closest match I found:\n${answer}` : answer;
const sentence = (text: string) => /[.!?]$/.test(text) ? text : `${text}.`;

const describeMessage = ({ author, date, text, citation, moreInThread }: FoundItem) => `- ${author}, ${date}: ${text} [${citation}]${moreInThread ? ` ${moreInThread} more in this thread.` : ""}`;

/** A record together with what else was found on its topic, because a problem and its fix use different words. */
const topicText = (records: FoundRecord[], topic: string) => `${topic} ${records.filter(record => record.topic === topic).map(record => record.statement).join(" ")}`;

/** The best record that supports an answer, and the share of the question it covers. */
function closest(context: AgentContext, plan: Plan, records: FoundRecord[]): { record: FoundRecord; score: number } | undefined {
  const isSupport = supports(context, "memory", plan.query);
  const [record] = orderByRelevance(plan.query, records.filter(item => isSupport(topicText(records, item.topic), item.topic)), item => topicText(records, item.topic));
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
    const best = closest(context, plan, records);
    const recordScore = best?.score ?? 0;
    if (best && recordScore >= certainCoverage) return describeRecord(context, records, best.record);
    if (plan.exact.length) {
      const quoted = await runTool(context, "search_messages", { exact: plan.exact, ...filtersOf(plan), onePerThread: true, limit: 5 });
      if (quoted.length) return [`These messages contain ${plan.exact.join(" and ")}:`, ...quoted.map(describeMessage)].join("\n");
    }
    if (measuresMeaning()) return byMeaning(context, plan);

    const documents = await runTool(context, "search_documents", { query: plan.query, ...filtersOf(plan), limit: 5 });
    const quotes = documents.map(item => ({ item, title: item.title!, quote: bestSentence(plan.query, item.text) }));
    const [passage] = orderByRelevance(plan.query, quotes, entry => `${entry.title} ${entry.quote}`);
    const passageScore = passage ? coverage(plan.query, `${passage.title} ${passage.quote}`) : 0;
    if (passage && passageScore > recordScore && supports(context, "documents", plan.query)(`${passage.title}. ${passage.quote}`)) {
      return hedged(passageScore, `"${passage.title}" says: ${sentence(passage.quote)} [${passage.item.citation}]`);
    }
    if (best) return hedged(recordScore, await describeRecord(context, records, best.record));

    const messages = await runTool(context, "search_messages", { query: plan.query, ...filtersOf(plan), limit: 5 });
    const related = messages.filter(message => isStatement(message.text) && coverage(plan.query, message.text) >= 0.6 && supports(context, "messages", plan.query)(message.text)).slice(0, 3);
    if (!related.length) return notFound;
    return ["I found no recorded decision or document, but these messages are related:", ...related.map(describeMessage)].join("\n");
  },

  async owner(context, plan) {
    const records = await runTool(context, "search_memory", { query: `${plan.query} owner`, ...filtersOf(plan), limit: memoryCandidates });
    const best = closest(context, plan, records);
    if (measuresMeaning() && (best?.score ?? 0) < certainCoverage) return byMeaning(context, plan);
    if (!best) return strategies.lookup(context, plan);
    const current = latest(records, best.record);
    // Only announcements about a person name an owner. Other decisions belong to whoever wrote them down.
    const named = current.owner && current.statement.includes(current.owner);
    return hedged(best.score, [...(named ? [`${current.owner}.`] : []), describeDecision(records, current)].join("\n"));
  },

  async problem(context, plan) {
    const matches = await runTool(context, "search_memory", { query: plan.query, ...filtersOf(plan), limit: memoryCandidates });
    const best = closest(context, plan, matches);
    if (measuresMeaning() && (best?.score ?? 0) < certainCoverage) return byMeaning(context, plan);
    if (!best) return strategies.lookup(context, plan);
    return hedged(best.score, await describeRecord(context, matches, best.record));
  },

  async timeline(context, plan) {
    const topic = plan.query.replace(/\b(timeline|history|over time|show me|give me|of|the)\b/gi, " ").replace(/\s+/g, " ").trim() || plan.query;
    const found = await runTool(context, "timeline", { topic });
    const isSupport = supports(context, "memory", topic);
    const events = found.filter(event => isSupport(topicText(found, event.topic), event.topic));
    if (!events.length) return notFound;
    return [`${events.length} recorded events, oldest first:`, ...events.map(event => `- ${event.date}, ${event.channel}, ${event.kind}: ${sentence(event.statement)} [${event.citation}]`)].join("\n");
  },

  async recent(context, plan) {
    const subject = plan.query.replace(/\b(summari[sz]e|summary|recap|catch me up|what('s| is) new|what happened|latest|recently|discussions?|news|please|the|of|on|in|about|with|for|me|give)\b|[?.!]/gi, " ").replace(/\s+/g, " ").trim();
    const newestFirst = await runTool(context, "search_threads", { query: subject, ...filtersOf(plan), sort: "newest", limit: subject ? 20 : 5 });
    const threads = newestFirst.filter(thread => !subject || supports(context, "threads", subject)(thread.text)).slice(0, 5);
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
    const found = await runTool(context, "search_memory", { query: plan.query, kinds, statuses: plan.status && [plan.status], ...filtersOf(plan), limit: 10 });
    const records = plan.query ? found.filter(record => supports(context, "memory", plan.query)(topicText(found, record.topic), record.topic)) : found;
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
      groupBy: plan.groupBy, channel: plan.channel, author: plan.author, from: plan.from, to: plan.to, query: plan.query || undefined, exact: plan.exact.length ? plan.exact : undefined, kinds: plan.kind ? [plan.kind] : undefined,
    });
    const scope = [plan.author && `by ${plan.author}`, plan.channel && `in ${plan.channel}`, plan.from && `from ${plan.from}`, plan.to && `to ${plan.to}`, plan.query && `about ${plan.query}`, plan.exact.length && `with ${plan.exact.map(text => `"${text}"`).join(" and ")}`].filter(Boolean).join(" ");
    const noun = plan.kind ? `${plan.kind}s` : "messages";
    const lines = [`${total} ${noun}${scope ? ` ${scope}` : ""}, in the channels you can read.`];
    if (groups.length > 1) lines.push(`Split by ${plan.groupBy}:`, ...groups.slice(0, 12).map(group => `- ${group[plan.groupBy]}: ${group.count}`));
    return lines.join("\n");
  },
};

/**
 * For questions whose words lead nowhere. Vectors tell what is closest, rules say how sure that is, what the person got wrong, and
 * which things they may mean when several are equally close.
 */
async function byMeaning(context: AgentContext, plan: Plan): Promise<string> {
  const near = (filters: Partial<Plan>) => runTool(context, "search_by_meaning", { query: plan.question.slice(0, 500), channel: plan.channel, ...filters });
  let subjects = await near({ from: plan.from, to: plan.to });
  if (plan.from || plan.to) {
    // People often remember the wrong year. Something much closer outside the period is what they mean.
    const anywhere = await near({});
    if ((anywhere[0]?.far ?? Infinity) < (subjects[0]?.far ?? Infinity) - sameDistance) subjects = anywhere;
  }
  // Small talk is near every casual question, so a message alone never counts as an answer.
  const written = subjects.filter(subject => !subject.message);
  const close = written.filter(subject => subject.closeness === "close");
  if (!close.length) {
    const nearest = [...written.filter(subject => subject.far <= nearlyClose), ...subjects.filter(subject => subject.message && subject.closeness === "close")].slice(0, mostReadings);
    return nearest.length ? ["I found nothing close enough to be sure. The nearest I have:", ...nearest.map(subject => `- ${describeSubject(context, plan, subject, true)}`)].join("\n") : notFound;
  }
  const readings = close.filter(subject => subject.far - close[0].far <= sameDistance).slice(0, mostReadings);
  if (readings.length > 1) {
    return ["This could be about several things:", ...readings.map(subject => `- ${describeSubject(context, plan, subject, true)}`), "Which one do you mean?"].join("\n");
  }
  return describeSubject(context, plan, close[0], false);
}

function describeSubject(context: AgentContext, plan: Plan, { topic, records = [], conversation = [], document, message }: Subject, short: boolean): string {
  if (document) return `"${document.title}" says: ${clip(document.text.replace(/^#.*$/gm, "").replace(/\s+/g, " ").trim(), short ? 160 : 400)} [${document.citation}]`;
  if (message) return `${message.author} wrote in ${message.channel} on ${message.date}: ${sentence(message.text)} [${message.citation}]`;
  const lines = short ? [] : [`I take this to be about ${topic!.replace(/ owner$/, "")}.`];
  const problem = records.find(record => record.kind === "problem");
  if (problem) {
    const cause = conversation.find(({ text }) => /\bcaused?\b|\bbecause\b/i.test(text));
    const solution = records.find(record => record.kind === "solution");
    lines.push(`Problem, ${problem.channel}, ${problem.date}: ${sentence(problem.statement)} [${problem.citation}]`);
    if (cause) lines.push(`${sentence(cause.text)} [${cause.citation}]`);
    lines.push(solution ? `Fix, ${solution.channel}, ${solution.date}: ${sentence(solution.statement)} [${solution.citation}]` : "I found no recorded fix.");
    return lines.join(short ? " " : "\n");
  }
  const current = records.find(record => record.status !== "superseded") ?? records[0];
  const replaced = records.find(record => record.status === "superseded" && record !== current);
  if (!current) return notFound;
  const told = (record: FoundRecord) => `${sentence(record.statement)} [${record.citation}] ${recordedBy(record)}`;
  if (replaced && asksForEarlier(plan.question)) return [...lines, `Before the change: ${told(replaced)}`, `Now: ${told(current)}`].join(short ? " " : "\n");
  if (!short) lines.push(...corrections(context, plan, current, replaced));
  lines.push(told(current));
  if (replaced) lines.push(`It replaced an earlier one: ${told(replaced)}`);
  return lines.join(short ? " " : "\n");
}

/** Records name either the person they are about or whoever wrote them. */
const recordedBy = (record: FoundRecord) =>
  record.owner && !record.statement.includes(record.owner) ? `Recorded by ${record.owner} in ${record.channel} on ${record.date}.` : `Recorded in ${record.channel} on ${record.date}.`;

/** What the question takes for granted and the records do not say. */
function corrections({ db }: AgentContext, { question }: Plan, current: FoundRecord, replaced: FoundRecord | undefined): string[] {
  const names = (record: FoundRecord | undefined, person: string) => record !== undefined && (record.owner === person || record.statement.includes(person));
  const wrongPeople = peopleIn(question, store.people(db)).filter(person => !names(current, person));
  const wrongYears = yearsIn(question).filter(year => !current.date.startsWith(year));
  return [
    ...wrongPeople.map(person => names(replaced, person) ? `${person} is no longer the one.` : `I found nothing that connects ${person} with it.`),
    ...(wrongYears.length ? [`This was not in ${wrongYears.join(" or ")}, but on ${current.date}.`] : []),
  ];
}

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
