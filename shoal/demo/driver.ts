/** Works Shoal's interface the way a person does and times what that person waits for. */
import type { AgentAnswer, IndexStatus, ReefCall, SearchHelp, SearchResponse, SearchScope, SignInOptions } from "../apps/web/lib/contract";
import { signIn } from "../scripts/sign-in.mjs";

/** Playwright is installed globally and has no types here. */
type Page = any;
type Frame = any;
type Locator = any;

/** What a recording shows around the app. overlay.ts and film2/strip.tsx have one each. */
export interface Surround {
  /** Opens the page that surrounds the app and returns the frame that the app runs in. */
  mount(page: any, base: string): Promise<any>;
  typed(text: string): Promise<void>; start(action: string): unknown; run(): unknown; stop(timing: Timing): unknown;
  /** Who is signed in now, null for nobody. */
  signedIn?(name: string | null): Promise<void>;
}

/** One wait: from the last key or click until the first and the last piece of the answer were on screen. */
export interface Timing {
  action: string; firstMs: number; doneMs: number; reefMs: number; reef: ReefCall[];
  /** The last key or click, in milliseconds since 1970. */
  startedAt?: number;
  /** Only for help on the search page: which model wrote which searches. */
  help?: { model: string | null; modelMs: number; searches: string[] };
  /** Only for answers of the agent. The model is null when the scripted agent answered. */
  agent?: { model: string | null; modelMs: number; modelCalls: number; failedCalls: number; inputTokens?: number; outputTokens?: number; /** It says itself that it is not sure. */ unsure?: boolean };
}

export interface Hit { id: string; href: string; text: string }
export interface Results { hits: Hit[]; status: string; total: number | null; failed: string | null; response: SearchResponse }
export interface Answer { text: string; answer: AgentAnswer; onScreen: string }

export interface SearchOptions {
  scope?: SearchScope; mode?: "Hybrid" | "Text" | "Semantic"; sort?: "Most relevant" | "Relevant, recent first" | "Relevant, decisions first" | "Newest first" | "Oldest first";
  channels?: string[]; authors?: string[]; kinds?: string[]; year?: string; from?: string; to?: string;
  /** Sets the filters before typing, like somebody who is sure about them. */
  filtersFirst?: boolean;
}

const scopeTabs: Record<SearchScope, string> = { messages: "Messages", threads: "Threads", memory: "Memory", documents: "Documents" };

/** Runs in every page before the app: remembers when the person last did something and which requests are under way. */
function instrument(): void {
  const demo = { actedAt: 0, drawnAt: 0, requests: [] as { path: string; body: string; startedAt: number; endedAt: number | null }[] };
  Object.assign(window, { shoalDemo: demo });
  for (const type of ["input", "click", "keydown", "change"]) addEventListener(type, () => { demo.actedAt = performance.now(); }, true);
  new MutationObserver(() => { demo.drawnAt = performance.now(); }).observe(document, { subtree: true, childList: true, characterData: true });
  const send = window.fetch;
  window.fetch = async (input, init) => {
    const request = { path: String(input instanceof Request ? input.url : input), body: typeof init?.body === "string" ? init.body : "", startedAt: performance.now(), endedAt: null as number | null };
    demo.requests.push(request);
    try {
      return await send(input, init);
    } finally {
      request.endedAt = performance.now();
    }
  };
}

const reefTime = (calls: ReefCall[]) => calls.reduce((sum, call) => sum + (call.serverMs ?? call.clientMs), 0);

const headers = new Map<string, Promise<{ Cookie: string }>>();

/** Asks the app without a browser, as one person. */
export async function askAs<T>(base: string, viewerId: string, route: string, body: object): Promise<T> {
  const key = `${base} ${viewerId}`;
  if (!headers.has(key)) headers.set(key, signIn(base, viewerId).then(session => session.headers));
  const response = await fetch(base + route, { method: "POST", headers: { "Content-Type": "application/json", ...await headers.get(key)! }, body: JSON.stringify(body) });
  if (!response.ok) throw new Error(`${route} answered ${response.status}: ${(await response.text()).slice(0, 200)}`);
  return await response.json() as T;
}

export class Shoal {
  timings: Timing[] = [];
  private readonly answers: { path: string; sent: string; body: Promise<string> }[] = [];

  /** Who is signed in in the browser. */
  private viewer = "";

  private constructor(readonly page: Page, private readonly frame: Frame, readonly base: string, private readonly overlay: Surround | null, private readonly onSignInPage: boolean) {}

  /** `onSignInPage` signs people in and out with the pages of the app. Otherwise a script does it, which is faster. */
  static async open(page: Page, base: string, overlay: Surround | null, { onSignInPage = false } = {}): Promise<Shoal> {
    await page.addInitScript(instrument);
    const frame = overlay ? await overlay.mount(page, base) : page.mainFrame();
    const shoal = new Shoal(page, frame, base, overlay, onSignInPage);
    page.on("response", (response: any) => {
      const path = new URL(response.url()).pathname;
      if (!path.startsWith("/api/")) return;
      shoal.answers.push({ path, sent: response.request().postData() ?? "", body: response.text().catch(() => "") });
    });
    if (onSignInPage) await frame.goto(`${base}/sign-in`);
    else await shoal.enter();
    return shoal;
  }

  begin(): void {
    this.timings = [];
    this.answers.length = 0;
  }

  // --- Moving around ---

  by = (role: string, options?: object): Locator => this.frame.getByRole(role, options);
  text = (text: string | RegExp): Locator => this.frame.getByText(text);
  locator = (selector: string): Locator => this.frame.locator(selector);
  visible = (locator: Locator, timeout = 15_000): Promise<void> => locator.first().waitFor({ state: "visible", timeout });
  /** Time for whoever watches a recording. Does nothing in a normal run. */
  look = async (ms = 1_200): Promise<void> => { if (this.overlay) await this.page.waitForTimeout(ms); };

  async click(locator: Locator): Promise<void> {
    if (this.overlay) {
      await locator.first().hover();
      await this.page.waitForTimeout(250);
    }
    await locator.first().click();
  }

  async type(locator: Locator, text: string): Promise<void> {
    // Long texts are pasted, as a person would.
    if (this.overlay && text.length < 200) {
      await locator.fill("");
      for (let end = 1; end <= text.length; end++) {
        await locator.pressSequentially(text[end - 1]);
        // Not awaited, so that it does not slow the typing down. The app searches when somebody pauses.
        void this.overlay.typed(text.slice(0, end));
        await this.page.waitForTimeout(24);
      }
    } else {
      await locator.fill(text);
      await this.overlay?.typed(text);
    }
  }

  async viewAs(name: string): Promise<void> {
    if (await this.by("dialog").count()) await this.closeQuickSearch();
    if (this.viewer !== name) await this.enter(name);
  }

  /** Signs out with the menu of the account. */
  async signOut(): Promise<void> {
    await this.click(this.by("button", { name: /^Signed in as / }));
    await this.click(this.by("menuitem", { name: "Sign out" }));
    // The strip says so as soon as the page changes, not only when the form is there.
    await this.frame.waitForURL("**/sign-in**", { waitUntil: "commit" });
    this.viewer = "";
    await this.overlay?.signedIn?.(null);
    await this.visible(this.by("button", { name: "Sign in" }));
  }

  /** Fills in the sign-in page. A wrong passphrase leaves the person there. */
  async fillSignIn(name: string, passphrase: string): Promise<void> {
    await this.by("combobox", { name: "Person" }).selectOption({ label: name });
    await this.look(400);
    // It is not shown in the strip, as the page does not show it either.
    await this.locator("#passphrase").fill("");
    await this.locator("#passphrase").pressSequentially(passphrase, { delay: this.overlay ? 40 : 0 });
    await this.click(this.by("button", { name: "Sign in" }));
  }

  private async enterOnPage(name: string): Promise<void> {
    if (this.viewer) await this.signOut();
    await this.fillSignIn(name, process.env.SHOAL_PASSPHRASE ?? "shoal-sample");
    await this.arrived(name);
  }

  /** Waits until the app itself says who is signed in. */
  async arrived(name: string): Promise<void> {
    await this.visible(this.by("button", { name: `Signed in as ${name}. Account` }));
    await this.frame.waitForURL("**/c/*");
    this.viewer = name;
    await this.overlay?.signedIn?.(name);
  }

  /** The name in the app, not the one that this class remembers. Null on the sign-in page. */
  async shownViewer(): Promise<string | null> {
    const account = this.by("button", { name: /^Signed in as / });
    if (!await account.count()) return null;
    return (await account.first().getAttribute("aria-label")).match(/^Signed in as (.+)\. Account$/)?.[1] ?? null;
  }

  /** Signs in as this person, or as the first one there is, and opens the app. */
  private async enter(name?: string): Promise<void> {
    if (this.onSignInPage && name) return this.enterOnPage(name);
    const { people } = await fetch(`${this.base}/api/session`).then(response => response.json()) as SignInOptions;
    const session = await signIn(this.base, name ?? people[0]!.id);
    await this.page.context().addCookies([session.cookie]);
    this.viewer = session.viewer.name;
    await this.frame.goto(this.base);
    await this.frame.waitForURL("**/c/*");
  }

  openPage = (name: "Search" | "Memory" | "Agent" | "Index"): Promise<void> => this.click(this.by("navigation", { name: "Workspace" }).getByRole("link", { name, exact: true }));

  async openChannel(name: string): Promise<void> {
    await this.click(this.by("navigation", { name: "Channels" }).getByRole("link", { name: new RegExp(`(^|\\s|#)${name}\\b`) }));
    await this.visible(this.by("textbox", { name: new RegExp(`^Message .*${name}`) }));
    await this.visible(this.by("article"));
  }

  /** Follows a link by address, for example one that somebody shared. */
  async visit(path: string): Promise<void> {
    await this.frame.goto(this.base + path);
  }

  address = (): string => this.frame.url().slice(this.base.length);

  // --- Timing ---

  /**
   * Does `act`, then waits until every request it caused to `path` was answered and drawn. `shown` can demand more of the page,
   * `begun` tells when the first part of an answer is there. Without `shown` it waits until the page stops changing.
   */
  private async timed(action: string, path: string, act: () => Promise<void>, { shown = "settled", begun, timeout = 90_000, sent = "" }: { shown?: string; begun?: string; timeout?: number; sent?: string } = {}): Promise<Timing> {
    this.overlay?.start(action);
    await this.frame.evaluate("window.shoalDemo.actedAt = Infinity");
    await act();
    this.overlay?.run();
    const wait = (condition: string) => this.frame.waitForFunction(`(() => {
      const { actedAt, drawnAt, requests } = window.shoalDemo;
      const mine = requests.filter(request => request.path.split('?')[0].endsWith(${JSON.stringify(path)}) && request.startedAt >= actedAt && request.body.includes(${JSON.stringify(sent)}));
      const answered = mine.length > 0 && mine.every(request => request.endedAt !== null);
      const settledAt = Math.max(drawnAt, ...mine.map(request => request.endedAt ?? Infinity));
      const settled = performance.now() - settledAt > 120;
      return (${condition}) ? (${condition === "answered && (settled)" ? "settledAt" : "performance.now()"}) - actedAt : null;
    })()`, null, { polling: "raf", timeout }).then((handle: any) => handle.jsonValue()) as Promise<number>;
    const first = wait(`answered && (${begun ?? shown})`);
    const done = wait(`answered && (${shown})`);
    const [firstMs, doneMs] = await Promise.all([first, done]);
    const startedAt = await this.frame.evaluate("performance.timeOrigin + window.shoalDemo.actedAt") as number;
    const timing: Timing = { action, firstMs, doneMs, startedAt, reefMs: 0, reef: [] };
    this.timings.push(timing);
    return timing;
  }

  /** Any other request of the app: does `act`, waits for the answer of `path` (or its end) and returns it. */
  async step<T>(action: string, path: string, act: () => Promise<void>, options: { shown?: string; timeout?: number; sent?: string } = {}): Promise<T> {
    const timing = await this.timed(action, path, act, options);
    const body = await this.answers.findLast(answer => answer.path.endsWith(path) && answer.sent.includes(options.sent ?? ""))?.body ?? "";
    let answer: T & { reef?: ReefCall[] };
    try { answer = JSON.parse(body); } catch { answer = body as T & { reef?: ReefCall[] }; }
    this.finish(timing, Array.isArray(answer?.reef) ? answer.reef : []);
    return answer;
  }

  private async lastAnswer(path: string, sent = ""): Promise<string> {
    const found = this.answers.findLast(answer => answer.path === path && answer.sent.includes(sent));
    if (!found) throw new Error(`The browser made no request to ${path}.`);
    return found.body;
  }

  private finish(timing: Timing, reef: ReefCall[] = []): void {
    timing.reef = reef;
    timing.reefMs = reefTime(reef);
    this.overlay?.stop(timing);
  }

  // --- Search page ---

  private readonly searchDrawn = `(() => {
    const status = document.querySelector('section[aria-label="Results"] p[role=status]')?.textContent ?? '';
    return / in /.test(status) || (status !== 'Searching…' && document.querySelector('[aria-label="Result list"] [role=alert]') !== null);
  })()`;

  async searched(action: string, act: () => Promise<void>, sent = ""): Promise<Results> {
    const timing = await this.timed(action, "/api/search", act, { shown: this.searchDrawn, sent });
    const response = JSON.parse(await this.lastAnswer("/api/search", sent)) as SearchResponse;
    this.finish(timing, response.reef);
    return this.results(response);
  }

  private async results(response: SearchResponse): Promise<Results> {
    const status: string = await this.by("region", { name: "Results" }).getByRole("status").first().innerText();
    const alert = this.by("region", { name: "Result list" }).getByRole("alert");
    const failed = await alert.count() ? await alert.first().innerText() : null;
    const total = status.match(/^([\d,.]+) results? in/)?.[1];
    return { hits: await this.hits(), status, total: total ? Number(total.replace(/\D/g, "")) : null, failed, response };
  }

  /** The results themselves, without what the page adds as help. */
  hits = (): Promise<Hit[]> => this.linksIn(this.by("region", { name: "Result list" }), 'section[aria-label="Search help"] a');

  private linksIn(region: Locator, except = ""): Promise<Hit[]> {
    return region.getByRole("link").evaluateAll((links: HTMLAnchorElement[], except: string) => links.filter(link => !except || !link.matches(except)).map(link => {
      const url = new URL(link.href);
      const [, , place] = url.pathname.split("/");
      const id = url.searchParams.get("m") ?? url.searchParams.get("document") ?? url.searchParams.get("record") ?? place ?? "";
      return { id, href: url.pathname + url.search, text: link.innerText };
    }), except);
  }

  /** Opens an empty search, sets the options one by one as a person would, and types the query last. */
  async search(query: string, options: SearchOptions = {}): Promise<Results> {
    let results = await this.emptySearch();
    // A search field drops line breaks when somebody pastes.
    const typed = query.replace(/\n/g, "").trim();
    const { scope = "messages", mode, sort } = options;
    if (scope !== "messages") results = await this.searched(`Switch to ${scopeTabs[scope]}`, () => this.click(this.by("tab", { name: scopeTabs[scope] })));
    if (mode && mode !== "Hybrid") results = await this.searched(`Match by ${mode.toLowerCase()}`, () => this.click(this.by("button", { name: mode, exact: true })));
    const filter = async () => {
      if (options.year) results = await this.choose("Year", options.year);
      for (const name of options.channels ?? []) results = await this.choose("Channel", name);
      for (const name of options.authors ?? []) results = await this.choose("Author", name);
      for (const name of options.kinds ?? []) results = await this.choose(scope === "threads" ? "Status" : "Kind", name);
    };
    if (options.filtersFirst) await filter();
    if (query) results = await this.retype(typed);
    // Choices usually follow the query, because the list of channels and people shows what the query found.
    if (!options.filtersFirst) await filter();
    const day = (name: string) => this.by("complementary", { name: "Filters" }).locator("label").filter({ hasText: new RegExp(`^${name}$`) }).locator("input");
    if (options.from) results = await this.searched(`From ${options.from}`, () => day("From").fill(options.from));
    if (options.to) results = await this.searched(`To ${options.to}`, () => day("To").fill(options.to));
    if (sort && sort !== "Most relevant") results = await this.searched(sort, () => this.by("combobox", { name: "Sort results" }).selectOption({ label: sort }));
    return results;
  }

  /** Replaces the text in the search box and leaves everything else as it is. */
  retype(text: string): Promise<Results> {
    return this.searched(`Search for "${text.length > 70 ? `${text.slice(0, 69)}…` : text}"`, () => this.type(this.by("searchbox"), text), JSON.stringify(text).slice(1, -1));
  }

  /** What the page adds to the results by itself, once it has arrived. Empty when the page adds nothing. */
  async help(): Promise<{ hits: Hit[]; text: string }> {
    const region = this.by("region", { name: "Search help" });
    if (!await region.count()) return { hits: [], text: "" };
    // The wait began with the last search. Help is on screen after its first part, and complete when nothing is loading.
    const started = performance.now();
    const { doneMs: before = 0, startedAt } = this.timings.at(-1) ?? {};
    const state = (condition: string) => this.frame.waitForFunction(`(() => { const help = document.querySelector('section[aria-label="Search help"]'); return !help || ${condition}; })()`, null, { polling: "raf", timeout: 60_000 }).then(() => performance.now() - started);
    const [firstMs, doneMs] = await Promise.all([state("!help.querySelector('[data-slot=skeleton]')"), state("help.getAttribute('aria-busy') === 'false'")]);
    const parts = await Promise.all(this.answers.filter(answer => answer.path === "/api/search/help").map(answer => answer.body));
    const last = parts.map(part => { try { return JSON.parse(part) as SearchHelp; } catch { return null; } }).findLast(part => part?.reef);
    this.timings.push({ action: "Search help", firstMs: before + firstMs, doneMs: before + doneMs, startedAt, reefMs: reefTime(last?.reef ?? []), reef: last?.reef ?? [], help: { model: last?.model ?? null, modelMs: last?.modelMs ?? 0, searches: last?.searches.map(({ query }) => query) ?? [] } });
    this.overlay?.stop(this.timings.at(-1)!);
    if (!await region.count()) return { hits: [], text: "" };
    return { hits: await this.linksIn(region), text: await region.innerText() };
  }

  /** Follows the page's offer to ask the agent the same thing. Null when there is no such offer. */
  async handOver(): Promise<Answer | null> {
    const offer = this.by("button", { name: "Ask the agent" });
    if (!await offer.count()) return null;
    return this.answered("Hand the search to the agent", () => this.click(offer), 0, 0);
  }

  /**
   * What the page itself says about an empty result: its status line, the empty state and the heading of the help, each on its own.
   * No text of a result is among them. `offered` is what the page adds as what may be meant.
   */
  async notices(): Promise<{ notices: string[]; offered: Hit[] }> {
    const dialog = this.by("dialog");
    if (await dialog.count()) return { notices: [await dialog.locator("p[role=status]").textContent() ?? ""], offered: [] };
    const { hits } = await this.help();
    const heading = this.by("region", { name: "Search help" }).getByRole("heading");
    const empty = this.locator('[aria-label="Result list"] [data-slot=empty]');
    return { notices: [await this.by("region", { name: "Results" }).getByRole("status").first().innerText(), ...await empty.allInnerTexts(), ...await heading.allInnerTexts()], offered: hits };
  }

  /** The search page without a query or filters. Loading it is not timed as part of the scenario. */
  private async emptySearch(): Promise<Results> {
    await this.openPage("Search");
    await this.frame.waitForURL((url: URL) => url.pathname === "/search" && !url.search);
    await this.frame.waitForFunction(this.searchDrawn, null, { polling: "raf", timeout: 90_000 });
    return this.results(JSON.parse(await this.lastAnswer("/api/search").catch(() => "{}")) as SearchResponse);
  }

  /** Ticks or clears a value in the filter list, opening the long list when needed. */
  async choose(group: string, value: string): Promise<Results> {
    const field = this.by("complementary", { name: "Filters" }).getByRole("group", { name: group });
    const option = field.locator("label").filter({ has: this.frame.getByText(value, { exact: true }) });
    const more = field.getByRole("button", { name: /^Show \d+ more/ });
    if (!await option.count() && await more.count()) await this.click(more);
    if (!await option.count()) throw new Error(`The filter "${group}" does not offer "${value}".`);
    return this.searched(`${group}: ${value}`, () => this.click(option));
  }

  /** The counts next to the values of one filter, with the long list opened. */
  async counts(group: string): Promise<Map<string, number>> {
    const field = this.by("complementary", { name: "Filters" }).getByRole("group", { name: group });
    const more = field.getByRole("button", { name: /^Show \d+ more/ });
    if (await more.count()) await more.click();
    const labels: string[] = await field.locator("label").allInnerTexts();
    return new Map(labels.map(label => label.split("\n").map(part => part.trim()).filter(Boolean)).map(([name, count]) => [name!, Number((count ?? "").replace(/\D/g, ""))]));
  }

  async clearFilters(): Promise<Results> {
    return this.searched("Clear all filters", () => this.click(this.by("complementary", { name: "Filters" }).getByRole("button", { name: "Clear all" })));
  }

  /** Loads further pages of results. Returns every hit on the page. */
  async showMore(times: number): Promise<Hit[]> {
    for (let page = 0; page < times; page++) {
      const before = (await this.hits()).length;
      const timing = await this.timed(`Show more results, page ${page + 2}`, "/api/search", () => this.click(this.by("button", { name: "Show more results" })),
        { shown: `document.querySelectorAll('[aria-label="Result list"] a:not([aria-label="Search help"] a)').length > ${before} || document.querySelector('[aria-label="Result list"] [role=alert]') !== null` });
      this.finish(timing, (JSON.parse(await this.lastAnswer("/api/search")) as SearchResponse).reef);
    }
    return this.hits();
  }

  /** Opens a hit and waits until its source is on screen. */
  async openHit(hit: Hit): Promise<void> {
    await this.click(this.by("region", { name: "Result list" }).locator(`a[href="${hit.href}"]`));
    await this.frame.waitForURL((url: URL) => url.pathname !== "/search");
  }

  // --- Channels, threads and documents ---

  /** The message a link pointed at, as shown in its channel or thread. */
  async markedMessage(): Promise<string> {
    const marked = this.locator("article[aria-current=true]");
    await this.visible(marked);
    // The visible text is empty for a moment while the list scrolls there.
    return (await marked.allTextContents() as string[]).join("\n");
  }

  inView = (locator: Locator): Promise<boolean> => locator.first().evaluate((element: Element) => {
    const { top, bottom } = element.getBoundingClientRect();
    return top < innerHeight && bottom > 0;
  });

  /** The passage of a document that a link pointed at. */
  async markedPassage(): Promise<{ title: string; passage: string; inView: boolean }> {
    const pane = this.by("complementary", { name: "Document" });
    await this.visible(pane.getByRole("heading", { level: 3 }));
    const title = await pane.getByRole("heading", { level: 3 }).first().innerText();
    const passage = pane.locator("[aria-current=true]");
    if (!await passage.count()) return { title, passage: "", inView: false };
    return { title, passage: await passage.first().innerText(), inView: await this.inView(passage) };
  }

  /** Posts in the open channel. */
  async post(text: string): Promise<string> {
    const timing = await this.timed("Post and index a message", "/messages", async () => {
      await this.type(this.by("textbox", { name: /^Message / }), text);
      await this.page.keyboard.press("Enter");
    }, { shown: "/^(Posted|Message not sent)/.test([...document.querySelectorAll('form [role=status], form p[role=status]')].at(-1)?.textContent ?? '')", sent: "text" });
    const body = JSON.parse(await this.answers.findLast(answer => answer.path.endsWith("/messages") && answer.sent)!.body) as { reef?: ReefCall[] };
    this.finish(timing, body.reef);
    return this.locator("form p[role=status]").last().innerText();
  }

  // --- Quick search ---

  async quickSearch(text: string): Promise<{ items: string[]; response: SearchResponse }> {
    await this.frame.evaluate("window.focus()");
    await this.page.keyboard.press("Control+k");
    const input = this.by("combobox", { name: /Quick search/ }).or(this.frame.getByPlaceholder("Search messages and channels"));
    await this.visible(input);
    const timing = await this.timed(`Quick search for "${text}"`, "/api/search", () => this.type(input.first(), text), { sent: JSON.stringify(text), shown: "!/Searching/.test(document.querySelector('[role=dialog] p[role=status]')?.textContent ?? '')" });
    const response = JSON.parse(await this.lastAnswer("/api/search", JSON.stringify(text))) as SearchResponse;
    this.finish(timing, response.reef);
    return { items: await this.by("dialog").getByRole("option").allInnerTexts(), response };
  }

  closeQuickSearch = (): Promise<void> => this.page.keyboard.press("Escape").then(() => this.by("dialog").waitFor({ state: "detached" }));

  /** Goes from the quick search to the search page with the same text. */
  async openAllResults(): Promise<Results> {
    return this.searched("See all results", () => this.click(this.by("dialog").getByRole("option", { name: /^See all results/ })));
  }

  // --- Memory ---

  /** Changes something on the memory page and returns the rows that are then listed. */
  async memory(action: string, act: () => Promise<void>): Promise<{ rows: string[]; status: string }> {
    const timing = await this.timed(action, "/api/memory", act);
    this.finish(timing, (JSON.parse(await this.lastAnswer("/api/memory")) as { reef: ReefCall[] }).reef);
    return this.memoryRows();
  }

  async memoryRows(): Promise<{ rows: string[]; status: string }> {
    const rows: string[] = await this.by("table").getByRole("row").allInnerTexts().catch(() => []);
    return { rows: rows.slice(1), status: await this.locator("p[role=status]").first().innerText() };
  }

  async openMemory(): Promise<void> {
    // The page keeps its filters while it is open, so leave it first.
    if (this.address().startsWith("/memory")) await this.openPage("Search");
    await this.openPage("Memory");
    await this.visible(this.by("table").getByRole("row").nth(1));
  }

  searchMemory = (query: string) => this.memory(`Search memory for "${query}"`, () => this.type(this.by("textbox", { name: "Search memory" }), query));

  // --- Agent ---

  /** Asks in a new conversation, or continues the one on screen. */
  async ask(question: string, { followUp = false } = {}): Promise<Answer> {
    if (!followUp) {
      await this.openPage("Agent");
      const restart = this.by("button", { name: "New conversation" });
      await this.visible(this.by("textbox", { name: "Ask the agent" }));
      if (await restart.count()) await this.click(restart);
      await this.locator('[aria-label="Conversation with the agent"] [data-slot=message]').first().waitFor({ state: "detached" });
    }
    return this.askHere(question);
  }

  /** Asks in whichever conversation is open, for example next to a channel. */
  async askHere(question: string): Promise<Answer> {
    const answered = await this.text(/^Answered in/).count();
    const turns = await this.locator('[aria-label="Conversation with the agent"] [data-slot=message]').count();
    return this.answered(`Ask: ${question}`, async () => {
      await this.type(this.by("textbox", { name: "Ask the agent" }), question);
      await this.page.keyboard.press("Enter");
    }, answered, turns);
  }

  /** Waits for the next answer of the agent when `answered` answers and `turns` messages are on screen already. */
  private async answered(action: string, act: () => Promise<void>, answered: number, turns: number): Promise<Answer> {
    const turn = `[...document.querySelectorAll('[aria-label="Conversation with the agent"] [data-slot=message]')].slice(${turns + 1})`;
    const timing = await this.timed(action, "/api/agent/stream", act, {
      shown: `[...document.querySelectorAll('p')].filter(p => p.textContent.startsWith('Answered in')).length > ${answered} || document.querySelector('[role=alert]') !== null`,
      begun: `${turn}.some(element => element.textContent.trim().length > 0)`, timeout: 180_000,
    });
    const stream = await this.lastAnswer("/api/agent/stream");
    const line = stream.split("\n").findLast(entry => entry.includes('"type":"data-answer"'));
    if (!line) throw new Error(`The agent gave no answer: ${stream.slice(-300)}`);
    const answer = (JSON.parse(line.slice(line.indexOf("{"))) as { data: AgentAnswer }).data;
    timing.agent = {
      model: answer.mode === "live" ? answer.model : null, modelMs: answer.timing.modelMs,
      modelCalls: answer.modelCalls.length, failedCalls: answer.modelCalls.filter(call => call.error).length,
      inputTokens: answer.modelCalls.reduce((sum, call) => sum + (call.inputTokens ?? 0), 0), outputTokens: answer.modelCalls.reduce((sum, call) => sum + (call.outputTokens ?? 0), 0),
      unsure: /^I found nothing close enough to be sure/.test(answer.answer),
    };
    this.finish(timing, answer.steps.flatMap(step => step.reef));
    const onScreen: string = await this.by("region", { name: "Conversation with the agent" }).or(this.locator('[aria-label="Conversation with the agent"]')).first().innerText();
    return { text: answer.answer, answer, onScreen };
  }

  async openSource(n: number): Promise<void> {
    await this.click(this.by("region", { name: "Sources" }).last().getByRole("listitem").nth(n - 1).getByRole("link"));
    await this.frame.waitForURL((url: URL) => url.pathname !== "/agent");
  }

  // --- Index page ---

  async indexStatus(): Promise<{ status: IndexStatus; onScreen: string }> {
    const timing = await this.timed("Open the index page", "/api/index/status", () => this.openPage("Index"), { shown: "document.querySelector('[aria-label=\"Index status\"] table') !== null" });
    this.finish(timing);
    return { status: JSON.parse(await this.lastAnswer("/api/index/status")) as IndexStatus, onScreen: await this.by("region", { name: "Index status" }).innerText() };
  }

  /** Every request of the app since the scenario began, with its answer. */
  received = (): Promise<{ path: string; sent: string; body: string }[]> => Promise.all(this.answers.map(async ({ path, sent, body }) => ({ path, sent, body: await body })));

  /** Everything the server sent to the browser since the scenario began, to look for leaks. */
  async everythingReceived(): Promise<string> {
    return (await Promise.all(this.answers.map(answer => answer.body))).join("\n");
  }
}
