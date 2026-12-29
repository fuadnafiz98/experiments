import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import path from "node:path";
import { looksAt } from "../../scripts/hard2-types";
import type { Film, Scene } from "./film";
import measured from "./measured.json";
import { plainText, Screen, shortened } from "./screen";
import { mainTerminal, previousRevision, terminalScenes, type TerminalScene } from "./setup-session";
import { columns, freshCopy, Shell, type Take } from "./shell";
import { option } from "./walkthrough";

export type Session = Record<string, Take[]>;

/** Holds the text of a chapter's card. `mode` gets whether a chat model and neural vectors are used. */
export interface Chapter { title: string; sentence: string; mode: (isLive: boolean, embedModel: string) => string }

const terminal = "A real terminal session, recorded byte by byte.", standIn = `${terminal} No model is asked, the vectors count words.`;

const models = (isLive: boolean, embedModel: string): string => {
  const chat = process.env.SHOAL_CHAT_URL ? `${process.env.SHOAL_CHAT_MODELS}, which runs on this machine, answers` : "A real chat model answers";
  return `${isLive ? `${chat} for the agent` : "The agent follows scripted rules"}, and the vectors come from ${embedModel}${embedModel.startsWith("local/") ? ", which counts words" : ""}.`;
};

export const chapters: Chapter[] = [
  { title: "1. New: Shoal on models of your own", sentence: "Search by meaning, reranking and the agent now work with models on one machine, without a paid provider.",
    mode: (isLive, embedModel) => `${models(isLive, embedModel)} The questions were chosen for the film. The last card has the measured scores.` },
  { title: "2. New in Reef: before and now", sentence: "The same requests go to the version before the latest changes and to the current one.", mode: () => `${terminal} The models run on this machine, and the times are those that Reef reports.` },
  { title: "3. Build and set up", sentence: "Reef and Shoal are installed, filled and started with a handful of commands.", mode: () => standIn },
  { title: "4. What Reef holds", sentence: "Reef keeps every message, thread, record and document of the company in six namespaces.", mode: () => standIn },
  { title: "5. Using Shoal", sentence: "People ask in their own words, half remembered and misspelt, and see only what they may read.",
    mode: (isLive, embedModel) => `${models(isLive, embedModel)} The questions were chosen for the film, so they are no measurement of how often a search succeeds.` },
  { title: "6. How it is tested", sentence: "Reef and Shoal are checked against recorded answers and against slower ways to the same result.", mode: () => `${terminal} No model is asked.` },
];

const nameOf = (chapter: number) => chapters[chapter - 1]!.title.replace(/^\d\. /, "");

/** Returns what a recorded scene lacks, or nothing if every command ended well and printed what it had to. */
export function lacking({ shows }: Pick<TerminalScene, "shows">, takes: Take[]): string[] {
  const text = plainText(takes.flatMap(({ output }) => output));
  return [...takes.filter(({ exit }) => exit).map(take => `"${take.text.slice(0, 60)}" ended with ${take.exit}`), ...shows.filter(shown => !new RegExp(shown).test(text)).map(shown => `Nothing in the output is like ${shown}`)];
}

/** Returns the absolute paths and e-mail addresses in a session, which a film must not show. */
export const revealing = (session: Session): string[] => Object.entries(session).flatMap(([id, takes]) => [...plainText(takes.flatMap(({ output }) => output)).matchAll(/\/(?:home|tmp|root|Users)\/\S*|\bsk-[\w-]{8,}|[\w.+-]+@[\w-]+\.[a-z]{2,}\b/g)].map(([found]) => `${id}: ${found}`));

/** Runs every terminal scene in a fresh copy of the repository and keeps the result in a file for the film. */
export async function recordSession(repository: string, data: string): Promise<Session> {
  const place = path.join(data, "session"), file = path.join(data, "session.json");
  if (existsSync(file)) return JSON.parse(readFileSync(file, "utf8")) as Session;
  freshCopy(repository, place);
  execFileSync("git", ["init", "-q", place]);
  mkdirSync(path.join(place, "before"));
  execFileSync("tar", ["-x", "-C", path.join(place, "before")], { input: execFileSync("git", ["-C", repository, "archive", previousRevision, "reef"], { maxBuffer: 2 ** 30 }) });
  mkdirSync(path.join(data, "temporary"), { recursive: true });
  const { PATH, HOME, LANG = "C.UTF-8", HTTPS_PROXY = "", HTTP_PROXY = "", NODE_EXTRA_CA_CERTS = "", PIP_CERT = "", SSL_CERT_FILE = "", REQUESTS_CA_BUNDLE = "" } = process.env;
  const environment = { ...Object.fromEntries(Object.entries({ PATH, HOME, LANG, HTTPS_PROXY, HTTP_PROXY, NODE_EXTRA_CA_CERTS, PIP_CERT, SSL_CERT_FILE, REQUESTS_CA_BUNDLE }).filter(([, value]) => value)), NO_PROXY: "127.0.0.1,localhost", PIP_DISABLE_PIP_VERSION_CHECK: "1", NEXT_TELEMETRY_DISABLED: "1", TMPDIR: path.join(data, "temporary") } as unknown as NodeJS.ProcessEnv;
  const shells = new Map<string, Shell>(), session: Session = {};
  try {
    for (const scene of terminalScenes) {
      session[scene.id] = [];
      for (const command of scene.commands) {
        if (!shells.has(command.terminal)) {
          const shell = new Shell(command.terminal, path.join(place, command.terminal === mainTerminal ? "reef" : "shoal"), environment);
          await shell.open();
          shells.set(command.terminal, shell);
        }
        const take = await shells.get(command.terminal)!.run(command);
        session[scene.id]!.push(take);
        console.log(`${scene.id.padEnd(20)} ${String(take.exit ?? "runs").padEnd(4)} ${(take.ms / 1_000).toFixed(2)} s  ${command.text.split("\n")[0]!.slice(0, 90)}`);
      }
      const problems = [...lacking(scene, session[scene.id]!), ...revealing({ [scene.id]: session[scene.id]! }).map(found => `It shows ${found}`)];
      if (problems.length) throw new Error(`${scene.id}: ${problems.join(". ")}\n${plainText(session[scene.id]!.flatMap(({ output }) => output)).slice(-1_500)}`);
    }
  } finally {
    await Promise.all([...shells.values()].map(shell => shell.close()));
  }
  writeFileSync(file, JSON.stringify(session));
  rmSync(place, { recursive: true, force: true });
  return session;
}

const linesShown = 23;

const duration = (ms: number) => ms < 1_000 ? `${ms} ms` : `${(ms / 1_000).toFixed(1)} s`;

async function replay(film: Film, screens: Map<string, Screen>, { terminal, text, folder, output, ms, exit }: Take, most: number): Promise<void> {
  const screen = screens.get(terminal) ?? new Screen(columns, linesShown);
  screens.set(terminal, screen);
  const title = `${terminal.split(",")[0]}${terminal.includes(",") ? `:${terminal.split(",")[1]}` : ""}`;
  const show = (at: number) => film.strip.terminal(title, screen.shown(), at);
  const wait = (time: number) => film.rest(Math.max(0, time));
  await film.strip.answered("");
  screen.print(`${folder} $ `, "text-muted-foreground");
  await show(0);
  await wait(300);
  const at = Math.max(1, Math.ceil(text.length / 70));
  for (let index = 0; index < text.length; index += at) {
    screen.print(text.slice(index, index + at), "font-semibold text-title");
    await show(0);
    await wait(22);
  }
  await wait(350);
  screen.print("\r\n");
  const times = shortened(output.map(([time]) => time), 350, most);
  const startedAt = performance.now();
  for (let index = 0; index < output.length;) {
    const now = film.isQuick ? Infinity : performance.now() - startedAt;
    let last = 0;
    while (index < output.length && times[index]! <= now) { last = output[index]![0]; screen.print(output[index]![1]); index++; }
    if (last || index === output.length) await show(last);
    await wait(40);
  }
  if (exit !== null && exit !== undefined) await show(ms);
  await film.strip.answered(exit === null ? `Started after ${duration(ms)}, and it runs on` : `Exit code ${exit} after ${duration(ms)}${ms > most + 1_000 ? ", shortened here" : ""}`);
}

const asker = "Thea Eldershaw", outsider = "Ravi Thornquill", member = "Quill Coppergate", administrator = "Lucan Fennwick";
const local = nameOf(1), using = nameOf(5);

const sourcesOf = ({ facts }: Film, topic: string) => new Set(facts.all<{ id: string; source: string }>("SELECT id, source_message_id AS source FROM memory WHERE topic = ?", topic).flatMap(({ id, source }) => [id, source]));
const placeOf = (hits: { id: string }[], wanted: Set<string>) => hits.findIndex(({ id }) => wanted.has(id)) + 1;
const without = (text: string) => text.replace(/\s*\[\d+\]/g, "").replace(/\s+/g, " ");

const appScenes: Scene[] = [
  {
    id: "new-models", chapter: local, title: "The vectors come from this machine", who: administrator, apis: ["metadata"], needs: "neural",
    caption: "The Index page names the embedding model. Every message, record and document has a vector from it.",
    rule: "the page names the model",
    async play(film) {
      const { status: { embedModel } } = await film.shoal.indexStatus();
      await film.shoal.visible(film.shoal.by("region", { name: "Index status" }).getByText(embedModel).first());
      await film.rest(3_000);
      return `The vectors come from ${embedModel}.`;
    },
  },
  {
    id: "new-rerank", chapter: local, title: "A model orders the best results again", who: asker, apis: ["rerank"], needs: "neural",
    caption: "The right conversation speaks of misted glass, not of moisture. A reranking model now reads the best 50 results together with the question.",
    rule: "the conversation about misted glass moves up to the first place, and its thread has the cure",
    async play(film) {
      const conversation = film.facts.message("m17073").threadId ?? "m17073";
      const placeNow = (hits: { id: string }[]) => hits.findIndex(({ id }) => id === conversation || film.facts.message(id).threadId === conversation) + 1;
      const first = await film.shoal.search("how did we stop moisture inside the camera"), before = placeNow(first.hits);
      await film.rest(3_500);
      const { hits, response } = await film.shoal.searched("Rerank the best results", () => option(film, "Rerank the best results"));
      await film.shoal.page.keyboard.press("Escape");
      film.expect(placeNow(hits) === 1 && before !== 1, `It was number ${before || "none"} and is number ${placeNow(hits) || "none"}`);
      await film.rest(4_000);
      await film.shoal.openHit(hits[0]!);
      const pane = film.shoal.by("complementary", { name: "Thread" });
      if (!await pane.count()) await film.shoal.click(film.shoal.locator("article[aria-current=true]").getByRole("button", { name: /repl(y|ies)$/i }));
      const cure = pane.getByText("silica gel").first();
      await film.shoal.visible(cure);
      await cure.scrollIntoViewIfNeeded();
      await film.rest(3_000);
      return `From ${before ? `number ${before}` : "beyond the first page"} to number 1. Reranking took ${duration(Math.round(response.rerankMs ?? 0))}.`;
    },
  },
  {
    id: "new-agent", chapter: local, title: "The agent, with a chat model of your own", who: asker, apis: ["permission"], isAgent: true, needs: "chat model",
    caption: "The agent searches Reef by itself, answers in its own words and cites its source. Nothing leaves the machine.",
    rule: "it names the northern standby site and cites the message, which then opens",
    async play(film) {
      const { text, answer } = await film.shoal.ask("where do duplicates of our database go in case the building gets wet?");
      film.expect(/northern standby site/i.test(text), `It says "${text.slice(0, 120)}"`);
      const place = answer.citations.findIndex(({ id }) => ["m3001", "r-m3001"].includes(id)) + 1;
      film.expect(place > 0, "It does not cite the message");
      await film.rest(4_500);
      if (place) { await film.shoal.openSource(place); await film.shoal.markedMessage(); await film.rest(2_500); }
      return `"${without(text).slice(0, 130)}"`;
    },
  },
  {
    id: "vague", chapter: using, title: "She remembers it wrongly", who: asker, apis: ["bm25", "ann", "multi"],
    caption: "Thea remembers cloudy cameras, and spring. It was July, and nobody wrote cloudy. Reef ranks by words and by meaning at once.",
    rule: "the problem or its solution is among the first five results or suggestions",
    async play(film) {
      const { hits } = await film.shoal.search("that thing with the camras going cloudy inside?? last spring maybe");
      const help = await film.shoal.help();
      const wanted = sourcesOf(film, "fogged lenses"), place = placeOf(hits, wanted), suggested = placeOf(help.hits, wanted);
      film.expect(place > 0 && place <= looksAt || suggested > 0 && suggested <= looksAt, `It is number ${place || "none"} of the results and ${suggested || "none"} of the suggestions`);
      await film.rest(3_500);
      return `Misted glass at the weir: ${[...(place ? [`number ${place} of the results`] : []), ...(suggested ? [`number ${suggested} of the suggestions`] : [])].join(", ")}.`;
    },
  },
  {
    id: "misspelt", chapter: using, title: "Typed in a hurry, then opened", who: asker, apis: ["bm25", "ann"],
    caption: "Connector is misspelt, and the word corroded does not come to her mind. She opens the result and reads the thread around it.",
    rule: "a message of that conversation is among the first five, and its thread has the cure",
    async play(film) {
      const { shoal, facts } = film;
      const { hits } = await shoal.search("conector pins going green at the harbor");
      const thread = facts.message([...sourcesOf(film, "corroded connectors")].find(id => id.startsWith("m"))!).threadId ?? "";
      const hit = hits.slice(0, looksAt).find(({ id }) => { const { threadId } = facts.message(id); return threadId === thread || id === thread; });
      film.expect(Boolean(hit), "No message of the conversation is among the first five");
      await film.rest(2_500);
      if (!hit) return "";
      await shoal.openHit(hit);
      await shoal.markedMessage();
      const pane = shoal.by("complementary", { name: "Thread" });
      if (!await pane.count()) await shoal.click(shoal.locator("article[aria-current=true]").getByRole("button", { name: /repl(y|ies)$/i }));
      const cure = pane.getByText("dielectric grease").first();
      await shoal.visible(cure);
      await cure.scrollIntoViewIfNeeded();
      await film.rest(3_000);
      return `Number ${hits.indexOf(hit) + 1}. The thread ends with sealed plugs and dielectric grease.`;
    },
  },
  {
    id: "filters", chapter: using, title: "Misspelt names and a filter", who: asker, apis: ["permission"],
    caption: "The names after in: and from: lack a letter. Shoal takes the channel and the people they resemble and says so. Then she keeps one year.",
    rule: "there are as many results as such messages in the app database, before and after the filter",
    async play(film) {
      const { shoal, facts } = film;
      const right = (from: string) => facts.messages(asker, /\btickets?\b/i, "ts >= ? AND channel_id = ? AND author_id IN (SELECT id FROM people WHERE name LIKE '%Marrowby')", from, facts.channelId("support")).length;
      const all = await shoal.search("ticket in:suport from:marowby", { mode: "Text" });
      film.expect(all.total === right("2000"), `${all.total} results, but the database has ${right("2000")}`);
      await film.rest(3_000);
      const { total, hits } = await shoal.choose("Year", "2026");
      film.expect(total === right("2026") && hits.length > 0, `${total} results for 2026, but the database has ${right("2026")}`);
      await film.rest(2_000);
      return `${all.total} messages about tickets in support, ${total} of them in 2026, as in the database.`;
    },
  },
  {
    id: "decision", chapter: using, title: "A decision that changed", who: asker, apis: ["bm25"],
    caption: "The memory keeps decisions with their reasons. When one replaces another, the old one stays and says so.",
    rule: "the memory lists the current rule, two days a week",
    async play(film) {
      await film.shoal.openMemory();
      const { rows: listed } = await film.shoal.searchMemory("how often do i have to come to the office");
      film.expect(listed.some(text => /two days a week/.test(text)), "The current rule is not listed");
      await film.rest(3_500);
      return "Two days a week now, three days before.";
    },
  },
  {
    id: "agent-message", chapter: using, title: "A rambling question for the agent", who: asker, apis: ["permission"], isAgent: true,
    caption: "The question is hidden in a story. The agent has to find the number, the change and the reason, and name its sources.",
    rule: "it says 300 requests, mentions the old limit of 60 and cites the decision, which then opens",
    async play(film) {
      const { text, answer } = await film.shoal.ask("so a custmer keeps running into some wall when his script calls us too often, what was the number again, didnt we bump it, and why?");
      film.expect(/300/.test(text) && /\b60\b/.test(text), `It says "${text.slice(0, 120)}"`);
      const place = answer.citations.findIndex(({ id }) => ["m16616", "r-m16616"].includes(id)) + 1;
      film.expect(place > 0, "It does not cite the decision");
      await film.rest(5_000);
      if (place) { await film.shoal.openSource(place); await film.shoal.markedMessage(); await film.rest(2_500); }
      return `"${without(text).slice(0, 130)}"`;
    },
  },
  {
    id: "agent-document", chapter: using, title: "An answer from a document", who: asker, apis: ["permission"], isAgent: true,
    caption: "Safety rules are in a shared handbook and not in the chat. The source opens the document at the very passage.",
    rule: "it says 0.9 metres per second, and the source opens the handbook there",
    async play(film) {
      const { text, answer } = await film.shoal.ask("when is the river too quick for our crews to wade in, theres a rule somewhere");
      film.expect(/0\.9/.test(text), `It says "${text.slice(0, 120)}"`);
      const place = answer.citations.findIndex(({ id }) => /^d7\b/.test(id)) + 1;
      film.expect(place > 0, `It does not cite the handbook but ${answer.citations.map(({ id }) => id).join(", ")}`);
      await film.rest(4_000);
      if (place) {
        await film.shoal.openSource(place);
        const { title, passage, inView } = await film.shoal.markedPassage();
        film.expect(/0\.9/.test(passage) && inView, `"${title}" opens elsewhere: ${passage.slice(0, 80)}`);
        await film.rest(3_000);
      }
      return `"${without(text).slice(0, 130)}"`;
    },
  },
  {
    id: "agent-unknown", chapter: using, title: "A question without an answer", who: asker, apis: ["permission"], isAgent: true,
    caption: "Nobody at the company ever wrote about this. The agent searches, finds nothing that fits and says so.",
    rule: "it says that it found nothing and cites nothing",
    async play(film) {
      const { text, answer } = await film.shoal.ask("did we ever agree who feeds the office parrot over the holidays?");
      film.expect(/\b(no|not|nothing|could ?n.t|cannot|did ?n.t)\b/i.test(text) && answer.citations.length === 0, `It says "${text.slice(0, 120)}" with ${answer.citations.length} sources`);
      await film.rest(3_500);
      return `"${without(text).slice(0, 130)}"`;
    },
  },
  {
    id: "private-outside", chapter: using, title: "A private channel, from outside", who: outsider, apis: ["permission"],
    caption: "Raises are discussed in a private channel. Ravi is not in it, so every request to Reef leaves that channel out.",
    rule: "nothing that his browser receives has the approved figure",
    async play(film) {
      await film.shoal.search("what percent raise was approved");
      await film.rest(3_000);
      film.expect(!/4\.7 percent/.test(await film.shoal.everythingReceived()), "The browser received the private figure");
      return "The figure is in no answer that his browser received.";
    },
  },
  {
    id: "private-inside", chapter: using, title: "The same words, typed by a member", who: member, apis: ["permission", "bm25"],
    caption: "Quill is a member of the channel. Nothing but the person changed.",
    rule: "the message with the figure is among the first five results",
    async play(film) {
      const { hits } = await film.shoal.search("what percent raise was approved");
      const place = hits.findIndex(({ id }) => /4\.7 percent/.test(film.facts.message(id).text)) + 1;
      film.expect(place > 0 && place <= looksAt, place ? `It is number ${place} only` : "It is not on the first page");
      await film.rest(2_500);
      return `Number ${place}, from the private channel compensation.`;
    },
  },
  {
    id: "index-page", chapter: using, title: "What an administrator sees", who: administrator, apis: ["metadata"],
    caption: "The Index page shows the state of Reef: the model of the vectors, whether every row is there, and each namespace.",
    rule: "the page lists the namespaces of Reef",
    async play(film) {
      await film.shoal.indexStatus();
      await film.rest(2_500);
      await film.shoal.click(film.shoal.by("tab", { name: "Namespaces", exact: true }));
      await film.shoal.visible(film.shoal.by("region", { name: "All namespaces" }).getByRole("row").nth(1));
      await film.rest(2_500);
      return "The same six namespaces, now with the vectors of a model.";
    },
  },
];

/**
 * Lists the scenes of the film about setting up and using Shoal.
 * Terminal scenes play what `recordSession` recorded: a command is typed again at a readable speed, then its output appears as it came, with long waits cut.
 */
export function setupScenes(session: Session): Scene[] {
  const screens = new Map<string, Screen>();
  let chapter = 0;
  const inTerminal = terminalScenes.map((scene): Scene => ({
    id: scene.id, chapter: nameOf(scene.chapter), title: scene.title, who: null, apis: [], isTerminal: true, caption: scene.caption, rule: scene.rule,
    async play(film) {
      if (chapter !== scene.chapter) screens.clear();
      chapter = scene.chapter;
      for (const take of session[scene.id]!) {
        await replay(film, screens, take, scene.most ?? 4_000);
        await film.rest(1_500);
      }
      for (const problem of lacking(scene, session[scene.id]!)) film.expect(false, problem);
      await film.rest(1_500);
      return scene.found;
    },
  }));
  return chapters.flatMap((_, index) => [...inTerminal.filter(({ chapter }) => chapter === nameOf(index + 1)), ...appScenes.filter(({ chapter }) => chapter === nameOf(index + 1))]);
}

/** Returns the rows of the last cards. Every number is read from the session, from HANDOFF-GPU.md or from measured.json. */
export function closing(session: Session, handoff: string): { checks: string[][]; changes: { source: string; rows: string[][] } } {
  const printed = (id: string) => plainText(session[id]!.flatMap(({ output }) => output));
  const passed = (check: string) => {
    const result = handoff.split("\n").find(line => line.startsWith(`| ${check}`))?.split("|")[2]?.trim();
    if (!result) throw new Error(`HANDOFF-GPU.md has no result for ${check}`);
    return result;
  };
  const own = [...printed("shoal-tests").matchAll(/(pass|fail|skipped) (\d+)/g)];
  const sum = (name: string) => own.filter(([, kind]) => kind === name).reduce((all, [, , count]) => all + Number(count), 0);
  const written = "reef/docs/HANDOFF-GPU.md", filmed = "filmed here";
  return {
    checks: [["Check", "Result", "Where the number comes from"],
      ["All tests of Reef", passed("Whole Reef suite, format 2"), written], ["Model checks", passed("Lean and TLA+ models"), written], ["Comparison through the official SDK", passed("Official SDK fixtures"), written],
      ["Trigram tests", printed("reef-tests").match(/\d+ passed/)![0], filmed], ["Compatibility", printed("compatibility").match(/\d+ cases, 0 not as recorded/)![0], filmed],
      ["All tests of Shoal, components included", `${sum("pass")} pass, ${sum("fail")} fail, ${sum("skipped")} skipped`, filmed], ["Who may read what", measured.scope.result, measured.scope.source]],
    changes: { source: measured.source, rows: [["Measured", "Before", "Now"], ...measured.beforeAndNow] },
  };
}
