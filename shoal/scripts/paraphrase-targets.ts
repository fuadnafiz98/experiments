/** Chooses what the paraphrase test looks for, and checks that a query shares no word with its target. */
import type { DatabaseSync } from "node:sqlite";
import type { SearchScope } from "../apps/web/lib/contract";
import { queryWords, stem } from "../apps/web/lib/highlight";
import { documentRows, memoryRow, threadRow } from "../apps/web/lib/namespaces";
import { readableChannelIds, pages } from "../apps/web/lib/store";
import { documentFacts, problems } from "./company/facts";
import { Random } from "./company/random";

export interface Target { scope: SearchScope; id: string; channel: string; year: string; topic: string; text: string }

const wanted: Record<SearchScope, number> = { messages: 24, threads: 12, memory: 12, documents: 12 };

/** Everything a person could remember: planted facts with one current version. Everyday chatter repeats itself, so it has no right answer. */
function candidates(db: DatabaseSync, viewerId: string): Target[] {
  const readable = new Set(readableChannelIds(db, viewerId));
  const channels = new Map((db.prepare("SELECT id, name FROM channels").all() as { id: string; name: string }[]).map(({ id, name }) => [id, name]));
  const memory = pages.memory(db, 0, 10_000).map(({ item }) => item).filter(item => readable.has(item.channelId) && item.status !== "superseded" && !item.topic.endsWith(" owner"));
  const topicOf = new Map(memory.map(item => [item.sourceMessageId, item.topic]));
  const threads = pages.threads(db, 0, 100_000).map(({ item }) => item);
  const threadTopics = new Map((db.prepare("SELECT id, thread_id AS thread FROM messages WHERE topic IS NOT NULL AND thread_id IS NOT NULL").all() as { id: string; thread: string }[])
    .filter(({ id }) => topicOf.has(id)).map(({ id, thread }) => [thread, topicOf.get(id)!]));
  const message = db.prepare("SELECT text FROM messages WHERE id = ?");
  const describe = (scope: SearchScope, id: string, channelId: string, ts: string, topic: string, text: string): Target => ({ scope, id, channel: channels.get(channelId)!, year: ts.slice(0, 4), topic, text });
  const sentences = [...documentFacts.map(fact => ({ title: fact.title, sentence: fact.sentence })), ...problems.map(problem => ({ title: `Postmortem: ${problem.topic}`, sentence: problem.cause }))];
  return [
    ...memory.map(item => describe("messages", item.sourceMessageId, item.channelId, item.ts, item.topic, (message.get(item.sourceMessageId) as { text: string }).text)),
    ...memory.map(item => describe("memory", item.id, item.channelId, item.ts, item.topic, String(memoryRow(item).statement))),
    // Only threads whose summary tells the story. Other summaries repeat the first message.
    ...threads.filter(item => threadTopics.has(item.id) && item.summary.includes("Outcome: ")).map(item => describe("threads", item.id, item.channelId, item.lastTs, threadTopics.get(item.id)!, String(threadRow(item).summary))),
    ...pages.documents(db, 0, 10_000).flatMap(({ item }) => {
      const fact = sentences.find(({ title }) => title === item.title);
      return fact ? documentRows(item).filter(row => String(row.text).includes(fact.sentence))
        .map(row => describe("documents", String(row.id), item.channelId, item.ts, item.title.replace("Postmortem: ", ""), String(row.text))) : [];
    }),
  ].filter(target => readable.has([...channels].find(([, name]) => name === target.channel)![0]));
}

/** The same seed gives the same targets. Each topic is used once, and the years take turns. */
export function pickTargets(db: DatabaseSync, viewerId: string, seed: number): Target[] {
  const random = new Random(seed);
  const all = candidates(db, viewerId);
  const used = new Set<string>();
  // Threads and documents first, because they have the fewest candidates.
  return (["threads", "documents", "memory", "messages"] as const).flatMap(scope => {
    const pool = random.sample(all.filter(target => target.scope === scope), all.filter(target => target.scope === scope).length);
    const years = [...new Set(pool.map(target => target.year))].sort();
    const chosen: Target[] = [];
    for (let turn = 0; chosen.length < wanted[scope] && turn < pool.length * years.length; turn++) {
      const next = pool.find(target => target.year === years[turn % years.length] && !used.has(target.topic));
      if (!next) continue;
      used.add(next.topic);
      chosen.push(next);
    }
    return chosen;
  });
}

/** Words of the query that also occur in the text, compared by stem and by a common beginning of five letters. */
export function sharedWords(query: string, text: string): string[] {
  const inText = queryWords(text).map(word => ({ word, stem: stem(word) }));
  return queryWords(query).filter(word => inText.some(other => other.stem === stem(word) || (word.length >= 5 && other.word.length >= 5 && word.slice(0, 5) === other.word.slice(0, 5))));
}

