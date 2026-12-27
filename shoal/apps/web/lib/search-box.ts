import type { DatabaseSync } from "node:sqlite";
import type { SearchRequest, UnderstoodPart } from "./contract";
import { differsInOneLetter } from "./highlight";
import { hasConditions, type ParsedQuery, parseQuery, periodOf, rankedText, type TextConditions } from "./query-syntax";
import type { Viewer } from "./scoped";
import * as store from "./store";

export interface Understood {
  request: SearchRequest & { conditions?: TextConditions; hasDocument?: boolean };
  understood: UnderstoodPart[];
  notices: string[];
  impossible: boolean;
}

const shortestMisspelled = 4;
const isAlmost = (typed: string, name: string): boolean => typed.length >= shortestMisspelled && name.length >= shortestMisspelled && differsInOneLetter(typed, name.toLowerCase());
const quoted = (text: string) => `“${text}”`;

const insteadOf = (names: string) => names && ` These results are from ${names}.`;

/** Reads the operators of a typed search. A name with one wrong letter stands for the one it resembles, and a notice says so. A channel that the viewer cannot read is reported exactly like one that does not exist. */
export function understand(db: DatabaseSync, viewer: Viewer, original: SearchRequest): Understood {
  const parsed = parseQuery(original.query);
  const request: Understood["request"] = { ...original, query: parsed.words };
  const understood: UnderstoodPart[] = [];
  const notices: string[] = [];
  let impossible = false;
  const say = (kind: UnderstoodPart["kind"], text: string) => { understood.push({ kind, text }); };

  const narrow = (field: "channelIds" | "authorIds", ids: string[]) => {
    const chosen = original[field];
    const both = chosen?.length ? ids.filter(id => chosen.includes(id)) : ids;
    request[field] = both;
    if (!both.length) impossible = true;
  };

  const archived = store.archivedChannels(db, viewer.personId);
  const sayArchived = ({ name }: { name: string }) => { notices.push(`${name} is archived. Search leaves archived channels out.`); };
  archived.filter(({ id }) => original.channelIds?.includes(id)).forEach(sayArchived);

  if (parsed.in.length) {
    const names = store.channelNames(db);
    const ids = parsed.in.flatMap(typed => {
      const name = typed.replace(/^#/, "").toLowerCase();
      const exact = viewer.channelIds.filter(id => names.get(id)?.toLowerCase() === name);
      const old = archived.filter(channel => channel.name.toLowerCase() === name);
      const similar = exact.length || old.length ? [] : viewer.channelIds.filter(id => isAlmost(name, names.get(id) ?? ""));
      const found = [...exact, ...similar];
      const called = [...new Set(found.map(id => names.get(id)!))].join(" or ");
      if (found.length) say("in", `in ${called}`);
      else if (old.length) sayArchived(old[0]!);
      if (!exact.length && !old.length) notices.push(`There is no channel named ${quoted(name)} that you can read.${insteadOf(called)}`);
      return found;
    });
    narrow("channelIds", ids);
  }
  if (parsed.from.length) {
    const people = store.people(db);
    const ids = parsed.from.flatMap(typed => {
      const name = typed.replace(/^@/, "").toLowerCase();
      const exact = people.filter(person => person.name.toLowerCase() === name || person.handle.toLowerCase() === name || (name === "me" && person.id === viewer.personId));
      const known = exact.length ? exact : people.filter(person => person.name.toLowerCase().split(" ").includes(name));
      const found = known.length ? known : people.filter(person => [person.name, person.handle, ...person.name.split(" ")].some(one => isAlmost(name, one)));
      const called = found.map(person => person.name).join(" or ");
      if (found.length) say("from", `from ${called}`);
      if (!known.length) notices.push(`There is no person named ${quoted(typed)}.${insteadOf(called)}`);
      return found.map(person => person.id);
    });
    narrow("authorIds", ids);
  }
  for (const field of ["after", "before"] as const) for (const typed of parsed[field]) {
    const period = periodOf(typed);
    if (!period) {
      notices.push(`${quoted(`${field}:${typed}`)} is not a date. Write a year, a month or a day, like 2025, 2025-03 or 2025-03-14.`);
      continue;
    }
    if (field === "after") {
      if (!request.from || new Date(request.from).toISOString() < period.end) request.from = period.end;
    } else if (!request.to || dayAfter(request.to) > period.start) request.to = period.start;
    say(field, `${field} ${typed}`);
  }
  for (const typed of parsed.has) {
    if (!/^(document|file|attachment)s?$/i.test(typed)) notices.push(`${quoted(`has:${typed}`)} is not known. Only has:document is.`);
    else if (original.scope === "messages") { request.hasDocument = true; say("has", "with a document"); }
    else if (original.scope !== "documents") notices.push("has:document only works for messages and was left out.");
  }
  for (const typed of parsed.refused) notices.push(`${quoted(typed)} was left out. A minus works before words, phrases and names, not before ${typed.slice(1, typed.indexOf(":") + 1)}.`);
  if (request.from && request.to && new Date(request.from).toISOString() >= dayAfter(request.to)) impossible = true;

  sayConditions(parsed, say);
  if (hasConditions(parsed)) {
    const { phrases, prefixes, all, any, patterns, without } = parsed;
    request.conditions = { phrases, prefixes, all, any, patterns, without };
  }
  return { request, understood, notices, impossible };
}

/** Returns the end of a period, which includes the whole day when only a date is given. */
export function dayAfter(to: string): string {
  const end = new Date(to);
  if (/^\d{4}-\d{2}-\d{2}$/.test(to)) end.setUTCDate(end.getUTCDate() + 1);
  return end.toISOString();
}

function sayConditions(parsed: ParsedQuery, say: (kind: UnderstoodPart["kind"], text: string) => void): void {
  for (const phrase of parsed.phrases) say("phrase", quoted(phrase));
  for (const prefix of parsed.prefixes) say("prefix", `words that begin with ${prefix}`);
  if (parsed.all.length) say("all", `must contain ${parsed.all.join(" and ")}`);
  for (const group of parsed.any) say("any", group.join(" or "));
  for (const { typed, shape } of parsed.patterns) say("name", `${shape === "wildcard" ? "names like" : "exactly"} ${typed}`);
  const { words, phrases, patterns } = parsed.without;
  for (const left of [...words, ...phrases.map(quoted), ...patterns.map(({ typed }) => typed)]) say("without", `without ${left}`);
}

/** Drops the names that were only recognised by their shape, for when nothing contains them. Null when there are none. */
export function withoutGuesses({ request, understood, notices }: Understood): Understood | null {
  const guesses = request.conditions?.patterns?.filter(({ shape }) => shape !== "wildcard") ?? [];
  if (!guesses.length || !request.conditions) return null;
  const conditions = { ...request.conditions, patterns: request.conditions.patterns!.filter(pattern => !guesses.includes(pattern)) };
  const names = guesses.map(({ typed }) => typed);
  return {
    request: { ...request, query: rankedText(request.query, { patterns: guesses }), conditions: hasConditions(conditions) ? conditions : undefined },
    understood: understood.filter(({ kind, text }) => kind !== "name" || !names.some(name => text === `exactly ${name}`)),
    notices: [...notices, `Nothing contains ${names.join(" and ")} exactly. These results match some of the words.`],
    impossible: false,
  };
}
