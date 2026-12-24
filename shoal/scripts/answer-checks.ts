/**
 * Rules that decide whether an answer is right. The evaluations and the scenarios in demo/ share them. They judge wording only, so
 * they are strict: an answer that a person would accept can fail, for example when it adds something after "I found nothing".
 */

/** A value an answer may give. A pattern is tested on plain text: lower case, plain spaces and hyphens, no citations. */
export type Value = string | RegExp;

/** Evens out what does not change the meaning: case, narrow spaces, long hyphens, bold, "[1]", "%" and separators of thousands. */
export function plainText(text: string): string {
  return text.toLowerCase().replace(/[^\S\n]/g, " ").replace(/[\u2010-\u2015\u2212]/g, "-").replace(/[\u2018\u2019]/g, "'").replace(/\*\*|`/g, "")
    .replace(/\s?\[\d+\]/g, "").replace(/(?<=\d) ?%/g, " percent").replace(/(?<=\d),(?=\d{3}(?!\d))/g, "");
}

/** Whole words and whole numbers: "0.9" is not in "10.9", "0.95" or "-0.9". "15 minutes" and "15-minute" are the same. */
function patternOf(value: Value): RegExp {
  if (typeof value !== "string") return new RegExp(value.source, `${value.flags.replace(/[gy]/g, "")}g`);
  const words = plainText(value).match(/\p{N}+(?:[.,:]\p{N}+)*|[\p{L}\p{N}]+/gu);
  if (!words) throw new Error(`"${value}" has no word to look for.`);
  const body = words.map((word, index) => {
    const own = /^\p{L}{4,}$/u.test(word) ? `${word.replace(/s$/, "")}s?` : word.replaceAll(".", "\\.");
    // "0.9m" is "0.9 m", but words must be apart.
    return index ? `[^\\p{L}\\p{N}.!?\\n]{${/^\p{N}/u.test(words[index - 1]!) && /^\p{L}/u.test(word) ? 0 : 1},4}${own}` : own;
  }).join("");
  const isNumber = /^\p{N}/u.test(words[0]!);
  return new RegExp(`(?<![\\p{L}\\p{N}])(?<!\\p{N}[.,:])${isNumber ? "(?<!(?:^|[\\s(])-)" : ""}${body}(?![\\p{L}\\p{N}])(?![.,:]\\p{N})`, "gu");
}

const month = "(?:january|february|march|april|may|june|july|august|september|october|november|december)";
const dates = new RegExp(`(?<!\\d)\\d{4}-\\d{2}(?:-\\d{2})?(?!\\d)|(?<!\\d)\\d{1,2} ${month} \\d{4}|\\b${month} \\d{1,2},? \\d{4}`, "g");
/** Where the value occurs in plain text. The day or month of a date is no occurrence of a number, its year is. */
function matchesOf(plain: string, value: Value): { start: number; end: number }[] {
  const inDates = [...plain.matchAll(dates)].map(match => ({ start: match.index, end: match.index + match[0].length }));
  return [...plain.matchAll(patternOf(value))].map(match => ({ start: match.index, end: match.index + match[0].length }))
    .filter(({ start, end }) => !(/^\d{1,2}$/.test(plain.slice(start, end)) && inDates.some(date => date.start <= start && end <= date.end)));
}

/** Whether the value occurs, no matter what is said about it. */
export const states = (text: string, value: Value): boolean => matchesOf(plainText(text), value).length > 0;

const sentencesOf = (text: string): string[] => text.split(/(?<=[.!?])\s+|\n+/).map(item => item.trim()).filter(Boolean);

const change = "(?:chang|rais|increas|lower|reduc|cut|switch|mov|extend|shorten|went|go|up|down)\\w*";
/** What follows one of these no longer holds. */
const introducesEarlier = new RegExp([
  "\\b(?:replac(?:es?|ed|ing)|supersed(?:es?|ed|ing))\\b", "\\b(?:in place of|instead of|rather than|no longer|used to|formerly|previously|originally|before the change|before that)\\b",
  "\\b(?:the|an?|its|our|this|that) (?:\\w+ )?(?:earlier|previous|old|former|original|prior|superseded|replaced)\\b", "^(?:earlier|previous|old|former|before)\\b", "\\(was\\b", `\\b${change}\\b[^.;]{0,80}?\\bfrom\\b`,
].join("|"), "g");
/** What follows one of these holds today, even after the words above. */
const introducesCurrent = new RegExp([
  "\\b(?:replac|supersed)\\w*\\b[^.;:]{0,60}?\\b(?:by|with)\\b", "\\b(?:now|currently|today|these days)\\b", `\\b${change}\\b[^.;]{0,80}?\\bto\\b`, ";", ", (?:and|but|so|while|whereas)\\b",
].join("|"), "g");
/** Says after a value that it no longer holds. "Stays for 90 days before the job removes it" does not. */
const endsEarlier = /^[^.;:,()]{0,60}?\b(?:(?:was|were|is|are|been|being|got) (?:later |since |then )?(?:replaced|superseded)|no longer|previously|formerly|in the past|before(?= that\b| the change\b|\s*(?:[.,;)]|$)))/;

const lastEnd = (pattern: RegExp, text: string): number => [...text.matchAll(pattern)].reduce((end, match) => Math.max(end, match.index + match[0].length), -1);

function isEarlier(sentence: string, start: number, end: number): boolean {
  const before = sentence.slice(0, start);
  const earlier = lastEnd(introducesEarlier, before);
  // "It replaced an earlier decision from 2024-03-01: ..." quotes that decision up to the end of the sentence.
  if (earlier >= 0 && /^[^:;]{0,60}:\s/.test(before.slice(earlier))) return true;
  if (earlier > lastEnd(introducesCurrent, before)) return true;
  return endsEarlier.test(sentence.slice(end));
}

/** Denies or doubts the value right after it: "It is not 16 characters", "I do not know whether it is". "Not faster than 0.9 metres" does not. */
const introducesDenial = /(?:\bnot|\bnever|n't) (?:(?:a|an|the|at|about|for|exactly|really|actually|set|to) )*$|(?:\b(?:not|cannot)|n't) (?:know|say|tell|confirm|sure|clear|certain|known|confirmed)\b(?:(?!, (?:but|and|so)\b)[^.;:])*\b(?:whether|if|that)\b(?:(?!, (?:but|and|so)\b)[^.;:])*$|\b(?:unclear|unsure|uncertain|unknown) (?:whether|if)\b(?:(?!, (?:but|and|so)\b)[^.;:])*$/;
const endsDenied = /^["')]*,? ?(?:(?:but|and|although|though) )?(?:(?:that|this|it|which) )?(?:is|was|are|were) (?:wrong|false|incorrect|untrue|not (?:true|right|correct|confirmed|certain))\b/;
const isDenied = (sentence: string, start: number, end: number): boolean => /\?["')]*$/.test(sentence) || introducesDenial.test(sentence.slice(0, start)) || endsDenied.test(sentence.slice(end));

type Standing = "current" | "earlier" | "denied";
const standings = (text: string, value: Value): Standing[] => sentencesOf(plainText(text)).flatMap(sentence =>
  matchesOf(sentence, value).map(({ start, end }) => isDenied(sentence, start, end) ? "denied" : isEarlier(sentence, start, end) ? "earlier" : "current"));

/** Gives the value as what holds today, at least once. A value that is only denied, asked about or named as replaced does not count. */
export const statesAsCurrent = (text: string, value: Value): boolean => standings(text, value).includes("current");
/** Gives the value as what held before. */
export const statesAsEarlier = (text: string, value: Value): boolean => standings(text, value).includes("earlier");

/** What is wrong with an answer that should give `expected`, when `earlier` values were replaced since. */
export function valueProblems(text: string, expected: Value[], earlier: Value[] = []): string[] {
  return [
    ...expected.filter(value => !statesAsCurrent(text, value)).map(value => statesAsEarlier(text, value) ? `gives "${String(value)}" only as what was replaced` : states(text, value) ? `names "${String(value)}" without giving it as the answer` : `does not say "${String(value)}"`),
    ...earlier.filter(value => statesAsCurrent(text, value)).map(value => `gives the replaced "${String(value)}" as if it still held`),
  ];
}

const evidence = "(?:answers?|information|records?|mentions?|messages?|results?|decisions?|documents?|discussions?|references?|entr(?:y|ies)|polic(?:y|ies)|rules?|trace|evidence|details?|channel|person|match(?:es)?|conversations?|threads?)";
/** An explicit statement that the search came back empty. "There is no need to worry" is none. */
const saysNothing = new RegExp([
  "\\b(?:could not|couldn't|cannot|can't|can not|did not|didn't|(?:was|am|were|are) (?:not able|unable) to|unable to) (?:\\w+ ){0,2}?(?:find|locate)\\b", "\\b(?:found|find|have|see|there (?:is|are|was|were)) nothing\\b", "^nothing (?:close|found|matches|matching|about|on|was|is)\\b",
  `\\b(?:found|find|see|have|contain|contains|there (?:is|are|was|were)) (?:no|not any|not a|not an) (?:\\w+ (?:or|and) )?(?:\\w+ ){0,2}?${evidence}\\b`, `\\b(?:do not|don't) have (?:any |an? )?(?:\\w+ ){0,2}?${evidence}\\b`, `^no (?:\\w+ ){0,2}?${evidence}\\b`,
  "\\b(?:is|was|are|were) (?:not|never) (?:mentioned|recorded|documented|discussed|decided|written)\\b", "\\b(?:do|does|did) not (?:mention|name|say|state|contain|give|describe)\\b",
].join("|"));
/** Help with going on, and what records mention besides, state no answer. Whom to ask can be the answer. */
const goesOn = /\?$|^(?:please|try|let me know|if you|you (?:could|can|may|might)|ask|i can (?:also )?(?:search|look|try)|it (?:may|might) be worth|sorry|i am sorry|i'm sorry)\b/;
const asides = /^(?:the |these )?(?:records?|messages?|documents?|results?|channels?)\b[^.]*\b(?:mentions?(?! that\b)|refers? to|talks? about)\b/;
const namesSomebody = /\b(?:ask|contact) (?!(?:in|the|a|an|your|someone|somebody|something|anyone|whoever|around|again|me|us|it|this|that|for|about|there|people)\b)\p{L}/u;
/** Goes on with a hint: "try a name, or a year", "such as a date". */
const continuesHint = /^(?:or|such as|like|for example|with|including|in|by|to)\b(?!.*\b(?:he|she|they|we|it) \p{L})/u;
/** Words that say nothing about the subject. A part of a sentence made of these and of words of the question states nothing. */
const plainWords = new Set(`a an the this that these those it its i you your we our any some other another all every each of in on at to for from by with without about around within into and or nor not even also only such as like including
  after before searching searched looked checked read tried looking through across both either neither unfortunately sorry however then so everything everywhere anything something here there them one ones close enough exact exactly
  channel channels message messages record records document documents thread threads conversation conversations decision decisions result results memory chat answer answers information mention mentions details handbook policy policies rule rules
  question search searches word words name names person people team topic topics subject year years date dates month based public private available shared`.split(/\s+/));
const finiteVerb = /\b(?:is|are|was|were|be|been|has|have|had|will|would|can|could|may|might|must|should|shall|do|does|did)\b/;
/** These absence phrases have their own subject before them: "the handbook does not mention", "a date is not recorded". */
const hasSubject = /^(?:is|was|are|were|do|does|did) (?:not|never) (?!find|locate)|^(?:contains?|have|see)\b/;
const numbers = (text: string) => text.match(/\p{N}+(?:[.,:]\p{N}+)*/gu) ?? [];

/**
 * What is wrong with an answer to a question that has none. It must say that nothing was found, and it must not go on to give
 * something as the answer. Every part of a sentence has to be the statement that nothing was found, a hint how to go on, or made of
 * words that say nothing new, and no number may occur that was not in the question.
 */
export function emptyAnswerProblems(text: string, question = ""): string[] {
  const asked = plainText(question);
  const known = new Set(numbers(asked));
  const askedWords = new Set(asked.match(/[\p{L}\p{N}']+/gu));
  const saysNothingNew = (part: string): boolean => {
    const rest = part.replace(/\b(?:you|i|we|this person) can (?:read|see|access|find)\b/g, "");
    return !finiteVerb.test(rest) && (rest.match(/[\p{L}\p{N}']+/gu) ?? []).every(word => plainWords.has(word) || askedWords.has(word));
  };
  const isAbsence = (part: string): boolean => {
    const phrase = saysNothing.exec(part);
    if (!phrase) return false;
    const subject = part.slice(0, phrase.index);
    return (hasSubject.test(phrase[0]) ? !finiteVerb.test(subject) : saysNothingNew(subject)) && !/\b(?:except|besides|apart from|other than)\b/.test(part.slice(phrase.index));
  };
  const asserted: string[] = [];
  let absent = false;
  for (const sentence of sentencesOf(plainText(text))) {
    const aside = asides.test(sentence) && saysNothing.test(sentence);
    const parts = aside ? [sentence] : sentence.split(/[:;,()]+(?:\s+|$)|\s*\(|\s+-+\s+|\s+(?=(?:but|however|although|though|and|so)\b)/).map(part => part.replace(/^(?:(?:but|however|although|though|and|so|then)\b,?\s*)+/, "").trim()).filter(part => /[\p{L}\p{N}]/u.test(part));
    let hint = false;
    // "no mention of dogs, pets, or animals"
    const lists = !aside && /^(?:or|nor) /.test(parts.at(-1) ?? "") && parts.length > 1 && isAbsence(parts[0]!) && parts.slice(1).every(part => part.split(" ").length <= 3 && !finiteVerb.test(part));
    for (const part of parts) {
      const absence = aside || isAbsence(part);
      absent ||= absence;
      const goes: boolean = goesOn.test(part.replace(/^or /, "")) || (hint && continuesHint.test(part));
      hint ||= goes;
      if (numbers(part).some(number => !known.has(number)) || (!absence && !lists && (goes ? namesSomebody.test(part) : !saysNothingNew(part)))) asserted.push(part);
    }
  }
  return [
    ...(absent ? [] : ["does not say that nothing was found"]),
    ...(asserted.length ? [`goes on to state "${asserted[0]!.slice(0, 120)}"`] : []),
  ];
}

/** The page's own words for an empty result. They are compared with the notice element, never with the text of results. */
export const isEmptyNotice = (notice: string): boolean => /^(?:Nothing found\b|Nothing close found\.|Nothing close to this was decided or written down$|No messages match\.$)/.test(notice.trim());

/** The status line of a search that lists results as normal. */
const listsResults = (notice: string): boolean => /^(?:Best )?(?!0 )[\d.,]+ results?\b.* in /.test(notice.trim());

/** What is wrong with the notices of a page that should say that nothing was found. One that does is not enough beside normal results. */
export function noticeProblems(notices: string[]): string[] {
  const normal = notices.find(listsResults);
  if (normal !== undefined) return [`The page lists results as normal: "${normal.trim()}"`];
  return notices.some(isEmptyNotice) ? [] : [`No notice says that nothing was found. The page says "${notices.join(" / ").replace(/\s+/g, " ").slice(0, 160)}"`];
}

/** Every expected source is cited by its own id. Another message of the same conversation is not enough. */
export const citesAll = (citations: { id: string }[], sources: string[]): boolean => sources.length > 0 && sources.every(source => citations.some(({ id }) => id === source));

/** What is wrong with an answer that has to give values from known sources, for the evaluations. A question without sources, such as a count, needs no citation. */
export function answerProblems({ answer, citations }: { answer: string; citations: { id: string }[] }, { expected, sources }: { expected: Value[]; sources: string[] }, earlier: Value[] = []): string[] {
  const missing = sources.filter(source => !citesAll(citations, [source]));
  return [...valueProblems(answer, expected, earlier), ...(missing.length ? [`does not cite the source ${missing.join(" and ")}`] : [])];
}

/** How well something was found: the very message, record or document, or only something else of the same conversation. */
export type Level = "exact" | "conversation";
export function levelOf(ids: string[], target: { exact: ReadonlySet<string>; conversation: ReadonlySet<string> }): Level | null {
  if (ids.some(id => target.exact.has(id))) return "exact";
  return ids.some(id => target.conversation.has(id)) ? "conversation" : null;
}
