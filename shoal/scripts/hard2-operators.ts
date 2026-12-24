/** Kind 7: what the search box and its buttons promise. Every expected set is counted in the corpus. */
import { type Corpus, dayOf, digestOf, idSet, type MessageRule } from "./hard2-corpus";
import type { Draft } from "./hard2-find";
import { exporting, type InventedWords, posting, removing, searching, step } from "./hard2-steps";
import type { ActionScenario, Action, Expect, Step } from "./hard2-types";

export function operators(corpus: Corpus, invented: InventedWords): Draft<ActionScenario>[] {
  const drafts: Draft<ActionScenario>[] = [];
  const channel = (name: string) => corpus.channel(name).id;
  const ids = (messages: { id: string }[]) => messages.map(({ id }) => id);
  const conversations = (messages: { id: string; threadId: string | null }[]) => [...new Set(messages.map(({ id, threadId }) => threadId ?? id))];
  const add = (title: string, as: string, actions: Action[], pass: string, more: Partial<Draft<ActionScenario>> = {}) =>
    drafts.push({ kind: "operators and features", form: "actions", title, asker: corpus.asker(as), actions, cleanup: [], pass, ...more });
  const everyResult = "All pages together hold exactly the messages that meet the text, no more and no fewer, and the total says the same.";
  /** One text whose whole result is known. */
  const exact = (title: string, text: (me: string) => string, rule: (me: string) => MessageRule, more: Partial<Draft<ActionScenario>> = {}) => {
    const as = corpus.anybody().id;
    const found = corpus.messages(as, rule(as));
    if (!found.length) throw new Error(`Nothing meets ${text(as)}.`);
    add(title, as, [step(text(as), as, searching(text(as), { limit: 100, facets: true }), { exactly: idSet(ids(found)), total: found.length }, { pages: 40 })], everyResult, more);
  };

  exact("Phrase, everywhere", () => "\"mounted upside down\"", () => ({ phrase: "mounted upside down" }));
  exact("Phrase with small words that nearly fits other texts", () => "\"out of stock\" in:supply-chain", () => ({ phrase: "out of stock", channel: "supply-chain" }));
  exact("Phrase in a channel after a year", () => "\"map view\" in:web-app after:2025", () => ({ phrase: "map view", channel: "web-app", from: "2026-01-01" }));
  exact("Beginning of a word", () => "turbid* in:research after:2024", () => ({ prefix: "turbid", channel: "research", from: "2025-01-01" }));
  exact("Beginning of a rare word", () => "calib*", () => ({ prefix: "calib" }));
  exact("Phrase without a word", () => "\"rain gauge\" -Saltmere", () => ({ phrase: "rain gauge", not: "saltmere" }), { missingFeature: "exclusion with a minus" });
  exact("Required word without another, in a channel", () => "+gateway -restart in:support", () => ({ all: ["gateway"], not: "restart", channel: "support" }), { missingFeature: "exclusion with a minus" });
  { const writer = corpus.person(corpus.anybody().id);
    exact("Person, period and required word", () => `from:"${writer.name}" after:2023 before:2026 +barometer`, () => ({ author: writer.id, from: "2024-01-01", to: "2026-01-01", all: ["barometer"] })); }
  exact("Own messages with a document", () => "from:me has:document", me => ({ author: me, hasDocument: true }));
  exact("Documents shared in a channel", () => "has:document in:research", () => ({ channel: "research", hasDocument: true }));
  exact("Either of two words in a period of months", () => "barometer|logger in:firmware after:2025-02 before:2025-11", () => ({ any: ["barometer", "logger"], channel: "firmware", from: "2025-03-01", to: "2025-11-01" }));
  exact("Two required words", () => "+barometer +logger", () => ({ all: ["barometer", "logger"] }));
  { const phrase = "needs another look";
    const [first] = corpus.messages(corpus.outsiders()[0]!, { phrase, to: "2026-01-01" });
    const writer = corpus.person(first!.authorId);
    exact("Phrase, person by handle, and a day", () => `"${phrase}" from:@${writer.handle} before:2026-01-01`, () => ({ phrase, author: writer.id, to: "2026-01-01" })); }

  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { phrase: "shows odd values", from: "2025-01-01", to: "2026-01-01" });
    add("One result for each thread", as, [step("one per thread", as, searching("\"shows odd values\" after:2024 before:2026", { onePerThread: true, facets: true, limit: 100 }), { conversations: idSet(conversations(found)), threads: conversations(found).length, total: found.length }, { pages: 20 })],
      "Each conversation with a match is there once, and both numbers are right."); }

  const paged = (title: string, text: string, rule: MessageRule, direction: "newest" | "oldest", limit: number, more: Partial<Draft<ActionScenario>> = {}) => {
    const as = corpus.anybody().id;
    const found = ids(corpus.messages(as, rule));
    // Of two messages at the same millisecond the one with the smaller id comes first both ways, but none are.
    if (direction === "oldest") found.reverse();
    add(title, as, [step(text, as, searching(text, { sort: direction, limit }), { exactly: idSet(found), order: digestOf(found) }, { pages: 60 })], `The cursor leads through all ${found.length} messages, ${direction} first, without a gap or a repetition.`, more);
  };
  paged("Newest first through some months of a channel", "in:training after:2025-02 before:2025-12", { channel: "training", from: "2025-03-01", to: "2025-12-01" }, "newest", 9);
  paged("Newest first across the turn of a year with a phrase", "\"needs a clean\" after:2025-09 before:2026-04", { phrase: "needs a clean", from: "2025-10-01", to: "2026-04-01" }, "newest", 7);
  paged("Oldest first of one person", `from:"${corpus.owner("bootloader").person.name}" after:2025-06`, { author: corpus.owner("bootloader").person.id, from: "2025-07-01" }, "oldest", 25);
  paged("Newest first of a phrase", "\"cinnamon buns\" in:random after:2024", { phrase: "cinnamon buns", channel: "random", from: "2025-01-01" }, "newest", 10, { smoke: true });

  { const [as, writer] = [corpus.anybody().id, corpus.anybody().id];
    const all = ids(corpus.messages(as, { channel: "finance-help" }));
    const page = (name: string, from: number, more: Partial<Step>, cursor?: string): Step => step(name, as, searching("in:finance-help", { sort: "newest", limit: 10, open: true, ...(cursor ? { cursor } : {}) }), { sequence: all.slice(from, from + 10) }, more);
    add("Pages stay in place while somebody posts", as, [page("first page", 0, { save: "$second" }), posting("somebody posts", writer, channel("finance-help"), `A new message about ${invented.next()}.`, "$post"), page("second page", 10, { save: "$third" }, "$second"), page("third page", 20, {}, "$third")],
      "The second and third page go on exactly where the first ended.", { cleanup: removing(writer, "$post") }); }

  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { phrase: "relay mast", channel: "field-ops" });
    add("Export as JSON", as, [step("json", as, exporting("\"relay mast\" in:field-ops", "json", { sort: "newest" }), { exactly: idSet(ids(found)), order: digestOf(ids(found)), rows: found.length, truncated: false })], "The file has every match once, newest first, and says that it is complete."); }
  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { channel: "sales", hasDocument: true });
    add("Export as CSV with quotation marks in the text", as, [step("csv", as, exporting("has:document in:sales", "csv", { sort: "newest" }), { exactly: idSet(ids(found)), rows: found.length, cell: { row: found[0]!.id, column: "text", value: found[0]!.text } })], "Every match is one row, and a text with quotation marks comes back unchanged."); }
  { const as = corpus.anybody().id;
    const readable = corpus.readable(as);
    const found = corpus.company.memory.filter(({ kind, channelId, ts }) => kind === "decision" && readable.has(channelId) && ts.startsWith("2026")).map(({ id }) => id);
    add("Export of all decisions of a year", as, [step("json", as, exporting("after:2025", "json", { scope: "memory", kinds: ["decision"] }), { exactly: idSet(found), rows: found.length, truncated: false })], "The file has every decision of 2026 that the person can read, replaced ones included."); }

  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { phrase: "price sheet", from: "2025-01-01", to: "2026-01-01" });
    const perChannel: Record<string, number> = {};
    for (const message of found) perChannel[message.channelId] = (perChannel[message.channelId] ?? 0) + 1;
    const [chosen] = Object.entries(perChannel).sort((a, b) => b[1] - a[1])[0]!;
    add("Counts beside a chosen channel", as, [step("with a choice", as, searching("\"price sheet\" after:2024 before:2026", { channelIds: [chosen], facets: true }), { total: perChannel[chosen], facets: { channel: perChannel } })],
      "The total is that of the chosen channel, and the counts of all other channels stay, so that another can be added."); }
  { const as = corpus.anybody().id;
    const found = corpus.messages(as, { phrase: "test pond" });
    add("A month that does not exist", as, [step("wrong date", as, searching("\"test pond\" after:2025-13", { limit: 100, facets: true }), { notice: "2025-13", exactly: idSet(ids(found)), total: found.length }, { pages: 20 }), step("nothing can match", as, searching("gateway after:2026 before:2025", { facets: true }), { none: true })],
      "The page says that the date was not understood and applies the rest. A period that ends before it begins has no result."); }
  { const as = corpus.anybody().id;
    const numbered = corpus.messages(as).flatMap(message => { const number = message.text.match(/^Ticket (\d{4}) is mine\./)?.[1]; return number && corpus.messages(as, { all: [number] }).length === 1 ? [{ message, number }] : []; });
    const [one, two, three] = corpus.random.sample(numbered, 3);
    const only = (message: { id: string }): Expect => ({ first: [message.id] });
    add("Ticket numbers", as, [
      step("as a phrase", as, searching(`"ticket ${one!.number}"`, { facets: true }), { exactly: idSet([one!.message.id]), total: 1 }), step("in plain words", as, searching(`who has ticket ${two!.number}`, { mode: "hybrid" }), only(two!.message)), step("the number alone", as, searching(three!.number, { mode: "hybrid", sort: "newest" }), only(three!.message)),
    ], "Each number leads to its one message."); }
  { const as = corpus.anybody().id;
    const target = corpus.decision("support hours");
    const day = dayOf(target.ts);
    const next = new Date(Date.parse(day) + 86_400_000).toISOString().slice(0, 10);
    const inDay = corpus.messages(as, { channel: "support", from: day, to: next });
    const eve = new Date(Date.parse(day) - 86_400_000).toISOString().slice(0, 10);
    add("One single day of a channel", as, [step("the day", as, searching(`in:support after:${eve} before:${next}`, { sort: "newest", limit: 100, facets: true }), { exactly: idSet(ids(inDay)), order: digestOf(ids(inDay)), total: inDay.length })], "The borders of the day are exact."); }
  return drafts;
}
