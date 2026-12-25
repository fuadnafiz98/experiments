/**
 * The words of a text as Reef has them in its index: split alike, without its stopwords and in the same basic form. Shoal computes
 * the scores of a search from them. The marks and the notices use the lighter `stem`, which leaves words readable.
 */
import { indexedWords } from "./highlight";

/** The words that Reef leaves out of its index. A search leaves out more, but the length of a text is measured without these. */
export const notIndexed = new Set("a an and are as at be but by for if in into is it no not of on or such that the their then there these they this to was will with".split(" "));

const vowel = "[aeiouy]";
const other = "[^aeiouy]";
/** Ends in a short syllable: "hop", "bed", "at", "past". */
const endsShort = new RegExp(`(?:${other}${vowel}[^aeiouywxY]|^${vowel}${other}|past)$`);
const hasVowel = (text: string): boolean => /[aeiouy]/.test(text);

/** Words that keep their form or have one of their own. */
const special = new Map(Object.entries({ andes: "andes", atlas: "atlas", bias: "bias", cosmos: "cosmos", early: "earli", gently: "gentl", howe: "howe", idly: "idl", news: "news", only: "onli", singly: "singl", skies: "sky", skis: "ski", sky: "sky", ugly: "ugli" }));
/** Beginnings after which the first region starts at once. */
const beginning = /^(?:arsen|commun|emerg|gener|inter|later|organ|past|univers)/;

/** Endings with what replaces them, longest first. `$1` stands for a letter that has to be before the ending. */
const derived: [RegExp, string][] = [[/ational$/, "ate"], [/ization$/, "ize"], [/fulness$/, "ful"], [/ousness$/, "ous"], [/iveness$/, "ive"], [/tional$/, "tion"], [/biliti$/, "ble"], [/lessli$/, "less"], [/entli$/, "ent"], [/ation$/, "ate"], [/alism$/, "al"], [/aliti$/, "al"], [/ousli$/, "ous"], [/iviti$/, "ive"], [/fulli$/, "ful"], [/ogist$/, "og"], [/enci$/, "ence"], [/anci$/, "ance"], [/abli$/, "able"], [/izer$/, "ize"], [/ator$/, "ate"], [/alli$/, "al"], [/bli$/, "ble"], [/ogi$/, "og"], [/li$/, ""]];
const shortened: [RegExp, string][] = [[/ational$/, "ate"], [/tional$/, "tion"], [/alize$/, "al"], [/icate$/, "ic"], [/iciti$/, "ic"], [/ative$/, ""], [/ical$/, "ic"], [/ness$/, ""], [/ful$/, ""]];
const dropped = /(?:ement|ance|ence|able|ible|ment|ant|ent|ism|ate|iti|ous|ive|ize|ion|al|er|ic)$/;

/** The English stemmer of Snowball 3.2, which Reef uses. */
export function snowball(typed: string): string {
  const own = special.get(typed);
  if (own !== undefined) return own;
  if (typed.length < 3) return typed;
  // A "y" that sounds like a consonant is written as "Y" meanwhile.
  let word = typed.replace(/^'/, "").replace(/^y/, "Y");
  word = word.replace(/(?<=[aeiouy])y/g, "Y");
  const region = (from: number): number => { const match = new RegExp(`${vowel}${other}`).exec(word.slice(from)); return match ? from + match.index + 2 : word.length; };
  const first = beginning.exec(word)?.[0].length ?? region(0);
  const second = region(first);
  /** Where the ending begins, if the word has it. */
  const at = (ending: RegExp): number => ending.exec(word)?.index ?? -1;

  word = word.replace(/'s?'?$/, match => match === "'" || match.startsWith("'s") ? "" : match);
  if (/sses$/.test(word)) word = word.slice(0, -2);
  else if (/ie[ds]$/.test(word)) word = word.slice(0, word.length > 4 ? -2 : -1);
  else if (/[^us]s$/.test(word) && hasVowel(word.slice(0, -2))) word = word.slice(0, -1);

  word = withoutTense(word, first);
  if (/.[^aeiouy][yY]$/.test(word)) word = `${word.slice(0, -1)}i`;

  const replace = (endings: [RegExp, string][], allowed: (ending: string, start: number) => boolean) => {
    for (const [ending, by] of endings) {
      const start = at(ending);
      if (start < 0) continue;
      if (start >= first && allowed(word.slice(start), start)) word = word.slice(0, start) + by;
      return;
    }
  };
  replace(derived, (ending, start) => ending === "ogi" ? word[start - 1] === "l" : ending !== "li" || /[cdeghkmnrt]/.test(word[start - 1] ?? ""));
  replace(shortened, (ending, start) => ending !== "ative" || start >= second);

  const start = at(dropped);
  if (start >= second && start >= 0 && (word.slice(start) !== "ion" || /[st]/.test(word[start - 1] ?? ""))) word = word.slice(0, start);

  const last = word.length - 1;
  if (word.endsWith("e") && (last >= second || (last >= first && !endsShort.test(word.slice(0, last))))) word = word.slice(0, last);
  else if (word.endsWith("ll") && last >= second) word = word.slice(0, last);
  return word.replaceAll("Y", "y");
}

/** Without "ed" and "ing", and with the "e" back that those took. */
function withoutTense(word: string, first: number): string {
  const ending = /(?:eedly|ingly|edly|eed|ing|ed)$/.exec(word)?.[0];
  if (!ending) return word;
  const rest = word.slice(0, -ending.length);
  if (ending.startsWith("eed")) return rest.length < first || /^(?:succ|proc|exc)$/.test(rest) ? word : `${rest}ee`;
  if (ending === "ing") {
    if (/^[^aeiouy][yY]$/.test(rest)) return `${rest[0]}ie`;
    if (/^(?:even|cann|inn|earr|herr|out)$/.test(rest)) return word;
  }
  if (!hasVowel(rest)) return word;
  if (/(?:at|bl|iz)$/.test(rest)) return `${rest}e`;
  if (/(?:bb|dd|ff|gg|mm|nn|pp|rr|tt)$/.test(rest)) return /^[aeo]..$/.test(rest) ? rest : rest.slice(0, -1);
  return rest.length === first && endsShort.test(rest) ? `${rest}e` : rest;
}

const ideograph = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u;
const pieces = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]|[^\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]+/gu;
/** Reef leaves out longer words, in bytes. */
const longest = 39;

/** The basic form of one word. The same words come again and again, so it is remembered. */
const forms = new Map<string, string>();
const mostForms = 100_000;
function formOf(word: string): string {
  let form = forms.get(word);
  if (form === undefined) {
    form = snowball(word);
    if (/[^\x00-\x7f]/.test(form)) form = form.replaceAll("’", "'").replaceAll("ß", "ss").normalize("NFKD").replace(/\p{M}/gu, "");
    if (forms.size >= mostForms) forms.clear();
    forms.set(word, form);
  }
  return form;
}

/** Chinese and Japanese characters are words by themselves. */
export const indexTerms = (text: string): string[] => indexedWords(text).flatMap(word => ideograph.test(word) ? word.match(pieces)! : [word])
  .filter(word => !notIndexed.has(word) && (word.length <= longest / 3 || Buffer.byteLength(word) <= longest)).map(formOf);
