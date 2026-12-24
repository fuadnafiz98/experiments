/** Kind 9: eight people search at once while two post. Every answer has to be right and in time. */
import { type Corpus, idSet } from "./hard2-corpus";
import type { Draft } from "./hard2-find";
import { exporting, type InventedWords, posting, removing, searching, smallSearch, smokePhrases, step } from "./hard2-steps";
import type { ActionScenario, Crowd, Step } from "./hard2-types";

/** What a person should wait at most while ten work at the same time. Set as a goal before anything was measured. */
export const budgets = { list: 800, words: 1_000, counted: 1_500, hybrid: 1_500, export: 2_000, post: 1_000 } as const;

const searchesEach = 3;
const postsEach = 3;

export function load(corpus: Corpus, invented: InventedWords, leaving: string): Draft<ActionScenario>[] {
  const channel = (name: string) => corpus.channel(name).id;
  const pool = corpus.outsiders().filter(id => id !== leaving);
  const drafts: Draft<ActionScenario>[] = [];
  type Make = (as: string, person: number, turn: number) => Step;

  const mix = (title: string, make: Make, { searchers, postInto = "general", smoke }: { searchers?: string[]; postInto?: string; smoke?: true } = {}) => {
    const chosen = searchers ?? corpus.random.sample(pool, 8);
    const posters = corpus.random.sample(pool.filter(id => !chosen.includes(id)), 2);
    const posts = posters.map((as, who) => Array.from({ length: postsEach }, (_, turn) => ({ as, word: invented.next(), name: `$post${who + 1}${turn + 1}` })));
    const crowd: Crowd = {
      name: "eight search, two post",
      together: [
        ...chosen.map((as, person) => ({ as, does: "search" as const, steps: Array.from({ length: searchesEach }, (_, turn) => make(as, person, turn)) })),
        ...posts.map((own, who) => ({ as: posters[who]!, does: "post" as const, steps: own.map(({ as, word, name }, turn) => ({ ...posting(`post ${turn + 1}`, as, channel(postInto), `Please keep the ${word} dry.`, name), budgetMs: budgets.post })) })),
      ],
    };
    drafts.push({
      kind: "concurrency", form: "actions", title, asker: corpus.asker(chosen[0]!), ...(smoke ? { smoke } : {}),
      pass: `All ${8 * searchesEach} answers are right and within the time stated for each request, all ${2 * postsEach} posts take at most ${budgets.post} ms, and each post is in the first search after them.`,
      actions: [crowd, ...posts.flat().map(({ word, name }, index) => step(`find post ${index + 1}`, chosen[index % 8]!, searching(word, { open: true, facets: true }), { exactlySaved: [name], total: 1 }))],
      cleanup: posts.flat().flatMap(({ as, name }) => removing(as, name)),
    });
  };
  const named = (person: number, turn: number, what: string) => `person ${person + 1}, ${turn + 1}: ${what}`;

  mix("Different phrases in different channels", (as, person, turn) => { const { text, ids } = smallSearch(corpus, as); return step(named(person, turn, text), as, searching(text, { limit: 100 }), { exactly: idSet(ids) }, { budgetMs: budgets.words }); });
  { const text = "\"solar panel\" in:sales after:2024";
    mix("All eight type the same", (as, person, turn) => step(named(person, turn, text), as, searching(text, { limit: 100 }), { exactly: idSet(corpus.messages(as, { phrase: "solar panel", channel: "sales", from: "2025-01-01" }).map(({ id }) => id)) }, { budgetMs: budgets.words })); }
  mix("Newest messages of a channel", (as, person, turn) => {
    const { name } = corpus.random.pick(corpus.company.channels.filter(({ kind }) => kind === "public"));
    return step(named(person, turn, name), as, searching(`in:${name}`, { sort: "newest" }), { sequence: corpus.messages(as, { channel: name }).slice(0, 20).map(({ id }) => id) }, { budgetMs: budgets.list });
  });
  mix("Counts of everything a person can read", (as, person, turn) => {
    const { name, id } = corpus.random.pick(corpus.company.channels.filter(({ kind }) => kind === "public"));
    const counts = corpus.counts(as, "messages", [id]);
    return step(named(person, turn, `counts of ${name}`), as, searching(`in:${name}`, { sort: "newest", facets: true }), { total: counts.total, facets: { author: counts.author, year: counts.year } }, { budgetMs: budgets.counted });
  });
  mix("One result for each thread", (as, person, turn) => {
    const { text, ids } = smallSearch(corpus, as);
    return step(named(person, turn, text), as, searching(text, { limit: 100, onePerThread: true }), { conversations: idSet(ids.map(id => corpus.message(id).threadId ?? id)) }, { budgetMs: budgets.words });
  });
  { const topics = corpus.company.memory.filter(({ kind, channelId, topic }) => kind === "decision" && !topic.endsWith(" owner") && corpus.channel(channelId).kind === "public");
    /** The first words of what was written. This only shows that hybrid search stays right under load, not that it is clever. */
    const opening = (text: string) => text.split(/[:;,.]/)[0]!.split(" ").slice(0, 9).join(" ");
    mix("Hybrid search with the words of a decision", (as, person, turn) => { const { statement, sourceMessageId } = corpus.random.pick(topics); return step(named(person, turn, opening(statement)), as, searching(opening(statement), { mode: "hybrid" }), { first: [sourceMessageId] }, { budgetMs: budgets.hybrid }); });
    mix("Memory and documents side by side", (as, person, turn) => {
      if (person % 2) { const { title, id } = corpus.random.pick(corpus.company.documents); return step(named(person, turn, title), as, searching(title, { scope: "documents", mode: "hybrid" }), { first: [id] }, { budgetMs: budgets.hybrid }); }
      const { statement, id } = corpus.random.pick(topics);
      return step(named(person, turn, opening(statement)), as, searching(opening(statement), { scope: "memory", mode: "hybrid" }), { first: [id] }, { budgetMs: budgets.hybrid });
    }); }
  { const secret = corpus.secret("salary band");
    const members = corpus.channel("compensation").memberIds;
    mix("Members and outsiders of a private channel at the same time", (as, person, turn) => step(named(person, turn, secret.secret), as, searching(`"${secret.secret}"`, { facets: true }), members.includes(as) ? { exactly: idSet([secret.message.id]), total: 1 } : { none: true }, { budgetMs: budgets.counted }),
      { searchers: [...members, ...corpus.random.sample(pool, 4)] }); }
  { const lists = new Map<number, { name: string; ids: string[] }>();
    mix("Everybody turns pages", (as, person, turn) => {
      if (!lists.has(person)) { const { name } = corpus.random.pick(corpus.company.channels.filter(({ kind }) => kind === "public")); lists.set(person, { name, ids: corpus.messages(as, { channel: name }).map(({ id }) => id) }); }
      const { name, ids } = lists.get(person)!;
      return step(named(person, turn, `page ${turn + 1} of ${name}`), as, searching(`in:${name}`, { sort: "newest", limit: 25, ...(turn ? { cursor: `$page${person + 1}${turn}` } : {}) }), { sequence: ids.slice(turn * 25, (turn + 1) * 25) }, { budgetMs: budgets.list, save: `$page${person + 1}${turn + 1}` });
    }); }
  mix("Two export while six search", (as, person, turn) => {
    const { text, ids } = smallSearch(corpus, as);
    return person < 2 ? step(named(person, turn, `export ${text}`), as, exporting(text, "json"), { exactly: idSet(ids), truncated: false }, { budgetMs: budgets.export }) : step(named(person, turn, text), as, searching(text, { limit: 100 }), { exactly: idSet(ids) }, { budgetMs: budgets.words });
  });
  { const prefixes = ["turbid", "barom", "relay"];
    mix("Beginnings of words and required words", (as, person, turn) => {
      const { name } = corpus.random.pick(corpus.company.channels.filter(({ kind, name }) => kind === "public" && name !== "training"));
      const prefix = prefixes[(person + turn) % prefixes.length]!;
      const found = person % 2 ? corpus.messages(as, { channel: name, prefix, from: "2025-01-01" }) : corpus.messages(as, { channel: name, all: ["barometer"], from: "2025-01-01" });
      const text = `${person % 2 ? `${prefix}*` : "+barometer"} in:${name} after:2024`;
      return step(named(person, turn, text), as, searching(text, { limit: 100 }), { exactly: idSet(found.map(({ id }) => id)) }, { budgetMs: budgets.words });
    }); }
  mix("Everybody reads the channel that two write into", (as, person, turn) => {
    const writers = corpus.random.pick(corpus.messages(as, { channel: "support" })).authorId;
    return step(named(person, turn, "support by person"), as, searching(`in:support from:"${corpus.person(writers).name}"`, { sort: "newest" }), { sequence: corpus.messages(as, { channel: "support", author: writers }).slice(0, 20).map(({ id }) => id) }, { budgetMs: budgets.list });
  }, { postInto: "support" });
  mix("Phrases, for the runner", (as, person, turn) => { const { text, ids } = smallSearch(corpus, as, smokePhrases); return step(named(person, turn, text), as, searching(text, { limit: 100 }), { exactly: idSet(ids) }, { budgetMs: budgets.words }); }, { smoke: true });
  return drafts;
}
