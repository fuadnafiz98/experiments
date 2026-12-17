// Browser smoke test against a running dev or preview server.
//   npm run dev            (in another terminal)
//   npm run smoke          (SMOKE_URL defaults to http://localhost:5173)
// Set SCREENSHOTS=dir to save screenshots.
import { createRequire } from "node:module";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");

const base = process.env.SMOKE_URL ?? "http://localhost:5173";
const shots = process.env.SCREENSHOTS;
if (shots) mkdirSync(shots, { recursive: true });

const browser = await chromium.launch();
const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: shots ? 2 : 1 });
const page = await context.newPage();
const pageErrors = [];
page.on("pageerror", (error) => pageErrors.push(String(error)));

let failures = 0;
async function step(name, run) {
  try {
    await run();
    console.log(`ok    ${name}`);
  } catch (error) {
    failures++;
    console.log(`FAIL  ${name}\n      ${String(error).split("\n")[0]}`);
    await page.screenshot({ path: `smoke-failure-${name.replace(/\W+/g, "-")}.png` }).catch(() => {});
  }
}
const shot = async (name) => shots && page.screenshot({ path: join(shots, `${name}.png`) });
const block = () => page.locator("[data-artifacts-root]");
const sidebar = () => page.locator("aside");
const visible = (locator) => locator.first().waitFor({ state: "visible", timeout: 15_000 });

// ---------------------------------------------------------------- browser fixture
await step("browser fixture opens the default repository", async () => {
  await page.goto(base);
  await visible(block().getByRole("heading", { name: "Agent Checkout App" }));
});

await step("file preview shows source code", async () => {
  await page.goto(`${base}/#repo=agent-checkout-app&file=src/pricing.ts`);
  await visible(block().getByText("calculateSubtotal"));
});

await step("branch change shows the branch's files", async () => {
  await page.goto(`${base}/#repo=agent-checkout-app`);
  await visible(block().getByRole("heading", { name: "Agent Checkout App" }));
  await block().getByRole("combobox", { name: "Branch or tag" }).first().click();
  await page.getByRole("option", { name: /feature\/gift-cards/ }).first().click();
  await page.waitForFunction(() => location.hash.includes("ref=feature"));
  await block().getByText("src", { exact: true }).first().click();
  await visible(block().getByText("gift-cards.ts"));
});

await step("history lists commits and opens one", async () => {
  await page.goto(`${base}/#repo=agent-checkout-app&tab=commits`);
  const commit = block().getByText("Add CheckoutSummary component, unit tests, and SVG badge").first();
  await visible(commit);
  await commit.click();
  await page.waitForFunction(() => location.hash.includes("commit="));
  await visible(block().getByText("assets/badge.svg"));
  await shot("commit");
});

await step("tour opens a branch compare", async () => {
  await page.goto(base);
  await sidebar().getByRole("button", { name: /Compare two agent attempts/ }).click();
  await page.waitForFunction(() => location.hash.includes("tab=compare"));
  await visible(block().getByText("src/retry.ts"));
  await shot("compare");
});

await step("CSV preview renders a table", async () => {
  await page.goto(`${base}/#repo=agent-run-review&file=evals/results.csv`);
  await visible(block().getByRole("cell", { name: "merged" }));
});

await step("Branches panel compares each branch with the default branch", async () => {
  await page.goto(`${base}/#repo=agent-run-review`);
  await sidebar().getByRole("tab", { name: "Branches" }).click();
  await visible(sidebar().getByText("agent/idempotency-key"));
  await visible(sidebar().getByText(/2 commits/));
  await shot("branches");
});

// ---------------------------------------------------------------- worker fixture
await step("worker fixture refuses a signed-out viewer", async () => {
  await context.clearCookies();
  await page.goto(`${base}/?mode=worker#repo=agent-checkout-app`);
  await visible(page.getByText("Every read answers 401"));
});

await step("signing in as Maya loads the repository through the Worker", async () => {
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/session")),
    page.getByLabel("Fixture user").selectOption("maya"),
  ]);
  await visible(block().getByRole("heading", { name: "Agent Checkout App" }));
  await sidebar().getByRole("tab", { name: "Requests" }).click();
  await visible(sidebar().getByText("/api/fixture/artifacts/namespaces/acme-agents/repos/agent-checkout-app/_sdk/refs"));
  await shot("requests");
});

await step("every access check answers as the policy says", async () => {
  await sidebar().getByRole("tab", { name: "Access" }).click();
  await sidebar().getByRole("button", { name: "Run all" }).click();
  await page.waitForFunction(() => document.querySelectorAll("[data-probe-status]").length === 8, null, { timeout: 20_000 });
  const mismatches = await sidebar().getByText(/^Expected \d+/).count();
  if (mismatches > 0) throw new Error(`${mismatches} checks answered differently than expected`);
  await shot("access");
});

await step("Guest is refused agent-run-review", async () => {
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/session")),
    page.getByLabel("Fixture user").selectOption("guest"),
  ]);
  await page.goto(`${base}/?mode=worker#repo=agent-run-review`);
  await visible(page.getByRole("alert").filter({ hasText: "Permission denied" }));
  await shot("denied");
  const mismatches = await (async () => {
    await sidebar().getByRole("tab", { name: "Access" }).click();
    await sidebar().getByRole("button", { name: "Run all" }).click();
    await page.waitForFunction(() => document.querySelectorAll("[data-probe-status]").length === 8, null, { timeout: 20_000 });
    return sidebar().getByText(/^Expected \d+/).count();
  })();
  if (mismatches > 0) throw new Error(`${mismatches} checks answered differently than expected for Guest`);
});

// ---------------------------------------------------------------- live binding
await step("bound repository stays closed without an auth policy", async () => {
  await page.goto(`${base}/?mode=live#repo=agent-checkout-app`);
  await visible(page.getByText("Live access is off").first());
  const status = await page.evaluate(async () => (await fetch("/api/artifacts/namespaces/default/repos")).status);
  if (status !== 401) throw new Error(`expected 401, got ${status}`);
});

// ---------------------------------------------------------------- Memory Garden (local simulator)
const main = () => page.locator("main");
const garden = (query = "") => `${base}/garden${query}`;
const tab = (name) => main().getByRole("tab", { name, exact: true }).click();
const toastText = (text) => visible(page.getByText(text));
async function signInGarden(user) {
  await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/api/garden/session") && response.request().method() === "GET"),
    page.getByLabel("Demo user").selectOption(user),
  ]);
}

await step("garden: signed out sees the sign-in prompt and every read answers 401", async () => {
  await page.goto(garden());
  await visible(page.getByText("Choose a demo user"));
  const status = await page.evaluate(async () => (await fetch("/api/garden/artifacts/namespaces/memory-maya/repos", { credentials: "omit" })).status);
  if (status !== 401) throw new Error(`expected 401, got ${status}`);
});

await step("garden: Maya signs in; seeds the workspaces if the simulator is empty", async () => {
  await signInGarden("maya");
  await visible(page.locator("[data-workspace]"));
  const seed = page.getByRole("button", { name: "Seed demo workspaces" });
  await page.waitForTimeout(1500);
  if (await seed.isVisible()) {
    await seed.click();
    await page.getByRole("button", { name: /checkout-app/ }).first().waitFor({ timeout: 120_000 });
  }
});

await step("gallery: listReposAcross shows Maya's workspaces and names the namespaces she cannot read", async () => {
  await visible(page.getByRole("button", { name: /checkout-app/ }));
  await page.waitForFunction(() => document.querySelectorAll("[data-namespace-error]").length === 2, null, { timeout: 15_000 });
});

await step("timeline: scrub, page older commits, play and see a session diff", async () => {
  await page.goto(garden("?ws=memory-maya/checkout-app"));
  await visible(page.locator("[data-timeline-commit]"));
  const first = await page.locator("[data-timeline-commit]").getAttribute("data-timeline-commit");
  await main().getByRole("button", { name: "Load 10 older" }).click();
  await page.waitForFunction(() => document.body.innerText.includes("20 commits loaded") || document.body.innerText.includes("/ 20"), null, { timeout: 15_000 });
  await page.keyboard.press("Tab");
  await main().getByRole("slider").first().focus();
  await page.keyboard.press("Home");
  await page.waitForFunction((hash) => document.querySelector("[data-timeline-commit]")?.getAttribute("data-timeline-commit") !== hash, first);
  await main().getByRole("button", { name: "Play" }).click();
  await page.waitForTimeout(1500);
  await main().getByRole("button", { name: "Pause" }).click();
  await visible(page.locator("[data-patch]"));
  await visible(page.getByText("Session log"));
  await shot("garden-timeline");
});

await step("agent session: Worker mints a token, runner pushes, the push event arrives", async () => {
  await main().getByRole("button", { name: "Run an agent session" }).click();
  await toastText("Agent session committed");
  await tab("Activity");
  await visible(page.locator('[data-activity="token.minted"] [data-token]'));
  await page.waitForSelector('[data-push-status="received"]', { timeout: 20_000 });
  await visible(page.locator('[data-activity="push"]'));
  await shot("garden-activity");
});

await step("dream: the messy seeded dream is flagged and discarded", async () => {
  await tab("Dream");
  const messy = main().getByRole("button", { name: /^dream\/2026-11-23$/ });
  if (await messy.isVisible().catch(() => false)) {
    await messy.click();
    await visible(page.getByText("This dream deletes facts without merging them"));
    await main().getByRole("button", { name: "Discard" }).click();
    await toastText("Discarded dream/2026-11-23");
  }
});

await step("dream: Dream now writes a dream branch; review in Kumo compare; approve", async () => {
  await main().getByRole("button", { name: "Dream now" }).click();
  await toastText(/Dream written to dream\//);
  await visible(page.getByText(/compareBranches from the merge base/));
  await visible(page.getByText(/^dream: write report for /));
  await shot("garden-dream");
  await main().getByRole("button", { name: "Review in Kumo compare" }).click();
  await page.waitForFunction(() => location.hash.includes("tab=compare"));
  await visible(block());
  await tab("Dream");
  await main().getByRole("button", { name: "Approve and merge" }).click();
  await toastText(/Merged dream\/.* into main/);
});

await step("forks: forkRepo plus a strategy adds a scorecard column", async () => {
  await tab("Forks");
  await visible(page.getByRole("table", { name: "Scorecard" }));
  const before = await page.getByRole("table", { name: "Scorecard" }).locator("thead th").count();
  await main().getByRole("button", { name: "Fork and try conservative" }).click();
  await toastText(/Forked to checkout-app--conservative/);
  await page.waitForFunction((count) => document.querySelectorAll('table[aria-label="Scorecard"] thead th').length > count, before, { timeout: 20_000 });
  await visible(page.getByText(/files, \+\d+ −\d+/));
  await shot("garden-forks");
});

await step("retro: select lines, add a note to the agent context tray, commit a correction", async () => {
  await tab("Retro");
  await visible(page.locator("[data-retro-file] [data-line]"));
  await page.locator('[data-line="6"]').click();
  await page.locator('[data-line="8"]').click({ modifiers: ["Shift"] });
  await visible(page.getByText(/Selected lessons\/.*:L6-L8@/));
  await page.getByLabel("Note").fill("This lesson is too vague to act on.");
  await main().getByRole("button", { name: "Add to agent context" }).click();
  await visible(page.getByLabel("Prompt for the next agent"));
  const prompt = await page.getByLabel("Prompt for the next agent").innerText();
  if (!prompt.includes("This lesson is too vague")) throw new Error("the prompt is missing the note");
  await shot("garden-retro");
  await main().getByRole("button", { name: "Commit as correction" }).click();
  await toastText("Correction committed");
});

await step("health: churn, reverted lessons, last changed, tag and roll back to known-good", async () => {
  await tab("Health");
  await page.getByText("Churning").first().waitFor({ timeout: 60_000 });
  await visible(page.locator("[data-reverted]"));
  await visible(page.locator("[data-last-changed='facts'] tbody tr td button"));
  await shot("garden-health");
  await main().getByRole("button", { name: "Tag main as known-good" }).click();
  await toastText("Tagged known-good");
  await main().getByRole("button", { name: "Run an agent session" }).click();
  await toastText("Agent session committed");
  await page.waitForFunction(() => !document.querySelector("button[disabled]")?.textContent?.includes("Roll back"), null, { timeout: 20_000 }).catch(() => {});
  const rollback = main().getByRole("button", { name: "Roll back to known-good" });
  await page.waitForFunction(() => [...document.querySelectorAll("button")].some((b) => b.textContent?.includes("Roll back to known-good") && !b.disabled), null, { timeout: 20_000 });
  await rollback.click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Roll back" }).click();
  await toastText("Rolled back to known-good");
});

await step("connections: graph of linked memory, search, open a file in the Kumo block", async () => {
  await tab("Connections");
  await page.waitForFunction(() => Number(document.querySelector("[data-graph-nodes]")?.getAttribute("data-graph-nodes")) > 10, null, { timeout: 20_000 });
  await page.getByLabel("Search memory").fill("payments");
  await visible(page.locator("[data-hit]"));
  await shot("garden-connections");
  const path = await page.locator("[data-hit]").first().getAttribute("data-hit");
  await page.locator("[data-hit]").first().click();
  await page.waitForFunction(() => location.search.includes("tab=browse"));
  await visible(block());
  await page.waitForFunction((file) => location.hash.includes(encodeURIComponent(file).replace(/%2F/g, "/")) || location.hash.includes(file), path, { timeout: 15_000 });
});

await step("access: every Memory Garden check answers as expected for Maya", async () => {
  await tab("Access");
  await main().getByRole("button", { name: "Run all" }).click();
  await page.waitForFunction(() => document.querySelectorAll("[data-probe-match]").length === 8, null, { timeout: 60_000 });
  const mismatches = await page.locator('[data-probe-match="no"]').count();
  if (mismatches > 0) throw new Error(`${mismatches} checks answered differently than expected`);
  await shot("garden-access");
});

await step("Sam reads Maya's memory but cannot write it, and every check holds for him", async () => {
  await signInGarden("sam");
  await page.goto(garden("?ws=memory-maya/checkout-app"));
  await visible(page.getByText("Read only"));
  if (await main().getByRole("button", { name: "Run an agent session" }).isEnabled()) throw new Error("Run an agent session is enabled for a reader");
  const status = await page.evaluate(async () => (await fetch("/api/garden/repos/memory-maya/checkout-app/dream", { method: "POST", headers: { "content-type": "application/json" }, body: "{}" })).status);
  if (status !== 403) throw new Error(`a reader's dream answered ${status}`);
  await tab("Access");
  await main().getByRole("button", { name: "Run all" }).click();
  await page.waitForFunction(() => document.querySelectorAll("[data-probe-match]").length === 8, null, { timeout: 60_000 });
  const mismatches = await page.locator('[data-probe-match="no"]').count();
  if (mismatches > 0) throw new Error(`${mismatches} checks answered differently than expected for Sam`);
});

await step("Priya cannot read Maya's memory", async () => {
  await signInGarden("priya");
  const status = await page.evaluate(async () => (await fetch("/api/garden/artifacts/namespaces/memory-maya/repos/checkout-app/_sdk/refs")).status);
  if (status !== 403) throw new Error(`expected 403, got ${status}`);
});

await step("gallery: create a workspace by forking the starter template", async () => {
  await page.goto(garden());
  await visible(page.locator("[data-workspace]"));
  const name = `smoke-${Date.now().toString(36)}`;
  await page.getByLabel("Workspace name").fill(name);
  await main().getByRole("button", { name: "Create workspace" }).click();
  await toastText(`Created memory-priya/${name}`);
  await visible(page.locator(`[data-workspace="memory-priya/${name}"]`));
});

if (pageErrors.length) {
  failures++;
  console.log(`FAIL  page errors\n      ${pageErrors.join("\n      ")}`);
}
await browser.close();
console.log(failures ? `\n${failures} failed` : "\nAll smoke checks passed");
process.exit(failures ? 1 : 0);
