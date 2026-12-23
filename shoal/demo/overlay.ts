/**
 * The strip above the app in a recording. The app runs in a frame below it, so nothing of the app is covered or changed.
 * It is part of the recording only.
 */
import type { Timing } from "./driver";

const height = 120;
const address = "/recording-of-shoal";

const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Shoal</title><style>
  * { box-sizing: border-box; margin: 0 }
  body { background: #fff; color: #111; font: 15px/1.35 system-ui, sans-serif; overflow: hidden }
  header { height: ${height}px; padding: 10px 20px; border-bottom: 1px solid #bbb; display: grid; grid-template-columns: 1fr 470px; gap: 24px; background: #f4f4f4 }
  header > div { min-width: 0 }
  #title { font-size: 14px; color: #555 }
  #ask { font-size: 20px; font-weight: 600; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; margin-top: 2px }
  #outcome { font-size: 14px; color: #333; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 3px }
  #action { font-size: 14px; color: #555; white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
  #clock { font-size: 26px; font-weight: 600; font-variant-numeric: tabular-nums }
  #detail { font-size: 14px; color: #333; font-variant-numeric: tabular-nums }
  #verdict { font-size: 15px; font-weight: 600 }
  #speed { position: absolute; top: 40px; right: 20px; font-size: 14px; color: #555 }
  .correct { color: #0a6b2d } .wrong { color: #b00020 }
  iframe { display: block; border: 0; width: 1440px; height: ${900 - height}px }
  #card { position: fixed; inset: 0; background: #fff; display: none; padding: 40px 110px; flex-direction: column; justify-content: center; gap: 12px }
  #card h1 { font-size: 40px } #card p { font-size: 19px; color: #333 }
  #card table { border-collapse: collapse; font-size: 18px; font-variant-numeric: tabular-nums; margin-top: 12px }
  #card td, #card th { padding: 6px 24px 6px 0; border-bottom: 1px solid #ddd; text-align: left; font-weight: 400 }
  #card th { color: #555 }
</style></head><body>
  <header><div><p id="title"></p><p id="ask"></p><p id="outcome"></p></div>
  <div><p id="action"></p><p id="clock"></p><p id="detail"></p><p id="verdict"></p><p id="speed"></p></div></header>
  <iframe name="app"></iframe><div id="card"></div>
  <script>
    const at = id => document.getElementById(id);
    let started = 0;
    const seconds = ms => ms < 1000 ? Math.round(ms) + " ms" : (ms / 1000).toFixed(2) + " s";
    const tick = () => { if (started) { at("clock").textContent = seconds(performance.now() - started); requestAnimationFrame(tick); } };
    window.strip = {
      scenario({ title, ask, outcome }) { started = 0; at("title").textContent = title; at("ask").textContent = ask; at("outcome").textContent = "Expected: " + outcome; for (const id of ["action", "clock", "detail", "verdict"]) at(id).textContent = ""; at("card").style.display = "none"; },
      start(action) { at("action").textContent = action; at("detail").textContent = "Waiting for the answer"; at("verdict").textContent = ""; at("clock").textContent = seconds(0); },
      speed(text) { at("speed").textContent = text; },
      run() { started = performance.now(); tick(); },
      stop({ firstMs, doneMs, reefMs, requests, agent }) { started = 0; at("clock").textContent = seconds(doneMs); at("detail").textContent = (doneMs - firstMs > 20 ? "first part after " + seconds(firstMs) + ", " : "") + (requests ? "Reef " + seconds(reefMs) + " in " + requests + (requests === 1 ? " request" : " requests") : "no Reef request") + (!agent ? "" : agent.model ? ", model " + seconds(agent.modelMs) : ", scripted agent"); },
      verdict(text, problem) { const node = at("verdict"); node.textContent = "Result: " + text; node.className = problem ? "wrong" : "correct"; if (problem) at("outcome").textContent = "Wrong: " + problem; },
      card(html) { at("card").innerHTML = html; at("card").style.display = "flex"; },
    };
  </script></body></html>`;

/** Shows where the mouse is, because recordings do not contain it. */
function pointer(): void {
  if (window === window.top) return;
  let dot: HTMLElement | undefined;
  addEventListener("mousemove", event => {
    dot ??= document.documentElement.appendChild(Object.assign(document.createElement("div"), { ariaHidden: "true" }));
    dot.style.cssText = `position:fixed;left:${event.clientX - 9}px;top:${event.clientY - 9}px;width:18px;height:18px;border-radius:50%;background:rgb(0 0 0 / .35);pointer-events:none;z-index:99999`;
  }, true);
}

const escape = (text: string) => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;");

export class Overlay {
  private page: any;

  /** `speed` is how much faster than real time the film plays, and the strip always says so. */
  constructor(private readonly speed: number) {}

  /** Opens the strip and returns the frame that the app runs in. */
  async mount(page: any, base: string): Promise<any> {
    this.page = page;
    await page.addInitScript(pointer);
    await page.route(base + address, (route: any) => route.fulfill({ contentType: "text/html", body: html }));
    await page.goto(base + address);
    if (this.speed !== 1) await this.call("speed", `Film plays at ${this.speed} times speed`);
    return page.frame({ name: "app" });
  }

  private call = (name: string, ...values: unknown[]): Promise<void> => this.page.evaluate(([method, args]: [string, unknown[]]) => (window as any).strip[method](...args), [name, values]);

  scenario = (scenario: { title: string; ask: string; outcome: string }) => this.call("scenario", { title: scenario.title, ask: scenario.ask, outcome: scenario.outcome });
  start = (action: string) => void this.call("start", action);
  /** Starts the stopwatch, after the last key or click. */
  run = () => void this.call("run", null);
  stop = ({ firstMs, doneMs, reefMs, reef, agent }: Timing) => void this.call("stop", { firstMs, doneMs, reefMs, requests: reef.length, agent });
  /** `problem` says what was wrong and takes the place of the expected outcome. */
  verdict = (text: string, problem?: string) => this.call("verdict", text, problem ?? "");

  async title(name: string, lines: string[]): Promise<void> {
    await this.call("card", `<h1>${escape(name)}</h1>${lines.map(line => `<p>${escape(line)}</p>`).join("")}`);
    await this.page.waitForTimeout(6_000);
  }

  async chapter(name: string, scenarios: number): Promise<void> {
    await this.call("card", `<h1>${escape(name)}</h1><p>${scenarios} ${scenarios === 1 ? "scenario" : "scenarios"}</p>`);
    await this.page.waitForTimeout(1_600);
  }

  /** A heading, some lines and a table. The first row is the head. */
  async table(title: string, lines: string[], rows: string[][], ms: number): Promise<void> {
    const [head, ...body] = rows.map(row => row.map(escape));
    await this.call("card", `<h1>${escape(title)}</h1>${lines.map(line => `<p>${escape(line)}</p>`).join("")}
      <table><tr>${head!.map(cell => `<th>${cell}</th>`).join("")}</tr>${body.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join("")}</tr>`).join("")}</table>`);
    await this.page.waitForTimeout(ms);
  }
}
