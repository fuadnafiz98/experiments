/**
 * Kinds 1 to 5: things that people look for. The texts are written by hand from the meaning of the facts, every target comes from the
 * corpus. `smoke` marks the few that only prove that the runner works. They are never part of the measured set.
 */
import type { MarkedMessage } from "../apps/web/lib/extract";
import type { SearchScope } from "../apps/web/lib/contract";
import { type Corpus, dayOf, lastDay, required } from "./hard2-corpus";
import { states } from "./answer-checks";
import type { AgentAnswerWanted, FindScenario, Look } from "./hard2-types";

export type Draft<T> = Omit<T, "id"> & { smoke?: true };
type FindDraft = Draft<FindScenario>;

/** Sources beyond the needed ones, for what was decided before or for the cause of a problem. */
const furtherSources = 2;
/** `about` names the topics whose other sources may be cited too. */
export const wanted = (corpus: Corpus, some: Partial<Omit<AgentAnswerWanted, "allowed" | "most">> & Pick<AgentAnswerWanted, "cites">, about: (string | null)[] = []): AgentAnswerWanted => {
  const answer = { says: [], mentions: [], notAsCurrent: [], saysAsEarlier: [], ...some };
  if (!answer.says.length && !answer.mentions.length) throw new Error(`The answer about ${about.join(" and ")} has no fact to state.`);
  return { ...answer, allowed: [...new Set([...some.cites.flat(), ...about.flatMap(topic => topic ? corpus.sourcesOn(topic) : [])])], most: some.cites.length + (about.length ? furtherSources : 0) };
};
/** A message and the record that was made from it are the same thing. */
export const names = (message: MarkedMessage): string[] => message.topic ? [message.id, `r-${message.id}`] : [message.id];
const inScope = (scope: SearchScope, message: MarkedMessage): string => scope === "memory" ? `r-${message.id}` : scope === "threads" ? message.threadId ?? message.id : message.id;

const things = ["gateway", "river probe", "relay mast", "turbidity head", "level sensor", "charging dock", "site list", "alert page", "export job", "sync worker", "login screen", "map view", "report template", "install checklist", "firmware image", "test pond", "cable gland", "solar panel", "data feed", "status page", "price sheet", "customer portal", "barometer", "logger", "camera box", "field tablet", "build server", "message queue", "chart legend", "photo upload", "search box", "unit test", "mounting plate", "rain gauge", "staging site", "parts order", "training video"];

/** Something that a person mentioned exactly once after a day, so that "what did they say about it later" has one answer. */
function laterRemark(corpus: Corpus, asker: string, author: string, after: string): { thing: string; message: MarkedMessage } {
  const own = corpus.messages(asker, { author, from: `${after}T23:59:59.999Z` });
  const once = things.flatMap(thing => {
    const about = own.filter(({ text }) => text.toLowerCase().includes(thing));
    return about.length === 1 ? [{ thing, message: about[0]! }] : [];
  });
  return corpus.random.pick(required(once.length ? once : undefined, `single later remark of ${author}`));
}

const multiStepRule = "Every search has the exact message among its first five results. The next search is made from what the found result shows, so a miss ends the scenario.";

export function multiStep(corpus: Corpus): FindDraft[] {
  const decided: [text: string, source: MarkedMessage, smoke?: true][] = [
    ["who raised the request ceiling for integrators on the public API", corpus.decision("api rate limit")],
    ["who said that failed webhooks now get more attempts spread over a day", corpus.decision("webhook retries")],
    ["who announced Wednesday as the shared office day", corpus.decision("desk policy")],
    ["who posted the new travel lead time after the agency complained", corpus.decision("travel booking")],
    ["who replaced the housing material for new probe batches", corpus.decision("probe housing")],
    ["who switched off shared logins for internal tools", corpus.decision("login method")],
    ["who told crews which lab the water bottles go to", corpus.decision("sample bottles")],
    ["who got yearly exports to run in the background with a download link", corpus.stated("export timeout", "solution")],
    ["who added the hidden field against bots on the contact form", corpus.stated("spam leads", "solution")],
    ["who renewed the certificate for push messages", corpus.stated("push notifications", "solution"), true],
  ];
  const owned: [text: string, thing: string][] = [
    ["who has the billing service and its pager now", "billing service"],
    ["who decides what gets cut from the regression suite", "regression suite"],
    ["who looks after the calibration rig these days", "calibration rig"],
    ["who owns the partner portal end to end", "partner portal"],
  ];
  const drafts: FindDraft[] = [];
  const add = (text: string, source: MarkedMessage, person: { id: string; name: string }, take: Look["take"], smoke?: true) => {
    const asker = corpus.anybody(person.id, source.authorId);
    const day = dayOf(source.ts);
    const { thing, message } = laterRemark(corpus, asker.id, person.id, day);
    drafts.push({
      kind: "multi-step", form: "find", title: `${text}, and what did that person say later about the ${thing}`, asker, pass: multiStepRule, ...(smoke ? { smoke } : {}),
      looks: [{ text, scope: "messages", find: [source.id], take }, { text: `from:"{person}" after:${day} ${thing}`, scope: "messages", find: [message.id] }],
      question: `${text[0]!.toUpperCase()}${text.slice(1)}, and what did that person write about the ${thing} after ${day}?`,
      answer: wanted(corpus, { says: [person.name], cites: [names(source), names(message)] }, [source.topic]),
    });
  };
  for (const [text, source, smoke] of decided) add(text, source, corpus.person(source.authorId), "author", smoke);
  for (const [text, thing] of owned) { const { message, person } = corpus.owner(thing); add(text, message, person, "mentioned"); }

  // Three steps: a decision, the document that its author shared, and that document.
  const sharers = corpus.company.memory.filter(({ kind, status, channelId }) => kind === "decision" && status === "resolved" && corpus.channel(channelId).kind === "public").flatMap(record => {
    const source = corpus.message(record.sourceMessageId);
    const shared = corpus.messages(source.authorId, { author: source.authorId, hasDocument: true });
    return shared.length === 1 && source.text.length < 160 ? [{ source, shared: shared[0]! }] : [];
  });
  const texts: Record<string, string> = {
    "firmware updates": "who set the waves for over-the-air builds", "calibration schedule": "who said when turbidity heads return to the bench", "report format": "who decided how monthly reports are delivered to councils", "backup location": "who chose where nightly backups are copied",
    "error budget": "who reset the availability goal for ingestion", "alert escalation": "who shortened the time until an unacknowledged flood warning escalates", "raw reading retention": "who set the new rule for keeping raw readings", "timestamp format": "who decided that readings are written in UTC",
    "event queue": "who put a log between gateways and workers", "course format": "who made installer training a workshop", "forecast model": "who announced the new model for river level forecasts", "component states": "who picked the colour for stale readings", "support hours": "who posted when the desk answers",
    "parental leave": "who announced paid leave for parents", "newsletter cadence": "who said how often the newsletter is sent", "browser support": "who decided which browser versions Shoreline supports", "second source": "who set how much pressure sensor stock we hold", "invoice currency": "who decided how overseas invoices are issued",
    "password policy": "who raised the staff password minimum", "gateway radio": "who switched the gateway radio after the valley trials", "release train": "who moved the Shoreline ship day", "incident channel": "who changed who runs the call in a serious outage", "dashboard map library": "who moved the site map to another renderer",
  };
  for (const { source, shared } of sharers.filter(({ source }) => texts[source.topic!]).slice(0, 3)) {
    const document = required(corpus.company.documents.find(({ id }) => id === shared.documentId), "shared document");
    const person = corpus.person(source.authorId);
    const text = texts[source.topic!]!;
    drafts.push({
      kind: "multi-step", form: "find", title: `${text}, and which document did that person share`, asker: corpus.anybody(person.id), pass: multiStepRule,
      looks: [
        { text, scope: "messages", find: [source.id], take: "author" }, { text: `from:"{person}" has:document`, scope: "messages", find: [shared.id], take: "title" }, { text: "{title}", scope: "documents", find: [document.id] },
      ],
      question: `${text[0]!.toUpperCase()}${text.slice(1)}, and which document did that person share?`,
      answer: wanted(corpus, { says: [person.name, document.title], cites: [names(source), [shared.id, document.id]] }, [source.topic]),
    });
  }
  return drafts;
}

export function crossYear(corpus: Corpus): FindDraft[] {
  const texts: [topic: string, text: string, smoke?: true][] = [
    ["alert escalation", "how long a flood alert may stay unacknowledged before it escalates, the old rule and the one today"],
    ["api rate limit", "requests per minute allowed for a customer key, then and now"],
    ["dashboard map library", "site map renderer in Shoreline, what we picked first and what replaced it"],
    ["field app offline storage", "how many days of visits the field app keeps offline, before and after it grew"],
    ["gateway radio", "gateway radio choice and the later switch away from it"],
    ["incident channel", "who ran the call in a serious outage at first, and who does since the change"],
    ["password policy", "minimum length of staff passwords, original and raised"],
    ["probe housing", "what probe housings were made of and what they are made of now"],
    ["release train", "day of the week on which Shoreline ships, earlier and current"],
    ["travel booking", "how early travel had to be booked and how early since the change"],
    ["discount authority", "discount an account manager can sign off alone, old limit against new limit"],
    ["probe sampling interval", "river probe sampling out of the box compared with the later factory setting"],
    ["test environment data", "what staging was filled with at first and what it gets instead", true],
  ];
  const pass = "One search without a year has both exact messages, from two different years, among its first five results.";
  const both = (now: MarkedMessage, before: MarkedMessage) => {
    if (now.ts.slice(0, 4) === before.ts.slice(0, 4)) throw new Error(`Both decisions on ${now.topic} are from one year.`);
    return [before.id, now.id];
  };
  return [
    ...texts.map(([topic, text, smoke]): FindDraft => {
      const [now, before] = [corpus.decision(topic), corpus.decision(topic, "before")];
      const { values } = corpus.fact(topic);
      return {
        kind: "cross-year", form: "find", title: `${topic}, reversed in a later year`, asker: corpus.anybody(now.authorId, before.authorId), pass, ...(smoke ? { smoke } : {}),
        looks: [{ text, scope: "messages", find: both(now, before) }], question: `${text[0]!.toUpperCase()}${text.slice(1)}? Give both decisions with their dates.`,
        answer: wanted(corpus, { says: [values.at(-1)!], saysAsEarlier: [values.at(-2)!], cites: [names(before), names(now)] }, [topic]),
      };
    }),
    ...["van bookings", "rainfall dataset", "deployment scripts", "bootloader"].map((thing): FindDraft => {
      const [now, before] = [corpus.owner(thing), corpus.owner(thing, "before")];
      return {
        kind: "cross-year", form: "find", title: `${thing}, handed over in a later year`, asker: corpus.anybody(now.person.id, before.person.id), pass,
        looks: [{ text: `who had the ${thing} first, and who took over in a later year`, scope: "messages", find: both(now.message, before.message) }], question: `Who had the ${thing} first, and who took over in a later year?`,
        answer: wanted(corpus, { says: [now.person.name], saysAsEarlier: [before.person.name], cites: [names(before.message), names(now.message)] }, [now.message.topic]),
      };
    }),
  ];
}

export function crossDocument(corpus: Corpus): FindDraft[] {
  const value = (topic: string) => corpus.fact(topic).values.at(-1)!;
  const pairs: [text: string, title: string, message: MarkedMessage, says: string, smoke?: true][] = [
    ["battery cells for cold climate units and how little current a sleeping gateway may draw", "Gateway power budget", corpus.decision("battery chemistry"), value("battery chemistry")],
    ["installer workshop at the test pond and how deep to mount the probe", "Probe installation guide", corpus.decision("course format"), value("course format")],
    ["log between gateways and ingestion workers and the peak it has to take", "Ingestion capacity plan", corpus.decision("event queue"), value("event queue")],
    ["turbidity in the water quality index and how often turbidity heads go back to the bench", "Water quality index definition", corpus.decision("calibration schedule"), value("calibration schedule")],
    ["how long raw readings stay, and when a customer's data is erased after the contract ends", "Customer data deletion procedure", corpus.decision("raw reading retention"), value("raw reading retention")],
    ["outdoor theme for charts and what the accessibility review of Shoreline found", "Accessibility review of Shoreline", corpus.stated("contrast complaints", "solution"), corpus.problem("contrast complaints").expected],
    ["webhook delivery attempts and how old a signature may be", "Webhook signature specification", corpus.decision("webhook retries"), value("webhook retries")],
    ["renewal rate of large accounts and the discount an account manager may give", "Renewal pricing study", corpus.decision("discount authority"), value("discount authority")],
    ["housing material for new batches and the pressure the mark 3 housing survived", "Mark 3 test report", corpus.decision("probe housing"), value("probe housing")],
    ["where nightly backups are copied and how fast the standby site takes over in a disaster", "Disaster recovery plan", corpus.decision("backup location"), value("backup location")],
    ["length of a flood alert text and after how many minutes an alert escalates", "Flood alert wording guide", corpus.decision("alert escalation"), value("alert escalation")],
    ["when crews can reach the support desk and at which flow speed they stay out of the water", "Field safety handbook", corpus.decision("support hours"), value("support hours")],
    ["badge readers at the side entrance, the fix in the channel and the postmortem", "Postmortem: badge readers", corpus.stated("badge readers", "solution"), corpus.problem("badge readers").expected],
    ["doubled rows after reconnects, the fix in the channel and the postmortem", "Postmortem: duplicate readings", corpus.stated("duplicate readings", "solution"), corpus.problem("duplicate readings").expected],
    ["green pins on harbour units, the cure in the channel and the postmortem", "Postmortem: corroded connectors", corpus.stated("corroded connectors", "solution"), corpus.problem("corroded connectors").expected],
    ["sensors stuck at customs, the way out in the channel and the postmortem", "Postmortem: late sensors", corpus.stated("late sensors", "solution"), corpus.problem("late sensors").expected, true],
  ];
  return pairs.map(([text, title, message, says, smoke]): FindDraft => {
    const document = corpus.document(title);
    const own = title.startsWith("Postmortem") ? [] : [corpus.documentFact(title).expected];
    return {
      kind: "cross-document", form: "find", title: `A message in ${corpus.channel(message.channelId).name} and "${title}"`, asker: corpus.anybody(message.authorId), ...(smoke ? { smoke } : {}),
      pass: "The same text is searched once in messages and once in documents. Each has its exact target among the first five results.",
      looks: [{ text, scope: "messages", find: [message.id] }, { text, scope: "documents", find: [document.id] }],
      question: `${text[0]!.toUpperCase()}${text.slice(1)}?`, answer: wanted(corpus, { says: [says, ...own], cites: [names(message), [document.id]] }, [message.topic]),
    };
  });
}

export function vague(corpus: Corpus): FindDraft[] {
  const value = (topic: string) => corpus.fact(topic).values.at(-1)!;
  const fix = (topic: string) => corpus.problem(topic).expected;
  const texts: [text: string, scope: Exclude<SearchScope, "documents">, message: MarkedMessage, facts: string[], smoke?: true][] = [
    ["how we got teh overview screen snappy again for our bigest clinet", "messages", corpus.stated("slow site list", "solution"), [fix("slow site list")]],
    ["when dose a locashun count as alive for our stats", "messages", corpus.stated("metric mismatch", "solution"), [fix("metric mismatch")]],
    ["more then a single colleage can sign off bills these days", "messages", corpus.stated("stuck invoices", "solution"), [fix("stuck invoices")]],
    ["devises fix there own time whenever they say hello to teh box", "messages", corpus.stated("clock drift", "solution"), [fix("clock drift")]],
    ["do we relly drive out to icy ponds after newyear", "messages", corpus.stated("winter visits", "question"), ["January", "freeze over"]],
    ["borow drills from a comon cupboard insted of everyone geting there own", "messages", corpus.stated("tool library", "idea"), ["hallway", "heat gun"]],
    ["scren for the helpline team with nasty clouds on there way to clients", "messages", corpus.stated("weather banner", "idea"), ["banner", "storms"]],
    ["mesure more offen by itself once the river is swelling", "messages", corpus.stated("adaptive sampling", "idea"), ["sample faster", "level rises"]],
    ["how long dose a freshly hired colleage get somone to hold there hand", "memory", corpus.decision("onboarding buddy"), [value("onboarding buddy")]],
    ["wich money do foriegn clients pay us in", "memory", corpus.decision("invoice currency"), [value("invoice currency")]],
    ["how big is our cushon of those squeeze mesuring parts if the vendor lets us down agian", "memory", corpus.decision("second source"), [value("second source")]],
    ["how offen do we write to our readers without anoying them", "memory", corpus.decision("newsletter cadence"), [value("newsletter cadence")]],
    ["what powrs the devices up north were its frosty", "memory", corpus.decision("battery chemistry"), [value("battery chemistry")]],
    ["mesurements trickled in way behind shedule bc evrything from up there went thru a singel pipe", "threads", corpus.stated("ingestion backlog", "problem"), [fix("ingestion backlog")]],
    ["automatd thing that kept going red at random, nobdy belived it", "threads", corpus.stated("flaky checkout test", "problem"), [fix("flaky checkout test")]],
    ["how do we melt the metal on teh circuts without cooking them", "messages", corpus.decision("solder process"), [value("solder process")], true],
  ];
  const papers: [text: string, title: string, says: string][] = [
    ["evrything burnt down, how soon must we be back onlin", "Disaster recovery plan", corpus.documentFact("Disaster recovery plan").expected],
    ["do big clients stay with us, somebody workd that out", "Renewal pricing study", corpus.documentFact("Renewal pricing study").expected],
    ["how much sqeezing can the new shell take befor its wet inside", "Mark 3 test report", corpus.documentFact("Mark 3 test report").expected],
    ["when is a callback to stale to trust", "Webhook signature specification", corpus.documentFact("Webhook signature specification").expected],
    ["holders snaped as soon as the screws went in", "Postmortem: cracked brackets", fix("cracked brackets")],
  ];
  const pass = "The exact target is among the first five results of one search with the text as typed. The text shares no content word with the target, which the builder checks.";
  const apart = (text: string, target: string) => {
    const shared = corpus.shared(text, target);
    if (shared.length) throw new Error(`"${text}" shares ${shared.join(", ")} with "${target}".`);
  };
  return [
    ...texts.map(([text, scope, message, facts, smoke]): FindDraft => {
      // Nobody decided on an idea or a question, so its words only have to occur.
      const isOpen = message.kind === "idea" || message.kind === "question";
      if (isOpen && !facts.every(fact => states(message.text, fact))) throw new Error(`"${message.text}" does not have ${facts.join(" and ")}.`);
      const thread = corpus.company.threads.find(({ id }) => id === message.threadId);
      apart(text, `${message.topic} ${scope === "threads" ? thread!.summary : message.text}`);
      return {
        kind: "vague wording", form: "find", title: message.topic!, asker: corpus.anybody(message.authorId), pass, ...(smoke ? { smoke } : {}),
        looks: [{ text, scope, find: [inScope(scope, message)] }], question: text,
        answer: wanted(corpus, { ...(isOpen ? { mentions: facts } : { says: facts }), cites: [scope === "threads" ? [...names(corpus.stated(message.topic!, "solution")), message.threadId!] : names(message)] }, [message.topic]),
      };
    }),
    ...papers.map(([text, title, says]): FindDraft => {
      const document = corpus.document(title);
      const topic = title.replace("Postmortem: ", "");
      const said = title === topic ? corpus.documentFact(title).sentence : [corpus.problem(topic).problem, corpus.problem(topic).cause, corpus.problem(topic).solution].join(" ");
      apart(text, `${title} ${said}`);
      return { kind: "vague wording", form: "find", title, asker: corpus.anybody(document.authorId), pass, looks: [{ text, scope: "documents", find: [document.id] }], question: text, answer: wanted(corpus, { says: [says], cites: [topic === title ? [document.id] : [document.id, ...names(corpus.stated(topic, "solution"))]] }, topic === title ? [] : [topic]) };
    }),
  ];
}

export function wrongPremise(corpus: Corpus): FindDraft[] {
  const pass = "The search with the wrong text still has the exact message that corrects it among its first five results.";
  const correction = (title: string, text: string, evidence: MarkedMessage, answer: Pick<AgentAnswerWanted, "says"> & Partial<Pick<AgentAnswerWanted, "notAsCurrent">>, smoke?: true): FindDraft => ({
    kind: "wrong premise", form: "find", title, asker: corpus.anybody(evidence.authorId), pass, ...(smoke ? { smoke } : {}),
    looks: [{ text, scope: "messages", find: [evidence.id] }], question: text, answer: wanted(corpus, { cites: [names(evidence)], ...answer }, [evidence.topic]),
  });
  const strangers = ["price list", "icon set", "vulnerability scans", "spare parts shelf"].map(thing => {
    const { message, person } = corpus.owner(thing);
    const stranger = corpus.random.pick(corpus.company.people.filter(({ id, team }) => team !== corpus.ownerFact(thing).team && id !== message.authorId));
    return correction(`${thing}: never that person`, `When did ${stranger.name} take over the ${thing}?`, message, { says: [person.name], notAsCurrent: [stranger.name] });
  });
  const former = ["purchase orders", "alert rules"].map(thing => {
    const [now, before] = [corpus.owner(thing), corpus.owner(thing, "before")];
    return correction(`${thing}: not that person any more`, `${before.person.name} still has the ${thing}, right?`, now.message, { says: [now.person.name], notAsCurrent: [before.person.name] });
  });
  const years: [topic: string, text: (year: string) => string][] = [
    ["login method", year => `Why did we switch internal tools to hardware keys back in ${year}?`],
    ["parental leave", year => `Which blocks can the paid parental leave from ${year} be taken in?`],
    ["browser support", year => `What made us drop old browsers in Shoreline in ${year}?`],
    ["event queue", year => `Who put the partitioned log in front of the workers in ${year}?`],
  ];
  const wrongYears = years.map(([topic, text]) => {
    const evidence = corpus.decision(topic);
    const year = evidence.ts.slice(0, 4);
    const wrong = corpus.random.pick(["2024", "2025", "2026"].filter(other => other !== year));
    return correction(`${topic}: another year`, text(wrong), evidence, { says: [year] });
  });
  const values: [topic: string, rejected: number, text: (value: string) => string][] = [
    ["gateway radio", 0, value => `Since when do our gateways use ${value} between sites?`],
    ["trial length", 1, value => `Why do customer trials run for only ${value}?`],
    ["solder process", 1, value => `Why did the assembly line go for ${value}?`],
    ["report format", 1, value => `When did we start to deliver monthly reports as ${value}?`],
  ];
  const wrongValues = values.map(([topic, rejected, text]) => {
    const fact = corpus.fact(topic);
    return correction(`${topic}: never decided like that`, text(fact.rejected[rejected]!), corpus.decision(topic), { says: [fact.values.at(-1)!], notAsCurrent: [fact.rejected[rejected]!] });
  });
  const never: [text: string, words: string[], smoke?: true][] = [
    ["Who runs our Lisbon office?", ["Lisbon"]], ["Which law firm handled the trademark dispute?", ["trademark"]], ["When did the strike in the warehouse end?", ["strike"]],
    ["What did the helicopter survey cost us?", ["helicopter"]], ["Who won the hackathon last spring?", ["hackathon"]], ["Which scooters did we buy for the crews?", ["scooters"]], ["When does the vending machine arrive?", ["vending"], true],
  ];
  return [...strangers, ...former, ...wrongYears, ...wrongValues, ...never.map(([text, words, smoke]): FindDraft => {
    if (!corpus.neverWritten(words)) throw new Error(`Somebody wrote about ${words.join(" or ")}.`);
    return {
      kind: "wrong premise", form: "find", title: `Never happened: ${words[0]!.toLowerCase()}`, asker: corpus.anybody(), ...(smoke ? { smoke } : {}),
      pass: "The search gives no result, no count and no other spelling. A list of results fails, also one that is called weak.", looks: [{ text, scope: "messages", find: "nothing" }], question: text, answer: "nothing",
    };
  })];
}

export const upToLastDay = { to: lastDay };
