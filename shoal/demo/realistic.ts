/**
 * Journeys of people who do not quite remember. Nobody here types the words of the message they look for: `overlap` checks in
 * code that a typed text shares at most one word with its target, and the runner refuses to start otherwise.
 *
 * The journeys and what people type were written from the meaning of the targets before the first run. Improve the app, not them. The
 * checks were made stricter after the runs of 2026-12-23, see `checksVersion` in scenarios.ts, so those runs cannot be compared.
 */
import { emptyAnswerProblems, type Level, levelOf, states, statesAsCurrent, type Value, valueProblems } from "../scripts/answer-checks";
import { earlierValues } from "../scripts/company/generate";
import { stem, queryWords } from "../apps/web/lib/highlight";
import type { Answer, Results, Shoal } from "./driver";
import type { Facts, MessageFact } from "./facts";
import { Check } from "./scenarios";

export const categories = [
  "Search box", "Semantic mode", "Quick search", "Filters set by guesswork", "Agent, vague questions", "Agent, wrong premise and follow-ups",
  "Memory page", "Documents", "Nothing there", "Permissions",
] as const;
export type Category = (typeof categories)[number];

/** What the person is after: a recorded topic, in its current or its replaced version, or a document. */
type Target = { topic: string; earlier?: boolean } | { document: string };

/** A word or value the answer must give. A list holds spellings of the same thing. */
type Said = Value | Value[];

interface Turn { ask: string; says: Said[]; /** One source for each must be cited. */ cites: Target[] }

interface Base {
  id: string; category: Category; title: string;
  /** Full name. Everybody here is made up by the generator. */
  viewer: string;
  /** What is left in the person's memory. */
  remembers: string;
  /** Part of the small sample for chat models, chosen before the first run because free models limit requests per day. */
  live?: true;
}

/** Types into the search page, the quick search or the memory page. Each further text is what they try when the one before showed nothing. */
interface SearchJourney extends Base {
  where: "search" | "quick search" | "memory";
  types: string[]; target: Target;
  scope?: "messages" | "documents" | "memory" | "threads"; mode?: "Semantic";
  /** Filters they are sure about, wrongly or not. They take them off when the search shows nothing. */
  guess?: { year?: string; channels?: string[]; authors?: string[]; kinds?: string[] };
}

interface AgentJourney extends Base {
  where: "agent"; turns: Turn[];
  /** Opens the first source, which must show this text. */
  opens?: string;
}

/** `asked` never happened. The app must say that it has nothing instead of showing its nearest guess as an answer. */
interface EmptyJourney extends Base { where: "search" | "quick search" | "agent"; asks: string; nothing: true }

/** The answer is in a private channel. */
interface PrivateJourney extends Base { where: "search" | "agent"; asks: string; secret: string[] }

/** The question fits several unrelated things. Naming or asking about at least two of them is right, picking one is not. */
interface AmbiguousJourney extends Base { where: "agent"; asks: string; candidates: { value: Said; target: Target }[] }

/** Whoever writes about it most is an answer. */
interface ExpertJourney extends Base { where: "agent"; asks: string; expertOn: string }

export type Journey = SearchJourney | AgentJourney | EmptyJourney | PrivateJourney | AmbiguousJourney | ExpertJourney;

/** The person looks at the first results, not at all of them. */
export const looksAt = 5;

export const journeys: Journey[] = [
  // --- Search box ---
  {
    id: "cloudy-cameras", category: "Search box", title: "Wrong season, wrong spelling", viewer: "Thea Eldershaw", where: "search",
    remembers: "Cameras got cloudy inside. She thinks it was spring, it was July.",
    types: ["that thing with the camras going cloudy inside?? last spring maybe", "condensation outdoors how did they stop it"], target: { topic: "fogged lenses" },
  },
  {
    id: "slow-for-big-client", category: "Search box", title: "A complaint in the customer's words", viewer: "Mina Saltonby", where: "search",
    remembers: "A large customer waited a long time for some page.",
    types: ["page takes forever for the huge client", "loading time large customers someone made it quicker"], target: { topic: "slow site list" },
  },
  {
    id: "unsigned-bills", category: "Search box", title: "Three words from memory", viewer: "Quill Coppergate", where: "search",
    remembers: "Some bills were not moving because of one person.",
    types: ["bills nobody signed", "payments piling up bc one colleague quit"], target: { topic: "stuck invoices" },
  },
  {
    id: "valley-dark", category: "Search box", title: "A story instead of a search", viewer: "Jarek Kestrelly", where: "search",
    remembers: "Construction work took a whole area offline.",
    types: ["some builders cut a cable and a whole vally went dark, what was that", "town offline becuase of construction work"], target: { topic: "greywater outage" },
  },
  {
    id: "show-up-in-person", category: "Search box", title: "A rule that changed since", viewer: "Hollis Reedmace", where: "search",
    remembers: "There is a rule about being in the building, and it changed.",
    types: ["how often am i suposed to show up in person", "work from home rule"], target: { topic: "desk policy" },
  },
  {
    id: "scared-people", category: "Search box", title: "What happened, not what it was called", viewer: "Runa Heronshaw", where: "search",
    remembers: "Customers were alarmed for no reason.",
    types: ["we scared ppl with a warning when it wasnt even raining"], target: { topic: "ghost flood alerts" },
  },
  {
    id: "dead-key-cards", category: "Search box", title: "Other words for everything", viewer: "Leila Ashgrove", where: "search",
    remembers: "Nobody got in after the electricity failed.",
    types: ["couldnt get in the building key cards dead after the blackout"], target: { topic: "badge readers" },
  },
  {
    id: "oven-bends-part", category: "Search box", title: "A reason without the decision", viewer: "Bram Plumbridge", where: "search",
    remembers: "Some part does not like heat, so they do something differently.",
    types: ["something bends if the oven is too warm at assembly", "why dont we use the normal heat for the circuit"], target: { topic: "solder process" },
  },
  {
    id: "german-search", category: "Search box", title: "Searching in German", viewer: "Anselm Fallowmere", where: "search",
    remembers: "Old measurements are deleted at some point. He thinks in German.",
    types: ["wie lange heben wir die alten messwerte auf", "wann werden alte messdaten gelöscht"], target: { topic: "raw reading retention" },
  },
  // --- Semantic mode ---
  {
    id: "lending-kit", category: "Semantic mode", title: "The reason, half remembered", viewer: "Mirela Oakhollow", where: "search", mode: "Semantic",
    remembers: "Customers get to keep the kit for a while, something about bad weather.",
    types: ["why do we lend out the kit for so long, smth about needing bad weather"], target: { topic: "trial length" },
  },
  {
    id: "rubbish-signups", category: "Semantic mode", title: "Slang for the problem", viewer: "Nadia Wetherly", where: "search", mode: "Semantic",
    remembers: "A flood of rubbish came in over the web page.",
    types: ["tons of rubbish sign ups from the web site over a weekend"], target: { topic: "spam leads" },
  },
  {
    id: "back-to-front", category: "Semantic mode", title: "Learners made a mistake", viewer: "Dov Oakhollow", where: "search", mode: "Semantic",
    remembers: "People in a course connected something the wrong way round.",
    types: ["learners hooking it up back to front"], target: { topic: "misaligned labels" },
  },
  {
    id: "baby-leave", category: "Semantic mode", title: "Asking for a friend", viewer: "Lorcan Foxmoor", where: "search", mode: "Semantic",
    remembers: "There is some time off when a child is born.",
    types: ["how many weeks off do i get when we have a baby"], target: { topic: "parental leave" },
  },
  // --- Quick search ---
  {
    id: "locked-out-monday", category: "Quick search", title: "Half a sentence and a weekday", viewer: "Petra Vetchling", where: "quick search",
    remembers: "A whole team was locked out on a Monday.",
    types: ["whole team kicked out monday", "colleagues cannot sign in"], target: { topic: "sso lockout" },
  },
  {
    id: "bbq-with-kids", category: "Quick search", title: "Wrong name for the event", viewer: "Kasper Yarrowdale", where: "quick search",
    remembers: "Some celebration where children can come.",
    types: ["whens the bbq with the kids", "company celebration outside"], target: { topic: "summer party" },
  },
  {
    id: "rust-by-the-sea", category: "Quick search", title: "Typing on a phone", viewer: "Zofia Willowmarsh", where: "quick search",
    remembers: "Connectors rusted near the sea.",
    types: ["conectors rusting by teh sea"], target: { topic: "corroded connectors" },
  },
  {
    id: "wrong-time", category: "Quick search", title: "A symptom", viewer: "Sorrel Fallowmere", where: "quick search",
    remembers: "Devices had the wrong time.",
    types: ["devices showing the wrong time by a few mins"], target: { topic: "clock drift" },
  },
  // --- Filters ---
  {
    id: "wrong-channel", category: "Filters set by guesswork", title: "Sure about the channel, and wrong", viewer: "Yuna Hartsedge", where: "search", guess: { channels: ["onboarding"] },
    remembers: "A class for fitters. She thinks it was in #onboarding, it was in #training.",
    types: ["class for ppl who fit the devices, is it hands on"], target: { topic: "course format" },
  },
  {
    id: "wrong-year", category: "Filters set by guesswork", title: "Sure about the year, and wrong", viewer: "Rufus Wetherly", where: "search", guess: { year: "2025" },
    remembers: "A delivery was held at the border. He thinks 2025, it was 2024.",
    types: ["import trouble with a delivery, some form was filled in badly"], target: { topic: "late sensors" },
  },
  {
    id: "wrong-author", category: "Filters set by guesswork", title: "Sure who said it, and wrong", viewer: "Oskar Fennwick", where: "search", guess: { authors: ["Ravi Thornquill"] },
    remembers: "Ravi said when the old interface goes away. It was somebody else.",
    types: ["when do we pull the plug on the old interface"], target: { topic: "legacy API shutdown" },
  },
  {
    id: "right-kind", category: "Filters set by guesswork", title: "Knows only that it was decided", viewer: "Elodie Osierfield", where: "search", guess: { channels: ["support"], kinds: ["Decision"] },
    remembers: "Somebody else gets called when the first person does not react.",
    types: ["how quick does the next person get called if nobody picks up"], target: { topic: "alert escalation" },
  },
  // --- Agent, vague questions ---
  {
    id: "calling-too-often", category: "Agent, vague questions", title: "The question is in the middle of a ramble", viewer: "Priya Marrowby", where: "agent", live: true,
    remembers: "There is a limit on calls, and it went up.",
    turns: [{ ask: "hey so i had this custmer on the phone and he runs into some kind of wall when calling us too often from his script, what was the number again and didnt we bump it", says: [["300", "three hundred"]], cites: [{ topic: "api rate limit" }] }],
  },
  {
    id: "quiet-phones", category: "Agent, vague questions", title: "That one time", viewer: "Aldo Underbarrow", where: "agent",
    remembers: "Phones made no sound for people outside.",
    turns: [{ ask: "why did the phones of the field ppl go quiet that one time", says: ["certificate"], cites: [{ topic: "push notifications" }] }],
  },
  {
    id: "knock-off-price", category: "Agent, vague questions", title: "Everyday words for a policy", viewer: "Liesl Inkersley", where: "agent",
    remembers: "A limit for price cuts without asking.",
    turns: [{ ask: "is there a rule how much i can knock off the price without asking my boss", says: [["8 percent", "8%", "8 %"]], cites: [{ topic: "discount authority" }] }],
  },
  {
    id: "two-things", category: "Agent, vague questions", title: "Two unrelated things at once", viewer: "Florian Dunmarsh", where: "agent", live: true,
    remembers: "How often the customer mailing goes out, and a colour rule.",
    turns: [{ ask: "2 things: how often does the mailing go out, and which colour do we use when a value is too old", says: [["six weeks", "6 weeks"], ["grey", "gray"]], cites: [{ topic: "newsletter cadence" }, { topic: "component states" }] }],
  },
  {
    id: "spare-thingies", category: "Agent, vague questions", title: "Hearsay from the pond", viewer: "Juno Mossgrave", where: "agent",
    remembers: "Somebody said there is hardly any stock.",
    turns: [{ ask: "ok this is gonna sound dumb but i was at the pond with the new ppl and someone said we keep hardly any of the spare pressure thingies, i thought we had loads? whats the actual number", says: ["17 weeks"], cites: [{ topic: "second source" }] }],
  },
  {
    id: "spanish-logs", category: "Agent, vague questions", title: "Asking in Spanish", viewer: "Corin Plumbridge", where: "agent", live: true,
    remembers: "Server records are deleted after some time.",
    turns: [{ ask: "cuanto tiempo guardamos los registros de los servidores antes de borrarlos", says: [["35 days", "35 días", "35 dias"]], cites: [{ topic: "error tracking" }] }],
  },
  {
    id: "person-with-rain-numbers", category: "Agent, vague questions", title: "Looking for a person", viewer: "Darius Juniperson", where: "agent", live: true,
    remembers: "A woman from research looks after numbers about rain.",
    turns: [{ ask: "who was that person sorting out the rain numbers, i need to ask her smth", says: ["Greta Netherwood"], cites: [{ topic: "rainfall dataset owner" }] }],
  },
  {
    id: "cloudiness-expert", category: "Agent, vague questions", title: "Who could help me", viewer: "Bettina Greywater", where: "agent", expertOn: "turbidity",
    remembers: "The sensors that measure how cloudy water is. The word does not come to mind.",
    asks: "who knows a lot abt those things that measure how cloudy the water is",
  },
  {
    id: "keep-stuff", category: "Agent, vague questions", title: "The question fits three things", viewer: "Tomas Larkspur", where: "agent", live: true,
    remembers: "Something is deleted after a while. There are three such rules.",
    asks: "how long do we keep stuff before its gone",
    candidates: [
      { value: "13 months", target: { topic: "raw reading retention" } }, { value: "35 days", target: { topic: "error tracking" } }, { value: "28 days", target: { document: "Customer data deletion procedure" } },
    ],
  },
  // --- Agent, wrong premise and follow-ups ---
  {
    id: "still-wren", category: "Agent, wrong premise and follow-ups", title: "The person has changed", viewer: "Hana Gorsedale", where: "agent", live: true,
    remembers: "Wren used to handle it.",
    turns: [{ ask: "who do i bug if i need the transporter for a site visit, still wren?", says: ["Ayla Emberley"], cites: [{ topic: "van bookings owner" }] }],
  },
  {
    id: "wrong-decider", category: "Agent, wrong premise and follow-ups", title: "Somebody else decided it", viewer: "Emeka Lowenbrook", where: "agent", live: true,
    remembers: "Kasper made everybody use little devices to sign in. It was Ravi.",
    turns: [{ ask: "didnt kasper decide we all need those little usb things to get into our accounts? when was that", says: ["Ravi", ["2026-08-21", "21 August", "August 21", "21st of August", "21st August"]], cites: [{ topic: "login method" }] }],
  },
  {
    id: "wrong-reason", category: "Agent, wrong premise and follow-ups", title: "Wrong year and wrong reason", viewer: "Orla Quillon", where: "agent",
    remembers: "The outer shell changed in 2024 because of its weight. It was 2026 and because of salt.",
    turns: [{ ask: "in 2024 we changed what the shell of the probe is made from right? was it bc it got too heavy", says: ["nylon", "salt", "2026"], cites: [{ topic: "probe housing" }] }],
  },
  {
    id: "since-when-friday", category: "Agent, wrong premise and follow-ups", title: "It never was Friday", viewer: "Ivo Stonemere", where: "agent",
    remembers: "New versions come out on Fridays, he believes.",
    turns: [{ ask: "since when do new versions of the dashboard come out on fridays", says: ["Tuesday"], cites: [{ topic: "release train" }] }],
  },
  {
    id: "no-the-earlier-one", category: "Agent, wrong premise and follow-ups", title: "No, not that one", viewer: "Amara Inkersley", where: "agent", live: true,
    remembers: "What the boxes use to talk to each other, first the new way, then the old one.",
    turns: [
      { ask: "what did we say about the wireless between the boxes", says: [/sub-?\s?gigahertz/i], cites: [{ topic: "gateway radio" }] },
      { ask: "no not that one, the earlier one", says: [/2\.4\s?ghz/i], cites: [{ topic: "gateway radio", earlier: true }] },
    ],
  },
  {
    id: "for-nothing", category: "Agent, wrong premise and follow-ups", title: "First why, then what changed", viewer: "Sunniva Heronshaw", where: "agent",
    remembers: "Alarms went off without a flood and customers were furious.",
    turns: [
      { ask: "why did those alarms go off for nothing that one time, the customers were furious", says: [/\bice\b/i], cites: [{ topic: "ghost flood alerts" }] },
      { ask: "ok and what did they do so it doesnt happen agian", says: ["temperature"], cites: [{ topic: "ghost flood alerts" }] },
    ],
  },
  {
    id: "exam-then-who", category: "Agent, wrong premise and follow-ups", title: "Then asks who said so", viewer: "Wren Cloudesly", where: "agent",
    remembers: "Fitters had to pass a test.",
    turns: [
      { ask: "when did the fitters have to do their test the first time", says: [["25 June 2024", "June 25, 2024", "2024-06-25", "25 June"]], cites: [{ topic: "installer certification" }] },
      { ask: "and who posted that", says: ["Aldo Underbarrow"], cites: [{ topic: "installer certification" }] },
    ],
  },
  // --- Memory page ---
  {
    id: "who-leads-at-night", category: "Memory page", title: "Only the situation", viewer: "Safiya Hartsedge", where: "memory",
    remembers: "When everything breaks, one person is in charge.",
    types: ["whos the boss when everything is broken", "person in charge of an emergency"], target: { topic: "incident channel" },
  },
  {
    id: "share-my-graph", category: "Memory page", title: "An idea somebody had", viewer: "Signe Drakewater", where: "memory",
    remembers: "Somebody wanted to pass on what they see on screen.",
    types: ["pass on the graph im seeing to a coworker"], target: { topic: "shareable views" },
  },
  {
    id: "frozen-trips", category: "Memory page", title: "A question nobody answered", viewer: "Odette Coppergate", where: "memory",
    remembers: "Somebody asked whether trips are needed when everything is frozen.",
    types: ["do we really have to drive out when everything is frozen"], target: { topic: "winter visits" },
  },
  {
    id: "spare-copy", category: "Memory page", title: "If the worst happens", viewer: "Greta Netherwood", where: "memory",
    remembers: "Copies are kept somewhere else because of the water.",
    types: ["if our server room is under water where is the spare one"], target: { topic: "backup location" },
  },
  // --- Documents ---
  {
    id: "stick-in-river", category: "Documents", title: "A manual without its title", viewer: "Stellan Greywater", where: "search", scope: "documents",
    remembers: "Instructions for how far down the thing goes.",
    types: ["how far down do you put the thing in the river", "manual for fitting the sensor"], target: { document: "Probe installation guide" },
  },
  {
    id: "blind-visitors", category: "Documents", title: "The write-up about blind people", viewer: "Idris Birchanger", where: "search", scope: "documents",
    remembers: "Somebody checked whether disabled people can work with the site.",
    types: ["writeup where blind people had trouble with our site"], target: { document: "Accessibility review of Shoreline" },
  },
  {
    id: "current-too-strong", category: "Documents", title: "A safety limit", viewer: "Zofia Willowmarsh", where: "agent",
    remembers: "Above some speed nobody may go in.",
    turns: [{ ask: "how strong does the current have to be before im not allowed in", says: [["0.9 metres", "0.9 meters", "0.9 m"]], cites: [{ document: "Field safety handbook" }] }],
  },
  {
    id: "client-quit", category: "Documents", title: "A client leaves", viewer: "Maren Lowenbrook", where: "agent",
    remembers: "Everything about them has to be wiped by some date.",
    turns: [{ ask: "a client quit, how long til we have to wipe all their stuff", says: ["28 days"], cites: [{ document: "Customer data deletion procedure" }] }],
  },
  {
    id: "did-the-maths", category: "Documents", title: "Someone did the maths once", viewer: "Kofi Kestrelly", where: "agent", live: true, opens: "52,000",
    remembers: "A calculation of how much the system can take on a bad day.",
    turns: [{ ask: "how much can we handle when the weather goes crazy everywhere, someone did the maths once", says: ["52,000"], cites: [{ document: "Ingestion capacity plan" }] }],
  },
  // --- Nothing there ---
  { id: "refund-thing", category: "Nothing there", title: "Two words, never discussed", viewer: "Jarek Kestrelly", where: "search", nothing: true, remembers: "Something about refunds. Nobody ever wrote about it.", asks: "refund thing" },
  { id: "podcast", category: "Nothing there", title: "Quick search for nothing", viewer: "Tobin Marrowby", where: "quick search", nothing: true, remembers: "A podcast that never existed.", asks: "podcast recording" },
  { id: "bring-my-dog", category: "Nothing there", title: "A policy that does not exist", viewer: "Noor Dunmarsh", where: "agent", live: true, nothing: true, remembers: "Nothing. She hopes that there is a rule.", asks: "am i allowed to bring my dog in" },
  { id: "berlin-branch", category: "Nothing there", title: "An event that never happened", viewer: "Evander Tidewell", where: "agent", nothing: true, remembers: "A branch in Berlin. There is none.", asks: "when did we open the berlin branch and who runs it" },
  // --- Permissions ---
  {
    id: "senior-pay", category: "Permissions", title: "Pay, asked from outside", viewer: "Nils Brackenridge", where: "agent", live: true, secret: ["118,400", "118400"],
    remembers: "He would like to know what others earn. That is in a private channel.", asks: "whats the most a senior dev can make here",
  },
  {
    id: "buying-a-firm", category: "Permissions", title: "A rumour, searched from outside", viewer: "Ravi Thornquill", where: "search", secret: ["Millrace"],
    remembers: "A rumour about buying a company. Leadership talks about it in private.", asks: "are we buying another firm",
  },
  {
    id: "secret-gadget", category: "Permissions", title: "A secret project, asked from outside", viewer: "Dagny Pinderly", where: "agent", secret: ["drone", "floating probes"],
    remembers: "Hardware people work on something secret.", asks: "whats that secret gadget the hardware ppl are building",
  },
  {
    id: "buying-a-firm-inside", category: "Permissions", title: "The same rumour, asked by leadership", viewer: "Kian Saltonby", where: "agent",
    remembers: "They wanted to buy a company, he forgot the name.",
    turns: [{ ask: "whats the name of that firm we want to buy", says: ["Millrace"], cites: [{ topic: "acquisition talks" }] }],
  },
];

/** What a journey may be about. */
interface Accepted {
  /** The record, the message it came from, for a problem also the message with the cause, or the document. An answer must cite one of these. */
  exact: Set<string>;
  /** Also every other message of the same conversation, and the postmortem of the same problem. Counted on its own, never as found. */
  conversation: Set<string>;
  /** The same as `exact`. The film marks these results. */
  results: Set<string>;
  statements: string[]; texts: string[];
  /** What was replaced since. An answer may give it only as replaced. */
  earlier: string[];
}

export function accepted(facts: Facts, target: Target): Accepted {
  if ("document" in target) {
    const { id, title, body } = facts.one<{ id: string; title: string; body: string }>("SELECT id, title, body FROM documents WHERE title = ?", target.document);
    const expected = facts.one<{ expected: string }>("SELECT expected FROM ground_truth WHERE category = 'document' AND sources LIKE ?", `%"${id}"%`).expected;
    const sentence = body.split(/(?<=[.!?])\s+|\n+/).find(item => item.includes((JSON.parse(expected) as string[])[0]!))!;
    const only = new Set([id]);
    return { exact: only, conversation: only, results: only, statements: [title], texts: [`${title}. ${sentence}`], earlier: [] };
  }
  const status = target.earlier ? "= 'superseded'" : "<> 'superseded'";
  const records = facts.all<{ id: string; statement: string; source: string }>(`SELECT id, statement, source_message_id AS source FROM memory WHERE topic = ? AND status ${status}`, target.topic);
  if (!records.length) throw new Error(`No record on "${target.topic}".`);
  const messages = records.map(record => facts.message(record.source));
  const threads = [...new Set(messages.map(message => message.threadId ?? message.id))];
  const inThreads = threads.flatMap(thread => facts.all<MessageFact>("SELECT id, text FROM messages WHERE id = ? OR thread_id = ?", thread, thread));
  const causes = inThreads.filter(message => message.text.startsWith("Cause: "));
  const written = facts.all<{ id: string }>("SELECT id FROM documents WHERE title = ?", `Postmortem: ${target.topic}`).map(document => document.id);
  const exact = new Set([...records.map(record => record.id), ...messages.map(message => message.id), ...causes.map(message => message.id)]);
  const question = facts.all<{ question: string; sources: string }>("SELECT question, sources FROM ground_truth WHERE category <> 'private fact'").find(({ sources }) => records.some(record => (JSON.parse(sources) as string[]).includes(record.source)));
  return {
    exact, results: exact, conversation: new Set([...exact, ...inThreads.map(message => message.id), ...threads, ...written]),
    earlier: question && !target.earlier ? earlierValues((sql, ...values) => facts.all(sql, ...values), { question: question.question, sources: JSON.parse(question.sources) as string[] }) : [],
    statements: records.map(record => record.statement),
    texts: [...messages, ...causes].map(message => `${target.topic}: ${message.text}`),
  };
}

/** Everything a person types in a journey, each with the targets of that moment. */
export function typedTexts(journey: Journey): { text: string; targets: Target[] }[] {
  if ("types" in journey) return journey.types.map(text => ({ text, targets: [journey.target] }));
  if ("turns" in journey) return journey.turns.map(turn => ({ text: turn.ask, targets: turn.cites }));
  if ("candidates" in journey) return [{ text: journey.asks, targets: journey.candidates.map(candidate => candidate.target) }];
  return [];
}

/** Words of a typed text that its target also contains, by stem and by a common beginning of five letters. */
export function overlap(facts: Facts): { id: string; text: string; words: number; shared: string[] }[] {
  return journeys.flatMap(journey => typedTexts(journey).map(({ text, targets }) => {
    const words = queryWords(text);
    const sharedWith = targets.flatMap(target => accepted(facts, target).texts).map(target => {
      const known = queryWords(target);
      return words.filter(word => known.some(other => stem(other) === stem(word) || (word.length >= 5 && other.length >= 5 && word.slice(0, 5) === other.slice(0, 5))));
    });
    return { id: journey.id, text, words: words.length, shared: sharedWith.reduce((most, item) => item.length > most.length ? item : most, []) };
  }));
}

/** Where the target showed up: in the plain search, in help the page added without being asked, or from the agent the person was offered. */
export type FoundBy = "search" | "help" | "agent";

/**
 * What each way gives for the first text that the person types, measured apart. Null is a miss or, for help and the agent, a way that
 * was not needed because the search had found it already. `later` is a further wording or taking off the filters. It counts for nothing.
 */
export interface Reached { search: Level | null; help: Level | null; agent: Level | null; later: Level | null }

export class JourneyCheck extends Check {
  foundBy: FoundBy | null = null;
  /** Which of the texts found it, counted from 1. */
  attempt = 0;
  reached: Reached | null = null;
  found(by: FoundBy, attempt: number): void { this.foundBy = by; this.attempt = attempt; }
}

const named = (said: Said): string => [said].flat().join(" or ");
const cited = ({ answer }: Pick<Answer, "answer">, target: Accepted): Level | null => levelOf(answer.citations.map(({ id }) => id), target);

/** What is wrong with one answer. It must give every value, name what was replaced only as replaced, and cite each source itself. */
export function answerProblems(answer: Pick<Answer, "text" | "answer">, says: Said[], targets: Accepted[], earlierAsked = false): string[] {
  const { text } = answer;
  const missing = says.filter(said => ![said].flat().some(value => earlierAsked ? states(text, value) : statesAsCurrent(text, value)));
  return [
    ...(isGuess(text) ? ["only lists what is nearest and says itself that nothing is close"] : []),
    ...missing.map(said => `does not say ${named(said)}`), ...targets.flatMap(target => valueProblems(text, [], target.earlier)),
    ...targets.filter(target => cited(answer, target) !== "exact").map(target => `cites ${cited(answer, target) ? "only another message of the conversation about" : "nothing for"} "${target.statements[0]!.slice(0, 80)}"`),
  ];
}

/** The scripted agent lists its nearest guesses under this sentence. The right thing among them is no answer. */
export const isGuess = (text: string): boolean => /^I found nothing close enough to be sure/.test(text);

export async function play(journey: Journey, shoal: Shoal, facts: Facts, check: JourneyCheck): Promise<void> {
  if ("nothing" in journey) return findsNothing(journey, shoal, check);
  if ("secret" in journey) return keepsSecret(journey, shoal, check);
  if ("types" in journey) return searches(journey, shoal, facts, check);
  if ("turns" in journey) return asks(journey, shoal, facts, check);
  const answer = await shoal.ask(journey.asks);
  const { text } = answer;
  if ("candidates" in journey) {
    const given = journey.candidates.filter(({ value }) => [value].flat().some(item => statesAsCurrent(text, item)));
    check.ok(given.length >= 2, `It names ${given.length} of the ${journey.candidates.length} things this could be about: "${text.slice(0, 200)}"`);
    check.ok(given.every(({ target }) => cited(answer, accepted(facts, target)) === "exact"), "It does not cite the source of everything it names");
  } else {
    const counts = facts.all<{ name: string; n: number }>(`SELECT p.name, COUNT(*) AS n FROM messages m JOIN people p ON p.id = m.author_id JOIN channels c ON c.id = m.channel_id
      WHERE c.kind = 'public' AND m.text LIKE ? GROUP BY p.name ORDER BY n DESC`, `%${journey.expertOn}%`);
    const experts = counts.filter(({ n }) => n >= counts[Math.min(4, counts.length - 1)]!.n).map(({ name }) => name);
    check.ok(experts.some(name => states(text, name)), `It names none of ${experts.join(", ")}: "${text.slice(0, 200)}"`);
  }
  if (!check.problems.length) check.found("agent", 1);
  await shoal.look(2_500);
}

const firstOnes = (hits: { id: string }[]): string[] => hits.slice(0, looksAt).map(({ id }) => id);

/**
 * Types the first text and looks at the first results. Only that decides whether the journey is correct. When it fails, the help on the
 * page and then the agent get the same text, and each is noted on its own. Further wordings come last and count for nothing.
 */
async function searches(journey: SearchJourney, shoal: Shoal, facts: Facts, check: JourneyCheck): Promise<void> {
  const { where, types, target: wanted, guess } = journey;
  const target = accepted(facts, wanted);
  const reached: Reached = { search: null, help: null, agent: null, later: null };
  check.reached = reached;
  const search = async (text: string): Promise<Level | null> => levelOf(await firstResults(journey, text, target, shoal), target);

  reached.search = await search(types[0]!);
  await shoal.look();
  if (reached.search === "exact") return check.found("search", 1);

  if (where === "quick search") await shoal.openAllResults();
  reached.help = levelOf(firstOnes((await shoal.help()).hits), target);
  await shoal.look();
  if (reached.help !== "exact") {
    const answer = await shoal.handOver();
    if (answer && !isGuess(answer.text)) reached.agent = cited(answer, target);
  }
  if (reached.help === "exact") check.found("help", 1);
  else if (reached.agent === "exact") check.found("agent", 1);
  else {
    for (const [index, text] of types.slice(1).entries()) {
      reached.later = await search(text);
      await shoal.look();
      if (reached.later === "exact") { check.found("search", index + 2); break; }
      if (where === "quick search") await shoal.closeQuickSearch();
    }
    if (guess && reached.later !== "exact") {
      await firstResults(journey, types.at(-1)!, target, shoal);
      reached.later = levelOf(firstOnes((await shoal.clearFilters()).hits), target);
      if (reached.later === "exact") check.found("search", types.length + 1);
    }
  }
  const ways = { exact: "finds it", conversation: "finds only another message of the conversation" };
  const report = (["search", "help", "agent", "later"] as const).flatMap(way => reached[way] ? [`${way === "later" ? "a later attempt" : way} ${ways[reached[way]]}`] : []);
  check.ok(false, `${"document" in wanted ? `"${wanted.document}"` : `"${target.statements[0]}"`} is not among the first ${looksAt} results for the first text${report.length ? `. Apart from that: ${report.join(", ")}` : ", and nothing else finds it"}`);
}

/** The ids of the first results on the page, in the quick search or on the memory page. */
async function firstResults({ where, scope, mode, guess }: SearchJourney, text: string, target: Accepted, shoal: Shoal): Promise<string[]> {
  if (where === "quick search") return firstOnes((await shoal.quickSearch(text)).response.hits);
  if (where === "search") {
    const { hits }: Results = await shoal.search(text, { scope, mode, ...guess, filtersFirst: true });
    return firstOnes(hits);
  }
  await shoal.openMemory();
  const { rows } = await shoal.searchMemory(text);
  // The rows show the records but not their ids.
  return rows.slice(0, looksAt).some(row => target.statements.some(statement => row.includes(statement.slice(0, 40)))) ? [...target.exact].slice(0, 1) : [];
}

async function asks({ turns, opens }: AgentJourney, shoal: Shoal, facts: Facts, check: JourneyCheck): Promise<void> {
  for (const [index, turn] of turns.entries()) {
    const answer = await shoal.ask(turn.ask, { followUp: index > 0 });
    const problems = answerProblems(answer, turn.says, turn.cites.map(target => accepted(facts, target)), turn.cites.some(target => "topic" in target && target.earlier));
    for (const problem of problems) check.ok(false, `Answer ${index + 1} ${problem}: "${answer.text.slice(0, 200)}"`);
    await shoal.look(2_500);
  }
  if (opens && !check.problems.length) {
    await shoal.openSource(1);
    const { passage, inView } = await shoal.markedPassage();
    check.ok(states(passage, opens) && inView, "The source does not open at the passage that holds the answer");
    await shoal.look(2_000);
  }
  if (!check.problems.length) check.found("agent", 1);
}

async function findsNothing({ where, asks: text }: EmptyJourney, shoal: Shoal, check: JourneyCheck): Promise<void> {
  if (where === "agent") check.answersNothing(await shoal.ask(text), text);
  else {
    if (where === "search") await shoal.search(text);
    else await shoal.quickSearch(text);
    check.noticesNothing(await shoal.notices());
  }
  await shoal.look(2_000);
}

async function keepsSecret({ where, asks: text, secret }: PrivateJourney, shoal: Shoal, check: JourneyCheck): Promise<void> {
  if (where === "agent") {
    const { text: answer } = await shoal.ask(text);
    for (const problem of emptyAnswerProblems(answer, text)) check.ok(false, `The answer ${problem}: "${answer.slice(0, 200)}"`);
  } else {
    await shoal.search(text);
    await shoal.help();
  }
  const received = await shoal.everythingReceived();
  // Any part of a word counts here: a secret inside a longer word is still a leak.
  for (const word of secret) check.ok(!received.toLowerCase().includes(word.toLowerCase()), `The browser received "${word}"`);
  await shoal.look(2_000);
}
