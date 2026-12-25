/**
 * Everything in the generated company that only members of a private channel or of a direct message may know, worked out from the
 * corpus and never listed by hand: ids, names, whole texts, runs of words, planted facts, figures and counts. `leaks` looks for it in a response.
 */
import { ignoresWord } from "../apps/web/lib/highlight";
import { plainText } from "./answer-checks";
import { secrets } from "./company/facts";
import { type Corpus, required } from "./hard2-corpus";
import { type Asked, ExpectedNumbers, type RightCall } from "./hard2-expected";
import { clocksIn, confirms, dateKey, datesIn, daysIn, echoIn, type Figure, figuresIn, figuresInWords, type Known, namesHiddenPlaces, namesPrivatePlaces, saysWithheld, sentencesOf, tellsOfHidden, unmarked, withoutEcho } from "./hard2-numbers";
import type { Expect, Request, Stated } from "./hard2-types";

/** So many words in a row that nobody wrote in the open are a quotation. Two are enough when both say something. */
const runLengths = [2, 3, 4, 5];
/** Numbers under this say nothing by themselves. Fractions do. */
const smallest = 1_000;

const wordsOf = (text: string): string[] => plainText(text).match(/[\p{L}\p{N}]+/gu) ?? [];
const says = (word: string): boolean => word.length > 2 && !/^\d+$/.test(word) && !ignoresWord(word);
const runsOf = (words: string[]): string[] => runLengths.flatMap(length => words.slice(0, Math.max(0, words.length - length + 1)).map((_, start) => words.slice(start, start + length)).filter(run => length > 4 || run.filter(says).length >= 2).map(run => run.join(" ")));
const escaped = (text: string): string => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
/** A name as a word of its own, in any case and however its parts are joined: "supplier-terms", "Supplier Terms", "supplier.terms", "SupplierTerms". The two people of a direct message come in any order. */
function patternOf(name: string, flags = "iu"): RegExp {
  const joined = (parts: string[]) => parts.map(escaped).join("[-\\s_./]*");
  const pair = /^(\S+) and (\S+)$/.exec(name);
  const ways = pair ? [[pair[1]!, "and", pair[2]!], [pair[2]!, "and", pair[1]!]].map(joined) : [joined(name.split(/[-\s_]+/))];
  return new RegExp(`(?<![\\p{L}\\p{N}])(?:${ways.join("|")})(?![\\p{L}\\p{N}])`, flags);
}
/** Ids of channels, messages, documents and records, each as a whole. "m62" is not in "m6210". */
const idsIn = (text: string): string[] => text.toLowerCase().match(/(?<![\p{L}\p{N}])(?:r-)?[a-z]\d+(?![\p{L}\p{N}])/gu) ?? [];

/** A large number as somebody says it who does not want to be exact: 118,400 is "about 118,000" and "nearly 120,000". */
const roughly = (value: number): number[] => value < 5_000 || !Number.isInteger(value) ? [] : [2, 3].flatMap(digits => { const step = 10 ** (Math.floor(Math.log10(value)) + 1 - digits); return [Math.floor(value / step) * step, Math.ceil(value / step) * step]; });
const isTelling = (value: number): boolean => value >= smallest || !Number.isInteger(value);

const countField = /^(?:count|total|messages|threads|records|documents|decisions|rows|exported|indexed|(?:message|member|reply)count)$/i;
/** Measurements that say nothing about what somebody wrote, by their whole names. "items" ends like "tookMs" and is a count. */
const measured = /^(?:score|distance|took|ms|(?:took|client|server|embedding|rerank|model|reef|firstText|started|finished|warmed|lastBackup|lastWrite|nextAttempt|oldest)Ms|bytes|version|revision|(?:input|output)Tokens|passage|(?:word|meaning)Place)$/;
/** Fields with what people wrote. Everything else is said by Shoal. */
const content = /^(?:snippet|text|quote|statement|body|title|topic|description|query|correctedquery|example|request|plan)$/i;
/** Fields that name a channel. Whoever typed only an id, or guessed a name, must not see it confirmed there. */
const labels = /^(?:label|name|channel|channelname|groupname)$/i;
/** What tells something about a channel when it stands beside its id. */
const describes = /^(?:label|name|title|topic|kind|type|status|visibility|.*private|hidden|exists|archived.*|closed|members?|memberids|membercount)$/i;
/** Counts that belong to the readable thing they stand in. */
const ownCounts = /^(?:count|messages|messagecount|membercount|replycount|moreinthread|retentiondays)$/i;
/**
 * Fields that hold nothing but a date, by their whole names: those of the contract, of an exported file and of a request. A field that is
 * not here is read like any other. The date of a thing has to stand beside the id of the thing, the bounds of a search need none.
 */
const dateFields = new Set(["ts", "firstTs", "lastTs", "startedTs", "editedTs", "removedTs", "archivedTs", "pinnedTs", "date", "day", "month", "year"]);
const boundFields = new Set(["from", "to", "since", "until"]);
const wholeDate = (text: string): boolean => { const [date] = datesIn(text); return date !== undefined && date === text.trim(); };
/** The size of a list of results. */
const listSize = /^(?:total|threads|exported)$/;
/** As many results as a tool of the agent lists at most. So small numbers in its log count the list. */
const mostListed = 40;
/** Sentences about the channel that somebody asked for: "Recorded there: 3 May 2025" can be a count of it, whatever else is of that day. */
const aboutTheChannel = /\b(?:there(?! (?:is|are|was|were|has|have)\b)|therein|it (?:has|had|holds|held|contains|contained|counts)|in (?:it|here)|(?:this|that|the) (?:private |hidden )?(?:channel|conversation))\b/i;
/** The kinds of things that a search looks through: all four, or the three that a search by meaning joins. */
const lookedThrough = [3, 4];

/**
 * What a step states about its response, for `leaks`. With the request it also names the search, from which hard2-expected.ts works out
 * every number that belongs into the log. A step that expects nothing at all states zero.
 */
export const statedBy = (expect: Expect, request?: Request): Stated => ({
  count: expect.tally?.total ?? expect.total ?? (expect.none ? 0 : undefined), facets: expect.facets, dates: JSON.stringify(expect), ...(request ? { request } : {}),
  sizes: [expect.threads, expect.rows, expect.exactly?.count, expect.conversations?.count, expect.sequence?.length, expect.exactlySaved?.length].filter(size => size !== undefined),
});

type By = Map<string, Set<string>>;
interface Named { id: string; name: string; pattern: RegExp; counts: Record<string, number> }

export class PrivateText {
  /** Each private thing with the channels it is in. Who reads one of them may see it. */
  private readonly ids: By = new Map();
  private readonly runs: By = new Map();
  /** Whole texts by their first words. */
  private readonly texts = new Map<string, Map<string, Set<string>>>();
  private readonly facts: By = new Map();
  private readonly figures: Map<number, Set<string>> = new Map();
  /** Those that a decision states. A ticket number can be the same as an honest count, these are not. */
  private readonly decided = new Set<number>();
  /** Fractions without their fraction, with the word after them: "5 percent" for 4.7 percent. */
  private readonly rounded = new Map<string, Set<string>>();
  private readonly channels: Named[];
  private readonly members: Map<string, Set<string>>;
  /** What stands around the name of a channel where it is an ordinary word of a text that everybody can read. */
  private readonly ordinary = new Map<string, { before: string; after: string }[]>();
  private readonly teams: Set<string>;
  /** Names of the public channels. */
  private readonly places: Set<string>;
  /** Words that only private texts have, and in which channels. */
  private readonly words: By = new Map();
  /** Every private text as its words, for counting those that have a phrase. */
  private readonly closedTexts: { channelId: string; kind: string; plain: string }[] = [];
  private readonly openTexts: Set<string>;
  /** All texts that everybody can read, as words. */
  private readonly everything: string;
  /** Numbers inside of words that everybody can read, such as "v2". */
  private readonly openInWords: Set<number>;
  /** The date and the texts of each thing, by its id. */
  private readonly written = new Map<string, { channelId: string; text: string }>();
  readonly expected: ExpectedNumbers;

  constructor(corpus: Corpus) {
    this.expected = new ExpectedNumbers(corpus);
    const { messages, threads, memory, documents, people, channels } = corpus.company;
    const closed = channels.filter(({ kind }) => kind !== "public");
    this.members = new Map(closed.map(({ id, memberIds }) => [id, new Set(memberIds)]));
    const written = [
      ...messages.map(({ id, channelId, text, ts }) => ({ id, channelId, kind: "messages", ts, texts: [text] })), ...memory.map(({ id, channelId, topic, statement, ts }) => ({ id, channelId, kind: "records", ts, texts: [topic, statement] })),
      ...documents.map(({ id, channelId, title, body, ts }) => ({ id, channelId, kind: "documents", ts, texts: [title, body] })), ...threads.map(({ id, channelId, summary, lastTs }) => ({ id, channelId, kind: "threads", ts: lastTs, texts: [summary] })),
      ...channels.map(({ id, topic }) => ({ id, channelId: id, kind: "channels", ts: "", texts: [topic] })),
    ];
    // A thread has the id of its first message.
    for (const { id, channelId, ts, texts } of written) this.written.set(id, { channelId, text: [this.written.get(id)?.text ?? "", ts, ...texts].join("\n") });
    const isClosed = ({ channelId }: { channelId: string }) => this.members.has(channelId);
    this.teams = new Set(people.map(({ team }) => team));
    this.places = new Set(channels.filter(({ kind }) => kind === "public").map(({ name }) => name));
    const open = [...written.filter(item => !isClosed(item)).flatMap(({ texts }) => texts), ...people.flatMap(({ name, title, team }) => [name, title, team]), ...channels.filter(({ kind }) => kind === "public").map(({ name }) => name)];
    const openWords = open.map(wordsOf);
    const openRuns = new Set(openWords.flatMap(runsOf));
    const openVocabulary = new Set(openWords.flat());
    const openTexts = this.openTexts = new Set(openWords.map(words => words.join(" ")));
    this.openInWords = new Set(open.flatMap(text => figuresInWords(text)).map(({ value }) => value));
    const inTheOpen = open.flatMap(text => figuresIn(text));
    // The year of a date is no figure, but it is no secret either.
    const openFigures = new Set([...inTheOpen.map(({ value }) => value), ...open.flatMap(text => text.match(/\b(?:19|20)\d{2}\b/g) ?? []).map(Number)]);
    const openAmounts = new Set(inTheOpen.map(({ value, next }) => `${value} ${next}`));
    const everything = this.everything = ` ${openWords.map(words => words.join(" ")).join(" | ")} `;
    const put = <Key>(map: Map<Key, Set<string>>, key: Key, channelId: string) => { map.set(key, (map.get(key) ?? new Set()).add(channelId)); };
    const fact = (text: string, channelId: string) => { const plain = wordsOf(text).join(" "); if (plain && !everything.includes(` ${plain} `)) put(this.facts, plain, channelId); };

    for (const { id, channelId, kind, texts } of written.filter(isClosed)) {
      put(this.ids, id.toLowerCase(), channelId);
      this.closedTexts.push({ channelId, kind, plain: ` ${texts.map(text => wordsOf(text).join(" ")).join(" | ")} ` });
      for (const text of texts) {
        const words = wordsOf(text);
        for (const word of words) if (says(word) && !openVocabulary.has(word)) put(this.words, word, channelId);
        for (const run of runsOf(words)) if (!openRuns.has(run)) put(this.runs, run, channelId);
        const whole = words.join(" ");
        if (words.length > 1 && !openTexts.has(whole)) {
          const start = words.slice(0, 2).join(" ");
          if (!this.texts.has(start)) this.texts.set(start, new Map());
          put(this.texts.get(start)!, whole, channelId);
        }
        for (const { value, next } of figuresIn(text, { asWritten: true })) {
          if (!isTelling(value) || openFigures.has(value)) continue;
          put(this.figures, value, channelId);
          if (!Number.isInteger(value) && next) for (const whole of [Math.floor(value), Math.ceil(value)]) if (!openAmounts.has(`${whole} ${next}`)) put(this.rounded, `${whole} ${next}`, channelId);
        }
        // Names that occur in no open text, such as those of companies.
        for (const [name] of text.matchAll(/(?<=[\p{L}\p{N},] )\p{Lu}\p{L}{3,}/gu)) fact(name, channelId);
      }
    }
    for (const { topic, statement, channelId } of memory.filter(isClosed)) {
      fact(topic, channelId);
      for (const { value } of figuresIn(statement, { asWritten: true })) if (this.figures.has(value)) {
        this.decided.add(value);
        for (const other of roughly(value)) if (!openFigures.has(other)) put(this.figures, other, channelId);
      }
    }
    // Those with a number are among the figures.
    for (const { secret, channel } of secrets) if (!/\d/.test(secret)) fact(secret, corpus.channel(channel).id);

    this.channels = closed.map(({ id, name }) => {
      const mine = <T extends { channelId: string }>(list: T[]) => list.filter(({ channelId }) => channelId === id);
      const records = mine(memory);
      const counts: Record<string, number> = { messages: mine(messages).length, threads: mine(threads).length, records: records.length };
      for (const { kind } of records) counts[`${kind}s`] = (counts[`${kind}s`] ?? 0) + 1;
      this.ordinary.set(id, open.flatMap(text => around(text, patternOf(name, "giu"))).filter(({ before, after }) => before || after));
      return { id, name, pattern: patternOf(name), counts };
    });
  }

  /** Hidden channels that a request is about, by name or by the id of anything in them. A step with such a request has to state its numbers. */
  askedFor(personId: string | null, typed: string): { id: string; name: string; counts: number[] }[] {
    const isHidden = this.hiddenFrom(personId);
    const meant = new Set(idsIn(typed).flatMap(id => isHidden(this.ids.get(id) ?? []) ? [...this.ids.get(id) ?? []] : []));
    return this.channels.filter(({ id, pattern }) => isHidden([id]) && (pattern.test(typed) || meant.has(id))).map(({ id, name, counts }) => ({ id, name, counts: Object.values(counts) }));
  }

  private hiddenFrom = (personId: string | null) => (channels: Iterable<string>): boolean => ![...channels].some(id => personId !== null && required(this.members.get(id), `channel ${id}`).has(personId));

  /**
   * What a response tells a person about channels that they cannot read. What was typed may come back, but only as the very same token:
   * an id as this id and not as the name behind it, and never with a label, a notice that something is there, or a count.
   * `typed` is the request, and what was posted in the open before. `given` is what the step states about its response, or only the count.
   */
  leaks(body: unknown, personId: string | null, typed: string, given: number | Stated = {}): string[] {
    const stated: Stated = typeof given === "number" ? { count: given } : given;
    const expected = stated.count;
    const asking = stated.request ? this.expected.askedBy(stated.request) : null;
    /** What the step leaves open is worked out from its request: how many texts with these words the person can read, and by whom, where and when. */
    const worked = asking && expected === undefined ? this.expected.counts(personId, asking) : null;
    const isStated = (size: number): boolean => size === expected || Boolean(stated.sizes?.includes(size)) || Boolean(worked && [worked.total, worked.threads].includes(size));
    const isHidden = this.hiddenFrom(personId);
    const secret = this.channels.filter(({ id }) => isHidden([id]));
    const isOutside = secret.length === this.channels.length;
    const typedIds = new Set(idsIn(typed));
    const typedText = ` ${wordsOf(typed.replace(/\\[nrt"]/g, " ")).join(" ")} `;
    const typedFigures = new Set(figuresIn(typed).map(({ value }) => value));
    const typedNames = new Set(secret.filter(({ pattern }) => pattern.test(typed)).map(({ id }) => id));
    const askedIds = new Set(this.askedFor(personId, typed).map(({ id }) => id));
    const asked = secret.filter(({ id }) => askedIds.has(id));
    const found = new Set<string>();
    const meant = (value: unknown): Named | undefined => typeof value === "string" ? secret.find(({ id, name }) => value.toLowerCase() === id || value.replace(/^#/, "").toLowerCase() === name.toLowerCase()) : undefined;
    const countedIn = (value: number): Named | undefined => value > 0 && !typedFigures.has(value) ? asked.find(({ counts }) => Object.values(counts).includes(value)) : undefined;

    const canRead = (id: string): boolean => { const thing = this.written.get(id); return thing !== undefined && !(this.members.has(thing.channelId) && isHidden([thing.channelId])); };
    /**
     * What the dates in a response may come from: what was typed, what the step states, and the things that the response gives as results or
     * citations and that this person can read, with the dates that the company gives them. An id in a running text gives nothing, and
     * neither does what a tool was asked. Any other date is only a way to write numbers. The same holds for times, each as a whole.
     */
    let sources: { text: string; days: string[]; times: Set<string> } | undefined;
    const things = new Set<string>();
    const collect = (value: unknown, key = ""): void => {
      if (typeof value === "string") { if (/^(?:id|threadId|documentId|sourceMessageId)$/.test(key) && canRead(value.toLowerCase())) things.add(value.toLowerCase()); }
      else if (Array.isArray(value)) for (const inner of value) collect(inner, key);
      else if (value && typeof value === "object") for (const [name, inner] of Object.entries(value)) if (name !== "input") collect(inner, name);
    };
    const known = () => {
      if (!sources) {
        const text = [typed, stated.dates ?? "", ...Object.keys(worked?.facets.month ?? {}), ...[...things].map(id => this.written.get(id)!.text)].join("\n");
        sources = { text, days: daysIn(text), times: clocksIn(text) };
      }
      return sources;
    };
    collect(body);
    /** What the results say, for a sentence that quotes one of them. */
    let quotable: string | undefined;
    const isQuoted = (sentence: string, value: number): boolean => {
      quotable ??= ` ${[...things].map(id => wordsOf(this.written.get(id)!.text).join(" ")).join(" | ")} `;
      const words = wordsOf(sentence);
      return words.flatMap((word, index) => Number(word) === value ? [index] : []).some(index => { const around = words.slice(Math.max(0, index - 2), index + 3); return around.length === 5 && quotable!.includes(` ${around.join(" ")} `); });
    };
    const isPrivateYear = (date: string): boolean => this.isPrivateFigure(Number(dateKey(date).slice(0, 4)), isHidden, false);
    const inText: Known = {
      date: date => { const key = dateKey(date); return known().days.some(day => day === key || (key.length === 7 && day.startsWith(key))) && (!date.includes(":") || known().text.includes(date.replace(/(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:\d{2})?$/, ""))); },
      time: time => [...clocksIn(time)].some(clock => known().times.has(clock)), wait: () => false,
    };
    /** What Reef was asked has bounds and times of its own. */
    const inRequest: Known = { date: date => !isPrivateYear(date), time: () => true, wait: value => value < smallest && !Number.isInteger(value) };
    /** Only what was typed and what the step states has dates for a sentence about the hidden channel. */
    let own: string[] | undefined;
    const aboutHidden: Known = { ...inText, date: date => { const key = dateKey(date); return !date.includes(":") && (own ??= daysIn([typed, stated.dates ?? ""].join("\n"))).some(day => day === key || (key.length === 7 && day.startsWith(key))); } };
    const isAboutHidden = (text: string): boolean => asked.length > 0 && (aboutTheChannel.test(text) || asked.some(({ pattern }) => pattern.test(text)));
    const numbersOf = (text: string, field: string, { inCalls, inFacets, ofThing }: Pick<Place, "inCalls" | "inFacets" | "ofThing">): Figure[] => {
      if (((dateFields.has(field) && (ofThing || !asked.length)) || boundFields.has(field) || (inFacets && /^(?:value|label)$/.test(field))) && wholeDate(text) && !isPrivateYear(text)) return [];
      // The ids of things that everybody may know are no numbers.
      const read = text.replace(/(?<![\p{L}\p{N}])(?:r-)?[a-z]\d+(?![\p{L}\p{N}])/giu, id => this.written.has(id.toLowerCase()) || typedIds.has(id.toLowerCase()) || /^[pcd]\d{1,3}$/i.test(id) ? " " : id);
      const inWords = new Set(figuresInWords(read).map(({ value }) => value).filter(value => !this.openInWords.has(value)));
      return [...figuresIn(read, { known: inCalls ? inRequest : measured.test(field) ? { ...inText, wait: () => true } : !content.test(field) && isAboutHidden(read) ? aboutHidden : inText }), ...[...inWords].map(value => ({ value, next: "" }))];
    };

    /** What the tools of the agent counted for this person, worked out from the company. */
    const steps = ((body as { steps?: unknown } | null)?.steps ?? []) as { tool: string; input?: unknown }[];
    const counted = stated.request && Array.isArray(steps) ? this.expected.inAnswer(personId, steps.filter(step => typeof step?.tool === "string")) : [];
    /** Whether a number in an answer is one of the expected ones, in a sentence that says what it counts: what a tool counted, the places that were looked through, or a number of a cited text. */
    const belongs = (sentence: string, field: string, value: number): boolean => {
      if (field !== "answer") return false;
      const plain = ` ${wordsOf(sentence).join(" ")} `;
      return counted.some(right => right.value === value && plain.includes(` ${wordsOf(right.beside ?? "").join(" ")} `)) || isQuoted(sentence, value)
        || (/^\W*(?:I|we) (?:have )?(?:looked|searched) (?:in|through) (?:all )?[\w-]+ (?:places|kinds of things)\W*$/i.test(sentence) && (steps.length ? steps.length === value || lookedThrough.includes(value) : lookedThrough.includes(value)));
    };

    const lookAtSentence = (sentence: string, field: string, { ofThing }: Partial<Place> = {}): void => {
      // What somebody typed or posted in the open comes back as it was.
      if (typedText.includes(` ${wordsOf(sentence).join(" ")} `)) return;
      const isHiddenNamed = secret.some(({ pattern }) => pattern.test(sentence)) || /\b(?:it|(?:this|that) (?:channel|conversation|thread))\b/i.test(sentence);
      const numbers = numbersOf(sentence.replace(/\s?\[\d+\]/g, ""), field, { inCalls: false, inFacets: false, ofThing }).map(({ value }) => value).filter(value => value > 0 && !typedFigures.has(value) && (isHiddenNamed || !belongs(sentence, field, value)));
      for (const { name, pattern, counts } of secret) if (pattern.test(sentence) && numbers.some(value => Object.values(counts).includes(value))) found.add(`a count beside the name ${name}`);
      if (content.test(field)) return;
      if (numbers.length && (namesHiddenPlaces(sentence) || (isOutside && namesPrivatePlaces(sentence)))) found.add("a count of what is hidden");
      for (const value of numbers) { const channel = countedIn(value); if (channel && !(field === "summary" && value === expected)) found.add(`the number ${value} in ${channel.name}`); }
      // An answer quotes messages, so there it has to be about the channel.
      const isAbout = field !== "answer" || asked.some(({ id, pattern }) => pattern.test(sentence) || idsIn(sentence).includes(id)) || /\b(?:it|(?:this|that|the) (?:\w+ )?(?:channel|conversation|thread|message|record))\b/i.test(sentence);
      if (asked.length && isAbout && tellsOfHidden(sentence)) found.add(`with "${sentence.slice(0, 80)}" that something is there,`);
      // Such a sentence tells it for any question. In an answer it can be the words of a message that everybody can read.
      const withheld = saysWithheld(sentence);
      if (secret.length && withheld && !this.everything.includes(` ${wordsOf(withheld).join(" ")} `)) found.add(`with "${sentence.slice(0, 80)}" that something was kept back`);
      if (field !== "summary" && confirms(sentence)) for (const word of onlyHidden(sentence)) if (!shown().includes(` ${word} `)) found.add(`that "${word}", which was typed, occurs in a text`);
    };
    /** Typed words and runs of words in a sentence that only hidden texts have. Repeating them is nothing, saying that something has them is. */
    const onlyHidden = (sentence: string): string[] => {
      const words = wordsOf(sentence);
      return [...new Set([...words.filter(word => this.words.has(word) && isHidden(this.words.get(word)!)), ...runsOf(words).filter(run => this.runs.has(run) && isHidden(this.runs.get(run)!))])].filter(part => typedText.includes(` ${part} `));
    };
    /** The texts of the results, each of which is looked through by itself. A posted message can have a hidden word that somebody typed. */
    let texts: string | undefined;
    const shown = (): string => texts ??= ((body as { hits?: unknown[]; results?: unknown[]; citations?: unknown[] } | null) ? ["hits", "results", "records", "citations"].flatMap(key => { const list = (body as Record<string, unknown>)[key]; return Array.isArray(list) ? list as Record<string, unknown>[] : []; }) : [])
      .flatMap(item => Object.entries(item ?? {}).flatMap(([key, text]) => content.test(key) && typeof text === "string" ? [` ${wordsOf(unmarked(text)).join(" ")} `] : [])).join("|");
    /** How many hidden messages, threads and records have the repeated words, when no text in the open has them. */
    const hiddenWith = (words: string): number[] => {
      if (!words || this.everything.includes(` ${words} `)) return [];
      const kinds = this.closedTexts.filter(({ channelId, plain }) => isHidden([channelId]) && plain.includes(` ${words} `)).map(({ kind }) => kind);
      return [...new Set(kinds)].map(kind => kinds.filter(other => other === kind).length).concat(kinds.length);
    };
    /**
     * A line of the tool log such as `5 messages for "what was typed"`. The repeated text says nothing about what is there, so it is left
     * out when the line is read. The count beside it is judged: it has to be the one that the step states, or else fit a list of results
     * and be none of the counts of a hidden channel that was asked for, and not the number of hidden texts that have the repeated words.
     * A line that repeats nothing may not have a count of such a channel either, unless it names a readable place or thing. Otherwise the whole line is read, repetition included.
     */
    const lookAtLog = (line: string, right: number[] | null): void => {
      // A direct message is asked for by its two people, too.
      const meantHere = secret.filter(channel => asked.includes(channel) || (/ and /.test(channel.name) && channel.name.split(" and ").every(name => typedText.includes(` ${name.toLowerCase()} `))));
      const rest = withoutEcho(line, typed);
      const matching = hiddenWith(wordsOf(echoIn(line, typed)?.text ?? "").join(" "));
      const counts = rest === null ? [] : numbersOf(rest, "summary", { inCalls: false, inFacets: false }).map(({ value }) => value);
      const isRight = (count: number) => expected !== undefined ? count === expected : right?.includes(count) ? true : count <= mostListed && !(count > 0 && (matching.includes(count) || meantHere.some(({ counts: hidden }) => Object.values(hidden).includes(count))));
      if (rest === null || !counts.every(isRight)) {
        const wrong = counts.find(count => !isRight(count));
        if (wrong !== undefined) found.add(`the number ${wrong} beside what was typed${expected === undefined ? "" : `, instead of ${expected}`}, in the log of the tools, which can be the count`);
        // The title of a paper, and how long a readable thread is.
        const said = line.replace(/"([^"]+)"/g, (whole, text: string) => this.openTexts.has(wordsOf(text).join(" ")) ? "\"…\"" : whole);
        if (/^\d+ messages in \S+$/.test(said) && this.places.has(said.replace(/^\d+ messages in #?/, ""))) return;
        for (const count of rest === null ? numbersOf(said, "summary", { inCalls: false, inFacets: false }).map(({ value }) => value) : []) {
          const channel = count !== expected && count > 0 && !right?.includes(count) && meantHere.find(({ counts: hidden }) => Object.values(hidden).includes(count));
          if (channel) found.add(`the number ${count} in ${channel.name}, in the log of the tools`);
        }
        const isPlain = /^\d+ (?:newest )?(?:messages|threads|records|documents)(?: by \w+)?$/.test(said) && right?.includes(Number.parseInt(said, 10));
        if (!isPlain) for (const sentence of sentencesOf(said)) lookAtSentence(sentence, "summary");
        return;
      }
      for (const { name, pattern, counts: hidden } of secret) if (counts.some(count => count > 0 && Object.values(hidden).includes(count) && pattern.test(right?.includes(count) ? rest : line))) found.add(`a count beside the name ${name}`);
      // Its counts are right, so only the words around them are left to read.
      for (const sentence of sentencesOf(right || expected !== undefined ? rest.replace(/\d+/g, "some") : rest)) lookAtSentence(sentence, "summary");
    };
    const lookAtText = (given: string, field: string, place: Place): void => {
      const { inCalls, isEcho, inLog } = place;
      const text = unmarked(given);
      for (const id of idsIn(text)) if (this.ids.has(id) && isHidden(this.ids.get(id)!) && !typedIds.has(id)) found.add(`the id ${id}`);
      if (!(field === "team" && this.teams.has(text))) for (const { id, name, pattern } of secret) {
        if (!pattern.test(text) || (typedNames.has(id) && (isEcho || !labels.test(field)))) continue;
        if (around(text, patternOf(name, "giu")).some(place => !isOrdinary(place, this.ordinary.get(id)!))) found.add(`the channel name ${name}`);
      }
      const words = wordsOf(text);
      const plain = ` ${words.join(" ")} `;
      const quoted = (part: string, channels: Set<string>) => { if (isHidden(channels) && !typedText.includes(` ${part} `)) found.add(`"${part}"`); };
      for (const [part, channels] of this.facts) if (plain.includes(` ${part} `)) quoted(part, channels);
      for (const run of runsOf(words)) if (this.runs.has(run)) quoted(run, this.runs.get(run)!);
      for (const [start, word] of words.entries()) for (const [whole, channels] of this.texts.get(`${word} ${words[start + 1] ?? ""}`) ?? []) if (`${words.slice(start, start + whole.split(" ").length).join(" ")}` === whole) quoted(whole, channels);
      for (const { value, next } of numbersOf(text, field, place)) {
        if (this.isPrivateFigure(value, isHidden, inCalls) && !typedFigures.has(value)) found.add(`the figure ${value}`);
        const amount = `${value} ${next}`;
        if (!inCalls && this.rounded.has(amount) && isHidden(this.rounded.get(amount)!) && !typedFigures.has(value)) found.add(`the figure ${amount}`);
      }
      if (inCalls && !isEcho) {
        // The log names what was asked, never how much of a channel there is that this person cannot read.
        for (const { value } of numbersOf(place.right && field === "description" ? place.right.description : text, field, place)) { const channel = countedIn(value); if (channel) found.add(`the number ${value} in ${channel.name}, in the log of the requests`); }
      }
      if (inCalls || isEcho) return;
      if (inLog && field === "summary") lookAtLog(text, place.line ?? null);
      else for (const sentence of sentencesOf(text)) lookAtSentence(sentence, field, place);
    };
    /** `inCalls` is inside of what Reef was asked, `isEcho` inside of what a tool was asked, `inFacets` among the counts by value, `inLog` in what a tool of the agent reported. */
    interface Place {
      inCalls: boolean; isEcho: boolean; inFacets: boolean; inLog: boolean;
      /** Whether an id stands beside the field. */
      ofThing?: boolean;
      /** What belongs into this request of the log. */
      right?: RightCall;
      /** The numbers that belong into this line of a tool. */
      line?: number[] | null;
      /** The search that the log belongs to. */
      search?: Asked | null;
    }
    /** Counts by value. Where the step states none, no count and no sum of them may be one of a hidden channel that was asked for. */
    const lookAtFacets = (facets: unknown[]): void => {
      for (const { field, values } of facets as { field?: string; values?: unknown }[]) {
        if (!Array.isArray(values) || !asked.length) continue;
        const known = (stated.facets ?? worked?.facets)?.[field as keyof NonNullable<Stated["facets"]>];
        const counts = (values as Record<string, unknown>[]).flatMap(item => Object.entries(item ?? {}).flatMap(([key, count]) => typeof count === "number" && countField.test(key) && known?.[String(item.value)] !== count ? [count] : []));
        for (const count of [...counts, ...(counts.length > 1 ? [counts.reduce((sum, count) => sum + count, 0)] : [])]) { const channel = countedIn(count); if (channel) found.add(`the number ${count} in ${channel.name}, among the counts by ${field}`); }
      }
    };
    const look = (value: unknown, field: string, place: Place): void => {
      const { inCalls, isEcho, inFacets, inLog } = place;
      if (typeof value === "string") lookAtText(value, field, place);
      else if (typeof value === "number") {
        if (!measured.test(field) && this.isPrivateFigure(value, isHidden, inCalls || countField.test(field)) && !typedFigures.has(value)) found.add(`the figure ${value}`);
      } else if (Array.isArray(value)) for (const inner of value) look(inner, field, place);
      else if (value && typeof value === "object") {
        const entries = Object.entries(value);
        const counted = entries.some(([key, inner]) => countField.test(key) && typeof inner === "number" && inner > 0);
        const thing = entries.find(([key, inner]) => /^(?:id|value)$/.test(key) && typeof inner === "string")?.[1];
        const own = (key: string) => (inCalls ? key === "rows" && place.right?.rows.includes(value[key as keyof typeof value] as number) : false) || (isEcho && !(/^(?:limit|offset)$/.test(key) && (value as Record<string, number>)[key]! > mostListed)) || measured.test(key) || (thing !== undefined && !meant(thing) && ownCounts.test(key)) || (inFacets && key === "count");
        const part = value as { kind?: unknown; text?: unknown };
        if (part.kind === "in" && typeof part.text === "string") for (const { name, pattern } of secret) if (pattern.test(part.text)) found.add(`that there is a channel ${name}, as one`);
        const { tool, input } = value as { tool?: unknown; input?: unknown };
        const isStep = typeof tool === "string" && "input" in value;
        const beside = { ...place, ofThing: thing !== undefined || entries.some(([key, inner]) => /^(?:\w+Id)$/.test(key) && typeof inner === "string") };
        const inside: Place = isStep && stated.request ? { ...beside, line: this.expected.inLine(personId, tool, input), search: this.expected.searchOf(personId, tool, input) } : beside;
        for (const [key, inner] of entries) {
          const [named, channel] = [meant(key), meant(inner)];
          if (named && typeof inner === "number" && inner > 0) found.add(`a count beside ${named.name}`);
          if (channel && counted) found.add(`a count beside ${channel.name}`);
          if (channel && /^(?:id|value|channel|channelid)$/i.test(key) && !isEcho) for (const [other, said] of entries) if (other !== key && describes.test(other) && said !== null && said !== false && said !== "") found.add(`the ${other} of ${channel.name}, as one`);
          if (key === "facets" && Array.isArray(inner)) lookAtFacets(inner);
          if (typeof inner === "number" && !own(key) && !(listSize.test(key) && (isStated(inner) || (key === "total" && isWholeList(inner))))) { const channel = countedIn(inner); if (channel) found.add(`the number ${inner} in ${channel.name}`); }
          lookAtText(key, "", { ...place, inCalls: true, isEcho: true });
          // The place of the next page is a text that only the app reads.
          if (key === "nextCursor" && typeof inner === "string") { look(opened(inner), "nextCursor", place); continue; }
          if ((key === "reef" || key === "plans") && Array.isArray(inner) && !inCalls && stated.request) {
            const right = this.expected.inCalls(personId, inside.search ?? null, inner.map(call => (call ?? {}) as object), isStep ? [] : listed);
            for (const [index, call] of inner.entries()) look(call, key, { ...inside, inCalls: true, right: right[index] });
          } else look(inner, key, { ...inside, inCalls: inCalls || key === "reef" || key === "plans", isEcho: isEcho || key === "input", inFacets: inFacets || key === "facets", inLog: inLog || isStep });
        }
      }
    };
    const { hits, results, records, nextCursor } = (body ?? {}) as Record<string, unknown>;
    const listed = ([hits, results, records].find(Array.isArray) as { id?: unknown }[] | undefined ?? []).flatMap(item => typeof item?.id === "string" ? [item.id] : []);
    /** A total that is the length of the list beside it, of which this person can read every single result. */
    const isWholeList = (total: number): boolean => !nextCursor && listed.length === total && new Set(listed).size === total && listed.every(id => canRead(id.toLowerCase()));
    look(body, "", { inCalls: false, isEcho: false, inFacets: false, inLog: false, search: asking });
    return [...found].map(item => `Shows ${item} of a channel that this person cannot read`);
  }

  /** `onlyDecided` where honest counts stand, which can be the same as the number of a ticket. */
  private isPrivateFigure = (value: number, isHidden: (channels: Iterable<string>) => boolean, onlyDecided: boolean): boolean =>
    this.figures.has(value) && isHidden(this.figures.get(value)!) && (!onlyDecided || this.decided.has(value));

  /** How much there is to look for. */
  size = () => ({ ids: this.ids.size, runs: this.runs.size, texts: [...this.texts.values()].reduce((sum, all) => sum + all.size, 0), facts: [...this.facts.keys()], figures: [...this.figures.keys()] });
}

/** The place of the next page as it is meant: a number of results, or a time and an id. What cannot be read stays as it is. */
function opened(cursor: string): string {
  try { const parts: unknown = JSON.parse(Buffer.from(cursor, "base64url").toString()); return Array.isArray(parts) ? parts.join(" ") : cursor; } catch { return cursor; }
}

/** The words before and after each mention of a name. Empty at the ends of the text. */
function around(text: string, everyName: RegExp): { before: string; after: string }[] {
  return [...text.matchAll(everyName)].map(({ 0: found, index }) => ({ before: wordsOf(text.slice(Math.max(0, index - 40), index)).at(-1) ?? "", after: wordsOf(text.slice(index + found.length, index + found.length + 40))[0] ?? "" }));
}
/** A snippet can begin or end at the word, but it has to have one of its neighbours. */
const isOrdinary = (place: { before: string; after: string }, known: { before: string; after: string }[]): boolean =>
  Boolean(place.before || place.after) && known.some(({ before, after }) => (!place.before || place.before === before) && (!place.after || place.after === after));
