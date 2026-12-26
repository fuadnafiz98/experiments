import type { Facts } from "../facts";
import type { Shoal } from "../driver";
import { type ApiId, reefApis } from "./reef-apis";
import type { Stack } from "./stack";
import type { FilmStrip } from "./strip";
import type { Kind } from "../../scripts/hard2-types";

/** Describes one thing that somebody does, from the title in the strip to the verdict. */
export interface Scene {
  id: string; chapter: string; title: string;
  who: string | null;
  caption: string;
  rule: string;
  apis: ApiId[];
  whole?: string;
  kind?: Kind; isAgent?: true;
  after?: string;
  needs?: "neural" | "chat model";
  isTerminal?: true;
  play(film: Film): Promise<string>;
}

export interface Outcome { id: string; chapter: string; title: string; who: string | null; kind?: Kind; isAgent?: true; passed: boolean; leaked: boolean; problems: string[]; found: string; apis: ApiId[]; steps: { action: string; totalMs: number; reefMs: number; embeddingMs: number; modelMs: number; requests: number; apis: ApiId[]; paths: string[] }[] }

const now = () => performance.timeOrigin + performance.now();

export class Film {
  private problems: string[] = [];
  private hasLeaked = false;
  private viewer: string | null = null;
  isQuick = false;
  readonly outcomes: Outcome[] = [];

  constructor(readonly shoal: Shoal, readonly strip: FilmStrip, readonly stack: Stack, readonly facts: Facts) {}

  expect(isRight: boolean, problem: string): void { if (!isRight) this.problems.push(problem); }

  leaked(problem: string): void { this.hasLeaked = true; this.problems.push(problem); }

  wait = (ms: number): Promise<void> => new Promise(resolve => setTimeout(resolve, ms));

  rest = (ms: number): Promise<void> => this.shoal.look(ms);

  async play(scene: Scene, position: number, count: number): Promise<Outcome> {
    this.problems = [];
    this.hasLeaked = false;
    this.shoal.begin();
    this.strip.about = scene.apis;
    const text = textOf(scene, position, count);
    if (scene.who && scene.who !== this.viewer) await this.strip.scene({ scene: `Before ${position} of ${count}`, caption: `${scene.who} signs in next.`, rule: "", progress: text.progress });
    else await this.strip.scene(text);
    let found = "";
    let startedAt = now();
    try {
      if (scene.who) {
        await this.shoal.viewAs(scene.who);
        if (scene.who !== this.viewer) await this.strip.scene(text);
        this.viewer = scene.who;
      }
      startedAt = now();
      found = await scene.play(this);
    } catch (error) {
      this.problems.push(`It stopped: ${(error as Error).message.split("\n").slice(0, 2).join(" ")}`);
    }
    const used = this.stack.tap.between(startedAt, now());
    for (const id of scene.apis.filter(id => !used.apis.includes(id))) this.problems.push(`Reef was not asked for ${reefApis[id].label}`);
    const shown = await this.shoal.shownViewer();
    if (scene.who && shown !== scene.who) this.problems.push(`The app shows ${shown ?? "nobody"} as signed in and not ${scene.who}`);
    this.viewer = shown;
    const outcome: Outcome = {
      id: scene.id, chapter: scene.chapter, title: scene.title, who: scene.who, kind: scene.kind, isAgent: scene.isAgent, leaked: this.hasLeaked, passed: !this.problems.length, problems: [...this.problems], found, apis: used.apis,
      steps: this.shoal.timings.map(({ action, startedAt = 0, doneMs, agent, help }) => {
        const { reefMs, embeddingMs, requests, apis, paths } = this.stack.tap.between(startedAt - 5, startedAt + doneMs);
        return { action, totalMs: Math.round(doneMs), reefMs: Math.round(reefMs), embeddingMs, modelMs: agent?.modelMs ?? help?.modelMs ?? 0, requests, apis, paths };
      }),
    };
    this.outcomes.push(outcome);
    if (scene.whole) { await this.strip.typed(""); await this.strip.rule(scene.whole); }
    await this.strip.progress(position / count);
    await this.strip.verdict(outcome.passed, outcome.problems[0] ?? found);
    await this.rest(outcome.passed ? 2_600 : 4_000);
    return outcome;
  }
}

export const textOf = ({ chapter, title, caption, rule, isTerminal }: Scene, position: number, count: number) =>
  ({ scene: `${position} of ${count}. ${chapter}: ${title}`, caption, rule: /^(Passes if|Not judged)/.test(rule) ? rule : `Passes if ${rule}`, progress: (position - 1) / count, isTerminal });
