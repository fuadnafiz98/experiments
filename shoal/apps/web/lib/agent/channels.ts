/** Channels that a question names. A name counts only as a whole: #security-incidents never stands for #security. */

export interface NamedChannel {
  /** As it was typed, in small letters and without #. */
  name: string;
  /** The channel with exactly this name, if there is one among those given. */
  channel?: string;
  /** The words of the question that name it. */
  phrase: string;
}

/** Some keyboards and models write other hyphens. */
export const plainHyphens = (text: string): string => text.replace(/(?<=[\p{L}\d])[\u2010-\u2013](?=[\p{L}\d])/gu, "-");
const nameOf = (typed: string): string => plainHyphens(typed).trim().replace(/^#/, "").replace(/[-_.\s]+$/, "").toLowerCase();

const word = "[\\p{L}\\d][\\p{L}\\d_-]*";
/** "In the same channel" and "in short:" name none. */
const names = `(?!(?:the|an?|this|that|these|those|which|what|each|every|any|some|all|others?|another|same|right|wrong|main|public|private|old|new|our|my|your|their|one|no|per|by|in|of|on|to|at|from|for|and|or|with|about|busiest|most|least|active|archived|channels?|single|whole|entire|team|project|company|first|last|correct|short|summary|brief|total|addition|particular|detail|fact|case|\\d+)(?![\\p{L}\\d_-]))${word}`;
const adjectives = "(?:(?:the|our|a|an|public|private|old|new|archived)\\s+)*";

const hashed = new RegExp(`(?<![\\p{L}\\d&]|://\\S*)(\\bin\\s+)?#(${word}(?:\\.\\p{Ll}[\\p{L}\\d_-]*)*)`, "giu");
const beforeColon = /^\s*in\s+([^:#]{1,60}):/iu;
const calledChannel = new RegExp(`\\b(?:in|from|to|on|of)\\s+${adjectives}(${names}(?:\\s+${names}){0,2})\\s+channel\\b`, "giu");
const channelCalled = new RegExp(`(?:\\b(?:in|from|to|on|of)\\s+)?${adjectives}\\bchannel\\s+(?:named|called)\\s+["“'‘]?(${word})["”'’]?`, "giu");
/** "How many messages are in support?", but not "how many messages in general mention rain?" */
const countedIn = new RegExp(`\\b(?:messages|posts|decisions|problems|solutions|questions|ideas)\\b[^?.]*?\\b(in\\s+(${names}))(?=\\W*$|[?,]|\\s+(?:in|since|per|by|last|this|between|from|about|during|before|after|on)\\b)`, "iu");
/** Without a # or a hyphen, "the drainage channel" can be a real one with water in it. */
const aboutMessages = /\b(?:messages?|posts?|posted|wrote|writes?|written|said|conversations?|threads?)\b/i;
/** "In mid-March" and "in real-time". */
const compound = /^(?:mid|early|late|real|pre|post|non|follow|e)-/i;
const looksLikeName = (name: string): boolean => /[\p{L}\d][-_][\p{L}\d]/u.test(name) && /\p{L}/u.test(name) && !compound.test(name);

/** The channels that a text names, in the order of the text. `readable` are the names that the person can read, and nothing else is known here. */
export function channelsNamed(question: string, readable: string[]): NamedChannel[] {
  const text = plainHyphens(question);
  const found: (NamedChannel & { at: number })[] = [];
  const known = (name: string) => readable.find(one => one.toLowerCase() === name) ?? readable.find(one => one.toLowerCase() === name.replace(/\s+/g, "-"));
  const add = (typed: string, phrase: string, at: number, isName: (name: string) => boolean) => {
    const name = nameOf(typed);
    const channel = known(name);
    if (name && (channel || isName(name)) && !found.some(one => one.name === name)) found.push({ name, channel, phrase, at });
  };
  // "#482" alone is rather a ticket.
  for (const match of text.matchAll(hashed)) add(match[2], match[0], match.index, name => /\p{L}/u.test(name) || match[1] !== undefined);
  const start = text.match(beforeColon);
  if (start) add(start[1], start[0], 0, name => new RegExp(`^${names}$`, "iu").test(name));
  for (const match of text.matchAll(calledChannel)) add(match[1], match[0], match.index, name => looksLikeName(name) || aboutMessages.test(text));
  for (const match of text.matchAll(channelCalled)) add(match[1], match[0], match.index, () => true);
  const counted = text.match(countedIn);
  if (counted) add(counted[2], counted[1], text.indexOf(counted[1], counted.index), looksLikeName);
  return found.sort((a, b) => a.at - b.at).map(({ at: _at, ...one }) => one);
}

const partsOf = (name: string): string[] => name.toLowerCase().split(/[-_\s.]+/).filter(part => part.length > 2);
const mostOffers = 2;

/** Readable channels whose names have a part in common with this one, best first. */
function similarTo(name: string, readable: string[]): string[] {
  const parts = partsOf(name);
  const shared = (other: string) => {
    const others = partsOf(other);
    return parts.findIndex(part => others.some(one => one === part || (Math.min(one.length, part.length) > 3 && (one.startsWith(part) || part.startsWith(one)))));
  };
  return readable.map(other => ({ other, at: shared(other) })).filter(({ at }) => at >= 0)
    .sort((a, b) => a.at - b.at || a.other.length - b.other.length || (a.other < b.other ? -1 : 1)).slice(0, mostOffers).map(({ other }) => other);
}

/** The same words whether the channel does not exist or is hidden: only the typed name and the readable channels go into them. */
export function channelNotFound(typed: string, readable: string[]): string {
  const name = nameOf(typed);
  const similar = similarTo(name, readable);
  return `I cannot find a channel named "${name}" that you can read.${similar.length ? ` Did you mean ${similar.map(one => `#${one}`).join(" or ")}?` : ""}`;
}

const agrees = /^\W*(?:yes|yeah|yep|yup|sure|ok|okay|correct|right|exactly)\b[^?#]{0,30}$/i;

/** "Yes" after "Did you mean #security?" asks the question before it again, about that channel. Null for everything else. */
export function acceptedOffer({ question, history = [] }: { question: string; history?: { role: string; text: string }[] }, readable: string[]): string | null {
  const [asked, offered] = history.slice(-2);
  if (!agrees.test(question.replace(beforeColon, "")) || asked?.role !== "user" || offered?.role !== "assistant") return null;
  const [, channel] = offered.text.match(/that you can read\. Did you mean #([\p{L}\d_-]+)\?/u) ?? [];
  const missing = channelsNamed(asked.text, readable).find(one => !one.channel);
  return channel && missing && readable.includes(channel) ? plainHyphens(asked.text).replace(missing.phrase, () => `${/^in\s/i.test(missing.phrase) ? "in " : ""}#${channel}${missing.phrase.endsWith(":") ? ":" : ""}`) : null;
}
