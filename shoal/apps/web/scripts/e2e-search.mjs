/**
 * Walks through what the search page can do beyond words, in a browser against a running web app and Reef, one step for each
 * feature. It posts messages, because the generated company has no ticket numbers, file names or Chinese texts:
 *
 *   npm run setup && npm run build && npm start
 *   node apps/web/scripts/e2e-search.mjs
 *
 * SHOAL_URL, SHOAL_PASSPHRASE and SHOAL_SHOTS work as in e2e.mjs. Playwright must be installed globally.
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { signIn } from "../../../scripts/sign-in.mjs";

const base = process.env.SHOAL_URL ?? "http://127.0.0.1:3000";
const shots = process.env.SHOAL_SHOTS;
const globalModules = execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim();
const { chromium } = createRequire(path.join(globalModules, "/"))("playwright");

const get = async (route, session) => {
  const response = await fetch(base + route, { headers: session.headers });
  assert.ok(response.ok, `${route} answered ${response.status}`);
  return response.json();
};
const send = (route, body, session) => fetch(base + route, { method: "POST", headers: { ...session.headers, "Content-Type": "application/json" }, body: JSON.stringify(body) });
const post = async (route, body, session) => {
  const response = await send(route, body, session);
  assert.ok(response.ok, `${route} answered ${response.status}`);
  return response.json();
};

/** Two people of whom only the second can read the private channel. */
const { people } = await (await fetch(`${base}/api/session`)).json();
let outsider, member, privateChannel, publicChannel;
for (const { id } of people) {
  const session = await signIn(base, id);
  const { channels } = await get("/api/me", session);
  const found = channels.find(({ name }) => name === "compensation");
  if (found) { member ??= session; privateChannel ??= found; } else { outsider ??= session; publicChannel ??= channels.find(({ kind }) => kind === "public"); }
  if (member && outsider) break;
}
assert.ok(member && outsider, "The generated company has nobody who differs in the private channel.");

const number = Date.now() % 10_000_000;
const ticket = `QX-${number}`;
const file = `gauge-${number}.yaml`;
const word = `tern${Date.now().toString(36)}`;
const say = async (channel, text, threadId, session = outsider) => (await post(`/api/channels/${channel.id}/messages`, { text, ...(threadId ? { threadId } : {}) }, session)).message;
const root = await say(publicChannel, `Ticket ${ticket} is about the ${word} buoy, details are in ${file}.`);
await say(publicChannel, `The ${word} buoy was painted.`, root.id);
await say(publicChannel, `Painting the ${word} took two days.`, root.id);
await say(publicChannel, `Ticket ${ticket}9 is another one.`);
await say(publicChannel, `我们讨论压力传感器的校准 ${word}cn。`);
await say(privateChannel, `Private: ${ticket} and ${file} for the ${word} buoy.`, undefined, member);

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: "light", acceptDownloads: true });
await context.addCookies([outsider.cookie]);
const page = await context.newPage();
const noise = [];
page.on("console", (message) => { if (["error", "warning"].includes(message.type())) noise.push(message.text()); });
page.on("pageerror", (error) => noise.push(String(error)));

const visible = (locator, timeout = 15_000) => locator.first().waitFor({ state: "visible", timeout });
const results = page.getByRole("region", { name: "Result list" });
const status = page.getByRole("region", { name: "Results" }).getByRole("status").first();
const conditions = page.getByRole("list", { name: "Conditions" });
const requests = page.getByRole("complementary", { name: "How Reef answered" });
const hits = results.locator("a[href]");
const shoot = async (name) => { if (shots) { await page.waitForTimeout(300); await page.screenshot({ path: path.join(shots, `search-${name}.png`) }); } };

async function open(query, params = {}) {
  await page.goto(`${base}/search?${new URLSearchParams({ q: query, ...params })}`);
  await visible(status.filter({ hasText: /results? in|0 results/ }));
}

const steps = {
  async "Reef fuses two orders of the matches, and the result says why it is there"() {
    await open("gateway firmware");
    await visible(requests.getByText(/fused by Reef \(RRF/));
    await results.getByRole("button", { name: "Why this result" }).first().click();
    await visible(results.getByText(/^Place \d+ by words and \d+ by similarity among the messages of \d{4} that contain any of the words\. Reef combined the two\.$/));
    await shoot("why");
  },
  async "decisions first and recent first change the order and explain their points"() {
    await open("pressure sensor");
    await page.getByRole("combobox", { name: "Sort results" }).selectOption({ label: "Relevant, decisions first" });
    await page.waitForURL("**sort=decisions**");
    await visible(requests.getByText(/order by match and boosts/));
    await visible(hits.first().getByText("Decision", { exact: true }));
    await results.getByRole("button", { name: "Why this result" }).first().click();
    await visible(results.getByText(/Match [\d.]+ .*Decision 6.* points\./));
    await shoot("decisions");
  },
  async "one result per thread opens the rest of it"() {
    await open(word);
    await page.getByRole("button", { name: "Options" }).click();
    await page.getByRole("switch", { name: "One result per thread" }).click();
    await page.waitForURL("**threads=1**");
    await page.keyboard.press("Escape");
    await visible(status.filter({ hasText: /3 results in 1 thread/ }));
    assert.equal(await hits.count(), 1);
    await results.getByRole("button", { name: "2 more in this thread" }).click();
    await hits.nth(2).waitFor();
    assert.equal(await hits.count(), 3);
    await shoot("threads");
  },
  async "Reef marks prefixes, misspelled words and Chinese"() {
    await open(`${word.slice(0, -2)}*`);
    await visible(results.locator("mark").filter({ hasText: word }));
    await open("压力传感器");
    await visible(results.locator("mark").filter({ hasText: "压力传感器" }));
    await visible(requests.getByText(/mark matches with Highlight/));
    assert.equal(await results.getByText(/Shoal marked the matching words itself/).count(), 0);
  },
  async "operators become conditions, and the help explains them"() {
    await open("");
    await page.getByRole("button", { name: "How to search precisely" }).click();
    await visible(page.getByText("these words next to each other"));
    await shoot("help");
    await page.keyboard.press("Escape");
    await page.getByRole("searchbox").fill(`"${word} buoy" in:${publicChannel.name} after:2020`);
    await visible(conditions.getByText(`in ${publicChannel.name}`));
    await visible(status.filter({ hasText: /^2 results/ }));
    await open(`${word} in:compensation`);
    await visible(page.getByText("There is no channel named “compensation” that you can read."));
    await open("has:document");
    await visible(conditions.getByText("with a document"));
    await visible(hits);
  },
  async "a ticket number and a file name are found exactly"() {
    await open(ticket);
    await visible(conditions.getByText(`exactly ${ticket}`));
    await visible(status.filter({ hasText: /^1 result / }));
    await visible(results.locator("mark").filter({ hasText: ticket }));
    await open(file.toUpperCase());
    await visible(status.filter({ hasText: /^1 result / }));
    await open(`gauge-*${String(number).slice(-3)}.yaml`);
    await visible(status.filter({ hasText: /^1 result / }));
    await shoot("names");
  },
  async "reranking is a setting and shows its time"() {
    await open("gateway firmware update");
    assert.equal(await status.getByText(/reranking/).count(), 0);
    await page.getByRole("button", { name: "Options" }).click();
    await page.getByRole("switch", { name: "Rerank the best results" }).click();
    await page.waitForURL("**rerank=1**");
    await page.keyboard.press("Escape");
    await visible(status.filter({ hasText: /reranking took [\d.]+ m?s of it/ }));
    await visible(requests.getByText(/rerank \d+ rows with local\/lexical-v1/));
  },
  async "pages follow each other, and an export has all of them"() {
    await open("firmware", { sort: "newest" });
    await hits.nth(19).waitFor();
    await results.getByRole("button", { name: "Show more results" }).click();
    await hits.nth(39).waitFor();
    const links = await hits.evaluateAll((all) => all.map((link) => link.getAttribute("href")));
    assert.equal(new Set(links).size, links.length);
    const total = Number((await status.innerText()).match(/^([\d,.]+) results/)[1].replace(/\D/g, ""));
    for (const [label, count] of [["As CSV", (text) => text.trimEnd().split("\r\n").length - 1], ["As JSON", (text) => JSON.parse(text).results.length]]) {
      const saved = page.waitForEvent("download");
      await page.getByRole("button", { name: "Export" }).click();
      await page.getByRole("menuitem", { name: label }).click();
      assert.equal(count(readFileSync(await (await saved).path(), "utf8")), total, label);
      await visible(page.getByText(/^Exported [\d,.]+ results\.$/));
    }
  },
  async "activity over time shows and picks a month"() {
    await open("firmware", { mode: "text" });
    const strip = page.getByRole("region", { name: "Activity over time" });
    await visible(strip.getByRole("img", { name: /^Results per month from/ }));
    const all = await status.innerText();
    const option = strip.getByRole("combobox", { name: "Show one month" }).locator("option").nth(2);
    const count = (await option.innerText()).match(/\((.+)\)/)[1];
    await shoot("activity");
    await strip.getByRole("combobox", { name: "Show one month" }).selectOption(await option.getAttribute("value"));
    await visible(status.filter({ hasText: new RegExp(`^${count} results? in`) }));
    await strip.getByRole("button", { name: "Show all months" }).click();
    await visible(status.filter({ hasText: all.split(" in ")[0] }));
    // A bar does the same as the select.
    await strip.locator(".recharts-bar-rectangle path").first().click();
    await visible(strip.getByText(/^Results in /));
  },
  async "the agent finds a ticket number and counts a quotation"() {
    for (const [question, answer] of [[`What do we know about ${ticket}?`, `These messages contain ${ticket}:`], [`How many messages say "${word} buoy"?`, `2 messages with "${word} buoy"`]]) {
      await page.goto(`${base}/agent`);
      await page.getByRole("textbox", { name: "Ask the agent" }).fill(question);
      await page.keyboard.press("Enter");
      await visible(page.getByText(/^Answered in/), 60_000);
      await visible(page.getByText(answer));
    }
  },
  async "none of it opens a private channel"() {
    const ways = [{ query: ticket }, { query: file }, { query: `"${word} buoy"` }, { query: `${word}*` }, { query: word, sort: "decisions" }, { query: word, sort: "recent" }, { query: word, onePerThread: true }, { query: word, rerank: true }, { query: "", sort: "newest" }, { query: word, channelIds: [privateChannel.id] }, { query: word, viewerId: member.viewer.id }];
    for (const way of ways) {
      const request = { scope: "messages", mode: "hybrid", sort: "relevance", ...way };
      const answers = [JSON.stringify(await post("/api/search", request, outsider)), ...await Promise.all(["csv", "json"].map(async (format) => (await send("/api/search/export", { ...request, format }, outsider)).text()))];
      for (const answer of answers) assert.ok(!answer.includes("Private:") && !answer.includes(`"${privateChannel.id}"`), `${JSON.stringify(way)} shows a private message`);
    }
    assert.ok((await (await send("/api/search/export", { query: ticket, scope: "messages", mode: "hybrid", sort: "relevance", format: "csv" }, member)).text()).includes("Private:"), "a member exports it");
    assert.equal((await fetch(`${base}/api/search/export`, { method: "POST", body: "{}" })).status, 401);
    assert.equal((await send("/api/search", { query: "x", scope: "messages", mode: "text", sort: "newest", cursor: "bm90LWEtY3Vyc29y" }, outsider)).status, 400);
  },
  async "the page works on a phone"() {
    await page.setViewportSize({ width: 390, height: 844 });
    await open("gateway firmware", { threads: "1" });
    await visible(hits);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), "the page scrolls sideways");
    await shoot("phone");
  },
};

const failures = [];
for (const [name, run] of Object.entries(steps)) {
  const started = performance.now();
  noise.length = 0;
  try {
    await run();
    assert.deepEqual(noise, [], "the console is not clean");
    console.log(`ok   ${name} (${Math.round(performance.now() - started)} ms)`);
  } catch (error) {
    failures.push(name);
    console.error(`FAIL ${name}: ${error.message.split("\n").slice(0, 4).join("\n")}`);
    await shoot(`failed-${failures.length}`);
  }
}
await browser.close();
console.log(`${Object.keys(steps).length - failures.length} passed, ${failures.length} failed`);
process.exitCode = failures.length ? 1 : 0;
