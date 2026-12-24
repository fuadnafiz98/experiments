/**
 * Opens every screen with fixture data, in light and dark and at desktop and phone size, and fails on missing
 * elements, sideways scrolling, layout shift, unnamed buttons or console errors.
 *
 *   NEXT_PUBLIC_SHOAL_FIXTURES=1 npx next dev --hostname 127.0.0.1 --port 3102      in one terminal
 *   node scripts/ui-check.mjs                                  in another
 *
 * SHOAL_UI_URL changes the address and SHOAL_UI_SHOTS the screenshot folder. Playwright must be installed globally.
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import path from "node:path";

const base = process.env.SHOAL_UI_URL ?? "http://127.0.0.1:3102";
const shots = process.env.SHOAL_UI_SHOTS ?? path.join(tmpdir(), "shoal-ui-shots");
const globalModules = execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim();
const { chromium } = createRequire(path.join(globalModules, "/"))("playwright");

const sizes = { desktop: { width: 1280, height: 800 }, phone: { width: 390, height: 844 } };
const isPhone = (page) => page.viewportSize().width < 768;

const visible = (locator) => locator.first().waitFor({ state: "visible", timeout: 15_000 });
const textbox = (page, name) => page.getByRole("textbox", { name });

/** Checks that run in every theme and size. Each one leaves the page in the state that is photographed. */
const screens = {
  async channel(page) {
    await page.goto(`${base}/`);
    await page.waitForURL("**/c/c1");
    await page.goto(`${base}/c/c2`);
    await visible(page.getByText("Exports now run on the new queue."));
    await visible(page.getByText("Solution", { exact: true }));
    await visible(page.getByRole("button", { name: "Open shared document: Job queue migration plan" }));
    await visible(textbox(page, "Message #engineering"));
  },
  async "linked-reply"(page) {
    await page.goto(`${base}/t/m1`);
    await page.waitForURL("**/c/c2?m=m1&thread=m1");
    await page.goto(`${base}/c/c2?m=m5&thread=m1`);
    const pane = isPhone(page) ? page.getByRole("dialog", { name: "Thread" }) : page.getByRole("complementary", { name: "Thread" });
    await visible(pane.getByText("we move background jobs to the Postgres queue"));
    await visible(pane.getByText("4 replies"));
    assert.match(await pane.locator("article[aria-current=true]").innerText(), /Decision: we move/);
  },
  async document(page) {
    await page.goto(`${base}/c/c2?document=d1`);
    await visible(page.getByRole("heading", { name: "Rollback" }));
  },
  async search(page) {
    await page.goto(`${base}/search`);
    await page.getByRole("searchbox").fill("export queue");
    await visible(page.locator("mark"));
    await page.waitForURL("**/search?q=export+queue");
    if (!isPhone(page)) {
      await visible(page.getByRole("complementary", { name: "How Reef answered" }).getByText("shoal-messages-2026"));
      await page.getByRole("checkbox", { name: /Tomas Lind/ }).click();
      await page.waitForURL("**author=p2**");
      await page.getByRole("button", { name: "Clear all" }).click();
      await page.waitForURL((url) => !url.search.includes("author"));
    }
    await page.getByRole("button", { name: "Semantic" }).click();
    await page.waitForURL("**mode=semantic**");
    await visible(page.locator("mark"));
  },
  async "search-documents"(page) {
    await page.goto(`${base}/search?q=job+queue`);
    await page.getByRole("tab", { name: "Documents" }).click();
    await visible(page.getByRole("link", { name: /Job queue migration plan/ }));
  },
  async palette(page) {
    await page.goto(`${base}/c/c2`);
    await visible(page.getByText("Exports now run on the new queue."));
    await page.keyboard.press("Control+k");
    await page.keyboard.type("queue");
    await visible(page.getByRole("dialog").locator("mark"));
  },
  async memory(page) {
    await page.goto(`${base}/memory?record=r2`);
    await visible(page.getByText("Replaced by"));
    await visible(page.getByText("Replaces"));
    await page.getByRole("tab", { name: /Decisions/ }).click();
    await page.getByText("Should webhooks be retried").waitFor({ state: "detached" });
  },
  async "memory-timeline"(page) {
    await page.goto(`${base}/memory`);
    await page.getByRole("tab", { name: "Timeline" }).click();
    await visible(page.getByRole("region", { name: "December 2026" }));
  },
  async "agent-start"(page) {
    await page.goto(`${base}/agent`);
    await visible(page.getByText("Demo mode, no model"));
    await visible(page.getByRole("button", { name: /Which questions are still open/ }));
  },
  async agent(page) {
    await page.goto(`${base}/agent`);
    await page.getByRole("button", { name: /billing service/ }).click();
    await visible(page.getByRole("link", { name: /Source 1/ }));
    await page.getByRole("button", { name: /2 steps, 2 Reef requests/ }).click();
    await page.getByRole("button", { name: /Search memory/ }).click();
    await visible(page.getByText("shoal-decisions"));
  },
  async "ask-channel"(page) {
    await page.goto(`${base}/c/c2`);
    await page.getByRole("button", { name: "Ask about this channel" }).click();
    await visible(page.getByRole("heading", { name: "Ask about #engineering" }));
  },
  async index(page) {
    await page.goto(`${base}/index-status`);
    await visible(page.getByText("Reachable", { exact: true }));
    await visible(page.getByRole("img", { name: /Latency of the last/ }));
  },
};

/** Behaviour that does not depend on theme. */
const flows = {
  async "posting shows the index time"(page) {
    await page.goto(`${base}/c/c2`);
    await textbox(page, "Message #engineering").fill("Checking that new messages are indexed.");
    await page.keyboard.press("Enter");
    await visible(page.getByText(/Posted and indexed in shoal-messages-\d+ in/));
    await visible(page.getByRole("article").getByText("Checking that new messages are indexed."));
  },
  async "replying to a plain message starts a thread"(page) {
    await page.goto(`${base}/c/c2`);
    await page.getByRole("article", { name: /Yuki Hara, Dec 18/ }).getByRole("button", { name: "Reply" }).click();
    const pane = page.getByRole("complementary", { name: "Thread" });
    await visible(pane.getByText("No replies yet"));
    await textbox(pane, "Reply in this thread").fill("Good idea.");
    await page.keyboard.press("Enter");
    await visible(pane.getByText("1 reply"));
    await visible(pane.getByText("Good idea."));
  },
  async "scrolling up loads older messages and keeps the place"(page) {
    await page.goto(`${base}/c/c2`);
    await visible(page.getByText("Exports now run on the new queue."));
    const list = page.locator("[data-slot=message-scroller-viewport]");
    const count = () => page.getByRole("article").count();
    const first = await count();
    await list.hover();
    await page.mouse.wheel(0, -100_000);
    await page.waitForFunction((before) => document.querySelectorAll("article").length > before, first);
    assert.ok(await list.evaluate((element) => element.scrollTop) > 200, "the list jumped to the top when older messages arrived");
    for (let step = 0; step < 8; step += 1) { await page.mouse.wheel(0, -100_000); await page.waitForTimeout(250); }
    await visible(page.getByText("This is the start of the channel."));
    assert.equal(await count(), 146);
  },
  async "a link to an old message opens there"(page) {
    await page.goto(`${base}/c/c2?m=c2-h20`);
    const target = page.locator("article[aria-current=true]");
    await visible(target);
    await page.waitForTimeout(300);
    const box = await target.boundingBox();
    assert.ok(box.y > 50 && box.y < 750, `the linked message is at y=${box.y}`);
    await page.getByRole("button", { name: "Go to latest messages" }).click();
    await visible(page.getByText("Exports now run on the new queue."));
  },
  async "signing in as somebody else changes what is readable"(page) {
    await page.goto(`${base}/c/c5`);
    await visible(textbox(page, "Message #leadership"));
    await page.getByRole("button", { name: /Signed in as Ines Okafor/ }).click();
    await page.getByRole("menuitem", { name: "Sign out" }).click();
    await page.getByRole("combobox", { name: "Person" }).selectOption({ label: "Yuki Hara" });
    await textbox(page, "Passphrase").fill("any");
    await page.getByRole("button", { name: "Sign in" }).click();
    await visible(page.getByRole("button", { name: /Signed in as Yuki Hara/ }));
    await page.goto(`${base}/c/c5`);
    await visible(page.getByText("You cannot read this channel"));
    assert.equal(await page.getByRole("link", { name: /leadership/ }).count(), 0);
  },
  async "the palette opens a message from the keyboard"(page) {
    await page.goto(`${base}/memory`);
    await visible(page.getByRole("table"));
    await page.keyboard.press("Control+k");
    await page.keyboard.type("lease");
    await visible(page.getByRole("dialog").locator("mark"));
    await page.keyboard.press("ArrowDown");
    await page.keyboard.press("Enter");
    await page.waitForURL("**/c/c2?m=m4&thread=m1");
  },
  async "a conversation survives opening a citation"(page) {
    await page.goto(`${base}/agent`);
    await textbox(page, "Ask the agent").fill("Who owns the job queue?");
    await page.keyboard.press("Enter");
    await page.getByRole("link", { name: /Source 1/ }).click();
    await page.waitForURL("**/c/c2?m=m5&thread=m1");
    await page.goBack();
    await visible(page.getByRole("link", { name: /Source 1/ }));
  },
  async "empty states"(page) {
    await page.goto(`${base}/`);
    await page.evaluate(() => localStorage.setItem("shoal.fixtures", "empty"));
    for (const [route, text] of [["/", "No channels"], ["/search?q=queue", "Nothing found"], ["/memory", "Nothing remembered yet"], ["/index-status", "Nothing indexed"]]) {
      await page.goto(base + route);
      await visible(page.getByText(text));
    }
  },
  async "error states"(page) {
    await page.goto(`${base}/`);
    await page.evaluate(() => localStorage.setItem("shoal.fixtures", "error"));
    for (const [route, text] of [["/c/c2", "Shoal did not load"], ["/search?q=queue", "Shoal did not load"], ["/memory", "Shoal did not load"], ["/agent", "Shoal did not load"], ["/index-status", "Index status did not load"]]) {
      await page.goto(base + route);
      await visible(page.getByText(text));
      await visible(page.getByRole("button", { name: "Try again" }));
    }
    await page.evaluate(() => localStorage.removeItem("shoal.fixtures"));
    await page.getByRole("button", { name: "Try again" }).click();
    await visible(page.getByText("Reachable", { exact: true }));
  },
};

async function checkPage(page) {
  const problems = await page.evaluate(() => {
    const found = [];
    if (window.layoutShift > 0.02) found.push(`the layout shifted by ${window.layoutShift.toFixed(3)} while loading`);
    if (document.documentElement.scrollWidth > window.innerWidth) found.push(`the page scrolls sideways (${document.documentElement.scrollWidth}px wide)`);
    for (const element of document.querySelectorAll("button, a[href]")) {
      const hidden = element.closest("[aria-hidden=true], [inert]") || !element.checkVisibility();
      if (!hidden && !element.textContent.trim() && !element.getAttribute("aria-label") && !element.title) found.push(`no accessible name: ${element.outerHTML.slice(0, 160)}`);
    }
    return found;
  });
  assert.deepEqual(problems, []);
}

const browser = await chromium.launch();
mkdirSync(shots, { recursive: true });
const failures = [];
let passed = 0;

async function run(name, options, check, shot) {
  const context = await browser.newContext(options);
  await context.addInitScript(() => {
    // Counts movement while a page loads. Once someone types, clicks or scrolls, movement is expected.
    window.layoutShift = 0;
    const observer = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) window.layoutShift += entry.value;
    });
    observer.observe({ type: "layout-shift", buffered: true });
    for (const type of ["input", "keydown", "pointerdown", "wheel"]) addEventListener(type, () => observer.disconnect(), { capture: true, once: true });
    addEventListener("DOMContentLoaded", () => {
      const style = document.createElement("style");
      style.textContent = "nextjs-portal { display: none }";
      document.head.append(style);
    });
  });
  const page = await context.newPage();
  const noise = [];
  page.on("console", (message) => { if (["error", "warning"].includes(message.type())) noise.push(message.text()); });
  page.on("pageerror", (error) => noise.push(String(error)));
  try {
    await check(page);
    await page.waitForTimeout(shot ? 350 : 0);
    await checkPage(page);
    assert.deepEqual(noise, [], "the console is not clean");
    passed += 1;
  } catch (error) {
    failures.push(`${name}: ${error.message}`);
  }
  if (shot) await page.screenshot({ path: path.join(shots, `${shot}.png`) });
  await context.close();
}

const only = process.argv[2] ?? "";
const jobs = [];
for (const [sizeName, viewport] of Object.entries(sizes)) {
  for (const colorScheme of ["light", "dark"]) {
    for (const [name, check] of Object.entries(screens)) {
      const id = `${name}-${sizeName}-${colorScheme}`;
      jobs.push([id, { viewport, colorScheme }, check, id]);
    }
  }
}
for (const [name, check] of Object.entries(flows)) jobs.push([name, { viewport: sizes.desktop }, check]);

const queue = jobs.filter(([name]) => name.includes(only));
await Promise.all(Array.from({ length: 4 }, async () => {
  for (let job = queue.shift(); job; job = queue.shift()) await run(...job);
}));

await browser.close();
console.log(`${passed} passed, ${failures.length} failed. Screenshots: ${shots}`);
for (const failure of failures) console.error(`\n- ${failure}`);
process.exitCode = failures.length ? 1 : 0;
