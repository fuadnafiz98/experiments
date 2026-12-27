import { readFileSync } from "node:fs";
import path from "node:path";
import { compile } from "@tailwindcss/node";
import { Scanner } from "@tailwindcss/oxide";
import { renderToStaticMarkup } from "react-dom/server";
import { Badge } from "@workspace/ui/components/badge";
import { CodeBlock, CodeBlockContent, CodeBlockHeader, CodeBlockTitle } from "@workspace/ui/components/code-block";
import { Progress } from "@workspace/ui/components/progress";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@workspace/ui/components/table";
import type { Timing } from "../driver";
import { type ApiId, reefApis } from "./reef-apis";
import type { Piece } from "./screen";
import { size } from "./size";
import type { ReefUse } from "./tap";

const stripHeight = 172;
const scale = 0.9;
const address = "/recording-of-shoal";
const styles = path.resolve(import.meta.dirname, "../../packages/ui/src/styles");

const Figure = ({ id, label }: { id: string; label: string }) => (
  <div id={`figure-${id}`} className="flex min-w-0 flex-col"><dt className="text-xs text-muted-foreground">{label}</dt><dd id={id} className="truncate text-base text-title tabular-nums" /></div>
);

function Strip() {
  return (
    <html lang="en">
      <head><meta charSet="utf-8" /><title>Shoal</title><link rel="stylesheet" href={`${address}.css`} /></head>
      <body className="overflow-hidden">
        <header className="flex flex-col gap-1.5 bg-panel px-4 pt-2" style={{ height: stripHeight }}>
          <div className="flex h-5 items-center gap-3 text-xs text-muted-foreground">
            <Badge id="who" className="max-w-96" />
            <span id="scene" className="min-w-0 flex-1 truncate" />
            <span id="speed" className="shrink-0" />
          </div>
          <div className="grid min-h-0 flex-1 grid-cols-2 gap-6">
            <div className="flex min-w-0 flex-col gap-1.5">
              <p id="caption" className="line-clamp-2 h-10 shrink-0 text-sm text-foreground" />
              <p id="typed" className="line-clamp-2 h-10 shrink-0 text-sm font-semibold text-title" />
              <p id="rule" className="line-clamp-2 h-8 shrink-0 text-xs text-muted-foreground" />
            </div>
            <div className="flex min-w-0 flex-col gap-1.5">
              <dl className="grid h-10 shrink-0 grid-cols-4 gap-3"><Figure id="total" label="Total" /><Figure id="reef" label="In Reef" /><Figure id="embedding" label="In embedding" /><Figure id="model" label="In the model" /></dl>
              <p id="answered" className="line-clamp-2 h-10 shrink-0 text-sm text-foreground" />
              <div className="flex h-8 min-w-0 shrink-0 items-start gap-2 text-xs text-muted-foreground">
                <Badge id="pass" variant="secondary" className="hidden bg-success-muted text-success">Pass</Badge>
                <Badge id="fail" variant="destructive" className="hidden">Fail</Badge>
                <span id="reason" className="line-clamp-2 min-w-0" />
              </div>
            </div>
          </div>
          <div id="progress" className="-mx-4 h-1 shrink-0"><Progress value={0} aria-label="Progress of the film" /></div>
        </header>
        <div className="overflow-clip" style={{ height: size.height - stripHeight }}>
          <iframe name="app" title="Shoal" className="block border-0" style={{ width: size.width / scale, height: (size.height - stripHeight) / scale, transform: `scale(${scale})`, transformOrigin: "0 0" }} />
        </div>
        <section id="terminal" aria-label="Terminal" className="fixed inset-x-0 bottom-0 z-40 hidden bg-background p-4" style={{ top: stripHeight }} />
        <main id="card" className="fixed inset-0 z-50 hidden flex-col justify-center gap-4 bg-background px-20 py-10" />
        {/* Upstream fix: the compiler of tsx calls __name on functions, and the page has none. */}
        <script dangerouslySetInnerHTML={{ __html: `const __name = value => value; window.strip = (${inPage.toString()})();` }} />
      </body>
    </html>
  );
}

function inPage() {
  const at = (id: string) => document.getElementById(id)!;
  let startedAt = 0;
  const format = (ms: number) => ms < 1_000 ? `${Math.round(ms)} ms` : `${(ms / 1_000).toFixed(2)} s`;
  const tick = () => { if (startedAt) { at("total").textContent = format(performance.now() - startedAt); requestAnimationFrame(tick); } };
  const clear = (...ids: string[]) => { for (const id of ids) at(id).textContent = ""; };
  const verdict = (passed: boolean | null, reason: string) => {
    at("pass").classList.toggle("hidden", passed !== true);
    at("fail").classList.toggle("hidden", passed !== false);
    at("reason").textContent = reason;
  };
  const advance = (progress: number) => { document.querySelector<HTMLElement>("[data-slot=progress-indicator]")!.style.scale = `${progress} 1`; };
  let signedIn = "";
  const showTerminal = (isShown: boolean) => {
    at("terminal").classList.toggle("hidden", !isShown);
    for (const id of ["reef", "embedding", "model"]) at(`figure-${id}`).classList.toggle("invisible", isShown);
  };
  const hideCard = () => { at("card").classList.replace("flex", "hidden"); };
  return {
    scene({ scene, caption, typed, rule, progress, speed, isTerminal }: { scene: string; caption: string; typed: string; rule: string; progress: number; speed: string; isTerminal: boolean }) {
      startedAt = 0;
      showTerminal(isTerminal);
      at("speed").textContent = speed;
      at("who").textContent = isTerminal ? "Terminal" : signedIn;
      hideCard();
      clear("total", "reef", "embedding", "model", "answered");
      verdict(null, "");
      at("scene").textContent = scene;
      at("caption").textContent = caption;
      at("typed").textContent = typed;
      at("rule").textContent = rule;
      advance(progress);
    },
    advance,
    signedIn(text: string) { signedIn = text; at("who").textContent = text; },
    set(id: string, text: string) { at(id).textContent = text; },
    typed(text: string) { at("typed").textContent = text && `Types: ${text}`; },
    start(action: string) { startedAt = 0; clear("reef", "embedding", "model"); verdict(null, ""); at("total").textContent = "0 ms"; at("answered").textContent = action; },
    run() { startedAt = performance.now(); tick(); },
    stop({ doneMs, reef, embedding, model, answered }: { doneMs: number; reef: string; embedding: string; model: string; answered: string }) {
      startedAt = 0;
      at("total").textContent = format(doneMs);
      at("reef").textContent = reef;
      at("embedding").textContent = embedding;
      at("model").textContent = model;
      at("answered").textContent = answered;
    },
    verdict,
    terminal(html: string, realMs: number) { at("terminal").innerHTML = html; at("total").textContent = format(realMs); },
    card(html: string) { at("card").innerHTML = html; at("card").classList.replace("hidden", "flex"); },
    hideCard,
    problems(): string[] {
      const progress = at("progress").getBoundingClientRect();
      const visible = [...document.querySelectorAll<HTMLElement>("header [id]:not(#progress)")].filter(element => element.offsetWidth && element.textContent);
      const card = at("card");
      return [
        ...visible.filter(element => element.dataset.slot !== "badge" && element.scrollHeight > element.clientHeight + 1 && element.clientHeight > 0 || element.scrollWidth > element.clientWidth + 1 && element.clientWidth > 0).map(element => `${element.id} does not fit: "${element.textContent}"`),
        ...visible.filter(element => element.getBoundingClientRect().bottom > progress.top).map(element => `${element.id} runs over the progress bar`),
        ...(card.classList.contains("flex") && (card.scrollHeight > card.clientHeight || card.scrollWidth > card.clientWidth) ? ["the card does not fit the page"] : []),
      ];
    },
  };
}

const wait = (ms: number) => ms < 1_000 ? `${Math.round(ms)} ms` : `${(ms / 1_000).toFixed(2)} s`;

/** Names the endpoint and the functions that answered. An example is "POST /v2/namespaces/…/query, 5 requests: BM25, RRF. Path: index". */
export function answeredBy({ endpoints, requests, apis, paths }: ReefUse, first: readonly ApiId[] = []): string {
  if (!requests) return "Answered without Reef, from the app database";
  const labels = [...new Set([...first.filter(id => apis.includes(id)), ...apis])].map(id => reefApis[id].label);
  const [[main]] = endpoints as [[string, number]];
  const head = `${main}${endpoints.length > 1 ? ` and ${endpoints.length - 1} more` : ""}, ${requests} ${requests === 1 ? "request" : "requests"}`;
  let shown = labels.length;
  const path = paths.length ? `. Path: ${paths.join(", ")}` : "";
  const text = () => `${head}: ${labels.slice(0, shown).join(", ")}${shown < labels.length ? ` and ${labels.length - shown} more` : ""}${path}`;
  while (shown > 1 && text().length > 165) shown--;
  return text();
}

async function stylesheet(): Promise<string> {
  const { build } = await compile(readFileSync(path.join(styles, "globals.css"), "utf8"), { base: styles, onDependency: () => undefined });
  const scanner = new Scanner({ sources: [
    { base: import.meta.dirname, pattern: "s*.ts*", negated: false },
    ...["badge", "code-block", "progress", "table"].map(name => ({ base: path.resolve(styles, "../components"), pattern: `${name}.tsx`, negated: false })),
  ] });
  return build(scanner.scan()).replace(/url\((["']?)([^"')]+\.woff2)\1\)/g, (_, _quote, font: string) => `url(data:font/woff2;base64,${readFileSync(path.resolve(styles, font)).toString("base64")})`);
}

function pointer(): void {
  if (window === window.top) return;
  let dot: HTMLElement | undefined;
  addEventListener("mousemove", event => {
    dot ??= document.documentElement.appendChild(Object.assign(document.createElement("div"), { ariaHidden: "true" }));
    dot.style.cssText = `position:fixed;left:${event.clientX - 9}px;top:${event.clientY - 9}px;width:18px;height:18px;border-radius:50%;background:var(--foreground);opacity:.35;pointer-events:none;z-index:99999`;
  }, true);
}

export interface SceneText { scene: string; caption: string; typed?: string; rule: string; progress: number; isTerminal?: boolean }

/**
 * Shows the strip above the app in a film.
 * It is part of the recording only. The app runs in a frame below, unchanged and never covered.
 */
export class FilmStrip {
  private page: any;
  readonly problems = new Set<string>();

  constructor(private readonly reefBetween: (from: number, to: number) => ReefUse, private readonly embeddedInReef: boolean) {}
  about: readonly ApiId[] = [];
  last: ReefUse | null = null;

  async mount(page: any, base: string): Promise<any> {
    this.page = page;
    const [html, css] = [`<!doctype html>${renderToStaticMarkup(<Strip />)}`, await stylesheet()];
    await page.addInitScript(pointer);
    await page.route(`${base}${address}`, (route: any) => route.fulfill({ contentType: "text/html", body: html }));
    await page.route(`${base}${address}.css`, (route: any) => route.fulfill({ contentType: "text/css", body: css }));
    await page.goto(base + address);
    await page.evaluate("document.fonts.ready");
    await this.signedIn(null);
    return page.frame({ name: "app" });
  }

  private call = async (name: string, ...values: unknown[]): Promise<void> => {
    const problems = await this.page.evaluate(([method, args]: [string, unknown[]]) => { const { strip } = window as any; strip[method](...args); return strip.problems(); }, [name, values]) as string[];
    for (const problem of problems) this.problems.add(problem);
  };

  private pace = "";

  scene = ({ typed = "", isTerminal = false, ...text }: SceneText): Promise<void> => this.call("scene", { ...text, typed, isTerminal, speed: isTerminal ? "Waits are cut, the time shown is real" : this.pace });

  terminal = (title: string, lines: Piece[][], realMs: number): Promise<void> => this.page.evaluate(([html, ms]: [string, number]) => (window as any).strip.terminal(html, ms), [renderToStaticMarkup(
    <CodeBlock className="h-full"><CodeBlockHeader><CodeBlockTitle>{title}</CodeBlockTitle></CodeBlockHeader>
      <CodeBlockContent className="text-lg">{lines.map((line, index) => <span key={index} className="block min-h-lh whitespace-pre">{line.map(({ text, style }, piece) => <span key={piece} className={style}>{text}</span>)}</span>)}</CodeBlockContent>
    </CodeBlock>), realMs]);

  answered = (text: string): Promise<void> => this.call("set", "answered", text);
  signedIn = (name: string | null): Promise<void> => this.call("signedIn", name ? `Signed in: ${name}` : "Nobody is signed in");
  speed = (speed: number): Promise<void> => this.call("set", "speed", this.pace = speed === 1 ? "Film in real time" : `Film at ${speed} times speed, times are real`);
  typed = (text: string): Promise<void> => this.page.evaluate((shown: string) => (window as any).strip.typed(shown), text.length > 170 ? `${text.slice(0, 169)}…` : text);
  start = (action: string): Promise<void> => this.call("start", action.length > 150 ? `${action.slice(0, 149)}…` : action);
  run = (): Promise<void> => this.call("run");

  stop({ startedAt = 0, doneMs, agent, help }: Timing): Promise<void> {
    const use = this.last = this.reefBetween(startedAt - 5, startedAt + doneMs);
    const modelMs = agent?.model ? agent.modelMs : help?.model ? help.modelMs : null;
    return this.call("stop", {
      doneMs, reef: use.requests ? wait(use.reefMs) : "none", model: modelMs === null ? agent ? "scripted" : "none" : wait(modelMs), answered: answeredBy(use, this.about),
      embedding: use.embeddingMs ? wait(use.embeddingMs) : use.apis.some(id => id === "ann" || id === "upsert") && this.embeddedInReef ? "inside Reef" : "none",
    });
  }

  progress = (share: number): Promise<void> => this.call("advance", share);
  rule = (text: string): Promise<void> => this.call("set", "rule", text);
  verdict = (passed: boolean | null, reason: string): Promise<void> => this.call("verdict", passed, reason.length > 160 ? `${reason.slice(0, 159)}…` : reason);

  async card(title: string, lines: string[], ms: number, rows: string[][] = []): Promise<void> {
    const [head, ...body] = rows;
    await this.call("card", renderToStaticMarkup(<>
      <h1 className="text-3xl text-title">{title}</h1>
      {lines.map(line => <p key={line} className="max-w-5xl text-lg">{line}</p>)}
      {head && <Table className="text-base"><TableHeader><TableRow>{head.map((cell, index) => <TableHead key={index}>{cell}</TableHead>)}</TableRow></TableHeader>
        <TableBody>{body.map((row, index) => <TableRow key={index}>{row.map((cell, column) => <TableCell key={column} className="py-1 whitespace-normal">{cell}</TableCell>)}</TableRow>)}</TableBody></Table>}
    </>));
    await this.page.waitForTimeout(ms);
  }

  async tryText(text: SceneText): Promise<string[]> {
    const before = new Set(this.problems);
    await this.scene(text);
    const found = [...this.problems].filter(problem => !before.has(problem));
    for (const problem of found) this.problems.delete(problem);
    return found;
  }
}
