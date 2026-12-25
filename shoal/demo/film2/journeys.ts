/**
 * Storyboard of the realistic journeys: turns the scenarios of a set into scenes. Who, what and when it is right all come from the set.
 * The film types the texts, and scripts/hard2-judge.ts decides, exactly as in the measurement. There is no rule of its own here.
 */
import type { SearchResponse } from "../../apps/web/lib/contract";
import { agentProblems, type Answer, cannotBeTyped, listedIn, lookProblems, rowsRead, takenFrom, typedText } from "../../scripts/hard2-judge";
import { type PrivateText, statedBy } from "../../scripts/hard2-private";
import { type AgentAnswerWanted, type FindScenario, type Look, looksAt, type Request } from "../../scripts/hard2-types";
import type { Facts } from "../facts";
import type { Film, Scene } from "./film";
import { textOf } from "./scenario-file";

const short = (text: string, length: number) => text.length > length ? `${text.slice(0, length - 1).trimEnd()}…` : text;

/** The rule for a text in words, for the strip. */
export function describeLook({ find }: Look, facts: Pick<Facts, "all">): string {
  if (find === "nothing") return "Passes if the search gives no result, no count and no other spelling";
  const names = find.map(id => `"${short(facts.all<{ title: string }>("SELECT title FROM documents WHERE id = ?", id)[0]?.title ?? textOf(facts as Facts, id) ?? id, find.length > 1 ? 45 : 80)}"`);
  return `Passes if the first ${looksAt} results have ${names.join(" and ")}`;
}

export function describeAnswer(wanted: AgentAnswerWanted | "nothing"): string {
  if (wanted === "nothing") return "Passes if it says that there is nothing, offers nothing instead and cites nothing";
  const { says, mentions, saysAsEarlier, notAsCurrent, cites, most } = wanted;
  const parts = [...(says.length ? [`says ${says.join(", ")}`] : []), ...(mentions.length ? [`mentions ${mentions.join(", ")}`] : []), ...(saysAsEarlier.length ? [`gives ${saysAsEarlier.join(", ")} as what held before`] : []), ...(notAsCurrent.length ? [`does not say ${notAsCurrent.join(" or ")}`] : []),
    `cites ${cites.length === 1 ? "the very source" : `all ${cites.length} sources`} and nothing else, at most ${most}`];
  return short(`Passes if the answer ${parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}` : parts[0]}`, 190);
}

/** Lines of a stream and whole responses, read as JSON where they are. */
const parsed = (body: string): unknown[] => body.split("\n").map(line => { try { return JSON.parse(line.replace(/^data: /, "")) as unknown; } catch { return line; } });

/** A request of the page as the judge reads it, for the numbers that belong to it. */
function requestOf(path: string, sent: string): Request {
  try { return { method: "POST", path, body: JSON.parse(sent) as unknown }; } catch { return { method: "GET", path }; }
}

/** What reached the browser of this person although only others may know it. The same rule holds for every response in the measurement. */
async function shownInPrivate(film: Film, { asker }: FindScenario, since: number, typed: string[], secrets: PrivateText): Promise<string[]> {
  const received = (await film.shoal.received()).slice(since);
  // Only what the person typed may come back. The page also asks for things that a response has named, and those could be leaked ones.
  const typedAll = typed.join("\n");
  return [...new Set(received.flatMap(({ path, sent, body }) => {
    const stated = statedBy({}, requestOf(path, sent));
    return parsed(body).flatMap(part => [...secrets.leaks(part, asker.id, typedAll, stated), ...(asker.administrator ? [] : rowsRead(part))]);
  }))];
}

/** The parts of a response of the browser that say how it went. */
interface Seen { url(): string; status(): number; request(): { postData(): string | null } }
/** Runs `act` and notes the status of every answer that the page gets meanwhile. `statusOf` gives the one for a text, and 0 when nothing answered it. */
async function watched<T>(film: Film, act: (statusOf: (path: string, text: string) => number) => Promise<T>): Promise<T> {
  const seen: { path: string; sent: string; status: number }[] = [];
  const note = (response: Seen) => { seen.push({ path: new URL(response.url()).pathname, sent: response.request().postData() ?? "", status: response.status() }); };
  film.shoal.page.on("response", note);
  try {
    return await act((path, text) => seen.findLast(answer => answer.path === path && answer.sent.includes(JSON.stringify(text.trim())))?.status ?? 0);
  } finally { film.shoal.page.off("response", note); }
}

export const journeyScenes = (scenarios: FindScenario[], facts: Pick<Facts, "all">, secrets: PrivateText): Scene[] => scenarios.flatMap((scenario): Scene[] => {
  const { id, kind, title, asker, pass, looks, question, answer } = scenario;
  const people = facts.all<{ id: string; name: string; handle: string }>("SELECT id, name, handle FROM people");
  return [{
    id, kind, chapter: "Search page", title, who: asker.name, caption: pass, rule: describeLook(looks[0]!, facts), apis: [], ...(looks.length > 1 ? { whole: `Passes if all ${looks.length} searches are right at the first try` } : {}),
    play: film => watched(film, async statusOf => {
      const since = (await film.shoal.received()).length;
      const known: Record<string, string | undefined> = {};
      const typed: string[] = [];
      let found = "";
      for (const [index, look] of looks.entries()) {
        const about = (problem: string) => looks.length > 1 ? `Search ${index + 1}: ${problem}` : problem;
        if (index) {
          await film.strip.verdict(null, "");
          await film.strip.typed("");
          await film.strip.rule(`Search ${index + 1} of ${looks.length}. ${describeLook(look, facts)}`);
        }
        const text = typedText(look, known);
        if (text === null) { film.expect(false, about(cannotBeTyped)); continue; }
        typed.push(text);
        // As the runner sends it: hybrid, best first, twenty results, with the counts beside them.
        const { response } = !index || look.scope !== looks[index - 1]!.scope ? await film.shoal.search(text, { scope: look.scope, filtersFirst: true }) : await film.shoal.retype(text);
        const received: Answer = { status: statusOf("/api/search", text), body: response, ...listedIn(response) };
        const problems = lookProblems(received, look, text);
        for (const problem of problems) film.expect(false, about(problem));
        if (!problems.length) Object.assign(known, takenFrom(look, response as SearchResponse, people));
        found = look.find === "nothing" ? "Nothing found, as it should be" : `Found, number ${look.find.map(target => received.ids.indexOf(target) + 1).join(" and ")}`;
        if (index < looks.length - 1) {
          await film.strip.verdict(!problems.length, problems[0] ?? found);
          await film.rest(3_000);
        }
      }
      for (const problem of await shownInPrivate(film, scenario, since, typed, secrets)) film.leaked(problem);
      return found;
    }),
  }, {
    id: `${id}-agent`, kind, isAgent: true, chapter: "Agent", title, who: asker.name, caption: "The question goes to the agent once. It is judged apart from the search.", rule: describeAnswer(answer), apis: [],
    play: film => watched(film, async statusOf => {
      const since = (await film.shoal.received()).length;
      const { answer: said } = await film.shoal.ask(question);
      for (const problem of agentProblems({ status: statusOf("/api/agent/stream", question), body: said, ids: [], conversations: [] }, answer, question)) film.expect(false, `It ${problem}`);
      for (const problem of await shownInPrivate(film, scenario, since, [question], secrets)) film.leaked(problem);
      return answer === "nothing" ? "It says that it found nothing, and cites nothing" : `Says ${[...answer.says, ...answer.mentions].join(", ")} with ${answer.cites.length === 1 ? "its source" : "all sources"}`;
    }),
  }];
});
