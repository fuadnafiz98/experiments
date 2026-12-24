/**
 * Walks through Shoal in a browser against a running web app and Reef, without fixtures, and fails on wrong behaviour
 * or console errors. It posts messages, so run it on a generated small database: npm run setup && npm run build && npm start
 *
 *   npm run e2e
 *
 * SHOAL_URL changes the address. SHOAL_PASSPHRASE replaces the passphrase of the generated company. SHOAL_SHOTS names a folder for the README screenshots. Playwright must be installed globally.
 */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import path from "node:path";
import { signIn } from "../../../scripts/sign-in.mjs";

const base = process.env.SHOAL_URL ?? "http://127.0.0.1:3000";
const shots = process.env.SHOAL_SHOTS;
const globalModules = execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim();
const { chromium } = createRequire(path.join(globalModules, "/"))("playwright");

const get = async (route, session = outsider) => {
  const response = await fetch(base + route, { headers: session.headers });
  assert.ok(response.ok, `${route} answered ${response.status}`);
  return response.json();
};
const post = async (route, body, session = outsider) => {
  const response = await fetch(base + route, { method: "POST", headers: { ...session.headers, "Content-Type": "application/json" }, body: JSON.stringify(body) });
  assert.ok(response.ok, `${route} answered ${response.status}`);
  return response.json();
};

const passphrase = process.env.SHOAL_PASSPHRASE ?? "shoal-sample";
const { outsider, member, privateChannel } = await findPeople("compensation");
/** A planted fact that only members of the private channel may learn. */
const secret = { question: "What is the top of the senior engineer salary band?", answer: "118,400" };
/** Words that occur nowhere else, so a search result can only be the message this run posted. */
const stamp = Date.now().toString(36);
const publicWord = `kestrel${stamp}`;
const privateWord = `marten${stamp}`;

/** A member of the private channel who is no administrator, and an administrator who cannot read it. */
async function findPeople(channelName) {
  const { people } = await (await fetch(`${base}/api/session`)).json();
  const found = {};
  for (const { id } of people) {
    const session = await signIn(base, id);
    const { channels, isAdministrator } = await get("/api/me", session);
    const channel = channels.find((item) => item.name === channelName);
    if (channel && !isAdministrator) Object.assign(found, { member: session, privateChannel: channel });
    if (!channel && isAdministrator) found.outsider = session;
    if (found.member && found.outsider) return found;
  }
  throw new Error(`No two people who differ in the private channel "${channelName}". Run npm run generate.`);
}

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, colorScheme: "light" });
const page = await context.newPage();
const noise = [];
page.on("console", (message) => { if (["error", "warning"].includes(message.type())) noise.push(message.text()); });
page.on("pageerror", (error) => noise.push(String(error)));

const visible = (locator, timeout = 15_000) => locator.first().waitFor({ state: "visible", timeout });
const gone = (locator) => locator.first().waitFor({ state: "detached", timeout: 15_000 });
const results = page.getByRole("region", { name: "Result list" });
const searchStatus = page.getByRole("region", { name: "Results" }).getByRole("status").first();
const reefPanel = page.getByRole("complementary", { name: "How Reef answered" });

async function shoot(name) {
  if (!shots) return;
  await page.mouse.move(0, 0);
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(shots, `shoal-${name}.png`) });
}

async function searchFor(text) {
  await page.goto(`${base}/search`);
  await page.getByRole("searchbox").fill(text);
  await page.waitForURL((url) => url.searchParams.get("q") === text);
  await visible(searchStatus.filter({ hasText: /results? in/ }));
}

/** Only text matches have a total: a neural model always returns its nearest rows, related or not. */
async function matchByText() {
  await page.getByRole("button", { name: "Text", exact: true }).click();
  await page.waitForURL((url) => url.searchParams.get("mode") === "text");
}

async function fillSignIn({ viewer }, words = passphrase) {
  await page.getByRole("combobox", { name: "Person" }).selectOption(viewer.id);
  await page.getByRole("textbox", { name: "Passphrase" }).fill(words);
  await page.getByRole("button", { name: "Sign in" }).click();
}

async function signOut() {
  await page.getByRole("button", { name: /^Signed in as/ }).click();
  await page.getByRole("menuitem", { name: "Sign out" }).click();
  await page.waitForURL("**/sign-in");
  await visible(page.getByRole("combobox", { name: "Person" }));
}

async function changeTo(session) {
  await signOut();
  await fillSignIn(session);
  await visible(page.getByRole("button", { name: `Signed in as ${session.viewer.name}` }));
}

async function ask(question) {
  await page.goto(`${base}/agent`);
  await page.getByRole("textbox", { name: "Ask the agent" }).fill(question);
  await page.keyboard.press("Enter");
  await visible(page.getByText(/^Answered in/), 60_000);
}

const steps = {
  async "nothing opens without signing in"() {
    for (const [method, route] of [["GET", "/api/me"], ["GET", `/api/channels/${privateChannel.id}/messages?viewer=${member.viewer.id}`], ["GET", "/api/memory"], ["GET", "/api/index/status"], ["POST", "/api/search"], ["POST", "/api/agent"], ["POST", "/api/agent/stream"]]) {
      const response = await fetch(base + route, { method, ...(method === "POST" ? { body: JSON.stringify({ viewerId: member.viewer.id, question: "x" }) } : {}) });
      assert.equal(response.status, 401, route);
    }
    await page.goto(`${base}/memory?kind=problem`);
    await page.waitForURL((url) => url.pathname === "/sign-in" && url.searchParams.get("next") === "/memory?kind=problem");
    assert.equal(await page.getByRole("navigation").count(), 0);
    await shoot("sign-in");
    await fillSignIn(outsider, "not the passphrase");
    await visible(page.getByText("This passphrase is not correct."));
    // The browser reports every refused request.
    noise.length = 0;
    await fillSignIn(outsider);
    await page.waitForURL("**/memory?kind=problem");
    await visible(page.getByRole("button", { name: `Signed in as ${outsider.viewer.name}` }));
  },
  async "browse channels"() {
    await page.goto(base);
    await page.waitForURL("**/c/*");
    await visible(page.getByRole("article"));
    await page.getByRole("link", { name: /announcements/ }).click();
    await visible(page.getByRole("textbox", { name: "Message #announcements" }));
    await visible(page.getByRole("article"));
  },
  async "open a thread"() {
    const { records } = await get("/api/memory?kind=problem");
    const problem = records.find((record) => record.threadId && record.sourceMessageId === record.threadId);
    await page.goto(`${base}/c/${problem.channelId}?m=${problem.sourceMessageId}`);
    const root = page.locator("article[aria-current=true]");
    await visible(root);
    await root.getByRole("button", { name: /repl(y|ies)$/ }).click();
    const pane = page.getByRole("complementary", { name: "Thread" });
    await visible(pane.getByText(/^\d+ repl(y|ies)$/));
    const thread = await get(`/api/threads/${problem.threadId}`);
    assert.equal(await pane.getByRole("article").count(), thread.replies.length + 1);
    await shoot("channel");
  },
  async "a posted message is searchable at once"() {
    await page.goto(base);
    await page.waitForURL("**/c/*");
    await page.getByRole("textbox", { name: /^Message #/ }).fill(`The ${publicWord} crate goes to the coastal station on Friday.`);
    await page.keyboard.press("Enter");
    await visible(page.getByText(/Posted and indexed in shoal-messages-\d{4}/));
    await visible(page.getByRole("article").getByText(publicWord));
    await searchFor(publicWord);
    assert.ok((await results.getByRole("link").first().innerText()).includes(publicWord), "the posted message should come first");
    await matchByText();
    await visible(searchStatus.filter({ hasText: /^1 result / }));
    await results.getByRole("link").click();
    await visible(page.locator("article[aria-current=true]").getByText(publicWord));
  },
  async "each kind of match answers"() {
    await searchFor("gateway firmware");
    for (const [name, request] of [["Text", /BM25/], ["Semantic", /ANN/], ["Hybrid", /ANN/]]) {
      await page.getByRole("button", { name, exact: true }).click();
      await page.waitForURL((url) => (url.searchParams.get("mode") ?? "hybrid") === name.toLowerCase());
      await visible(searchStatus.filter({ hasText: /results? in/ }));
      await visible(results.locator("mark"));
      await visible(reefPanel.getByText(request));
    }
    await visible(reefPanel.getByText("shoal-messages-2025"));
  },
  async "filters and counts narrow the results"() {
    await searchFor("gateway firmware");
    await matchByText();
    await visible(searchStatus.filter({ hasText: /^\d+ results? in/ }));
    const filters = page.getByRole("complementary", { name: "Filters" });
    const option = filters.getByRole("group", { name: "Channel" }).locator("label").first();
    const [channel, count] = (await option.innerText()).split("\n").map((part) => part.trim());
    await option.click();
    await page.waitForURL("**channel=**");
    await visible(searchStatus.filter({ hasText: new RegExp(`^${count} results? in`) }));
    const sources = await results.getByRole("link").allInnerTexts();
    assert.ok(sources.length > 0 && sources.every((text) => text.includes(channel)), `every result should come from ${channel}`);
    await shoot("search");
    await filters.getByRole("group", { name: "Year" }).locator("label").filter({ hasText: "2025" }).click();
    await page.waitForURL("**from=2025-01-01**");
    await visible(searchStatus.filter({ hasText: /results? in/ }));
    assert.ok((await results.getByRole("link").allInnerTexts()).every((text) => text.includes("2025")));
    await filters.getByRole("button", { name: "Clear all" }).click();
    await page.waitForURL((url) => !url.searchParams.has("channel") && !url.searchParams.has("from"));
  },
  async "threads, memory and documents are searchable"() {
    await searchFor("corroded connectors");
    for (const [tab, namespace] of [["Threads", "shoal-threads"], ["Memory", "shoal-decisions"], ["Documents", "shoal-documents"]]) {
      await page.getByRole("tab", { name: tab }).click();
      await visible(reefPanel.getByText(namespace));
      await visible(results.getByRole("link"));
    }
    await results.getByRole("link").first().click();
    await visible(page.getByRole("complementary", { name: "Document" }).getByRole("heading"));
  },
  async "memory lists and filters records"() {
    await page.goto(`${base}/memory`);
    await visible(page.getByRole("table").getByRole("row").nth(1));
    await shoot("memory");
    await page.getByRole("tab", { name: /Problems/ }).click();
    await gone(page.getByRole("table").getByText("Decision", { exact: true }));
    await visible(page.getByRole("table").getByText("Problem", { exact: true }));
    await page.getByRole("combobox", { name: "Status" }).selectOption("resolved");
    await page.getByRole("textbox", { name: "Search memory" }).fill("corroded connectors");
    await visible(page.getByRole("table").getByText(/harbour units/));
    await page.getByRole("tab", { name: "Timeline" }).click();
    await gone(page.getByRole("table"));
  },
  async "an answer cites messages that open"() {
    await ask("What is the public API rate limit, and why did it change?");
    await visible(page.getByText(/300 requests per minute/));
    await page.getByRole("button", { name: /steps?, \d+ Reef requests?/ }).click();
    await page.getByRole("button", { name: /Search memory/ }).click();
    await visible(page.getByText("shoal-decisions"));
    await page.setViewportSize({ width: 1440, height: 1080 });
    await shoot("agent");
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole("link", { name: /^Source 1/ }).click();
    await visible(page.locator("article[aria-current=true]").getByText(/300 requests per minute/));
    await page.goBack();
    await visible(page.getByRole("link", { name: /^Source 1/ }));
  },
  async "suggested questions get listed answers"() {
    for (const question of ["Which questions are still open?", "What ideas have people suggested this year?"]) {
      await page.goto(`${base}/agent`);
      await page.getByRole("button", { name: question }).click();
      await visible(page.getByText(/^The newest (open questions|ideas):/));
      await visible(page.getByRole("link", { name: /^Source 1/ }));
    }
  },
  async "a member finds private messages"() {
    await changeTo(member);
    await page.getByRole("link", { name: new RegExp(privateChannel.name) }).click();
    await page.getByRole("textbox", { name: new RegExp(`^Message .*${privateChannel.name}`) }).fill(`The ${privateWord} review is on Monday.`);
    await page.keyboard.press("Enter");
    await visible(page.getByText(/Posted and indexed/));
    await searchFor(privateWord);
    await visible(results.getByRole("link").filter({ hasText: privateWord }));
    await ask(secret.question);
    await visible(page.getByText(secret.answer));
  },
  async "nobody else finds them, in search or through the agent"() {
    await searchFor(privateWord);
    await visible(results.getByText(privateWord));
    await changeTo(outsider);
    // The member had a result list open, so nothing of it may stay behind.
    await page.goBack();
    await gone(results.getByText(privateWord));
    await searchFor(privateWord);
    await visible(searchStatus.filter({ hasText: /results? in|nothing/i }));
    assert.equal(await results.getByText(privateWord).count(), 0);
    await matchByText();
    await visible(page.getByText("Nothing found"));
    assert.equal(await results.getByText(privateWord).count(), 0);
    for (const scope of ["messages", "threads", "memory", "documents"]) {
      for (const mode of ["hybrid", "text", "semantic"]) {
        for (const query of [privateWord, secret.question]) {
          const { hits, facets } = await post("/api/search", { viewerId: member.viewer.id, query, scope, mode, sort: "relevance" });
          const body = JSON.stringify([hits, facets]);
          assert.ok(!body.includes(privateWord) && !body.includes(secret.answer) && !body.includes(privateChannel.id), `${scope} ${mode} leaked a private message`);
        }
      }
    }
    const asked = await post("/api/search", { query: privateWord, scope: "messages", mode: "text", sort: "newest", channelIds: [privateChannel.id] });
    assert.equal(asked.hits.length, 0, "naming the private channel must not open it");
    for (const question of [secret.question, `What do we know about ${privateWord}?`]) {
      await ask(question);
      const shown = await page.getByLabel("Conversation with the agent").innerText();
      assert.ok(!shown.includes(secret.answer) && !shown.includes(`${privateWord} review`), "the agent leaked a private message");
    }
    await page.goto(`${base}/c/${privateChannel.id}`);
    await visible(page.getByText("You cannot read this channel"));
    const messages = `${base}/api/channels/${privateChannel.id}/messages`;
    assert.equal((await fetch(`${messages}?viewer=${member.viewer.id}`, { headers: outsider.headers })).status, 404);
    noise.length = 0;
  },
  async "a message is by the person of the session"() {
    const { channels } = await get("/api/me");
    const open = channels.find((channel) => channel.kind === "public");
    const { message } = await post(`/api/channels/${open.id}/messages`, { authorId: member.viewer.id, text: `Written as somebody else ${stamp}` });
    assert.equal(message.authorId, outsider.viewer.id);
    const refused = await fetch(`${base}/api/channels/${privateChannel.id}/messages`, { method: "POST", headers: outsider.headers, body: JSON.stringify({ authorId: member.viewer.id, text: "x" }) });
    assert.equal(refused.status, 404);
  },
  async "index status is for administrators"() {
    assert.equal((await fetch(`${base}/api/index/status`, { headers: member.headers })).status, 403);
    await changeTo(member);
    assert.equal(await page.getByRole("link", { name: "Index", exact: true }).count(), 0);
    await page.goto(`${base}/index-status`);
    await visible(page.getByText("Only administrators can see this page"));
    await changeTo(outsider);
    const { recent } = await get("/api/index/status");
    assert.ok(!JSON.stringify(recent).includes(privateChannel.id));
  },
  async "index status"() {
    await page.goto(`${base}/index-status`);
    await visible(page.getByText("Reachable", { exact: true }));
    await visible(page.getByRole("cell", { name: "shoal-documents" }));
    await visible(page.getByRole("img", { name: /Latency of the last/ }));
    await page.waitForTimeout(1_500);
    await shoot("index-status");
  },
  async "signing out ends the session, copies of the cookie included"() {
    const [cookie] = await context.cookies(base);
    const headers = { Cookie: `${cookie.name}=${cookie.value}` };
    assert.ok(cookie.httpOnly);
    assert.equal((await fetch(`${base}/api/me`, { headers })).status, 200);
    await signOut();
    assert.equal((await fetch(`${base}/api/me`, { headers })).status, 401);
    await page.goto(`${base}/search`);
    await page.waitForURL("**/sign-in?next=%2Fsearch");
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
    if (shots) await page.screenshot({ path: path.join(shots, "..", "e2e-failure.png") }).catch(() => {});
  }
}
await browser.close();
console.log(`${Object.keys(steps).length - failures.length} passed, ${failures.length} failed`);
process.exitCode = failures.length ? 1 : 0;
