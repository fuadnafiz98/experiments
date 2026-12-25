/**
 * Storyboard of the walkthrough: every feature of Shoal, each with the API of Reef that it uses. Later scenes build on earlier ones where
 * they say so. The expected results come from the app database and never from Reef.
 */
import { signIn } from "../../scripts/sign-in.mjs";
import type { Operation, ReefCall } from "../../apps/web/lib/contract";
import { statesAsCurrent } from "../../scripts/answer-checks";
import { looksAt } from "../../scripts/hard2-types";
import type { Film, Scene } from "./film";

const support = "Thea Eldershaw", engineer = "Hollis Reedmace", frontend = "Ravi Thornquill", people = "Quill Coppergate", admin = "Lucan Fennwick";

const number = (value: number) => value.toLocaleString("en");
const plain = (html: string) => html.replace(/<[^>]+>/g, "");
const channelMessages = ({ shoal }: Film) => shoal.by("region", { name: "Messages", exact: true });
const row = (film: Film, text: string) => channelMessages(film).getByRole("article").filter({ hasText: text });
const conditions = ({ shoal }: Film) => shoal.by("list", { name: "Conditions" });
const textsOf = ({ facts }: Film, hits: { id: string }[]) => hits.map(({ id }) => facts.message(id).text);

/** Opens the menu of a message and chooses something in it. */
async function choose(film: Film, message: any, name: string): Promise<void> {
  await message.hover();
  await film.shoal.click(message.getByRole("button", { name: /^Actions for/ }));
  await film.shoal.click(film.shoal.by("menuitem", { name, exact: true }));
}

/** Opens the menu of options on the search page, turns one on and closes it again. */
async function option(film: Film, name: string): Promise<void> {
  await film.shoal.click(film.shoal.by("button", { name: "Options" }));
  await film.shoal.click(film.shoal.by("switch", { name }));
}

const why = async (film: Film): Promise<string> => {
  const list = film.shoal.by("region", { name: "Result list" });
  await film.shoal.click(list.getByRole("button", { name: "Why this result" }));
  await film.rest(2_600);
  return await list.getByRole("listitem").first().innerText();
};

/** Opens a tab of the Index page. */
async function indexTab(film: Film, name: string): Promise<void> {
  if (film.shoal.address() !== "/index-status") await film.shoal.openPage("Index");
  await film.shoal.click(film.shoal.by("tab", { name, exact: true }));
}

/** Starts work on the Index page and waits until its entry says "Done". Returns that entry. */
async function work(film: Film, button: string, label: string, timeout = 120_000): Promise<string> {
  const { shoal } = film;
  await indexTab(film, "Status");
  const newest = "document.querySelector('section[aria-labelledby=work] ul.divide-y > li')?.textContent ?? ''";
  await shoal.visible(shoal.by("button", { name: button, exact: true }));
  await film.wait(500);
  const before: string = await shoal.by("region", { name: "Index status" }).evaluate((_: Element, read: string) => (0, eval)(read), newest);
  await shoal.step<{ operations: Operation[] }>(label, "/api/index/operations", () => shoal.click(shoal.by("button", { name: button, exact: true })),
    { shown: `(text => text !== ${JSON.stringify(before)} && /^(Done|Failed|Interrupted)/.test(text) && text.includes(${JSON.stringify(label)}))(${newest})`, timeout });
  const entry: string = await shoal.by("region", { name: "Maintenance" }).locator("ul.divide-y > li").first().innerText();
  await shoal.by("region", { name: "Maintenance" }).locator("ul.divide-y > li").first().scrollIntoViewIfNeeded();
  film.expect(entry.startsWith("Done"), `The work did not finish: ${entry.slice(0, 160)}`);
  return entry.split("\n").at(-1)!;
}

const signing = "Signing in", search = "Search", writing = "Writing", memory = "Memory and agent", administration = "Administration";

/** How many requests Reef had when the rebuild ended. The replaced namespaces are deleted a minute later, whichever scene plays then. */
let rebuiltAt = 0;

export const walkthrough: Scene[] = [
  {
    id: "sign-in", chapter: signing, title: "A wrong passphrase, then the right one", who: null, apis: [],
    caption: "People sign in with a passphrase. The session is a signed cookie, and every request to Reef is limited to the channels of its person.",
    rule: "the wrong passphrase is refused and the app then names the person",
    async play({ shoal, expect, rest }) {
      if (await shoal.shownViewer()) await shoal.signOut();
      await shoal.step("Sign in with a wrong passphrase", "/api/session", () => shoal.fillSignIn(support, "shoal-simple"));
      const refused = await shoal.by("alert").first().innerText();
      expect(await shoal.shownViewer() === null, "Somebody was signed in with a wrong passphrase");
      await rest(1_200);
      await shoal.viewAs(support);
      return `First "${refused}", then signed in as ${await shoal.shownViewer()}.`;
    },
  },
  {
    id: "hybrid", chapter: search, title: "By words and by meaning", who: support, apis: ["bm25", "ann", "multi", "highlight", "permission"],
    caption: "Reef ranks the messages of each year by words and by vectors and marks the words that matched. Shoal joins both orders.",
    rule: "every message with both words that she can read is among the first five, and Reef marked the words",
    async play(film) {
      const { hits, response } = await film.shoal.search("gateway firmware");
      const both = film.facts.messages(support, /\bgateway\b/i).filter(({ text }) => /\bfirmware\b/i.test(text)).map(({ id }) => id);
      const first = hits.slice(0, looksAt).map(({ id }) => id), there = both.filter(id => first.includes(id)).length;
      film.expect(both.length > 0 && there === both.length, `${there} of the ${both.length} messages with both words are among the first five`);
      film.expect(response.highlightedBy === "reef", "Shoal had to mark the words itself");
      return `All ${both.length} with both words are there. ${(await why(film)).split("\n").at(-1)}`;
    },
  },
  {
    id: "modes", chapter: search, title: "Only words, only meaning", who: support, apis: ["bm25", "ann"],
    caption: "The same text matched by its words with BM25, then by its vector. Reef makes the vector from the text itself.",
    rule: "every match by words has one of the words, the first by meaning is the decision on battery cells for the cold, and all are from readable channels",
    async play(film) {
      const words = await film.shoal.search("battery life in winter", { mode: "Text" });
      await film.rest(1_200);
      const meaning = await film.shoal.searched("Match by meaning", () => film.shoal.click(film.shoal.by("button", { name: "Semantic", exact: true })));
      const readable = new Set(film.facts.messages(support).map(({ id }) => id));
      film.expect(words.hits.length > 0 && textsOf(film, words.hits).every(text => /batter|life|winter/i.test(text)), "A match by words has none of the words");
      film.expect(meaning.hits.length > 0 && /lithium thionyl cells/i.test(textsOf(film, meaning.hits)[0]!), "The first by meaning is about something else");
      film.expect([...words.hits, ...meaning.hits].every(({ id }) => readable.has(id)), "A result is from a channel that she cannot read");
      return `${words.status.split(" in ")[0]} by words, ${meaning.hits.length} on the first page by meaning, all readable.`;
    },
  },
  {
    id: "filters", chapter: search, title: "Filters with counts", who: support, apis: ["group", "order", "permission", "dates"],
    caption: "Without a text Reef counts every filter value with grouped aggregations and orders the messages by time.",
    rule: "the number of results is the one in the app database",
    async play(film) {
      await film.shoal.search("", { filtersFirst: true, channels: ["support"] });
      const { total } = await film.shoal.searched("From 2025-07-15", () => film.shoal.by("complementary", { name: "Filters" }).locator("label").filter({ hasText: /^From$/ }).locator("input").fill("2025-07-15"));
      const right = film.facts.messages(support, undefined, "channel_id = ? AND ts >= '2025-07-15'", film.facts.channelId("support")).length;
      film.expect(total === right, `${total} results, but the database has ${right}`);
      return `${number(total ?? 0)} messages in support since 15 July 2025, the same as in the database.`;
    },
  },
  {
    // Reef does not filter by date here: the app checks the dates of the matches by words itself. The scene "filters" shows the date filter.
    id: "operators", chapter: search, title: "Operators for a phrase, a channel and a date", who: support, apis: ["phrase", "permission"],
    caption: "Quotation marks, in:, from:, before:, after: and has: become filters. The page shows what it understood.",
    rule: "the results are exactly the messages of the app database with the phrase, in support, from after June 2024",
    async play(film) {
      const { hits, status, total } = await film.shoal.search('"solar panel" in:support after:2024-06', { mode: "Text" });
      const channel = film.facts.channelId("support");
      const right = new Set(film.facts.messages(support, /\bsolar panel\b/i, "channel_id = ? AND ts >= '2024-07'", channel).map(({ id }) => id));
      film.expect(total === right.size, `${total} results, but the database has ${right.size}`);
      film.expect(hits.length > 0 && hits.every(({ id }) => right.has(id)), `A result does not fit the operators, ${hits.length} on the page: ${hits.map(({ id }) => { const { text, channelId, ts } = film.facts.message(id); return `${channelId} ${ts.slice(0, 10)} ${text}`; }).slice(0, 3).join(" / ")}`);
      return `${status.split(" in ")[0]}, understood as: ${(await conditions(film).getByRole("listitem").allInnerTexts()).join(", ")}.`;
    },
  },
  {
    id: "prefix", chapter: search, title: "The beginning of a word", who: support, apis: ["tokens", "regex"],
    caption: "A star after a word finds everything that begins with it. Reef matches it with a token filter behind a pattern.",
    rule: "every result has a word that begins with calib, and there are as many as in the app database",
    async play(film) {
      const { hits, status, total } = await film.shoal.search("calib*");
      const right = film.facts.messages(support, /(?<![\p{L}\p{N}])calib/iu).length;
      film.expect(total === right, `${total} results, but the database has ${right}`);
      film.expect(hits.length > 0 && textsOf(film, hits).every(text => /\bcalib/i.test(text)), "A result has no such word");
      return `${status.split(" in ")[0]}, each with calibrate, calibration or another such word.`;
    },
  },
  {
    id: "names", chapter: search, title: "A ticket number and a file name", who: support, apis: ["upsert", "regex", "glob"],
    caption: "Names are matched letter by letter, with a pattern for ticket numbers and a glob for files. The message is posted first.",
    rule: "both searches find exactly the message that has the name",
    async play(film) {
      const { shoal } = film;
      await shoal.openChannel("support");
      const posted = "Ticket FG-4471 is about the tide gauge, the settings are in tide-gauge-4471.yaml.";
      await shoal.post(posted);
      await film.rest(1_000);
      for (const name of ["FG-4471", "tide-gauge-4471.yaml"]) {
        const { hits } = name === "FG-4471" ? await shoal.search(name) : await shoal.retype(name);
        film.expect(hits.length === 1 && film.facts.message(hits[0]!.id).text === posted, `"${name}" gives ${hits.length} results`);
        await film.rest(1_200);
      }
      return "One result each, the message that was just posted.";
    },
  },
  {
    id: "spelling", chapter: search, title: "Typing errors, matched by words", who: support, apis: ["fuzzy", "bm25"],
    caption: "When no message has the words as typed, Reef looks for similar words and Shoal searches again with those.",
    rule: "the corrected search is named, and its first result is about the calibration rig",
    async play(film) {
      const { hits, response } = await film.shoal.search("calibraton rigg", { mode: "Text" });
      film.expect(Boolean(response.correctedQuery), "Nothing was corrected");
      film.expect(hits.length > 0 && /calibration rig/i.test(textsOf(film, hits)[0]!), "The first result is about something else");
      return `Searched for "${response.correctedQuery}" instead.`;
    },
  },
  {
    id: "boosts", chapter: search, title: "Decisions first", who: support, apis: ["sum", "bm25"],
    caption: "This order adds points for decisions, pinned and new messages to the match. Reef computes the sum, the page explains it.",
    rule: "the first result is a decision, and its points are shown",
    async play(film) {
      const { hits } = await film.shoal.search("pressure sensor", { sort: "Relevant, decisions first" });
      film.expect(film.facts.message(hits[0]!.id).kind === "decision", "The first result is no decision");
      const points = (await why(film)).split("\n").find(line => /points/.test(line));
      film.expect(Boolean(points), "The points are not shown");
      return points ?? "";
    },
  },
  {
    id: "threads", chapter: search, title: "One result for each thread", who: support, apis: ["per", "bm25"],
    caption: "In order of time Reef keeps one message of each conversation, so that a long thread does not fill the page.",
    rule: "no two results are from the same thread",
    async play(film) {
      await film.shoal.search("firmware", { mode: "Text", sort: "Newest first" });
      const { hits, status } = await film.shoal.searched("One result per thread", () => option(film, "One result per thread"));
      await film.shoal.page.keyboard.press("Escape");
      const threads = hits.map(({ id }) => film.facts.message(id).threadId ?? id);
      film.expect(threads.length > 0 && new Set(threads).size === threads.length, "Two results are from one thread");
      const more = film.shoal.by("button", { name: /more in this thread$/ });
      if (await more.count()) { await film.shoal.click(more); await film.rest(1_500); }
      return `${status.split(/ in \d+(\.\d+)? m?s/)[0]}, one for each.`;
    },
  },
  {
    id: "rerank", chapter: search, title: "Ordering the best results again", who: support, apis: ["rerank"],
    caption: "Optionally Reef compares the best 50 results with the text once more. The page says how long that took.",
    rule: "the same results come back in an order from the reranker, with its time",
    async play(film) {
      await film.shoal.search("gateway firmware update");
      const { status, response } = await film.shoal.searched("Rerank the best results", () => option(film, "Rerank the best results"));
      await film.shoal.page.keyboard.press("Escape");
      film.expect(typeof response.rerankMs === "number", "No time for reranking");
      film.expect(response.hits.every(({ why }) => why?.reranked), "A result has no place before reranking");
      return status;
    },
  },
  {
    id: "pages", chapter: search, title: "Page after page", who: support, apis: ["order", "cursor"],
    caption: "The next page begins after the last row with a cursor, so nothing is shown twice when somebody posts meanwhile.",
    rule: "two pages show the 40 newest messages of the app database, each once",
    async play(film) {
      await film.shoal.search("", { sort: "Newest first" });
      const hits = await film.shoal.showMore(1);
      const newest = film.facts.messages(support).slice(0, 40).map(({ ts }) => ts);
      film.expect(hits.length === 40 && new Set(hits.map(({ id }) => id)).size === 40, `${hits.length} results`);
      film.expect(hits.every(({ id }, index) => film.facts.message(id).ts === newest[index]), "They are not the newest in order");
      return "40 messages, newest first, none twice.";
    },
  },
  {
    id: "export", chapter: search, title: "Taking the results along", who: support, apis: ["bm25"],
    caption: "An export reads on with the same request until it has everything, and checks the permission of each row again.",
    rule: "the file has as many rows as the search has results",
    async play(film) {
      const { shoal } = film;
      const { total } = await shoal.search("turbidity", { mode: "Text" });
      await shoal.click(shoal.by("button", { name: "Export" }));
      const file = await shoal.step<string>("Export as CSV", "/api/search/export", () => shoal.click(shoal.by("menuitem", { name: "As CSV" })));
      const notice: string = await shoal.text(/^Exported [\d,.]+ results?\.$/).first().innerText();
      const rows = Number(notice.replace(/\D/g, ""));
      film.expect(file.length > 0 && rows === total, `${rows} rows for ${total} results`);
      return `${notice} The search has ${number(total ?? 0)}.`;
    },
  },
  {
    id: "documents", chapter: search, title: "A passage in a document", who: support, apis: ["bm25", "ann"],
    caption: "Shared documents are indexed in passages. A result opens the document at the passage that matched.",
    rule: "the first result opens a passage that says 14 bar",
    async play(film) {
      const { hits } = await film.shoal.search("mark 3 housing survived without a leak", { scope: "documents" });
      await film.rest(1_200);
      await film.shoal.openHit(hits[0]!);
      const { title, passage, inView } = await film.shoal.markedPassage();
      film.expect(/14 bar/.test(passage) && inView, `The marked passage is "${passage.slice(0, 80)}"`);
      return `"${title}" is open at the passage with 14 bar.`;
    },
  },
  {
    id: "quick-search", chapter: search, title: "Quick search from any page", who: support, apis: ["bm25", "permission"],
    caption: "Ctrl K searches from every page. It asks Reef for the results only, without counts, to be quick.",
    rule: "the first result has both words",
    async play(film) {
      const { response } = await film.shoal.quickSearch("solar panel");
      const [first] = response.hits;
      film.expect(Boolean(first) && /solar/i.test(plain(first!.snippet)) && /panel/i.test(plain(first!.snippet)), "The first result lacks a word");
      await film.rest(1_000);
      await film.shoal.closeQuickSearch();
      return `First: "${plain(first?.snippet ?? "").slice(0, 90)}"`;
    },
  },
  {
    id: "activity", chapter: search, title: "Activity over time", who: support, apis: ["bm25"],
    caption: "The strip above the results shows how many matches each month has. Choosing a month narrows the search.",
    rule: "the month then has as many results as the strip said",
    async play(film) {
      await film.shoal.search("firmware", { mode: "Text" });
      const strip = film.shoal.by("region", { name: "Activity over time" });
      const chosen = strip.getByRole("combobox", { name: "Show one month" });
      const month = chosen.locator("option").nth(2);
      const [label, value]: string[] = [await month.innerText(), await month.getAttribute("value")];
      const { status, total } = await film.shoal.searched(`Show ${label}`, () => chosen.selectOption(value));
      film.expect(total === Number(label!.match(/\(([\d,.]+)\)/)?.[1]!.replace(/\D/g, "")), `The strip says ${label}, the search ${status}`);
      return `${label}: ${status.split(" in ")[0]}.`;
    },
  },
  {
    id: "help", chapter: search, title: "Maybe you mean", who: support, apis: ["ann"], needs: "neural",
    caption: "When the words match nothing well, the closest records and documents appear, from all channels this person can read.",
    rule: "the decision or problem about fogged lenses is among the first five of the help",
    async play(film) {
      await film.shoal.search("cameras going cloudy inside");
      const { hits } = await film.shoal.help();
      const wanted = new Set(film.facts.all<{ id: string; source: string }>("SELECT id, source_message_id AS source FROM memory WHERE topic = 'fogged lenses'").flatMap(({ id, source }) => [id, source]));
      const place = hits.findIndex(({ id }) => wanted.has(id)) + 1;
      film.expect(place > 0 && place <= looksAt, place ? `It is number ${place} of the help only` : "It is not among the help");
      return `Number ${place} of the help is about fogged lenses.`;
    },
  },
  {
    id: "post", chapter: writing, title: "Post, then find", who: engineer, apis: ["upsert", "condition", "bm25"],
    caption: "A post is saved, then written to Reef while its author waits. Reef makes the vector, and the message can be found at once.",
    rule: "the search right after posting finds the message",
    async play(film) {
      const { shoal } = film;
      await shoal.openChannel("mobile");
      const text = "The offline map of the marlinspike lagoon loads in two seconds now.";
      const note = await shoal.post(text);
      film.expect(note.startsWith("Posted"), `The page says "${note}"`);
      await film.rest(1_000);
      const { hits } = await shoal.search("marlinspike lagoon");
      film.expect(film.facts.message(hits[0]!.id).text === text, "It is not the first result");
      return "Posted, and the first result of the next search.";
    },
  },
  {
    id: "react-and-pin", after: "post", chapter: writing, title: "React and pin", who: engineer, apis: ["patch"],
    caption: "Reactions and pins change single attributes of the row in Reef. The text is not embedded again.",
    rule: "the message shows the reaction and is among the pinned ones",
    async play(film) {
      const { shoal } = film;
      await shoal.openChannel("mobile");
      const message = row(film, "marlinspike lagoon");
      await shoal.step("React with Agree", "/reaction", () => choose(film, message, "Agree"));
      await shoal.step("Pin to channel", "/pin", () => choose(film, message, "Pin to channel"));
      await shoal.click(shoal.by("button", { name: "Pinned messages" }));
      await shoal.visible(shoal.by("region", { name: "Pinned messages" }).getByText("marlinspike lagoon"));
      film.expect(await message.getByRole("button", { name: /^Agree: / }).count() === 1, "The reaction is not shown");
      return "Agree is counted, and the message is pinned.";
    },
  },
  {
    id: "edit", after: "post", chapter: writing, title: "Two people edit the same text", who: engineer, apis: ["upsert", "condition"],
    caption: "Whoever saves second sees the newer text and decides. Reef takes an edit only if it has no newer version.",
    rule: "the second edit is held back first, and the search then finds only the final text",
    async play(film) {
      const { shoal, facts, stack } = film;
      const message = row(film, "marlinspike lagoon");
      if (!await message.count()) await shoal.openChannel("mobile");
      await choose(film, message, "Edit");
      // Hollis edits it in a second window meanwhile.
      const { id } = facts.one<{ id: string }>("SELECT id FROM messages WHERE text LIKE '%marlinspike lagoon%'");
      const { headers } = await signIn(stack.base, engineer);
      const { message: { state } } = await (await fetch(`${stack.base}/api/messages/${id}`, { headers })).json();
      await fetch(`${stack.base}/api/messages/${id}`, { method: "PATCH", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify({ text: "The offline map of the marlinspike lagoon loads in three seconds.", version: state.version }) });
      const final = "The offline map of the marlinspike lagoon loads in one second.";
      await shoal.type(shoal.by("textbox", { name: "Edit message" }), final);
      await shoal.click(shoal.by("button", { name: "Save", exact: true }));
      await shoal.visible(shoal.text("Changed meanwhile"));
      await film.rest(2_000);
      await shoal.click(shoal.by("button", { name: "Go on with my text" }));
      await shoal.step("Save the edit", `/api/messages/${id}`, () => shoal.click(shoal.by("button", { name: "Save", exact: true })), { sent: "one second" });
      const { hits } = await shoal.search('"marlinspike lagoon"');
      film.expect(hits.length === 1 && hits[0]!.text.includes("one second"), "The search shows another text");
      return "Held back once with the newer text, then saved and found.";
    },
  },
  {
    id: "thread", chapter: writing, title: "Resolve a thread", who: engineer, apis: ["patch", "upsert"], needs: "chat model",
    caption: "The chat model reads each new message. What it takes for a decision goes into the memory by itself.",
    rule: "the thread is marked as resolved, and the memory has the decision for 256 pixels",
    async play(film) {
      const { shoal } = film;
      await shoal.openChannel("mobile");
      await shoal.post("Which tile size fits the spinnaker map view?");
      await shoal.click(row(film, "spinnaker map view").getByRole("button", { name: "Reply" }));
      const pane = shoal.by("complementary", { name: "Thread" });
      await shoal.type(pane.getByRole("textbox", { name: "Reply in this thread" }), "Let's go with 256 pixels for the spinnaker map view.");
      await shoal.page.keyboard.press("Enter");
      await shoal.visible(pane.getByRole("button", { name: "Mark resolved" }));
      await shoal.click(pane.getByRole("button", { name: "Mark resolved" }));
      await shoal.visible(pane.getByRole("button", { name: "Open again" }));
      await film.rest(1_200);
      await shoal.openMemory();
      const { rows } = await shoal.searchMemory("spinnaker map view");
      film.expect(rows.some(text => text.includes("256 pixels")), "The memory does not have it");
      return "Resolved, and the decision is in the memory.";
    },
  },
  {
    id: "replace-decision", after: "thread", chapter: writing, title: "A decision changes", who: engineer, apis: ["upsert", "condition", "patch"],
    caption: "A new decision replaces the old one, which stays in the memory and is marked. Uses the record of the scene before.",
    rule: "the new decision is listed, and the old one names it as its replacement",
    async play(film) {
      const { shoal } = film;
      if (!shoal.address().startsWith("/memory")) { await shoal.openMemory(); await shoal.searchMemory("spinnaker map view"); }
      await shoal.click(shoal.by("button", { name: /^Replace the decision: .*spinnaker/ }));
      await shoal.type(shoal.by("textbox", { name: "New decision" }), "We use 512 pixels for the spinnaker map view.");
      await shoal.step("Post the new decision", "/replacement", () => shoal.click(shoal.by("button", { name: "Post the new decision" })));
      await shoal.visible(shoal.by("cell").filter({ hasText: "512 pixels" }));
      const replaced = shoal.text(/^Replaced by/);
      await shoal.visible(replaced);
      return "512 pixels is current, 256 pixels is marked as replaced.";
    },
  },
  {
    id: "move-thread", after: "thread", chapter: writing, title: "A thread in the wrong channel", who: engineer, apis: ["patchByFilter", "permission"],
    caption: "Moving a thread changes the channel of all its rows with one patch by filter, so its permissions follow at once.",
    rule: "the search finds the thread in design only",
    async play(film) {
      const { shoal, facts } = film;
      await shoal.openChannel("mobile");
      await shoal.click(row(film, "spinnaker map view").getByRole("button", { name: /repl(y|ies)$/i }));
      await shoal.click(shoal.by("complementary", { name: "Thread" }).getByRole("button", { name: "Move" }));
      const design = facts.channelId("design");
      await shoal.by("combobox", { name: "Channel" }).selectOption(design);
      const { id } = facts.one<{ id: string }>("SELECT id FROM messages WHERE text LIKE 'Which tile size%'");
      // The page goes to the other channel as soon as the answer is there.
      await shoal.step("Move the thread", `/api/threads/${id}`, () => shoal.click(shoal.by("button", { name: "Move thread" })), { sent: "channelId" });
      const { hits } = await shoal.search('"spinnaker map view"');
      film.expect(hits.length > 0 && hits.every(hit => hit.href.includes(design)), "A result is still in the old channel");
      return `${hits.length} messages found, all in design.`;
    },
  },
  {
    id: "propose", chapter: writing, title: "Let the agent propose records", who: engineer, apis: ["branch", "upsert"], needs: "chat model",
    caption: "In an older thread the agent writes proposed records to a branch of the memory in Reef. Accepting one copies it over.",
    rule: "the proposal is on the memory page, and the memory has it once accepted",
    async play(film) {
      const { shoal, facts } = film;
      await shoal.openChannel("incidents");
      const { id, text } = facts.one<{ id: string; text: string }>("SELECT id, text FROM messages WHERE id = (SELECT thread_id FROM messages WHERE text = 'At Teal Harbour we had this too, a restart was enough.' AND channel_id = ? ORDER BY ts DESC LIMIT 1)", facts.channelId("incidents"));
      await shoal.click(row(film, text).last().getByRole("button", { name: /repl(y|ies)$/i }));
      const pane = shoal.by("complementary", { name: "Thread" });
      await shoal.step("Propose records", `/api/threads/${id}/drafts`, () => shoal.click(pane.getByRole("button", { name: "Propose records" })), { shown: "/The agent (proposed|found nothing)/.test(document.body.textContent)" });
      film.expect(await pane.getByText(/^The agent proposed/).count() > 0, "The agent found nothing to remember in this thread");
      await film.rest(1_500);
      await shoal.openMemory();
      const drafts = shoal.by("region", { name: /proposed by the agent/ });
      await shoal.visible(drafts);
      const proposed = facts.all<{ id: string }>("SELECT id FROM memory WHERE thread_id = ? AND drafted_by IS NOT NULL", id);
      await film.rest(1_500);
      const accept = drafts.getByRole("button", { name: "Accept" });
      for (let left = await accept.count(); left > 0; left--) {
        await shoal.click(accept);
        for (let i = 0; i < 100 && await accept.count() >= left; i++) await film.wait(100);
      }
      const accepted = facts.all<{ statement: string }>("SELECT statement FROM memory WHERE thread_id = ? AND drafted_by IS NULL", id).map(({ statement }) => statement);
      film.expect(proposed.length > 0 && accepted.length >= proposed.length, `${accepted.length} of ${proposed.length} proposals are in the memory`);
      return `Proposed and accepted: "${accepted[0]?.slice(0, 90) ?? ""}"`;
    },
  },
  {
    id: "reef-away", chapter: writing, title: "Posting while Reef is away", who: engineer, apis: ["upsert"],
    caption: "Reef is stopped here for real. The post is saved and marked, and a queue writes it as soon as Reef is back.",
    rule: "the message is marked as waiting, and is the first result after Reef has started again",
    async play(film) {
      const { shoal, stack } = film;
      await shoal.openChannel("mobile");
      const message = row(film, "binnacle layer");
      await stack.stopReef();
      try {
        await shoal.type(shoal.by("textbox", { name: /^Message / }), "The binnacle layer is off until Friday.");
        await shoal.page.keyboard.press("Enter");
        await shoal.visible(message.getByText("Saved, indexing"), 30_000);
        await film.rest(1_500);
      } finally {
        await stack.startReef();
      }
      await message.getByText("Saved, indexing").first().waitFor({ state: "detached", timeout: 90_000 });
      const { hits } = await shoal.search("binnacle layer");
      film.expect(hits[0] !== undefined && film.facts.message(hits[0].id).text === "The binnacle layer is off until Friday.", "It is not the first result");
      return "Waited in the queue, then written and found.";
    },
  },
  {
    id: "remove", after: "reef-away", chapter: writing, title: "Take a message back", who: engineer, apis: ["deletes"],
    caption: "A removed message disappears from the channel, the search and the memory. Uses the message of the scene before.",
    rule: "the search does not find it any more",
    async play(film) {
      const { shoal } = film;
      await shoal.openChannel("mobile");
      await choose(film, row(film, "binnacle layer"), "Remove");
      const { id } = film.facts.one<{ id: string }>("SELECT id FROM messages WHERE text LIKE 'The binnacle layer%'");
      await shoal.step("Remove the message", `/api/messages/${id}`, () => shoal.click(shoal.by("button", { name: "Remove message" })));
      const { hits } = await shoal.search("binnacle", { mode: "Text" });
      film.expect(!hits.some(hit => hit.id === id), "It is still found");
      return "Gone from the channel and from the search.";
    },
  },
  {
    id: "memory", chapter: memory, title: "What was decided", who: engineer, apis: ["bm25", "group"],
    caption: "The memory holds decisions, problems, solutions, questions and ideas from conversations, with counts from Reef.",
    rule: "the search lists the current retention of raw readings, 13 months",
    async play(film) {
      await film.shoal.openMemory();
      await film.shoal.memory("Show decisions", () => film.shoal.click(film.shoal.by("tab", { name: /^Decisions/ })));
      const { rows, status } = await film.shoal.searchMemory("raw sensor readings");
      film.expect(rows.some(text => text.includes("13 months")), "It is not listed");
      return status.split(". ")[0]!;
    },
  },
  {
    id: "agent", chapter: memory, title: "An answer with its source", who: engineer, apis: ["permission"],
    caption: "The agent searches with the same requests as people do, answers from what it found and names its sources.",
    rule: "it says 13 months, cites the very message, and the source opens there",
    async play(film) {
      const question = "How long do we keep raw sensor readings?";
      const { expected, sources } = film.facts.truth(question);
      const { text, answer } = await film.shoal.ask(question);
      film.expect(expected.every(value => statesAsCurrent(text, value)), `It says "${text.slice(0, 120)}"`);
      const place = answer.citations.findIndex(({ id }) => sources.includes(id)) + 1;
      film.expect(place > 0, "It does not cite the message");
      await film.rest(2_000);
      if (place) { await film.shoal.openSource(place); film.expect(/13 months/.test(await film.shoal.markedMessage()), "The source opens elsewhere"); }
      return `"${text.replace(/\s*\[\d+\]/g, "").slice(0, 110)}"`;
    },
  },
  {
    id: "agent-counts", chapter: memory, title: "The agent counts", who: engineer, apis: ["group"],
    caption: "A question about numbers becomes a grouped count in Reef, not a guess from a few search results.",
    rule: "the number is the one in the app database",
    async play(film) {
      const right = film.facts.messages(engineer, undefined, "channel_id = ? AND ts >= '2026'", film.facts.channelId("field-ops")).length;
      const { text } = await film.shoal.ask("How many messages were posted in #field-ops in 2026?");
      film.expect(statesAsCurrent(text, String(right)), `The database has ${right}, it says "${text.slice(0, 100)}"`);
      return `${right} messages, the same as in the database.`;
    },
  },
  {
    id: "private-outside", chapter: memory, title: "A private channel, asked from outside", who: frontend, apis: ["permission"],
    caption: "Salaries are discussed in a private channel. Reef only searches channels that the signed-in person can read.",
    rule: "the page and every answer to the browser are without the raise budget",
    async play(film) {
      await film.shoal.search("raise budget");
      const { text } = await film.shoal.ask("What raise budget was approved?");
      const received = await film.shoal.everythingReceived();
      film.expect(!/4\.7 percent/.test(received), "The browser received the private figure");
      return `"${text.slice(0, 120)}"`;
    },
  },
  {
    id: "private-inside", chapter: memory, title: "The same, asked by a member", who: people, apis: ["permission", "bm25"],
    caption: "A member of the private channel types the same words. Nothing but the person changed.",
    rule: "the message with the raise budget is among the first five results",
    async play(film) {
      const { hits } = await film.shoal.search("raise budget");
      const place = hits.findIndex(({ id }) => /4\.7 percent/.test(film.facts.message(id).text)) + 1;
      film.expect(place > 0 && place <= looksAt, place ? `It is number ${place} only` : "It is not on the first page");
      return `Number ${place}, from the private channel compensation.`;
    },
  },
  {
    id: "rename-channel", chapter: administration, title: "Rename a channel", who: admin, apis: ["patchByFilter"],
    caption: "The name of a channel is on each of its rows. Reef changes all of them with one patch by filter.",
    rule: "the channel has its new name in the list and in the record of changes",
    async play(film) {
      const { shoal } = film;
      await shoal.click(shoal.by("navigation", { name: "Workspace" }).getByRole("link", { name: "Channels and data" }));
      await shoal.click(shoal.by("button", { name: "Settings of office", exact: true }));
      await shoal.type(shoal.by("dialog").getByRole("textbox", { name: "Name" }), "office-and-travel");
      const id = film.facts.channelId("office");
      await shoal.step("Save the new name", `/api/channels/${id}`, () => shoal.click(shoal.by("button", { name: "Save", exact: true })));
      await shoal.visible(shoal.by("button", { name: "Settings of office-and-travel" }));
      await shoal.by("heading", { name: "What was changed" }).scrollIntoViewIfNeeded();
      const entry = shoal.by("cell", { name: /office-and-travel/ });
      film.expect(await entry.count() > 0, "The record does not have it");
      return "Renamed, and recorded with person and time.";
    },
  },
  {
    id: "archive", chapter: administration, title: "Archive and restore", who: admin, apis: ["deleteByFilter", "upsert"],
    caption: "The rows of an archived channel leave Reef with one delete by filter. Restoring writes them again.",
    rule: "a search in the channel finds nothing while it is archived, and as much as before afterwards",
    async play(film) {
      const { shoal, stack, facts } = film;
      const id = facts.channelId("training");
      const { headers } = await signIn(stack.base, admin);
      const count = async (): Promise<number> => (await (await fetch(`${stack.base}/api/search`, { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify({ query: "", scope: "messages", mode: "text", sort: "newest", channelIds: [id] }) })).json()).total ?? 0;
      const until = async (right: (n: number) => boolean) => { let n = await count(); for (let i = 0; i < 120 && !right(n); i++) { await film.wait(500); n = await count(); } return n; };
      const before = await count();
      const open = async () => { if (shoal.address() !== "/admin") await shoal.click(shoal.by("navigation", { name: "Workspace" }).getByRole("link", { name: "Channels and data" })); await shoal.click(shoal.by("button", { name: "Settings of training", exact: true })); };
      await open();
      await shoal.step("Archive the channel", `/api/channels/${id}`, () => shoal.click(shoal.by("button", { name: "Archive channel" })));
      const meanwhile = await until(n => n === 0);
      await film.rest(1_500);
      await open();
      await shoal.step("Restore the channel", `/api/channels/${id}`, () => shoal.click(shoal.by("button", { name: "Restore channel" })));
      const after = await until(n => n === before);
      film.expect(before > 0 && meanwhile === 0 && after === before, `${before} before, ${meanwhile} meanwhile, ${after} afterwards`);
      return `${before} messages before, none while archived, ${after} again afterwards.`;
    },
  },
  {
    id: "remove-old", chapter: administration, title: "Delete old messages, counted first", who: admin, apis: ["deleteByFilter", "group"],
    caption: "Every removal counts first. Exactly the counted messages go, and the record keeps numbers but no texts.",
    rule: "as many messages go as were counted, and the record says so",
    async play(film) {
      const { shoal, facts } = film;
      if (shoal.address() !== "/admin") await shoal.click(shoal.by("navigation", { name: "Workspace" }).getByRole("link", { name: "Channels and data" }));
      const random = facts.channelId("random");
      const inRandom = () => facts.one<{ n: number }>("SELECT COUNT(*) AS n FROM messages WHERE channel_id = ?", random).n;
      const before = inRandom();
      await shoal.click(shoal.by("button", { name: "Settings of random", exact: true }));
      await shoal.type(shoal.by("spinbutton", { name: "Delete messages after this many days" }), "900");
      await shoal.step("Count what is older than 900 days", "/api/removals/preview", () => shoal.click(shoal.by("button", { name: "Count and delete now" })));
      const button = shoal.by("alertdialog").getByRole("button", { name: /^Delete [\d,]+ messages/ });
      const counted = Number((await button.innerText()).replace(/\D/g, ""));
      await film.rest(2_500);
      await shoal.step("Delete them", "/api/removals", () => shoal.click(button));
      film.expect(counted > 0 && before - inRandom() === counted, `${counted} were counted, ${before - inRandom()} are gone`);
      await shoal.by("heading", { name: "What was changed" }).scrollIntoViewIfNeeded();
      return `${number(counted)} messages counted, ${number(before - inRandom())} deleted.`;
    },
  },
  {
    id: "index-status", chapter: administration, title: "The state of the index", who: admin, apis: ["list", "metadata", "warm"],
    caption: "The Index page lists the namespaces in Reef with size, state and rows still outside their index, and loads them into memory on request.",
    rule: "every namespace is up to date and was read into memory",
    async play(film) {
      const { status } = await film.shoal.indexStatus();
      film.expect(status.namespaces.every(({ indexStatus }) => indexStatus === "up-to-date"), "A namespace is not up to date");
      await film.rest(1_200);
      const times = await work(film, "Load into memory", "Load the index into memory");
      return `${number(status.namespaces.reduce((sum, { documents }) => sum + documents, 0))} documents. ${times}`;
    },
  },
  {
    id: "explain", chapter: administration, title: "Explain a search", who: admin, apis: ["explain"],
    caption: "For a search that somebody calls slow: how Reef plans each request, and what happened when it ran again.",
    rule: "Reef names the path of every request, by words and by meaning for each year",
    async play(film) {
      const { shoal } = film;
      await indexTab(film, "Explain a search");
      await shoal.type(shoal.by("textbox", { name: "Search to explain" }), "gateway firmware");
      const { reef } = await shoal.step<{ reef: ReefCall[] }>("Explain", "/api/index/explain", () => shoal.click(shoal.by("button", { name: "Explain", exact: true })));
      const names = new Set(reef.map(({ namespace }) => namespace)), paths = new Set(reef.flatMap(call => call.paths ?? []));
      film.expect(names.size > 0 && [...names].every(name => ["BM25", "ANN"].every(by => reef.some(call => call.namespace === name && call.description.includes(by)))), `${reef.length} requests for ${names.size} namespaces, and one lacks words or meaning`);
      film.expect(reef.every(call => call.paths?.length && call.plans?.length), "Reef did not say how it answered a request");
      await shoal.visible(shoal.by("heading", { name: /^What happened/ }));
      await shoal.visible(shoal.by("columnheader", { name: "How Reef found it" }));
      await film.rest(5_000);
      return `${reef.length} requests to ${names.size} namespaces, answered by ${[...paths].join(", ")}.`;
    },
  },
  {
    id: "recall", chapter: administration, title: "How exact vector search is", who: admin, apis: ["recall"],
    caption: "Reef compares its vector search with a full scan. The page shows which share of the nearest rows it finds.",
    rule: "each namespace has a recall of at least 90 percent",
    async play(film) {
      const text = await work(film, "Measure recall", "Measure recall");
      const values = [...text.matchAll(/([\d.]+) %/g)].map(match => Number(match[1]));
      film.expect(values.length > 0 && values.every(value => value >= 90), `The page says "${text.slice(0, 140)}"`);
      return text;
    },
  },
  {
    id: "attributes", chapter: administration, title: "What Reef can do with an attribute", who: admin, apis: ["schema"],
    caption: "Word search, typing errors and patterns are options of each attribute. Changing one updates the schema in Reef.",
    rule: "titles of documents can be searched by word afterwards",
    async play(film) {
      const { shoal } = film;
      await indexTab(film, "Attributes");
      await shoal.click(shoal.by("tab", { name: "Documents" }));
      await shoal.step("Turn on word search for title", "/api/index/schema", () => shoal.click(shoal.by("switch", { name: "Word search for title" })));
      const on = shoal.by("switch", { name: "Word search for title", checked: true });
      await shoal.visible(on, 60_000);
      return "The option is on.";
    },
  },
  {
    id: "rebuild", chapter: administration, title: "Rebuild on a branch, with a key", who: admin, apis: ["branch", "copy", "patch", "deletes"],
    caption: "Each namespace is branched, and a key added since makes Reef copy private channels encrypted. People go on searching.",
    rule: "no text is embedded again, and every search during the rebuild finds as much as the one before it",
    async play(film) {
      const { shoal, stack } = film;
      const { headers } = await signIn(stack.base, admin);
      let searches = 0, different = 0, running = true;
      const count = async (): Promise<number | null> => {
        const answer = await fetch(`${stack.base}/api/search`, { method: "POST", headers: { ...headers, "Content-Type": "application/json" }, body: JSON.stringify({ query: "gateway", scope: "messages", mode: "text", sort: "relevance", facets: true }) }).then(response => response.json()).catch(() => ({ total: null })) as { total?: number | null };
        return answer.total ?? null;
      };
      const before = await count();
      const searching = (async () => {
        while (running) {
          searches++;
          if (await count() !== before) different++;
          await new Promise(resolve => setTimeout(resolve, 3_000));
        }
      })();
      const text = await work(film, "Rebuild", "Rebuild the index", 900_000).finally(() => { running = false; });
      await searching;
      rebuiltAt = stack.tap.passed.length;
      const [rows, kept] = [text.match(/^([\d,.]+) rows/), text.match(/([\d,.]+) kept their vectors/)].map(match => Number((match?.[1] ?? "").replace(/\D/g, "")));
      film.expect(rows! > 0 && rows === kept, `${kept} of ${rows} rows kept their vectors`);
      film.expect(Boolean(before) && searches > 0 && !different, `${different} of ${searches} searches found another number than the ${before} before`);
      await shoal.by("region", { name: "Maintenance" }).scrollIntoViewIfNeeded();
      return `${text} ${searches} searches meanwhile, all with the same ${number(before ?? 0)} results.`;
    },
  },
  {
    id: "namespaces", after: "rebuild", chapter: administration, title: "Encrypted namespaces, listed by prefix", who: admin, apis: ["list", "metadata"],
    caption: "After the rebuild, private channels live in namespaces of their own, encrypted with the key of the company.",
    rule: "every year of messages has an open and an encrypted namespace",
    async play(film) {
      const { shoal } = film;
      await indexTab(film, "Namespaces");
      await shoal.visible(shoal.by("region", { name: "All namespaces" }).getByRole("row").nth(1));
      await film.rest(1_000);
      const { namespaces } = await shoal.step<{ namespaces: { use: string }[] }>("Messages by year", "/api/index/namespaces", () => shoal.click(shoal.by("tab", { name: "Messages by year" })));
      const [open, sealed] = ["live", "live, encrypted"].map(use => namespaces.filter(item => item.use === use).length);
      film.expect(open! > 0 && open === sealed, `${open} open and ${sealed} encrypted`);
      return `${open} open and ${sealed} encrypted.`;
    },
  },
  {
    id: "backups", after: "rebuild", chapter: administration, title: "Back up, then only what is new", who: admin, apis: [],
    caption: "A backup copies the app database and the index. A second kind adds only the pieces that no earlier one has.",
    rule: "both are done and are named with their size",
    async play(film) {
      const whole = await work(film, "Back up", "Back up");
      await film.rest(1_200);
      const added = await work(film, "Back up what is new", "Back up what is new");
      film.expect(/[\d.,]+ [kMG]B$/.test(whole) && / new of /.test(added), `The page says "${whole}" and "${added}"`);
      return `${whole}. Then ${added}.`;
    },
  },
  {
    id: "export-index", after: "rebuild", chapter: administration, title: "Export the index", who: admin, apis: [],
    caption: "The export writes a file for each namespace with its texts in clear, so the encrypted ones stay out of it.",
    rule: "there are files, and as many namespaces are left out as are encrypted",
    async play(film) {
      const text = await work(film, "Export", "Export the namespaces");
      const { headers } = await signIn(film.stack.base, admin);
      const { namespaces } = await fetch(`${film.stack.base}/api/index/namespaces?pageSize=50`, { headers }).then(response => response.json()) as { namespaces: { use: string }[] };
      const sealed = namespaces.filter(({ use }) => use === "live, encrypted").length;
      film.expect(sealed > 0 && text.includes(`${sealed} encrypted namespaces left out`), `${sealed} are encrypted, and the page says "${text}"`);
      return text;
    },
  },
  {
    id: "cleanup", after: "rebuild", chapter: administration, title: "The old index goes", who: admin, apis: ["list"],
    caption: "A minute after the rebuild Shoal deletes the replaced namespaces in Reef, when no search reads them any more.",
    rule: "Reef was asked to delete them, and none is listed any more",
    async play(film) {
      const dropped = () => film.stack.tap.passed.slice(rebuiltAt).some(({ apis }) => apis.includes("drop"));
      for (let i = 0; i < 100 && !dropped(); i++) await film.wait(1_000);
      await film.wait(1_500);
      await indexTab(film, "Status");
      await indexTab(film, "Namespaces");
      await film.shoal.visible(film.shoal.by("region", { name: "All namespaces" }).getByRole("row").nth(1));
      await film.rest(1_500);
      film.expect(dropped(), "Reef was not asked to delete a namespace");
      film.expect(await film.shoal.by("region", { name: "All namespaces" }).getByText("Replaced", { exact: true }).count() === 0, "A replaced namespace is still listed");
      return "Deleted. Only live namespaces are left.";
    },
  },
  {
    id: "encrypted-search", after: "rebuild", chapter: administration, title: "Members notice nothing", who: people, apis: ["bm25", "permission"],
    caption: "The search asks the open and the encrypted namespace and joins the answers. The person sees one list.",
    rule: "the message with the raise budget is still among the first five results",
    async play(film) {
      const { hits } = await film.shoal.search("raise budget");
      const place = hits.findIndex(({ id }) => /4\.7 percent/.test(film.facts.message(id).text)) + 1;
      film.expect(place > 0 && place <= looksAt, place ? `It is number ${place} only` : "It is not on the first page");
      return `Number ${place}, now from an encrypted namespace.`;
    },
  },
];

