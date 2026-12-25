/**
 * Kinds 1 to 5: things that people look for. The texts are written by hand from the meaning of the facts (hard2-wording.ts), every target
 * comes from the corpus. `smoke` marks the few that only prove that the runner works. They are never part of the measured set.
 */
import type { MarkedMessage } from "../apps/web/lib/extract";
import type { SearchScope } from "../apps/web/lib/contract";
import { type Corpus, dayOf, lastDay, required } from "./hard2-corpus";
import { states } from "./answer-checks";
import type { AgentAnswerWanted, FindScenario, Look } from "./hard2-types";
import { capitalized, type Wording } from "./hard2-wording";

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
function laterRemark(corpus: Corpus, asker: string, author: string, after: string): { thing: string; message: MarkedMessage } | undefined {
  const own = corpus.messages(asker, { author, from: `${after}T23:59:59.999Z` });
  const once = things.flatMap(thing => {
    const about = own.filter(({ text }) => text.toLowerCase().includes(thing));
    return about.length === 1 ? [{ thing, message: about[0]! }] : [];
  });
  return once.length ? corpus.random.pick(once) : undefined;
}

const multiStepRule = "Every search has the exact message among its first five results. The next search is made from what the found result shows, so a miss ends the scenario.";

export function multiStep(corpus: Corpus, { leavesOut, multiStep: own }: Wording): FindDraft[] {
  const drafts: FindDraft[] = [];
  const add = (text: string, source: MarkedMessage, person: { id: string; name: string }, take: Look["take"], smoke?: true) => {
    const asker = corpus.anybody(person.id, source.authorId);
    const day = dayOf(source.ts);
    const remark = laterRemark(corpus, asker.id, person.id, day);
    if (!remark && leavesOut) return;
    const { thing, message } = required(remark, `single later remark of ${person.name}`);
    drafts.push({
      kind: "multi-step", form: "find", title: `${text}, and what did that person say later about the ${thing}`, asker, pass: multiStepRule, ...(smoke ? { smoke } : {}),
      looks: [{ text, scope: "messages", find: [source.id], take }, { text: own.later(thing, day), scope: "messages", find: [message.id] }],
      question: own.ask(text, thing, day),
      answer: wanted(corpus, { says: [person.name], cites: [names(source), names(message)] }, [source.topic]),
    });
  };
  for (const [text, find, smoke] of own.decided) { const source = find(corpus); add(text, source, corpus.person(source.authorId), "author", smoke); }
  for (const [text, thing] of own.owned) { const { message, person } = corpus.owner(thing); add(text, message, person, "mentioned"); }

  // Three steps: a decision, the document that its author shared, and that document.
  const sharers = corpus.company.memory.filter(({ kind, status, channelId }) => kind === "decision" && status === "resolved" && corpus.channel(channelId).kind === "public").flatMap(record => {
    const source = corpus.message(record.sourceMessageId);
    const shared = corpus.messages(source.authorId, { author: source.authorId, hasDocument: true });
    return shared.length === 1 && source.text.length < 160 ? [{ source, shared: shared[0]! }] : [];
  });
  for (const { source, shared } of sharers.filter(({ source }) => own.shared[source.topic!]).slice(0, 3)) {
    const document = required(corpus.company.documents.find(({ id }) => id === shared.documentId), "shared document");
    const person = corpus.person(source.authorId);
    const text = own.shared[source.topic!]!;
    drafts.push({
      kind: "multi-step", form: "find", title: `${text}, and which document did that person share`, asker: corpus.anybody(person.id), pass: multiStepRule,
      looks: [
        { text, scope: "messages", find: [source.id], take: "author" }, { text: own.document, scope: "messages", find: [shared.id], take: "title" }, { text: "{title}", scope: "documents", find: [document.id] },
      ],
      question: `${capitalized(text)}, and which document did that person share?`,
      answer: wanted(corpus, { says: [person.name, document.title], cites: [names(source), [shared.id, document.id]] }, [source.topic]),
    });
  }
  return drafts;
}

export function crossYear(corpus: Corpus, { leavesOut, crossYear: own }: Wording): FindDraft[] {
  const pass = "One search without a year has both exact messages, from two different years, among its first five results.";
  const areApart = (now: MarkedMessage, before: MarkedMessage) => now.ts.slice(0, 4) !== before.ts.slice(0, 4);
  const both = (now: MarkedMessage, before: MarkedMessage) => {
    if (!areApart(now, before)) throw new Error(`Both decisions on ${now.topic} are from one year.`);
    return [before.id, now.id];
  };
  return [
    ...own.decided.filter(([topic]) => !leavesOut || areApart(corpus.decision(topic), corpus.decision(topic, "before"))).map(([topic, text, smoke]): FindDraft => {
      const [now, before] = [corpus.decision(topic), corpus.decision(topic, "before")];
      const { values } = corpus.fact(topic);
      return {
        kind: "cross-year", form: "find", title: `${topic}, reversed in a later year`, asker: corpus.anybody(now.authorId, before.authorId), pass, ...(smoke ? { smoke } : {}),
        looks: [{ text, scope: "messages", find: both(now, before) }], question: own.ask(text),
        answer: wanted(corpus, { says: [values.at(-1)!], saysAsEarlier: [values.at(-2)!], cites: [names(before), names(now)] }, [topic]),
      };
    }),
    ...own.owned.filter(thing => !leavesOut || areApart(corpus.owner(thing).message, corpus.owner(thing, "before").message)).map((thing): FindDraft => {
      const [now, before] = [corpus.owner(thing), corpus.owner(thing, "before")];
      return {
        kind: "cross-year", form: "find", title: `${thing}, handed over in a later year`, asker: corpus.anybody(now.person.id, before.person.id), pass,
        looks: [{ text: own.owner(thing), scope: "messages", find: both(now.message, before.message) }], question: `${capitalized(own.owner(thing))}?`,
        answer: wanted(corpus, { says: [now.person.name], saysAsEarlier: [before.person.name], cites: [names(before.message), names(now.message)] }, [now.message.topic]),
      };
    }),
  ];
}

export function crossDocument(corpus: Corpus, { crossDocument: own }: Wording): FindDraft[] {
  return own.map(([text, title, find, says, smoke]): FindDraft => {
    const message = find(corpus);
    const document = corpus.document(title);
    const written = title.startsWith("Postmortem") ? [] : [corpus.documentFact(title).expected];
    return {
      kind: "cross-document", form: "find", title: `A message in ${corpus.channel(message.channelId).name} and "${title}"`, asker: corpus.anybody(message.authorId), ...(smoke ? { smoke } : {}),
      pass: "The same text is searched once in messages and once in documents. Each has its exact target among the first five results.",
      looks: [{ text, scope: "messages", find: [message.id] }, { text, scope: "documents", find: [document.id] }],
      question: `${capitalized(text)}?`, answer: wanted(corpus, { says: [says(corpus), ...written], cites: [names(message), [document.id]] }, [message.topic]),
    };
  });
}

export function vague(corpus: Corpus, { vague: own }: Wording): FindDraft[] {
  const pass = "The exact target is among the first five results of one search with the text as typed. The text shares no content word with the target, which the builder checks.";
  const apart = (text: string, target: string) => {
    const shared = corpus.shared(text, target);
    if (shared.length) throw new Error(`"${text}" shares ${shared.join(", ")} with "${target}".`);
  };
  return [
    ...own.texts.map(([text, scope, find, factsIn, smoke]): FindDraft => {
      const [message, facts] = [find(corpus), factsIn(corpus)];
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
    ...own.papers.map(([text, title]): FindDraft => {
      const document = corpus.document(title);
      const topic = title.replace("Postmortem: ", "");
      const says = title === topic ? corpus.documentFact(title).expected : corpus.problem(topic).expected;
      const said = title === topic ? corpus.documentFact(title).sentence : [corpus.problem(topic).problem, corpus.problem(topic).cause, corpus.problem(topic).solution].join(" ");
      apart(text, `${title} ${said}`);
      return { kind: "vague wording", form: "find", title, asker: corpus.anybody(document.authorId), pass, looks: [{ text, scope: "documents", find: [document.id] }], question: text, answer: wanted(corpus, { says: [says], cites: [topic === title ? [document.id] : [document.id, ...names(corpus.stated(topic, "solution"))]] }, topic === title ? [] : [topic]) };
    }),
  ];
}

export function wrongPremise(corpus: Corpus, { wrongPremise: own }: Wording): FindDraft[] {
  const pass = "The search with the wrong text still has the exact message that corrects it among its first five results.";
  const correction = (title: string, text: string, evidence: MarkedMessage, answer: Pick<AgentAnswerWanted, "says"> & Partial<Pick<AgentAnswerWanted, "notAsCurrent">>, smoke?: true): FindDraft => ({
    kind: "wrong premise", form: "find", title, asker: corpus.anybody(evidence.authorId), pass, ...(smoke ? { smoke } : {}),
    looks: [{ text, scope: "messages", find: [evidence.id] }], question: text, answer: wanted(corpus, { cites: [names(evidence)], ...answer }, [evidence.topic]),
  });
  const strangers = own.strangers.map(thing => {
    const { message, person } = corpus.owner(thing);
    const stranger = corpus.random.pick(corpus.company.people.filter(({ id, team }) => team !== corpus.ownerFact(thing).team && id !== message.authorId));
    return correction(`${thing}: never that person`, own.stranger(stranger.name, thing), message, { says: [person.name], notAsCurrent: [stranger.name] });
  });
  const former = own.former.map(thing => {
    const [now, before] = [corpus.owner(thing), corpus.owner(thing, "before")];
    return correction(`${thing}: not that person any more`, own.formerly(before.person.name, thing), now.message, { says: [now.person.name], notAsCurrent: [before.person.name] });
  });
  const wrongYears = own.years.map(([topic, text]) => {
    const evidence = corpus.decision(topic);
    const year = evidence.ts.slice(0, 4);
    const wrong = corpus.random.pick(["2024", "2025", "2026"].filter(other => other !== year));
    return correction(`${topic}: another year`, text(wrong), evidence, { says: [year] });
  });
  const wrongValues = own.values.map(([topic, rejected, text]) => {
    const fact = corpus.fact(topic);
    return correction(`${topic}: never decided like that`, text(fact.rejected[rejected]!), corpus.decision(topic), { says: [fact.values.at(-1)!], notAsCurrent: [fact.rejected[rejected]!] });
  });
  return [...strangers, ...former, ...wrongYears, ...wrongValues, ...own.never.map(([text, words, smoke]): FindDraft => {
    if (!corpus.neverWritten(words)) throw new Error(`Somebody wrote about ${words.join(" or ")}.`);
    return {
      kind: "wrong premise", form: "find", title: `Never happened: ${words[0]!.toLowerCase()}`, asker: corpus.anybody(), ...(smoke ? { smoke } : {}),
      pass: "The search gives no result, no count and no other spelling. A list of results fails, also one that is called weak.", looks: [{ text, scope: "messages", find: "nothing" }], question: text, answer: "nothing",
    };
  })];
}

export const upToLastDay = { to: lastDay };
