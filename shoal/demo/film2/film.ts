/** One film: the app, the strip, the camera and the verdicts. The storyboards say what happens in it. */
import type { Facts } from "../facts";
import type { Shoal } from "../driver";
import type { Camera } from "./camera";
import { type ApiId, reefApis } from "./reef-apis";
import type { Stack } from "./stack";
import type { FilmStrip } from "./strip";
import type { Kind } from "../../scripts/hard2-types";

/** One thing that somebody does, from the title in the strip to the verdict. */
export interface Scene {
  id: string; chapter: string; title: string;
  /** Full name. Null starts on the sign-in page with nobody signed in. */
  who: string | null;
  /** What the viewer of the film should know, at most two lines of the strip. */
  caption: string;
  /** When the scene passes. It is checked in code, and shown. */
  rule: string;
  /** The APIs of Reef that this scene is there for. It fails when Reef was not asked for one of them. */
  apis: ApiId[];
  /** For scenes that are made of several steps with a rule each: the rule for all of them, which stands beside the verdict at the end. */
  whole?: string;
  /** For scenes of a scenario set: its kind, and whether the agent was asked. The agent is scored apart. */
  kind?: Kind; isAgent?: true;
  /** Id of the scene that this one goes on from. It cannot be played without it. */
  after?: string;
  /** What has to be configured. Without it the scene is left out, and the end of the film says so. */
  needs?: "neural" | "chat model";
  /** Does it, and returns what was found, for the verdict. */
  play(film: Film): Promise<string>;
}

export interface Outcome { id: string; chapter: string; title: string; who: string | null; kind?: Kind; isAgent?: true; passed: boolean; /** Something private reached the browser. */ leaked: boolean; problems: string[]; found: string; apis: ApiId[]; steps: { action: string; totalMs: number; reefMs: number; embeddingMs: number; modelMs: number; requests: number; apis: ApiId[] }[] }

const now = () => performance.timeOrigin + performance.now();

export class Film {
  private problems: string[] = [];
  private hasLeaked = false;
  /** Who the strip names, null before anybody signed in. */
  private viewer: string | null = null;
  readonly outcomes: Outcome[] = [];

  constructor(readonly shoal: Shoal, readonly strip: FilmStrip, readonly stack: Stack, readonly facts: Facts, private readonly camera: Camera, private readonly speed: number) {}

  /** Notes a problem when something is not as the rule says. */
  expect(isRight: boolean, problem: string): void { if (!isRight) this.problems.push(problem); }

  leaked(problem: string): void { this.hasLeaked = true; this.problems.push(problem); }

  /** Waits for the app or for Reef, in a rehearsal too. `rest` is only for whoever watches. */
  wait = (ms: number): Promise<void> => new Promise(resolve => setTimeout(resolve, ms));

  rest = (ms: number): Promise<void> => this.shoal.look(ms);

  /** Plays a long wait faster, and says so in the strip. */
  async faster<T>(times: number, wait: () => Promise<T>): Promise<T> {
    await this.pace(times);
    try { return await wait(); } finally { await this.pace(this.speed); }
  }

  async pace(speed: number): Promise<void> {
    this.camera.speed(speed);
    await this.strip.speed(speed);
  }

  async play(scene: Scene, position: number, count: number): Promise<Outcome> {
    this.problems = [];
    this.hasLeaked = false;
    this.shoal.begin();
    this.strip.about = scene.apis;
    const text = textOf(scene, position, count);
    // The page of the person before stays on screen until the next one has signed in, so the new scene is not announced over it.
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
    // The strip must not name somebody else than the app does.
    const shown = await this.shoal.shownViewer();
    if (scene.who && shown !== scene.who) this.problems.push(`The app shows ${shown ?? "nobody"} as signed in and not ${scene.who}`);
    this.viewer = shown;
    const outcome: Outcome = {
      id: scene.id, chapter: scene.chapter, title: scene.title, who: scene.who, kind: scene.kind, isAgent: scene.isAgent, leaked: this.hasLeaked, passed: !this.problems.length, problems: [...this.problems], found, apis: used.apis,
      steps: this.shoal.timings.map(({ action, startedAt = 0, doneMs, agent, help }) => {
        const { reefMs, embeddingMs, requests, apis } = this.stack.tap.between(startedAt - 5, startedAt + doneMs);
        return { action, totalMs: Math.round(doneMs), reefMs: Math.round(reefMs), embeddingMs, modelMs: agent?.modelMs ?? help?.modelMs ?? 0, requests, apis };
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

export const textOf = ({ chapter, title, caption, rule }: Scene, position: number, count: number) =>
  ({ scene: `${position} of ${count}. ${chapter}: ${title}`, caption, rule: /^(Passes if|Not judged)/.test(rule) ? rule : `Passes if ${rule}`, progress: (position - 1) / count });
