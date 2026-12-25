/**
 * Changes messages, threads, channels and the index in a browser: npm run build, then npm run e2e:writes
 *
 * It starts a Reef and a web app of its own with a new small company in a temporary folder, because it deletes channels and stops
 * Reef on the way. Private channels are encrypted there. Playwright must be installed globally. SHOAL_SHOTS names a folder for
 * screenshots, SHOAL_ONLY runs the steps whose name contains it.
 */
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { randomBytes } from "node:crypto";
import { existsSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { signIn } from "../../../scripts/sign-in.mjs";

const root = path.resolve(import.meta.dirname, "../../..");
const globalModules = execFileSync("npm", ["root", "-g"], { encoding: "utf8" }).trim();
const { chromium } = createRequire(path.join(globalModules, "/"))("playwright");

const freePort = () => new Promise((resolve) => { const server = createServer().listen(0, "127.0.0.1", () => { const { port } = server.address(); server.close(() => resolve(port)); }); });
const folder = mkdtempSync(path.join(tmpdir(), "shoal-e2e-"));
const keys = path.join(folder, "keys.json");
writeFileSync(keys, JSON.stringify({ "private-channels": randomBytes(32).toString("base64") }), { mode: 0o600 });
const base = `http://127.0.0.1:${await freePort()}`;
const env = {
  ...process.env, SHOAL_MODE: "demo", OPENROUTER_API_KEY: "", SHOAL_DB: path.join(folder, "shoal.db"), REEF_DB: path.join(folder, "reef.sqlite3"), REEF_URL: `http://127.0.0.1:${await freePort()}`,
  REEF_API_KEY: "local-development-key", REEF_EMBED_URL: "", REEF_EMBED_MODEL: "", REEF_KEYS_FILE: keys, SHOAL_PRIVATE_KEY_NAME: "private-channels", SHOAL_BACKUPS: path.join(folder, "backups"),
};
const script = (name, ...values) => ["--disable-warning=ExperimentalWarning", "--import", "tsx", path.join(root, "scripts", name), ...values];
const run = (name, ...values) => execFileSync(process.execPath, script(name, ...values), { cwd: root, env, stdio: ["ignore", "ignore", "inherit"] });
const answers = async (url, headers = {}) => {
  for (let i = 0; i < 300; i++) {
    if (await fetch(url, { headers }).then((response) => response.ok, () => false)) return;
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  throw new Error(`${url} did not start.`);
};

let reef;
async function startReef() {
  reef = spawn(process.execPath, script("reef.ts"), { cwd: root, env, stdio: ["ignore", "ignore", "ignore"] });
  await answers(`${env.REEF_URL}/v1/namespaces`, { Authorization: `Bearer ${env.REEF_API_KEY}` });
}
const stop = (child) => new Promise((resolve) => { if (!child || child.exitCode !== null) return resolve(); child.once("exit", resolve); child.kill("SIGTERM"); });

run("generate.ts");
run("passphrases.ts", "--sample");
await startReef();
run("index.ts");
const web = spawn(process.execPath, [path.join(root, "node_modules/next/dist/bin/next"), "start", "--hostname", "127.0.0.1", "--port", new URL(base).port], { cwd: path.join(root, "apps/web"), env, stdio: ["ignore", "ignore", "pipe"] });
let log = "";
web.stderr.on("data", (chunk) => { log = (log + chunk).slice(-6_000); });
await answers(`${base}/api/session`);

/** An administrator and somebody who is none. */
const { people } = await (await fetch(`${base}/api/session`)).json();
const found = {};
for (const { id } of people) {
  const session = await signIn(base, id);
  const me = await (await fetch(`${base}/api/me`, { headers: session.headers })).json();
  found[me.isAdministrator ? "admin" : "person"] ??= { ...session, channels: me.channels };
  if (found.admin && found.person) break;
}
const { admin, person } = found;
const get = async (route, session = person) => {
  const response = await fetch(base + route, { headers: session.headers });
  assert.ok(response.ok, `${route} answered ${response.status}`);
  return response.json();
};
const send = (method, route, body, session = person) => fetch(base + route, { method, headers: { ...session.headers, "Content-Type": "application/json" }, body: JSON.stringify(body) });

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, colorScheme: "light" });
const page = await context.newPage();
const noise = [];
page.on("console", (message) => { if (["error", "warning"].includes(message.type())) noise.push(message.text()); });
page.on("pageerror", (error) => noise.push(String(error)));
const visible = (locator, timeout = 15_000) => locator.first().waitFor({ state: "visible", timeout });
const gone = (locator, timeout = 15_000) => locator.first().waitFor({ state: "detached", timeout });
const shoot = async (name) => { if (process.env.SHOAL_SHOTS) await page.screenshot({ path: path.join(process.env.SHOAL_SHOTS, `writes-${name}.png`) }); };
const as = async (session) => { await context.clearCookies(); await context.addCookies([session.cookie]); };

const open = person.channels.filter((channel) => channel.kind === "public");
const [channel, otherChannel] = open;
const word = `kestrel${Date.now().toString(36)}`;
const row = (text) => page.getByRole("region", { name: "Messages", exact: true }).getByRole("article").filter({ hasText: text });
async function act(message, name) {
  await message.hover();
  await message.getByRole("button", { name: /^Actions for/ }).click();
  await page.getByRole("menuitem", { name, exact: true }).click();
}
async function say(text) {
  const box = page.getByRole("textbox", { name: /^Message / });
  await box.fill(text);
  await page.keyboard.press("Enter");
  await visible(row(text));
}
/** Hits that have every word, because the search also returns those with one of them. */
const matches = async (query, session = person, scope = "messages") => {
  const { hits } = await (await send("POST", "/api/search", { query, scope, mode: "text", sort: "relevance" }, session)).json();
  return hits.filter(({ snippet }) => { const text = snippet.replace(/<\/?mark>/g, ""); return query.split(" ").every((item) => text.includes(item)); });
};
const settle = async (check, what) => { for (let i = 0; i < 60; i++) { if (await check()) return; await page.waitForTimeout(500); } throw new Error(`${what} did not happen.`); };

const steps = {
  async "react, pin and edit"() {
    await as(person);
    await page.goto(`${base}/c/${channel.id}`);
    await say(`The ${word} crate goes north.`);
    await act(row(word), "Agree");
    await visible(row(word).getByRole("button", { name: /^Agree:/, pressed: true }));
    await act(row(word), "Pin to channel");
    await visible(row(word).getByText("Pinned"));
    await shoot("reactions");
    await page.getByRole("button", { name: "Pinned messages" }).click();
    await visible(page.getByRole("region", { name: "Pinned messages" }).getByText(word));
    await act(row(word), "Edit");
    await page.getByRole("textbox", { name: "Edit message" }).fill(`The ${word} crate goes south.`);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await visible(row(`${word} crate goes south`).getByText("edited"));
    const [hit] = await matches(`${word} south`);
    assert.ok(hit.snippet.includes("south"));
  },
  async "the second of two edits is told"() {
    const [{ id }] = await matches(word);
    await act(row(word), "Edit");
    const { message } = await get(`/api/messages/${id}`);
    assert.equal((await send("PATCH", `/api/messages/${id}`, { text: `The ${word} crate stays.`, version: message.state.version })).status, 200);
    await page.getByRole("textbox", { name: "Edit message" }).fill(`The ${word} crate goes east.`);
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await visible(page.getByText("Changed meanwhile"));
    await visible(page.getByRole("alert").getByText(`The ${word} crate stays.`));
    await shoot("changed-meanwhile");
    await page.getByRole("button", { name: "Go on with my text" }).click();
    await page.getByRole("button", { name: "Save", exact: true }).click();
    await visible(row(`${word} crate goes east`));
    // The refused request is in the console of the browser.
    noise.length = 0;
  },
  async "nobody changes the message of somebody else or of a hidden channel"() {
    const [{ id }] = await matches(word);
    assert.equal((await send("PATCH", `/api/messages/${id}`, { text: "x", version: 1 }, admin)).status, 403);
    const mine = new Set(person.channels.map((item) => item.id));
    const hidden = admin.channels.find((item) => !mine.has(item.id));
    if (hidden) {
      const { messages } = await get(`/api/channels/${hidden.id}/messages?limit=1`, admin);
      for (const [method, route, body] of [["PUT", "pin", { pinned: true }], ["PUT", "reaction", { name: "agree", on: true }]]) assert.equal((await send(method, `/api/messages/${messages[0].id}/${route}`, body)).status, 404);
      assert.equal((await get(`/api/messages/${messages[0].id}`, admin)).message.id, messages[0].id);
    }
    for (const route of ["/api/audit", "/api/index/schema", "/api/index/operations", "/api/index/namespaces"]) {
      assert.equal((await fetch(base + route, { headers: person.headers })).status, 403, route);
      assert.equal((await fetch(base + route)).status, 401, route);
    }
  },
  async "resolve and move a thread, and let the agent propose records"() {
    await page.goto(`${base}/c/${channel.id}`);
    await say(`Which sensor fits the ${word} mast?`);
    await row(`${word} mast`).getByRole("button", { name: "Reply" }).click();
    const pane = page.getByRole("complementary", { name: "Thread" });
    await pane.getByRole("textbox", { name: "Reply in this thread" }).fill(`Let's go with the small one for the ${word} mast.`);
    await page.keyboard.press("Enter");
    await visible(pane.getByRole("button", { name: "Mark resolved" }));
    await pane.getByRole("button", { name: "Mark resolved" }).click();
    await visible(pane.getByRole("button", { name: "Open again" }));
    await pane.getByRole("button", { name: "Propose records" }).click();
    await visible(pane.getByText(/The agent proposed 1 record/));
    await pane.getByRole("button", { name: "Move" }).click();
    await page.getByRole("combobox", { name: "Channel" }).selectOption(otherChannel.id);
    await page.getByRole("button", { name: "Move thread" }).click();
    await page.waitForURL(`**/c/${otherChannel.id}**`);
    await visible(row(`${word} mast`));
    assert.ok((await matches(`${word} mast`)).every((hit) => hit.channelId === otherChannel.id));
    assert.equal((await matches(word, person, "memory")).length, 0, "a proposal is not in the memory");
    await page.goto(`${base}/memory`);
    const drafts = page.getByRole("region", { name: /proposed by the agent/ });
    await visible(drafts.getByText(`for the ${word} mast`));
    await shoot("drafts");
    await drafts.getByRole("button", { name: "Accept" }).click();
    await gone(drafts);
    await settle(async () => (await matches(word, person, "memory")).length === 1, "The accepted record in the memory");
  },
  async "nobody takes what others wrote into a private channel"() {
    let hidden, starter, outsider;
    for (const { id } of people) {
      const session = await signIn(base, id);
      const { channels, isAdministrator } = await get("/api/me", session);
      const own = channels.find((item) => item.kind === "private");
      if (!starter && own && !isAdministrator) [starter, hidden] = [session, own];
      else if (starter && !channels.some((item) => item.id === hidden.id)) outsider = session;
      if (outsider) break;
    }
    const { message } = await (await send("POST", `/api/channels/${channel.id}/messages`, { text: `Who has the ${word} ladder?` }, starter)).json();
    await send("POST", `/api/channels/${channel.id}/messages`, { text: `The ${word} ladder is with me.`, threadId: message.id }, outsider);
    const answer = await send("PATCH", `/api/threads/${message.id}`, { channelId: hidden.id }, starter);
    assert.equal(answer.status, 403);
    assert.match((await answer.json()).error, /not a member of that channel/);
    assert.equal((await matches(`${word} ladder`, outsider)).length, 2);
  },
  async "replace a decision"() {
    await page.getByRole("textbox", { name: "Search memory" }).fill(`${word} mast`);
    const button = page.getByRole("button", { name: new RegExp(`^Replace the decision: .*${word}`) });
    await button.click();
    await page.getByRole("textbox", { name: "New decision" }).fill(`We use the large sensor for the ${word} mast.`);
    await page.getByRole("button", { name: "Post the new decision" }).click();
    await visible(page.getByRole("cell").filter({ hasText: `large sensor for the ${word} mast` }));
    await visible(page.getByText(/^Replaced by/));
  },
  async "a post while Reef is away is saved and indexed later"() {
    await page.goto(`${base}/c/${channel.id}`);
    await visible(page.getByRole("article"));
    await stop(reef);
    await say(`Written while the ${word} index was away.`);
    await visible(row("index was away").getByText("Saved, indexing"));
    await visible(page.getByText(/^Saved, indexing\. Everybody can read it/));
    await shoot("saved-indexing");
    await startReef();
    await gone(row("index was away").getByText("Saved, indexing"), 90_000);
    assert.equal((await matches(`${word} away`)).length, 1);
    noise.length = 0;
  },
  async "archive, restore, count and delete"() {
    await as(admin);
    await page.goto(`${base}/admin`);
    const settings = page.getByRole("button", { name: `Settings of ${otherChannel.name}`, exact: true });
    await settings.click();
    await page.getByRole("button", { name: "Archive channel" }).click();
    await visible(page.getByText(`${otherChannel.name} is archived.`));
    await settle(async () => !(await matches(`${word} mast`)).length, "The archived channel leaving the search");
    await page.goto(`${base}/c/${otherChannel.id}`);
    await visible(page.getByText(/^This channel is archived/));
    await page.goto(`${base}/admin`);
    await settings.click();
    await page.getByRole("button", { name: "Restore channel" }).click();
    await settle(async () => (await matches(`${word} mast`)).length > 0, "The restored channel coming back");
    const [hit] = await matches(`${word} crate`);
    await page.getByRole("combobox", { name: "Person" }).selectOption(person.viewer.id);
    await page.getByRole("button", { name: "Count messages" }).click();
    const dialog = page.getByRole("alertdialog");
    await visible(dialog.getByText(/^This deletes [\d,]+ messages/));
    await visible(dialog.getByText(/^Reef finds/));
    await visible(dialog.getByText(/^If there are messages in private channels or direct messages that you cannot read, they stay/));
    await shoot("count-first");
    await dialog.getByRole("button", { name: "Cancel" }).click();
    assert.equal((await matches(`${word} crate`))[0].id, hit.id, "counting deletes nothing");
    await page.getByRole("combobox", { name: "Person" }).selectOption(person.viewer.id);
    await page.getByRole("button", { name: "Count messages" }).click();
    await dialog.getByRole("button", { name: /^Delete [\d,]+ messages/ }).click();
    await visible(page.getByText(/messages deleted\.$/));
    await settle(async () => !(await matches(`${word} crate`, admin)).length, "The messages leaving the search");
    await visible(page.getByRole("cell", { name: /^Person's messages removed: / }));
    await shoot("admin");
  },
  async "rebuild while people search"() {
    await page.goto(`${base}/index-status`);
    await page.getByRole("button", { name: "Rebuild" }).click();
    let searches = 0;
    const finished = async () => (await get("/api/index/operations", admin)).operations.find(({ kind }) => kind === "rebuild").state !== "running";
    while (!await finished()) {
      const response = await send("POST", "/api/search", { query: "gateway", scope: "messages", mode: "text", sort: "relevance" }, admin);
      assert.equal(response.status, 200);
      assert.ok((await response.json()).hits.length > 0, "a search during the rebuild found nothing");
      searches++;
    }
    const { operations } = await get("/api/index/operations", admin);
    const { state, result } = operations.find(({ kind }) => kind === "rebuild");
    assert.equal(state, "done");
    assert.equal(result.vectorsKept, result.rows, "no text changed, so no vector is made again");
    assert.ok(searches > 0);
    console.log(`  rebuilt ${result.rows} rows, ${searches} searches meanwhile`);
  },
  async "look after the index"() {
    const work = async (button, label) => {
      await page.getByRole("button", { name: button, exact: true }).click();
      const entry = page.getByRole("region", { name: "Maintenance" }).getByRole("listitem").filter({ hasText: label }).filter({ hasText: "Done" });
      await visible(entry, 90_000);
      await page.waitForTimeout(800);
    };
    for (const [button, label] of [["Measure recall", "Measure recall"], ["Back up", "Back up"], ["Load into memory", "Load the index into memory"]]) await work(button, label);
    assert.equal(readdirSync(path.join(env.SHOAL_BACKUPS, readdirSync(env.SHOAL_BACKUPS)[0])).length, 2);
    const status = await get("/api/index/status", admin);
    // The released Reef has no commands for these.
    if (status.canAddBackups) await work("Back up what is new", "Back up what is new");
    if (status.canExport) await work("Export", "Export the namespaces");
    await shoot("index");
    await page.getByRole("tab", { name: "Namespaces" }).click();
    await page.getByRole("tab", { name: "Messages by year" }).click();
    await visible(page.getByText("Live, encrypted"));
    await shoot("namespaces");
    await page.getByRole("tab", { name: "Attributes" }).click();
    await visible(page.getByRole("switch", { name: "Typing errors for kind" }));
    assert.equal(await page.getByRole("switch", { name: /^(Patterns for text|Filter for kind)$/ }).count(), 0, "what search needs has no switch");
    assert.equal((await send("POST", "/api/index/schema", { scope: "messages", attribute: "text", option: "regex", value: false }, admin)).status, 400);
    const option = page.getByRole("switch", { name: "Word search for title" });
    await page.getByRole("tab", { name: "Documents" }).click();
    await option.click();
    await visible(page.getByText("Change search of title in documents"));
    await visible(page.getByRole("switch", { name: "Word search for title", checked: true }), 60_000);
    await visible(page.getByText(/encrypted namespaces with your own key/));
    await shoot("attributes");
    await page.getByRole("tab", { name: "Explain a search" }).click();
    await page.getByRole("textbox", { name: "Search to explain" }).fill("gateway firmware");
    await page.getByRole("button", { name: "Explain", exact: true }).click();
    await visible(page.getByRole("heading", { name: /^What (happened|Reef plans)/ }));
    if (status.canAddBackups) {
      await visible(page.getByText("bm25-filtered").first());
      await page.getByRole("textbox", { name: "Search to explain" }).fill("gate*ay");
      await page.getByRole("button", { name: "Explain", exact: true }).click();
      await visible(page.getByRole("button", { name: "Explain", exact: true, disabled: false }), 30_000);
      await visible(page.getByText(/^Read every row: /));
    }
    await shoot("explain");
  },
  async "restore a backup"() {
    const kept = path.join(env.SHOAL_BACKUPS, "incremental");
    if (!existsSync(kept)) return console.log("  this version of Reef has no incremental backups");
    const reefFolder = process.env.SHOAL_REEF_DIR ? path.resolve(process.env.SHOAL_REEF_DIR) : path.resolve(root, "../reef");
    const virtual = path.join(reefFolder, ".venv/bin/python");
    const python = process.env.REEF_PYTHON || (existsSync(virtual) ? virtual : "python3");
    // While a command runs, this script has to notice that the web app closes idle connections, so it may not block.
    const command = (...values) => new Promise((resolve, reject) => spawn(python, ["-m", ...values], { cwd: reefFolder, env, stdio: ["ignore", "ignore", "inherit"] })
      .on("error", reject).on("exit", (code) => code === 0 ? resolve() : reject(new Error(`${values[0]} ended with ${code}.`))));
    const restored = path.join(folder, "restored.sqlite3");
    const [manifest] = readdirSync(path.join(kept, "manifests")).sort().reverse();
    await command("reef.chunkstore", "restore", path.join(kept, "manifests", manifest), "--output", restored);
    await command("reef.index", "check", "--db", restored);
    // An export can be loaded again, into the restored copy.
    const exported = path.join(env.SHOAL_BACKUPS, readdirSync(env.SHOAL_BACKUPS).find((name) => name.startsWith("export-")));
    const decisions = readdirSync(exported).find((name) => name.startsWith("shoal-decisions"));
    await command("reef.export", "load", "loaded-decisions", "--input", path.join(exported, decisions), "--db", restored);
    // Reef starts with the restored database, and people find what they found before.
    const rows = async () => (await get("/api/index/status", admin)).namespaces.map(({ namespace, documents }) => `${namespace} ${documents}`);
    const found = async (session) => (await (await send("POST", "/api/search", { query: "gateway", scope: "messages", mode: "hybrid", sort: "relevance" }, session)).json()).hits.map(({ id }) => id);
    const before = [await rows(), await found(person), await found(admin)];
    assert.ok(before[1].length > 0);
    await stop(reef);
    const live = env.REEF_DB;
    env.REEF_DB = restored;
    try {
      await startReef();
      assert.deepEqual([await rows(), await found(person), await found(admin)], before);
      const loaded = await (await fetch(`${env.REEF_URL}/v2/namespaces/loaded-decisions/metadata`, { headers: { Authorization: `Bearer ${env.REEF_API_KEY}` } })).json();
      assert.equal(`${loaded.approx_row_count}`, before[0].find((line) => line.startsWith(`${decisions.replace(".ndjson", "")} `)).split(" ")[1]);
    } finally {
      await stop(reef);
      env.REEF_DB = live;
      await startReef();
    }
  },
  async "small screens"() {
    await page.setViewportSize({ width: 390, height: 844 });
    for (const route of ["/admin", "/index-status", "/memory", `/c/${channel.id}`]) {
      await page.goto(base + route);
      await page.waitForTimeout(700);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      assert.ok(overflow <= 0, `${route} is ${overflow} pixels too wide`);
      await shoot(`small-${route.split("/")[1]}`);
    }
  },
};

const failures = [];
try {
  for (const [name, step] of Object.entries(steps)) {
    if (process.env.SHOAL_ONLY && !name.includes(process.env.SHOAL_ONLY)) continue;
    const started = performance.now();
    noise.length = 0;
    try {
      await step();
      assert.deepEqual(noise, [], "the console has errors");
      console.log(`ok    ${name} (${((performance.now() - started) / 1000).toFixed(1)} s)`);
    } catch (error) {
      failures.push(name);
      await shoot("failure");
      console.log(`FAIL  ${name}\n${error.stack ?? error}\nat ${page.url()}\n${noise.join("\n")}`);
      // Later steps build on earlier ones.
      break;
    }
  }
} finally {
  await browser.close();
  await stop(web);
  await stop(reef);
  rmSync(folder, { recursive: true, force: true });
}
if (failures.length) { console.log(log); process.exit(1); }
