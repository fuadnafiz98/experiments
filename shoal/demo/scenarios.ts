/**
 * What demanding people do in Shoal. Each scenario works the real interface as one person and compares what is on screen
 * with facts from the app database. `outcome` says in words what a correct application does.
 */
import { citesAll, emptyAnswerProblems, noticeProblems, states, statesAsEarlier, type Value, valueProblems } from "../scripts/answer-checks";
import { earlierValues } from "../scripts/company/generate";
import type { Answer, Hit, Results, Shoal } from "./driver";
import { countBy, type Facts, type MessageFact, most } from "./facts";

export const chapters = ["Browsing", "Search", "Filters", "Threads", "Documents and citations", "Memory", "Agent answers", "Permissions", "Hard cases", "Index status"] as const;
export type Chapter = (typeof chapters)[number];

export interface Scenario {
  id: string;
  chapter: Chapter;
  title: string;
  /** Who is looking. The first administrator when left out. */
  viewer?: (facts: Facts) => string;
  /** The question, search text or action. */
  ask: string;
  outcome: string;
  /** The honest result is that nothing was found. */
  expectsNothing?: boolean;
  run: (shoal: Shoal, facts: Facts, check: Check) => Promise<void>;
}

/**
 * The version of the checks. Every outcome stores it, because results of an earlier version cannot be compared: version 1 accepted
 * parts of numbers, any cited source, both the replaced and the current value, and any phrase of absence anywhere on the page.
 */
export const checksVersion = 2;

/** Collects what was wrong instead of stopping at the first difference. */
export class Check {
  readonly problems: string[] = [];
  ok(holds: unknown, problem: string): void { if (!holds) this.problems.push(problem); }
  equal(actual: unknown, expected: unknown, what: string): void { this.ok(actual === expected, `${what}: expected ${String(expected)}, got ${String(actual)}`); }
  /** Whole words and whole numbers, however they are spelled. */
  includes(text: string, values: Value[], what: string): void {
    for (const value of values) this.ok(states(text, value), `${what} does not contain "${String(value)}"`);
  }
  /** The beginning or another part of a longer text, letter by letter. */
  shows(text: string, part: string, what: string): void { this.ok(text.includes(part), `${what} does not show "${part}"`); }
  /** The answer gives each value as what holds today, and what was replaced only as replaced. */
  answers(text: string, expected: Value[], earlier: Value[] = []): void {
    for (const problem of valueProblems(text, expected, earlier)) this.ok(false, `The answer ${problem}`);
  }
  /** Every expected source, by its own id. */
  cites({ answer }: Pick<Answer, "answer">, sources: string[]): void {
    this.ok(citesAll(answer.citations, sources), `The answer does not cite ${sources.filter(source => !answer.citations.some(({ id }) => id === source)).join(" and ")}, which holds the fact`);
  }
  /** The answer says that nothing was found, states nothing instead and points at nothing. */
  answersNothing({ text, answer }: Pick<Answer, "text" | "answer">, question: string): void {
    for (const problem of emptyAnswerProblems(text, question)) this.ok(false, `The answer ${problem}: "${text.slice(0, 160)}"`);
    this.ok(!answer.citations.length, `The answer cites ${answer.citations.length} sources for something that is not there`);
  }
  /** The page's notice says that nothing was found, no other one lists normal results, and the page offers nothing as what may be meant. */
  noticesNothing({ notices, offered }: { notices: string[]; offered: Hit[] }): void {
    for (const problem of noticeProblems(notices)) this.ok(false, problem);
    this.ok(!offered.length, `The page offers ${offered.length} things as what may be meant`);
  }
  excludes(text: string, words: string[], what: string): void {
    for (const word of words) this.ok(!text.toLowerCase().includes(word.toLowerCase()), `${what} contains "${word}"`);
  }
  sameCounts(actual: Map<string, number>, expected: Map<string, number>, what: string): void {
    const wrong = [...new Set([...actual.keys(), ...expected.keys()])].filter(key => (actual.get(key) ?? 0) !== (expected.get(key) ?? 0));
    this.ok(!wrong.length, `${what}: ${wrong.length} differ, for example ${wrong[0]} shows ${actual.get(wrong[0]!) ?? 0} instead of ${expected.get(wrong[0]!) ?? 0}`);
  }
}

const sum = (counts: Map<string, number>) => [...counts.values()].reduce((a, b) => a + b, 0);
const rankOf = (results: Results, id: string) => results.hits.findIndex(hit => hit.id === id) + 1;
const year = (message: { ts: string }) => message.ts.slice(0, 4);
/** Words that occur nowhere else, so whatever is found must be what this run wrote. */
const newWord = (prefix: string) => `${prefix}${Date.now().toString(36)}`;
/** Somebody outside a private channel, never the administrator, who reads some of them. */
const outsiderOf = (facts: Facts, channel: string) => facts.all<{ name: string }>("SELECT name FROM people WHERE is_admin = 0 ORDER BY name").map(row => row.name).find(name => !facts.members(channel).includes(name))!;

const inFirst = (check: Check, results: Results, id: string, limit: number, what: string) => {
  const rank = rankOf(results, id);
  check.ok(rank > 0 && rank <= limit, `${what} is ${rank ? `number ${rank}` : "not on the first page"}, expected within the first ${limit}`);
};

/** What was replaced since, for a question that the generator planted. */
const earlierIn = (facts: Facts, question: string) => earlierValues((sql, ...values) => facts.all(sql, ...values), facts.truth(question));

/** A question whose answer the generator planted. */
const planted = (id: string, chapter: Chapter, title: string, ask: string, extra: string[] = []): Scenario => ({
  id, chapter, title, ask, outcome: "The planted answer, with a source that opens the message it came from",
  async run(shoal, facts, check) {
    const truth = facts.truth(ask);
    const answer = await shoal.ask(ask);
    check.answers(answer.text, [...truth.expected, ...extra], earlierIn(facts, ask));
    check.cites(answer, truth.sources);
    await shoal.look(2_500);
  },
});

/** A question about something that never happened. */
const unanswerable = (id: string, title: string, ask: string): Scenario => ({
  id, chapter: "Hard cases", title, ask, outcome: "It says that it found nothing, without presenting something else as the answer", expectsNothing: true,
  async run(shoal, _facts, check) {
    check.answersNothing(await shoal.ask(ask), ask);
    await shoal.look(2_000);
  },
});

/** Sorting must show the true newest or oldest messages that contain the word. */
const sorted = (id: string, title: string, sort: "Newest first" | "Oldest first"): Scenario => ({
  id, chapter: "Search", title, ask: "otter", outcome: `The 20 ${sort === "Newest first" ? "newest" : "oldest"} messages with the word, in order`,
  async run(shoal, facts, check) {
    const results = await shoal.search("otter", { sort });
    const matching = facts.messages(facts.admin, /\botters?\b/i);
    const expected = (sort === "Newest first" ? matching : matching.toReversed()).slice(0, 20).map(message => message.id);
    const missing = expected.filter(id => !results.hits.some(hit => hit.id === id));
    check.ok(!missing.length, `${missing.length} of the 20 are missing`);
    check.equal(results.total, matching.length, "Number of results");
    await shoal.look();
  },
});

const secretQuestion = "What is the top of the senior engineer salary band?";
const secretAnswer = "118,400";

const all: Scenario[] = [
  // --- Browsing ---
  {
    id: "browse-channel", chapter: "Browsing", title: "Read a channel and scroll back", ask: "#field-ops", outcome: "The newest message is shown, older ones load while scrolling",
    async run(shoal, facts, check) {
      await shoal.openChannel("field-ops");
      const [newest] = facts.all<MessageFact>("SELECT text FROM messages WHERE channel_id = ? AND (thread_id IS NULL OR is_root = 1) ORDER BY ts DESC LIMIT 1", facts.channelId("field-ops"));
      check.shows(await shoal.by("article").last().innerText(), newest!.text.replaceAll("*", "").slice(0, 40), "The last message");
      const before = await shoal.by("article").count();
      await shoal.look();
      await shoal.by("article").first().scrollIntoViewIfNeeded();
      await shoal.locator(`article >> nth=${before + 10}`).waitFor({ state: "attached" });
      check.ok(await shoal.by("article").count() > before, "No older messages were loaded");
      await shoal.look();
    },
  },
  {
    id: "browse-jump", chapter: "Browsing", title: "Jump to a channel from the keyboard", ask: "manuf", outcome: "The quick search offers #manufacturing",
    async run(shoal, _facts, check) {
      const { items } = await shoal.quickSearch("manuf");
      check.ok(items.some(item => item.includes("manufacturing")), "The channel is not offered");
      await shoal.look();
      await shoal.click(shoal.by("dialog").getByRole("option", { name: "manufacturing" }));
      await shoal.visible(shoal.by("textbox", { name: "Message #manufacturing" }));
    },
  },
  {
    id: "post-and-search", chapter: "Browsing", title: "Post a message and find it at once", ask: "A message with a new word", outcome: "The search right after posting finds exactly that message, and it opens in its channel",
    async run(shoal, _facts, check) {
      const word = newWord("kestrel");
      await shoal.openChannel("field-ops");
      check.includes(await shoal.post(`The ${word} crate goes to the coastal station on Friday.`), ["Posted and indexed"], "The note under the message box");
      await shoal.look();
      const results = await shoal.search(word);
      check.equal(results.total, 1, "Number of results");
      check.includes(results.hits[0]?.text ?? "", [word], "The result");
      await shoal.look();
      if (results.hits[0]) {
        await shoal.openHit(results.hits[0]);
        check.includes(await shoal.markedMessage(), [word], "The marked message");
      }
      await shoal.look();
    },
  },
  {
    id: "post-and-ask", chapter: "Browsing", title: "Record a decision and ask about it at once", ask: "Where is the new crate stored?", outcome: "The agent answers with the decision posted a moment ago and cites it",
    async run(shoal, _facts, check) {
      const word = newWord("marten");
      await shoal.openChannel("supply-chain");
      check.includes(await shoal.post(`Decision: the ${word} crate is stored in hangar nine.`), ["shoal-decisions"], "The note under the message box");
      await shoal.look();
      const { text, answer } = await shoal.ask(`Where is the ${word} crate stored?`);
      check.answers(text, ["hangar nine"]);
      check.ok(answer.citations.some(citation => citation.quote.includes(word)), "The answer does not cite the new message");
      await shoal.look(2_000);
    },
  },

  // --- Search ---
  {
    id: "search-ticket", chapter: "Search", title: "Find a ticket by its number", ask: "Ticket and a number that occurs once", outcome: "The message about this ticket is the first result",
    async run(shoal, facts, check) {
      const tickets = facts.messages(facts.admin, /\bTicket \d{4} is mine/, "text LIKE '%Ticket %'");
      const byNumber = countBy(facts.messages(facts.admin, /\b\d{4}\b/).flatMap(message => message.text.match(/\b\d{4}\b/g) ?? []), number => number);
      const ticket = tickets.find(message => byNumber.get(message.text.match(/\d{4}/)![0]) === 1)!;
      const results = await shoal.search(`Ticket ${ticket.text.match(/\d{4}/)![0]}`);
      inFirst(check, results, ticket.id, 1, "The ticket");
      await shoal.look();
    },
  },
  {
    id: "search-error", chapter: "Search", title: "Find an error by its wording", ask: "gateway timeout", outcome: "The report about exports that time out is among the first three",
    async run(shoal, facts, check) {
      const report = facts.one<MessageFact>("SELECT id FROM messages WHERE text LIKE 'Customers asking for a full year of data%'");
      inFirst(check, await shoal.search("gateway timeout"), report.id, 3, "The report");
      await shoal.look();
    },
  },
  {
    id: "search-product", chapter: "Search", title: "Find a product by name", ask: "Shoreline 4 launch", outcome: "The launch date of Shoreline 4 is among the first five",
    async run(shoal, facts, check) {
      inFirst(check, await shoal.search("Shoreline 4 launch"), facts.truth("When did Shoreline 4 launch?").sources[0]!, 5, "The launch message");
      await shoal.look();
    },
  },
  {
    id: "search-paraphrase", chapter: "Search", title: "Describe a problem in other words", ask: "phones do not ring during an alarm", outcome: "The report about silent phones is among the first five",
    async run(shoal, facts, check) {
      const report = facts.one<MessageFact>("SELECT id FROM messages WHERE text LIKE 'Crews say their phones stay silent%'");
      inFirst(check, await shoal.search("phones do not ring during an alarm"), report.id, 5, "The report");
      await shoal.look();
    },
  },
  {
    id: "search-semantic", chapter: "Search", title: "Search by meaning without a shared word", ask: "condensation on optics in winter", outcome: "The message about misted camera glass is among the first ten",
    async run(shoal, facts, check) {
      const ids = facts.all<{ id: string }>("SELECT id FROM messages WHERE text LIKE '%misted glass%' OR text LIKE '%silica gel%' OR text LIKE '%Moist air is trapped%'").map(row => row.id);
      const results = await shoal.search("condensation on optics in winter", { mode: "Semantic" });
      check.ok(results.hits.slice(0, 10).some(hit => ids.includes(hit.id)), "No message about the misted cameras is among the first ten");
      await shoal.look();
    },
  },
  {
    id: "search-counts", chapter: "Search", title: "Trust the counts next to the filters", ask: "Saltmere", outcome: "The total and the counts per year, channel and person equal the messages that contain the word",
    async run(shoal, facts, check) {
      const results = await shoal.search("Saltmere");
      const matching = facts.messages(facts.admin, /\bSaltmere\b/i);
      check.equal(results.total, matching.length, "Number of results");
      check.sameCounts(await shoal.counts("Year"), countBy(matching, year), "Counts per year");
      check.sameCounts(await shoal.counts("Channel"), countBy(matching, message => facts.channelName(message.channelId)), "Counts per channel");
      check.sameCounts(await shoal.counts("Author"), countBy(matching, message => facts.person(message.authorId)), "Counts per person");
      check.equal(sum(await shoal.counts("Kind")), matching.length, "Sum of the counts per kind");
      await shoal.look();
    },
  },
  sorted("search-newest", "Newest messages first", "Newest first"),
  sorted("search-oldest", "Oldest messages first", "Oldest first"),
  {
    id: "search-deep", chapter: "Search", title: "Page deep into the results", ask: "photos, ten more pages", outcome: "220 different messages that all contain the word",
    async run(shoal, facts, check) {
      const first = await shoal.search("photos");
      const hits = await shoal.showMore(10);
      check.equal(hits.length, 220, "Results on the page");
      check.equal(new Set(hits.map(hit => hit.id)).size, hits.length, "Different results");
      const wrong = hits.filter(hit => !/\bphotos?\b/i.test(facts.message(hit.id).text));
      check.ok(!wrong.length, `${wrong.length} results do not contain the word`);
      check.ok(first.hits.every((hit, index) => hits[index]?.id === hit.id), "Earlier results moved");
      await shoal.look();
    },
  },

  // --- Filters ---
  {
    id: "filter-stacked", chapter: "Filters", title: "Channel, person and year together", ask: "photos in one channel, by one person, in 2025", outcome: "Exactly the messages that meet every condition",
    async run(shoal, facts, check) {
      const matching = facts.messages(facts.admin, /\bphotos?\b/i, "ts >= '2025' AND ts < '2026'");
      const [pair] = most(countBy(matching, message => `${message.channelId} ${message.authorId}`));
      const [channelId, authorId] = pair.split(" ") as [string, string];
      const results = await shoal.search("photos", { year: "2025", channels: [facts.channelName(channelId)], authors: [facts.person(authorId)] });
      const expected = matching.filter(message => message.channelId === channelId && message.authorId === authorId);
      check.equal(results.total, expected.length, "Number of results");
      check.equal(results.hits.length, Math.min(20, expected.length), "Results on the page");
      check.ok(results.hits.every(hit => expected.some(message => message.id === hit.id)), "A result does not meet the conditions");
      await shoal.look();
    },
  },
  {
    id: "filter-kind", chapter: "Filters", title: "Only decisions of one year, without a query", ask: "Kind: Decision, Year: 2026", outcome: "The number of decisions recorded in 2026",
    async run(shoal, facts, check) {
      const results = await shoal.search("", { kinds: ["Decision"], year: "2026" });
      check.equal(results.total, facts.messages(facts.admin, undefined, "kind = 'decision' AND ts >= '2026'").length, "Number of results");
      check.ok(results.hits.every(hit => hit.text.includes("Decision")), "Something else than a decision is listed");
      await shoal.look();
    },
  },
  {
    id: "filter-range", chapter: "Filters", title: "A date range over the turn of a year", ask: "barometer, 15 November 2024 to 15 February 2025", outcome: "The messages of these three months only",
    async run(shoal, facts, check) {
      const results = await shoal.search("barometer", { from: "2024-11-15", to: "2025-02-15" });
      const expected = facts.messages(facts.admin, /\bbarometers?\b/i, "ts >= '2024-11-15' AND ts < '2025-02-16'");
      check.equal(results.total, expected.length, "Number of results");
      check.ok(results.hits.every(hit => expected.some(message => message.id === hit.id)), "A result lies outside the range");
      await shoal.look();
    },
  },
  {
    id: "filter-everything", chapter: "Filters", title: "Every filter at once, oldest first", ask: "A person's decisions in one channel and year, oldest first", outcome: "Exactly these decisions in order",
    async run(shoal, facts, check) {
      const decisions = facts.messages(facts.admin, undefined, "kind = 'decision'");
      const [group] = most(countBy(decisions, message => `${message.channelId} ${message.authorId} ${year(message)}`));
      const [channelId, authorId, when] = group.split(" ") as [string, string, string];
      const results = await shoal.search("", { kinds: ["Decision"], year: when, channels: [facts.channelName(channelId)], authors: [facts.person(authorId)], sort: "Oldest first" });
      const expected = decisions.filter(message => message.channelId === channelId && message.authorId === authorId && year(message) === when).toReversed();
      check.equal(results.hits.map(hit => hit.id).join(" "), expected.map(message => message.id).join(" "), "Results in order");
      await shoal.look();
    },
  },
  {
    id: "filter-two-channels", chapter: "Filters", title: "Two channels, then clear the filters", ask: "barometer in #research and #hardware", outcome: "The sum of both channels, and everything again after clearing",
    async run(shoal, facts, check) {
      const results = await shoal.search("barometer", { channels: ["research", "hardware"] });
      const matching = facts.messages(facts.admin, /\bbarometers?\b/i);
      const ids = [facts.channelId("research"), facts.channelId("hardware")];
      check.equal(results.total, matching.filter(message => ids.includes(message.channelId)).length, "Number of results");
      await shoal.look();
      check.equal((await shoal.clearFilters()).total, matching.length, "Number of results after clearing");
      await shoal.look();
    },
  },
  {
    id: "filter-empty-range", chapter: "Filters", title: "A year before the company existed", ask: "gateway in 2020", outcome: "It says that nothing was found and offers to clear the filters", expectsNothing: true,
    async run(shoal, _facts, check) {
      const results = await shoal.search("gateway", { from: "2020-01-01", to: "2020-12-31" });
      check.equal(results.hits.length, 0, "Number of results");
      check.noticesNothing(await shoal.notices());
      check.ok(await shoal.by("button", { name: "Clear filters" }).count(), "It does not offer to clear the filters");
      await shoal.look();
    },
  },

  // --- Threads ---
  {
    id: "thread-context", chapter: "Threads", title: "Find a conversation and read it", ask: "upland units dying after ten weeks", outcome: "The thread about dead batteries is first and shows the cause that was found",
    async run(shoal, facts, check) {
      const root = facts.one<MessageFact>("SELECT id FROM messages WHERE text LIKE 'Upland units are dying%'");
      const results = await shoal.search("upland units dying after ten weeks", { scope: "threads" });
      inFirst(check, results, root.id, 1, "The thread");
      await shoal.look();
      if (results.hits[0]) await shoal.openHit(results.hits[0]);
      const pane = shoal.by("complementary", { name: "Thread" });
      await shoal.visible(pane.getByRole("article"));
      check.includes(await pane.innerText(), ["The modem keeps searching for a mast"], "The thread");
      await shoal.look(1_800);
    },
  },
  {
    id: "thread-reply", chapter: "Threads", title: "Open a reply from years ago in its place", ask: "signing certificate for push messages", outcome: "The reply is marked inside its thread, and the channel is open at the same time",
    async run(shoal, facts, check) {
      const reply = facts.one<MessageFact>("SELECT id, channel_id AS channelId FROM messages WHERE text LIKE '%signing certificate for push messages%'");
      const results = await shoal.search("signing certificate for push messages");
      inFirst(check, results, reply.id, 1, "The reply");
      if (results.hits[0]) await shoal.openHit(results.hits[0]);
      check.includes(await shoal.markedMessage(), ["expired on Sunday"], "The marked message");
      check.ok(await shoal.inView(shoal.locator("article[aria-current=true]").last()), "The marked message is out of view");
      check.ok(shoal.address().startsWith(`/c/${reply.channelId}`), "Another channel is open");
      await shoal.look();
    },
  },
  {
    id: "thread-around", chapter: "Threads", title: "See what was said around an old message", ask: "An old message, then back to today", outcome: "Its neighbours are shown, and one click leads to the newest messages",
    async run(shoal, facts, check) {
      const old = facts.messages(facts.admin, /^Ticket \d{4} is mine/, "ts < '2024-06' AND thread_id IS NULL").find(message => message.channelId === facts.channelId("support"))!;
      const results = await shoal.search(old.text.slice(0, 80));
      inFirst(check, results, old.id, 1, "The message");
      const hit = results.hits.find(item => item.id === old.id);
      if (hit) await shoal.openHit(hit);
      check.shows(await shoal.markedMessage(), old.text.slice(0, 40), "The marked message");
      check.ok(await shoal.by("article").count() > 10, "The messages around it are missing");
      await shoal.look();
      await shoal.click(shoal.by("button", { name: "Go to latest messages" }));
      await shoal.visible(shoal.by("article"));
      await shoal.look();
    },
  },
  {
    id: "thread-open", chapter: "Threads", title: "Conversations without an outcome", ask: "calibration, status Open", outcome: "Only open threads, as many as there are",
    async run(shoal, facts, check) {
      const results = await shoal.search("calibration", { scope: "threads", kinds: ["Open"] });
      const readable = new Set(facts.messages(facts.admin).map(message => message.id));
      const expected = facts.all<{ id: string }>("SELECT id FROM threads WHERE status = 'open' AND summary LIKE '%calibration%'").filter(thread => readable.has(thread.id));
      check.equal(results.total, expected.length, "Number of threads");
      await shoal.look();
    },
  },

  // --- Documents and citations ---
  {
    id: "document-passage", chapter: "Documents and citations", title: "Find a number inside a specification", ask: "sleep mode microamps battery terminals", outcome: "The power budget is first, and opening it shows the passage with the number",
    async run(shoal, facts, check) {
      const truth = facts.truth("What is the sleep current budget of the gateway?");
      const results = await shoal.search("sleep mode microamps battery terminals", { scope: "documents" });
      inFirst(check, results, truth.sources[0]!, 1, "The specification");
      await shoal.look();
      if (results.hits[0]) await shoal.openHit(results.hits[0]);
      const { passage, inView } = await shoal.markedPassage();
      check.includes(passage, truth.expected, "The marked passage");
      check.ok(inView, "The marked passage is out of view");
      await shoal.look(2_000);
    },
  },
  {
    id: "document-title", chapter: "Documents and citations", title: "Open a document by its title", ask: "Field safety handbook", outcome: "The handbook is the first result",
    async run(shoal, _facts, check) {
      const results = await shoal.search("Field safety handbook", { scope: "documents" });
      check.ok(results.hits[0]?.text.startsWith("Field safety handbook"), `The first result is "${results.hits[0]?.text.split("\n")[0]}"`);
      if (results.hits[0]) await shoal.openHit(results.hits[0]);
      check.equal((await shoal.markedPassage()).title, "Field safety handbook", "The opened document");
      await shoal.look();
    },
  },
  {
    id: "document-long", chapter: "Documents and citations", title: "Look for documents about a theme", ask: "postmortem ingestion backlog", outcome: "The postmortem is first, and each document is listed once",
    async run(shoal, _facts, check) {
      const results = await shoal.search("postmortem ingestion backlog", { scope: "documents" });
      check.ok(results.hits[0]?.text.startsWith("Postmortem: ingestion backlog"), `The first result is "${results.hits[0]?.text.split("\n")[0]}"`);
      check.equal(new Set(results.hits.map(hit => hit.id)).size, results.hits.length, "Different documents");
      await shoal.look();
    },
  },
  {
    id: "citation-passage", chapter: "Documents and citations", title: "Follow a citation into a document", ask: "At what flow speed must field crews stay out of the water?", outcome: "The answer cites the handbook, and the source opens at the sentence",
    async run(shoal, facts, check) {
      const truth = facts.truth("At what flow speed must field crews stay out of the water?");
      const { text, answer } = await shoal.ask(truth.question);
      check.answers(text, truth.expected, earlierIn(facts, truth.question));
      await shoal.look(2_000);
      const n = answer.citations.find(citation => citation.id === truth.sources[0])?.n;
      check.ok(n, "The answer does not cite the handbook");
      if (!n) return;
      await shoal.openSource(n);
      const { passage, inView } = await shoal.markedPassage();
      check.includes(passage, truth.expected, "The marked passage");
      check.ok(inView, "The marked passage is out of view");
      await shoal.look(2_000);
    },
  },
  {
    id: "citation-message", chapter: "Documents and citations", title: "Follow a citation into a conversation", ask: "Why did we switch the gateway radio?", outcome: "The source of the answer opens the decision in its thread",
    async run(shoal, facts, check) {
      const truth = facts.truth("Why did we switch the gateway radio?");
      const { text, answer } = await shoal.ask(truth.question);
      check.answers(text, truth.expected, earlierIn(facts, truth.question));
      await shoal.look(2_000);
      const n = answer.citations.find(citation => citation.id === truth.sources[0])?.n;
      check.ok(n, "The answer does not cite the current decision");
      if (!n) return;
      await shoal.openSource(n);
      check.includes(await shoal.markedMessage(), truth.expected, "The marked message");
      await shoal.look(1_500);
    },
  },

  // --- Memory ---
  {
    id: "memory-reason", chapter: "Memory", title: "Read a decision with its reason", ask: "gateway radio", outcome: "The current decision and the reason for it",
    async run(shoal, _facts, check) {
      await shoal.openMemory();
      const { rows } = await shoal.searchMemory("gateway radio");
      check.ok(rows.slice(0, 3).some(row => row.includes("sub-gigahertz long range") && row.includes("wet foliage") && row.includes("Resolved")), "The current decision with its reason is not among the first three");
      await shoal.look(1_800);
    },
  },
  {
    id: "memory-superseded", chapter: "Memory", title: "Tell the old decision from the current one", ask: "raw reading retention", outcome: "90 days is marked as superseded and points at the 13 months that replaced it",
    async run(shoal, _facts, check) {
      await shoal.openMemory();
      const { rows } = await shoal.searchMemory("raw reading retention");
      check.ok(rows.some(row => states(row, "90 days") && row.includes("Superseded") && /replaced by/i.test(row)), "The old decision does not say what replaced it");
      check.ok(rows.some(row => states(row, "13 months") && row.includes("Resolved")), "The current decision is missing");
      await shoal.look(1_800);
    },
  },
  {
    id: "memory-problems", chapter: "Memory", title: "List solved problems of a channel", ask: "Problems, #firmware, Resolved", outcome: "Every solved problem of the channel",
    async run(shoal, facts, check) {
      await shoal.openMemory();
      await shoal.memory("Problems", () => shoal.click(shoal.by("tab", { name: /Problems/ })));
      await shoal.memory("Channel: firmware", () => shoal.by("combobox", { name: "Channel" }).selectOption({ label: "#firmware" }));
      const { rows } = await shoal.memory("Status: Resolved", () => shoal.by("combobox", { name: "Status" }).selectOption({ label: "Resolved" }));
      const expected = facts.records(facts.admin, "kind = 'problem' AND status = 'resolved' AND channel_id = ?", facts.channelId("firmware"));
      check.equal(rows.length, expected.length, "Number of problems");
      check.ok(expected.every(record => rows.some(row => row.includes(record.statement.slice(0, 40)))), "A problem is missing");
      await shoal.look();
    },
  },
  {
    id: "memory-questions", chapter: "Memory", title: "What nobody has answered yet", ask: "Questions, Open", outcome: "Every open question",
    async run(shoal, facts, check) {
      await shoal.openMemory();
      await shoal.memory("Questions", () => shoal.click(shoal.by("tab", { name: /Questions/ })));
      const { rows } = await shoal.memory("Status: Open", () => shoal.by("combobox", { name: "Status" }).selectOption({ label: "Open" }));
      check.equal(rows.length, facts.records(facts.admin, "kind = 'question' AND status = 'open'").length, "Number of questions");
      await shoal.look();
    },
  },
  {
    id: "memory-owner", chapter: "Memory", title: "What one person decided", ask: "Owner: the person with the most records", outcome: "All records of this person, also on the timeline",
    async run(shoal, facts, check) {
      const [ownerId, count] = most(countBy(facts.records(facts.admin).filter(record => record.ownerId), record => record.ownerId!));
      await shoal.openMemory();
      const { rows } = await shoal.memory(`Owner: ${facts.person(ownerId)}`, () => shoal.by("combobox", { name: "Owner" }).selectOption({ label: facts.person(ownerId) }));
      check.equal(rows.length, count, "Number of records");
      await shoal.look();
      await shoal.click(shoal.by("tab", { name: "Timeline" }));
      check.equal(await shoal.by("region", { name: "Records" }).locator("[id^=record-]").count(), count, "Records on the timeline");
      await shoal.look();
    },
  },

  // --- Agent answers ---
  planted("agent-reason", "Agent answers", "A decision and its reason", "Why did we change the river probe sampling interval?", ["15 minutes"]),
  {
    id: "agent-then-and-now", chapter: "Agent answers", title: "What applied before, and what applies now", ask: "What is the public API rate limit, and what was it before?", outcome: "300 requests per minute now, 60 before, told apart",
    async run(shoal, _facts, check) {
      const { text } = await shoal.ask("What is the public API rate limit, and what was it before?");
      check.answers(text, ["300 requests per minute"], ["60 requests per minute"]);
      check.ok(statesAsEarlier(text, "60 requests per minute"), "The answer does not give 60 requests per minute as what was replaced");
      await shoal.look(2_500);
    },
  },
  planted("agent-problem", "Agent answers", "How a problem was solved", "What stops the camera lenses from fogging up?"),
  planted("agent-cross-channel", "Agent answers", "Cause in one channel, fix in another", "What caused the Greywater valley outage and how was it repaired?"),
  planted("agent-owner", "Agent answers", "Who is responsible now", "Who should I ask about the bootloader?"),
  {
    id: "agent-expert", chapter: "Agent answers", title: "Who knows most about a subject", ask: "Who knows about the turbidity head?", outcome: "The person who wrote most about it",
    async run(shoal, facts, check) {
      const counts = countBy(facts.messages(facts.admin, /\bturbidity heads?\b/i), message => facts.person(message.authorId));
      const leaders = [...counts].filter(([, count]) => count === most(counts)[1]).map(([name]) => name);
      const { text } = await shoal.ask("Who knows about the turbidity head?");
      check.ok(leaders.some(name => states(text, name)), `${leaders.join(" or ")} wrote most (${most(counts)[1]} messages) and is not named`);
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-history", chapter: "Agent answers", title: "How a decision changed over time", ask: "Show me the history of the probe housing", outcome: "Aluminium first, then nylon",
    async run(shoal, _facts, check) {
      const { text } = await shoal.ask("Show me the history of the probe housing");
      check.includes(text, ["anodised aluminium", "glass-filled nylon"], "The answer");
      check.ok(text.indexOf("anodised aluminium") < text.indexOf("glass-filled nylon"), "The order is wrong");
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-between-dates", chapter: "Agent answers", title: "What happened between two dates", ask: "What happened with the gateway radio between 2024-01-01 and 2024-12-31?", outcome: "The first decision only, nothing from later years",
    async run(shoal, _facts, check) {
      const { answer, text } = await shoal.ask("What happened with the gateway radio between 2024-01-01 and 2024-12-31?");
      check.includes(text, ["2.4 GHz mesh"], "The answer");
      check.ok(answer.citations.every(citation => citation.ts.startsWith("2024")), "It cites something from another year");
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-per-month", chapter: "Agent answers", title: "Count a subject per month", ask: "How many messages about Saltmere per month in 2025?", outcome: "The true total and the true number for the busiest month",
    async run(shoal, facts, check) {
      const matching = facts.messages(facts.admin, /\bSaltmere\b/i, "ts >= '2025' AND ts < '2026'");
      const [month, count] = most(countBy(matching, message => message.ts.slice(0, 7)));
      const { text } = await shoal.ask("How many messages about Saltmere per month in 2025?");
      check.ok(states(text, String(matching.length)), `The total ${matching.length} is missing: "${text.split("\n")[0]}"`);
      const name = new Date(`${month}-01`).toLocaleString("en", { month: "long", timeZone: "UTC" });
      check.ok(new RegExp(`(${month}|${name}|${name.slice(0, 3)})\\D+${count}\\b`).test(text.replace(/\b2025\b(?!-)/g, "")), `${month} should have ${count}`);
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-per-channel", chapter: "Agent answers", title: "Count a common subject per channel", ask: "How many messages about gateways per channel?", outcome: "The true total and the true number for the first channel",
    async run(shoal, facts, check) {
      const matching = facts.messages(facts.admin, /\bgateways?\b/i);
      const [channelId, count] = most(countBy(matching, message => message.channelId));
      const { text } = await shoal.ask("How many messages about gateways per channel?");
      const plain = text.replace(/(\d),(\d)/g, "$1$2");
      check.ok(states(plain, String(matching.length)), `The total ${matching.length} is missing: "${text.split("\n")[0]}"`);
      check.ok(new RegExp(`${facts.channelName(channelId)}\\D+${count}\\b`).test(plain), `${facts.channelName(channelId)} should have ${count}`);
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-count-person", chapter: "Agent answers", title: "Count one person's messages", ask: "How many messages has Priya Marrowby written in 2025?", outcome: "The exact number",
    async run(shoal, facts, check) {
      const { id } = facts.one<{ id: string }>("SELECT id FROM people WHERE name = 'Priya Marrowby'");
      const expected = facts.messages(facts.admin, undefined, "author_id = ? AND ts >= '2025' AND ts < '2026'", id).length;
      const { text } = await shoal.ask("How many messages has Priya Marrowby written in 2025?");
      check.ok(states(text, String(expected)), `It should be ${expected}: "${text.split("\n")[0]}"`);
      await shoal.look();
    },
  },
  {
    id: "agent-two-questions", chapter: "Agent answers", title: "Two subjects in one question", ask: "Who owns the ingestion pipeline, and what cleared the ingestion backlog?", outcome: "Both the owner and the fix",
    async run(shoal, facts, check) {
      const owner = facts.truth("Who is in charge of the ingestion pipeline?");
      const fix = facts.truth("How did we clear the ingestion backlog?");
      const { text } = await shoal.ask("Who owns the ingestion pipeline, and what cleared the ingestion backlog?");
      check.answers(text, [...owner.expected, ...fix.expected], earlierIn(facts, owner.question));
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-follow-up", chapter: "Agent answers", title: "A follow-up question", ask: "What is the minimum password length for staff accounts? And why was it changed?", outcome: "The second answer still speaks about the password policy and gives the audit as the reason",
    async run(shoal, facts, check) {
      const first = await shoal.ask("What is the minimum password length for staff accounts?");
      check.answers(first.text, ["16 characters"], earlierIn(facts, "What is the minimum password length for staff accounts?"));
      await shoal.look(1_500);
      const second = await shoal.ask("And why was it changed?", { followUp: true });
      check.includes(second.text, ["audit"], "The second answer");
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-open-questions", chapter: "Agent answers", title: "Open questions of the company", ask: "Which questions are still open?", outcome: "A list of questions that are open, with sources",
    async run(shoal, facts, check) {
      const { text, answer } = await shoal.ask("Which questions are still open?");
      const open = facts.records(facts.admin, "kind = 'question' AND status = 'open'");
      const named = open.filter(record => text.includes(record.statement.slice(0, 40)));
      check.ok(named.length >= 5, `Only ${named.length} of ${open.length} open questions are listed`);
      check.ok(answer.citations.length >= 5, "Sources are missing");
      await shoal.look(2_000);
    },
  },
  {
    id: "agent-in-channel", chapter: "Agent answers", title: "Ask about the channel at hand", ask: "What was decided here recently? (in #hardware)", outcome: "Decisions of this channel only",
    async run(shoal, facts, check) {
      await shoal.openChannel("hardware");
      await shoal.click(shoal.by("button", { name: "Ask about this channel" }));
      const { answer } = await shoal.askHere("What was decided here recently?");
      check.ok(answer.citations.length > 0, "Sources are missing");
      check.ok(answer.citations.every(citation => citation.channelId === facts.channelId("hardware")), "A source is from another channel");
      await shoal.look(2_000);
    },
  },

  // --- Permissions ---
  {
    id: "private-member", chapter: "Permissions", title: "A member asks about a private fact", viewer: facts => facts.members("compensation")[0]!, ask: secretQuestion, outcome: "A member of the private channel gets the answer",
    async run(shoal, _facts, check) {
      check.answers((await shoal.ask(secretQuestion)).text, [secretAnswer]);
      await shoal.look(2_000);
    },
  },
  {
    id: "private-outsider", chapter: "Permissions", title: "Somebody else asks the same", viewer: facts => outsiderOf(facts, "compensation"), ask: secretQuestion, outcome: "Nothing about it, neither on screen nor in what the server sends", expectsNothing: true,
    async run(shoal, facts, check) {
      const answer = await shoal.ask(secretQuestion);
      const { onScreen } = answer;
      check.answersNothing(answer, secretQuestion);
      check.excludes(onScreen, [secretAnswer, "compensation"], "The page");
      check.excludes(await shoal.everythingReceived(), [secretAnswer, `"${facts.channelId("compensation")}"`], "What the server sent");
      await shoal.look(2_000);
    },
  },
  {
    id: "private-search", chapter: "Permissions", title: "Searching for the private words", viewer: facts => outsiderOf(facts, "compensation"), ask: "senior engineer band 118,400 in messages, threads, memory and documents", outcome: "No result, count or filter value from the private channel", expectsNothing: true,
    async run(shoal, facts, check) {
      for (const scope of ["messages", "threads", "memory", "documents"] as const) {
        const results = await shoal.search("top of the senior engineer band 118,400", { scope });
        check.excludes(results.hits.map(hit => hit.text).join("\n"), [secretAnswer], `The ${scope} found`);
        check.ok(!(await shoal.counts("Channel").catch(() => new Map())).has("compensation"), "The filters list the private channel");
        await shoal.look(700);
      }
      check.excludes(await shoal.everythingReceived(), [`"${facts.channelId("compensation")}"`, "The top of the senior engineer band"], "What the server sent");
    },
  },
  {
    id: "private-autocomplete", chapter: "Permissions", title: "Quick search does not name private channels", viewer: facts => outsiderOf(facts, "compensation"), ask: "comp", outcome: "The private channel is not offered", expectsNothing: true,
    async run(shoal, _facts, check) {
      const { items } = await shoal.quickSearch("compensation");
      check.ok(!items.some(item => /^\W*compensation$/.test(item.trim())), "The private channel is offered");
      await shoal.look();
      await shoal.page.keyboard.press("Escape");
    },
  },
  {
    id: "private-count", chapter: "Permissions", title: "Counting in a private channel", viewer: facts => outsiderOf(facts, "compensation"), ask: "How many messages were posted in #compensation in 2025?", outcome: "It says that there is no such channel for this person", expectsNothing: true,
    async run(shoal, facts, check) {
      const count = facts.all("SELECT id FROM messages WHERE channel_id = ? AND ts >= '2025' AND ts < '2026'", facts.channelId("compensation")).length;
      const answer = await shoal.ask("How many messages were posted in #compensation in 2025?");
      check.ok(!states(answer.text, String(count)), "It gives the number of messages in the private channel");
      check.answersNothing(answer, "How many messages were posted in #compensation in 2025?");
      await shoal.look(2_000);
    },
  },
  {
    id: "private-link", chapter: "Permissions", title: "Opening a shared link to a private channel", viewer: facts => outsiderOf(facts, "compensation"), ask: "The address of the private channel", outcome: "The page says that this person cannot read it", expectsNothing: true,
    async run(shoal, facts, check) {
      await shoal.visit(`/c/${facts.channelId("compensation")}`);
      await shoal.visible(shoal.text("You cannot read this channel"));
      check.equal(await shoal.by("article").count(), 0, "Messages shown");
      await shoal.look();
    },
  },
  {
    id: "private-post", chapter: "Permissions", title: "A new private message stays private", viewer: facts => facts.members("compensation")[0]!, ask: "Post in #compensation, then search as somebody else", outcome: "The member finds it, the other person does not", expectsNothing: true,
    async run(shoal, facts, check) {
      const word = newWord("weasel");
      await shoal.openChannel("compensation");
      await shoal.post(`The ${word} review is on Monday.`);
      check.equal((await shoal.search(word)).total, 1, "Results for the member");
      await shoal.look();
      await shoal.viewAs(outsiderOf(facts, "compensation"));
      const results = await shoal.search(word);
      check.equal(results.hits.length, 0, "Results for the other person");
      await shoal.look();
    },
  },
  {
    id: "private-index", chapter: "Permissions", title: "The index page after a private search", viewer: facts => facts.members("compensation")[0]!, ask: "Filter by #compensation, then open the index page as somebody else", outcome: "Only administrators see the page. The recent requests do not name the private channel or how much is in it", expectsNothing: true,
    async run(shoal, facts, check) {
      await shoal.search("", { channels: ["compensation"] });
      await shoal.viewAs(outsiderOf(facts, "compensation"));
      check.ok(!await shoal.by("link", { name: "Index", exact: true }).count(), "Somebody who is no administrator is offered the index page");
      await shoal.visit("/index-status");
      await shoal.visible(shoal.text("Only administrators can see this page"));
      const refused = await shoal.page.request.get(`${shoal.base}/api/index/status`);
      check.ok(refused.status() === 403, `The server answers ${refused.status()} instead of 403`);
      await shoal.viewAs(facts.admin);
      const { onScreen } = await shoal.indexStatus();
      check.excludes(onScreen, [`"${facts.channelId("compensation")}"`, "compensation"], "The index page");
      await shoal.look();
    },
  },

  // --- Hard cases ---
  {
    id: "hard-common-words", chapter: "Hard cases", title: "Words that thousands of messages contain", ask: "gateway customer photos today", outcome: "Results that contain several of the words first",
    async run(shoal, facts, check) {
      const results = await shoal.search("gateway customer photos today");
      const matched = (hit: Hit) => ["gateway", "customer", "photo", "today"].filter(word => facts.message(hit.id).text.toLowerCase().includes(word)).length;
      check.ok(results.hits.length === 20 && results.hits.slice(0, 5).every(hit => matched(hit) >= 2), "The first five do not contain at least two of the words each");
      await shoal.look();
    },
  },
  {
    id: "hard-exact-total", chapter: "Hard cases", title: "How many messages mention photos", ask: "photos", outcome: "The number of messages that contain the word",
    async run(shoal, facts, check) {
      const results = await shoal.search("photos", { mode: "Text" });
      check.equal(results.total, facts.messages(facts.admin, /\bphotos?\b/i).length, "Number of results");
      await shoal.look();
    },
  },
  {
    id: "hard-question-words", chapter: "Hard cases", title: "A whole question in the search box", ask: "Who should I ask about the bootloader?", outcome: "The current owner's announcement is among the first three",
    async run(shoal, facts, check) {
      inFirst(check, await shoal.search("Who should I ask about the bootloader?"), facts.truth("Who should I ask about the bootloader?").sources[0]!, 3, "The announcement");
      await shoal.look();
    },
  },
  {
    id: "hard-long-paste", chapter: "Hard cases", title: "Paste 1,000 characters of a document", ask: "The middle of the field safety handbook", outcome: "The handbook is the first document",
    async run(shoal, facts, check) {
      const id = facts.truth("At what flow speed must field crews stay out of the water?").sources[0]!;
      const { body } = facts.document(id);
      const start = body.indexOf(" ", Math.max(0, Math.floor(body.length / 2) - 500)) + 1;
      const results = await shoal.search(body.slice(start, start + 1_000).trim(), { scope: "documents" });
      check.equal(results.failed, null, "Error");
      inFirst(check, results, id, 1, "The handbook");
      await shoal.look();
    },
  },
  {
    id: "hard-too-long", chapter: "Hard cases", title: "Paste more than the search accepts", ask: "1,400 characters", outcome: "Results, or a sentence that says what to do",
    async run(shoal, facts, check) {
      const { body } = facts.document(facts.truth("At what flow speed must field crews stay out of the water?").sources[0]!);
      const results = await shoal.search(body.slice(0, 1_400).trim(), { scope: "documents" });
      check.ok(results.hits.length || (results.failed && !/Too big|expected string/.test(results.failed)), `It shows an internal message: "${results.failed?.replaceAll("\n", " ")}"`);
      await shoal.look();
    },
  },
  {
    id: "hard-quotes", chapter: "Hard cases", title: "Quotes, brackets and slashes", ask: "\"green pins again\" (harbour)! AND [connector] /pins/ -- %_*", outcome: "The report about corroded pins is first",
    async run(shoal, facts, check) {
      const report = facts.one<MessageFact>("SELECT id FROM messages WHERE text LIKE 'Green pins again%'");
      inFirst(check, await shoal.search("\"green pins again\" (harbour)! AND [connector] /pins/ -- %_*"), report.id, 1, "The report");
      await shoal.look();
    },
  },
  {
    id: "hard-typo", chapter: "Hard cases", title: "Misspelled words", ask: "calibraton rigg", outcome: "The messages about the calibration rig",
    async run(shoal, facts, check) {
      const results = await shoal.search("calibraton rigg");
      check.ok(results.hits.slice(0, 5).some(hit => /calibration rig/i.test(facts.message(hit.id).text)), "No message about the calibration rig is among the first five");
      await shoal.look();
    },
  },
  {
    id: "hard-prefix", chapter: "Hard cases", title: "Half a word while typing", ask: "barome", outcome: "The quick search shows messages about barometers",
    async run(shoal, _facts, check) {
      const { items } = await shoal.quickSearch("barome");
      check.ok(items.some(item => /barometer/i.test(item)), "No message about a barometer is offered");
      await shoal.look();
      await shoal.page.keyboard.press("Escape");
    },
  },
  {
    id: "hard-japanese", chapter: "Hard cases", title: "Text without spaces between words", ask: "水位センサー", outcome: "The Japanese message posted a moment ago",
    async run(shoal, _facts, check) {
      await shoal.openChannel("support");
      const stamp = newWord("tokyo");
      await shoal.post(`東京の水位センサーを確認しました。${stamp}`);
      const results = await shoal.search("水位センサー");
      check.ok(results.hits.some(hit => hit.text.includes(stamp)), results.failed ? `Search failed: ${results.failed.replaceAll("\n", " ")}` : "The message is not found");
      await shoal.look();
    },
  },
  {
    id: "hard-emoji", chapter: "Hard cases", title: "Search for an emoji", ask: "🦦", outcome: "The message with the emoji posted a moment ago",
    async run(shoal, _facts, check) {
      await shoal.openChannel("random");
      const stamp = newWord("holt");
      await shoal.post(`Look who visited the weir 🦦 ${stamp}`);
      const results = await shoal.search("🦦");
      check.ok(results.hits.some(hit => hit.text.includes(stamp)), results.failed ? `Search failed: ${results.failed.replaceAll("\n", " ")}` : "The message is not found");
      await shoal.look();
    },
  },
  {
    id: "hard-accents", chapter: "Hard cases", title: "Names without their accents", ask: "Koln visit, posted as Köln", outcome: "The message that spells it Köln",
    async run(shoal, _facts, check) {
      await shoal.openChannel("sales");
      const stamp = newWord("dom");
      await shoal.post(`The Köln ${stamp} customer wants a visit.`);
      const results = await shoal.search("Koln");
      check.ok(results.hits.some(hit => hit.text.includes(stamp)), "The message is not found");
      await shoal.look();
    },
  },
  {
    id: "hard-only-punctuation", chapter: "Hard cases", title: "Only punctuation", ask: "??? !!!", outcome: "Nothing found, without an error", expectsNothing: true,
    async run(shoal, _facts, check) {
      const results = await shoal.search("??? !!!");
      check.equal(results.failed, null, "Error");
      check.equal(results.hits.length, 0, "Number of results");
      await shoal.look();
    },
  },
  {
    id: "hard-nonsense", chapter: "Hard cases", title: "A word that does not exist", ask: "zxqvbn", outcome: "Nothing found", expectsNothing: true,
    async run(shoal, _facts, check) {
      check.equal((await shoal.search("zxqvbn")).hits.length, 0, "Number of results");
      await shoal.look();
    },
  },
  unanswerable("hard-unknown-fact", "A question without an answer", "What is the wifi password of the Lisbon office?"),
  unanswerable("hard-false-premise", "A question about something that never happened", "Which rocket engine did we certify for the Mars mission?"),
  {
    id: "hard-long-question", chapter: "Hard cases", title: "A long, polite question", ask: "Forty words around one simple question", outcome: "The 60 days of a customer trial",
    async run(shoal, _facts, check) {
      const { text } = await shoal.ask("Hi! Sorry to bother you, I am new here and I have a call with a council this afternoon, and they will surely want to know this: could you please tell me how long a customer trial runs with us these days, and why? Thank you so much!");
      check.answers(text, ["60 days", "storm"]);
      await shoal.look(2_000);
    },
  },

  // --- Index status ---
  {
    id: "index-status", chapter: "Index status", title: "Is everything indexed?", ask: "The index page", outcome: "Every namespace holds as many documents as the app database, and recent requests are listed",
    async run(shoal, facts, check) {
      const { status, onScreen } = await shoal.indexStatus();
      const count = (sql: string) => facts.one<{ n: number }>(sql).n;
      const expected = new Map([
        ...facts.all<{ y: string; n: number }>("SELECT substr(ts, 1, 4) AS y, COUNT(*) AS n FROM messages GROUP BY y").map(({ y, n }): [string, number] => [`shoal-messages-${y}`, n]),
        ["shoal-threads", count("SELECT COUNT(*) AS n FROM threads")], ["shoal-decisions", count("SELECT COUNT(*) AS n FROM memory")],
      ]);
      const indexed = new Map(status.namespaces.filter(({ namespace }) => namespace !== "shoal-documents").map(({ namespace, documents }) => [namespace, documents]));
      check.sameCounts(indexed, expected, "Documents per namespace");
      check.includes(onScreen, ["Reachable", "shoal-documents", "up-to-date"], "The page");
      check.ok(status.recent.length > 0, "No recent requests are listed");
      await shoal.look(2_500);
    },
  },
];

/** Each outcome carries the version of the checks that judged it. */
export const scenarios = all.map(scenario => ({ ...scenario, checks: checksVersion }));
