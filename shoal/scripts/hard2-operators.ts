/** Kind 7: what the search box and its buttons promise. Every expected set is counted in the corpus. */
import { type Corpus, dayOf, digestOf, idSet, type MessageRule, required } from "./hard2-corpus";
import type { Draft } from "./hard2-find";
import { exporting, type InventedWords, posting, removing, searching, step } from "./hard2-steps";
import type { ActionScenario, Action, Expect, Step } from "./hard2-types";
import type { ExactSearch, Wording } from "./hard2-wording";

export function operators(corpus: Corpus, invented: InventedWords, { operators: own, hasSmoke }: Wording): Draft<ActionScenario>[] {
  const drafts: Draft<ActionScenario>[] = [];
  const channel = (name: string) => corpus.channel(name).id;
  const ids = (messages: { id: string }[]) => messages.map(({ id }) => id);
  const conversations = (messages: { id: string; threadId: string | null }[]) => [...new Set(messages.map(({ id, threadId }) => threadId ?? id))];
  const add = (title: string, as: string, actions: Action[], pass: string, more: Partial<Draft<ActionScenario>> = {}) =>
    drafts.push({ kind: "operators and features", form: "actions", title, asker: corpus.asker(as), actions, cleanup: [], pass, ...more });
  const everyResult = "All pages together hold exactly the messages that meet the text, no more and no fewer, and the total says the same.";
  /** One text whose whole result is known. */
  const exact = ({ title, text, rule, missingFeature }: ExactSearch) => {
    // Somebody for whom there is something to find. "from:me" has nothing for a person who shared nothing.
    let as = "", found: ReturnType<Corpus["messages"]> = [];
    for (let attempt = 0; attempt < 50 && !found.length; attempt++) { as = corpus.anybody().id; found = corpus.messages(as, rule(as)); }
    if (!found.length) throw new Error(`Nothing meets ${text}.`);
    add(title, as, [step(text, as, searching(text, { limit: 100, facets: true }), { exactly: idSet(ids(found)), total: found.length }, { pages: 40 })], everyResult, missingFeature ? { missingFeature } : {});
  };
  for (const make of own.exact) exact(make(corpus));

  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { phrase: own.perThread.phrase, from: own.perThread.from, to: own.perThread.to });
    add("One result for each thread", as, [step("one per thread", as, searching(own.perThread.text, { onePerThread: true, facets: true, limit: 100 }), { conversations: idSet(conversations(found)), threads: conversations(found).length, total: found.length }, { pages: 20 })],
      "Each conversation with a match is there once, and both numbers are right."); }

  const paged = (title: string, text: string, rule: MessageRule, direction: "newest" | "oldest", limit: number, more: Partial<Draft<ActionScenario>> = {}) => {
    const as = corpus.anybody().id;
    const found = ids(corpus.messages(as, rule));
    // Of two messages at the same millisecond the one with the smaller id comes first both ways, but none are.
    if (direction === "oldest") found.reverse();
    add(title, as, [step(text, as, searching(text, { sort: direction, limit }), { exactly: idSet(found), order: digestOf(found) }, { pages: 60 })], `The cursor leads through all ${found.length} messages, ${direction} first, without a gap or a repetition.`, more);
  };
  for (const make of own.paged) {
    const { title, text, rule, direction, limit, smoke } = make(corpus);
    if (!smoke || hasSmoke) paged(title, text, rule, direction, limit, smoke ? { smoke } : {});
  }

  { const [as, writer] = [corpus.anybody().id, corpus.anybody().id];
    const all = ids(corpus.messages(as, { channel: own.stays.channel }));
    const page = (name: string, from: number, more: Partial<Step>, cursor?: string): Step => step(name, as, searching(`in:${own.stays.channel}`, { sort: "newest", limit: 10, open: true, ...(cursor ? { cursor } : {}) }), { sequence: all.slice(from, from + 10) }, more);
    add("Pages stay in place while somebody posts", as, [page("first page", 0, { save: "$second" }), posting("somebody posts", writer, channel(own.stays.channel), own.stays.text.replace("{}", invented.next()), "$post"), page("second page", 10, { save: "$third" }, "$second"), page("third page", 20, {}, "$third")],
      "The second and third page go on exactly where the first ended.", { cleanup: removing(writer, "$post") }); }

  { const as = corpus.anybody().id;
    const found = corpus.messages(as, own.json);
    add("Export as JSON", as, [step("json", as, exporting(`"${own.json.phrase}" in:${own.json.channel}`, "json", { sort: "newest" }), { exactly: idSet(ids(found)), order: digestOf(ids(found)), rows: found.length, truncated: false })], "The file has every match once, newest first, and says that it is complete."); }
  { const as = corpus.anybody().id;
    const shared = (channel: string) => corpus.messages(as, { channel, hasDocument: true });
    const place = required(own.csv.find(channel => shared(channel).length), "channel with a shared document");
    const found = shared(place);
    add("Export as CSV with quotation marks in the text", as, [step("csv", as, exporting(`has:document in:${place}`, "csv", { sort: "newest" }), { exactly: idSet(ids(found)), rows: found.length, cell: { row: found[0]!.id, column: "text", value: found[0]!.text } })], "Every match is one row, and a text with quotation marks comes back unchanged."); }
  { const as = corpus.anybody().id;
    const readable = corpus.readable(as);
    const found = corpus.company.memory.filter(({ kind, channelId, ts }) => kind === own.records.kind && readable.has(channelId) && own.records.holds(ts)).map(({ id }) => id);
    add(`Export of all ${own.records.kind}s of a year`, as, [step("json", as, exporting(own.records.text, "json", { scope: "memory", kinds: [own.records.kind] }), { exactly: idSet(found), rows: found.length, truncated: false })], own.records.pass); }

  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { phrase: own.beside.phrase, from: own.beside.from, to: own.beside.to });
    const perChannel: Record<string, number> = {};
    for (const message of found) perChannel[message.channelId] = (perChannel[message.channelId] ?? 0) + 1;
    const [chosen] = Object.entries(perChannel).sort((a, b) => b[1] - a[1])[0]!;
    add("Counts beside a chosen channel", as, [step("with a choice", as, searching(own.beside.text, { channelIds: [chosen], facets: true }), { total: perChannel[chosen], facets: { channel: perChannel } })],
      "The total is that of the chosen channel, and the counts of all other channels stay, so that another can be added."); }
  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { phrase: own.noMonth.phrase });
    add("A month that does not exist", as, [step("wrong date", as, searching(`"${own.noMonth.phrase}" after:${own.noMonth.date}`, { limit: 100, facets: true }), { notice: own.noMonth.date, exactly: idSet(ids(found)), total: found.length }, { pages: 20 }), step("nothing can match", as, searching(own.noMonth.never, { facets: true }), { none: true })],
      "The page says that the date was not understood and applies the rest. A period that ends before it begins has no result."); }
  { const as = corpus.anybody().id;
    const numbered = corpus.messages(as).flatMap(message => { const number = message.text.match(/^Ticket (\d{4}) is mine\./)?.[1]; return number && corpus.messages(as, { all: [number] }).length === 1 ? [{ message, number }] : []; });
    const [one, two, three] = corpus.random.sample(numbered, 3);
    const only = (message: { id: string }): Expect => ({ first: [message.id] });
    add("Ticket numbers", as, [
      step("as a phrase", as, searching(`"ticket ${one!.number}"`, { facets: true }), { exactly: idSet([one!.message.id]), total: 1 }), step("in plain words", as, searching(own.ticket(two!.number), { mode: "hybrid" }), only(two!.message)), step("the number alone", as, searching(three!.number, { mode: "hybrid", sort: "newest" }), only(three!.message)),
    ], "Each number leads to its one message."); }
  { const as = corpus.anybody().id;
    const target = corpus.decision(own.day.topic);
    const day = dayOf(target.ts);
    const next = new Date(Date.parse(day) + 86_400_000).toISOString().slice(0, 10);
    const inDay = corpus.messages(as, { channel: own.day.channel, from: day, to: next });
    const eve = new Date(Date.parse(day) - 86_400_000).toISOString().slice(0, 10);
    add("One single day of a channel", as, [step("the day", as, searching(`in:${own.day.channel} after:${eve} before:${next}`, { sort: "newest", limit: 100, facets: true }), { exactly: idSet(ids(inDay)), order: digestOf(ids(inDay)), total: inDay.length })], "The borders of the day are exact."); }
  return drafts;
}
