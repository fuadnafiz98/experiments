/**
 * The set that the film of journeys takes its people and texts from. It has the format of scripts/hard2-types.ts, and is judged by
 * scripts/hard2-judge.ts, so that the film and the measurement cannot differ. stand-in.json is a small example with facts of its own.
 */
import { Corpus } from "../../scripts/hard2-corpus";
import { PrivateText } from "../../scripts/hard2-private";
import { canBeTyped, type ReadSet, readSet } from "../../scripts/hard2-set";
import type { FindScenario } from "../../scripts/hard2-types";
import type { Facts } from "../facts";

/** The kinds that send requests no person types stay with their own runner. */
export interface Journeys extends Pick<ReadSet<FindScenario>, "sha" | "frozen" | "home"> { name: string; scenarios: FindScenario[]; /** Of the generated company that the set belongs to. */ seed: number }

/** Checks the SHA-256 before it looks at anything else. */
export function readJourneys(file: string): Journeys {
  const { set, sha, frozen, home } = readSet(file);
  const scenarios = set.scenarios.filter(canBeTyped);
  return { name: `Set ${set.name}, ${scenarios.length} of its ${set.scenarios.length} scenarios can be typed`, sha, frozen, home, scenarios, seed: set.corpus?.seed ?? 7 };
}

/** The text behind an id. Null when the database has no such thing. */
export function textOf(facts: Facts, id: string): string | null {
  const [found] = facts.all<{ text: string }>(`SELECT text FROM messages WHERE id = ?1 UNION ALL SELECT topic || ': ' || statement FROM memory WHERE id = ?1
    UNION ALL SELECT title || '. ' || body FROM documents WHERE id = ?1`, id);
  return found?.text ?? null;
}

/** Everything that does not fit the database, so that no film stops in the middle. */
export function misfits(scenarios: FindScenario[], facts: Facts): string[] {
  const people = new Map(facts.all<{ id: string; name: string }>("SELECT id, name FROM people").map(({ id, name }) => [id, name]));
  return scenarios.flatMap(({ id, asker, looks, answer }) => [
    ...(people.get(asker.id) === asker.name ? [] : [`${id}: ${asker.id} is not ${asker.name}`]),
    ...looks.flatMap(({ find }) => find === "nothing" ? [] : find).filter(target => textOf(facts, target) === null).map(target => `${id}: the database has no ${target}`),
    ...(answer === "nothing" ? [] : answer.cites.filter(group => !group.some(source => textOf(facts, source) !== null)).map(([source]) => `${id}: the database has no ${source}`)),
  ]);
}

/** What only members may know in the generated company, when the database is that company. */
export function privateTextOf(facts: Facts, seed: number): PrivateText {
  const corpus = new Corpus(seed, "small");
  const stored = facts.all<{ id: string; text: string }>("SELECT id, text FROM messages");
  const texts = new Map(stored.map(({ id, text }) => [id, text]));
  if (texts.size !== corpus.company.messages.length || corpus.company.messages.some(({ id, text }) => texts.get(id) !== text)) throw new Error(`The database is not the company of seed ${seed} and scale small, so nobody can tell what is private in it.`);
  return new PrivateText(corpus);
}
