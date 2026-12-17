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

if (pageErrors.length) {
  failures++;
  console.log(`FAIL  page errors\n      ${pageErrors.join("\n      ")}`);
}
await browser.close();
console.log(failures ? `\n${failures} failed` : "\nAll smoke checks passed");
process.exit(failures ? 1 : 0);
