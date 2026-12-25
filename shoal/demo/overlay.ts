/**
 * The strip above the app in a recording. The app runs in a frame below it, so nothing of the app is covered or changed.
 * It is part of the recording only.
 */
import type { Timing } from "./driver";
import type { Column } from "./film";

const height = 158;
const address = "/recording-of-shoal";

const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Shoal</title><style>
  * { box-sizing: border-box; margin: 0 }
  body { background: #fff; color: #111; font: 15px/1.35 system-ui, sans-serif; overflow: hidden }
  header { height: ${height}px; padding: 10px 20px; border-bottom: 1px solid #bbb; display: grid; grid-template-columns: 1fr 560px; gap: 24px; background: #f4f4f4 }
  header > div { min-width: 0 }
  #title { font-size: 14px; color: #555 }
  #title, #remembers { white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
  #remembers { font-size: 15px; color: #333; margin-top: 2px }
  #ask { min-height: 52px; font-size: 20px; font-weight: 600; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; margin-top: 2px }
  #outcome { font-size: 14px; color: #333; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; margin-top: 3px }
  #ask.long { font-size: 16px; line-height: 1.2; -webkit-line-clamp: 3 }
  #ask.typed::before { content: "Types: "; color: #555; font-weight: 400 }
  #action { font-size: 14px; color: #555; white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
  #clock { font-size: 26px; font-weight: 600; font-variant-numeric: tabular-nums }
  #detail { font-size: 14px; color: #333; font-variant-numeric: tabular-nums }
  #helped { font-size: 14px; color: #333 }
  #verdict { font-size: 15px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis }
  #speed { position: absolute; top: 40px; right: 20px; font-size: 14px; color: #555 }
  .correct { color: #0a6b2d } .wrong { color: #b00020 }
  iframe { display: block; border: 0; width: 1440px; height: ${900 - height}px }
  #card { position: fixed; inset: 0; background: #fff; display: none; padding: 40px 110px; flex-direction: column; justify-content: center; gap: 12px }
  #card h1 { font-size: 40px } #card p { font-size: 19px; color: #333 }
  #card table { border-collapse: collapse; font-size: 18px; font-variant-numeric: tabular-nums; margin-top: 12px }
  #card td, #card th { padding: 6px 24px 6px 0; border-bottom: 1px solid #ddd; text-align: left; font-weight: 400 }
  #card th { color: #555 }
  #card .sides { display: grid; grid-template-columns: 1fr 1fr; gap: 40px; margin-top: 12px }
  #card h2 { font-size: 24px } #card .sides p { font-size: 17px } #card .hit { margin-top: 10px; padding: 9px 14px; border: 1px solid #ddd; border-radius: 6px }
  #card .hit p:first-child { font-size: 14px; color: #555 } #card .wanted { border: 2px solid #0a6b2d; background: #eef7f0 }
</style></head><body>
  <header><div><p id="title"></p><p id="remembers"></p><p id="ask"></p><p id="outcome"></p></div>
  <div><p id="action"></p><p id="clock"></p><p id="detail"></p><p id="helped"></p><p id="verdict"></p><p id="speed"></p></div></header>
  <iframe name="app"></iframe><div id="card"></div>
  <script>
    const at = id => document.getElementById(id);
    let started = 0;
    const seconds = ms => ms < 1000 ? Math.round(ms) + " ms" : (ms / 1000).toFixed(2) + " s";
    const tick = () => { if (started) { at("clock").textContent = seconds(performance.now() - started); requestAnimationFrame(tick); } };
    window.strip = {
      scenario({ title, remembers, ask, outcome }) { started = 0; at("title").textContent = title; at("remembers").textContent = remembers ? "Remembers: " + remembers : ""; at("ask").className = remembers ? "typed" : ""; at("ask").textContent = remembers ? "" : ask; at("outcome").textContent = "Expected: " + outcome; for (const id of ["action", "clock", "detail", "helped", "verdict"]) at(id).textContent = ""; at("card").style.display = "none"; },
      start(action) { at("action").textContent = action; at("detail").textContent = "Waiting for the answer"; at("verdict").textContent = ""; at("clock").textContent = seconds(0); },
      typed(text) { const ask = at("ask"); if (!ask.className) return; ask.textContent = text; ask.className = text.length > 110 ? "typed long" : "typed"; },
      speed(text) { at("speed").textContent = text; },
      run() { started = performance.now(); tick(); },
      stop({ firstMs, doneMs, reefMs, embeddingMs, requests, agent, help }) { started = 0; at("clock").textContent = seconds(doneMs); at("detail").textContent = "first part " + seconds(firstMs) + " | " + (requests ? "Reef " + seconds(reefMs - embeddingMs) + " in " + requests + (requests === 1 ? " request" : " requests") : "no Reef request") + (embeddingMs ? " | embedding " + seconds(embeddingMs) : "") + (agent && agent.model || help && help.model ? " | model " + seconds((agent || help).modelMs) : agent ? " | scripted agent" : ""); },
      verdict(text, problem, helped) { at("helped").textContent = helped; const node = at("verdict"); node.textContent = "Result: " + text; node.className = problem ? "wrong" : "correct"; if (problem) at("outcome").textContent = "Wrong: " + problem; },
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

  /** `speed` is how much faster than real time the film plays. The strip always says so, and which chat model answers. */
  constructor(private readonly speed: number, private readonly chatModel: string | null = null) {}

  /** Opens the strip and returns the frame that the app runs in. */
  async mount(page: any, base: string): Promise<any> {
    this.page = page;
    await page.addInitScript(pointer);
    await page.route(base + address, (route: any) => route.fulfill({ contentType: "text/html", body: html }));
    await page.goto(base + address);
    const notes = [this.chatModel && `Chat model ${this.chatModel}`, this.speed !== 1 && `film at ${this.speed} times speed`].filter(Boolean);
    if (notes.length) await this.call("speed", notes.join(" | "));
    return page.frame({ name: "app" });
  }

  private call = (name: string, ...values: unknown[]): Promise<void> => this.page.evaluate(([method, args]: [string, unknown[]]) => (window as any).strip[method](...args), [name, values]);

  scenario = (scenario: { title: string; remembers?: string; ask: string; outcome: string }) => this.call("scenario", { title: scenario.title, remembers: scenario.remembers ?? "", ask: scenario.ask, outcome: scenario.outcome });
  /** What stands in the text field, letter by letter. */
  typed = (text: string) => this.call("typed", text);
  start = (action: string) => void this.call("start", action);
  /** Starts the stopwatch, after the last key or click. */
  run = () => void this.call("run", null);
  stop = ({ firstMs, doneMs, reefMs, reef, agent, help }: Timing) => void this.call("stop", { firstMs, doneMs, reefMs, embeddingMs: reef.reduce((sum, call) => sum + (call.embeddingMs ?? 0), 0), requests: reef.length, agent, help });
  /** `problem` says what was wrong and takes the place of the expected outcome. */
  verdict = (text: string, problem?: string, helped = "") => this.call("verdict", text, problem ?? "", helped);

  async title(name: string, lines: string[]): Promise<void> {
    await this.call("card", `<h1>${escape(name)}</h1>${lines.map(line => `<p>${escape(line)}</p>`).join("")}`);
    await this.page.waitForTimeout(8_000);
  }

  async chapter(name: string, scenarios: number): Promise<void> {
    await this.call("card", `<h1>${escape(name)}</h1><p>${scenarios} ${scenarios === 1 ? "example" : "examples"}</p>`);
    await this.page.waitForTimeout(1_600);
  }

  /** The same text in two searches, next to each other. */
  async sides(text: string, columns: Column[], ms: number): Promise<void> {
    const hit = ({ head, text, wanted }: Column["rows"][number]) => `<div class="hit${wanted ? " wanted" : ""}"><p>${escape(head)}${wanted ? ". This is the one" : ""}</p><p>${escape(text.length > 150 ? `${text.slice(0, 149)}…` : text)}</p></div>`;
    await this.call("card", `<p>The same text, searched twice</p><h1 style="font-size:28px">"${escape(text)}"</h1>
      <div class="sides">${columns.map(({ title, note, rows }) => `<div><h2>${escape(title)}</h2><p>${escape(note)}</p>${rows.map(hit).join("")}</div>`).join("")}</div>`);
    await this.page.waitForTimeout(ms);
  }

  /** A heading, some lines and a table. The first row is the head. */
  async table(title: string, lines: string[], rows: string[][], ms: number): Promise<void> {
    const [head, ...body] = rows.map(row => row.map(escape));
    await this.call("card", `<h1>${escape(title)}</h1>${lines.map(line => `<p>${escape(line)}</p>`).join("")}
      <table><tr>${head!.map(cell => `<th>${cell}</th>`).join("")}</tr>${body.map(row => `<tr>${row.map(cell => `<td>${cell}</td>`).join("")}</tr>`).join("")}</table>`);
    await this.page.waitForTimeout(ms);
  }
}
