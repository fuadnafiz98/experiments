// Loads the content script into a stand-in PR page and drives it in Chromium.
// Run with: npm run test:browser (needs Playwright and Chromium).
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { page as fixturePage, PATHS, digest } from "./fixture/build.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const root = new URL("../", import.meta.url);

const LAYOUT = process.env.LAYOUT || "react";
let server, browser, page, base;

before(async () => {
  server = createServer(async (req, res) => {
    if (req.url.startsWith("/src/")) {
      res.setHeader("content-type", req.url.endsWith(".css") ? "text/css" : "text/javascript");
      return res.end(await readFile(new URL("." + req.url, root)));
    }
    res.setHeader("content-type", "text/html");
    res.end(fixturePage({ classic: LAYOUT === "classic" }).replace("</head>", '<link rel="stylesheet" href="/src/content.css"></head>')
      .replace("</body>", '<script src="/src/classify.js"></script><script src="/src/content.js"></script></body>'));
  });
  await new Promise((r) => server.listen(0, r));
  base = `http://localhost:${server.address().port}`;
  browser = await chromium.launch();
  page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.goto(`${base}/octo/repo/pull/1080/files`);
  await page.waitForSelector("#prfg-panel .prfg-group");
});

after(async () => {
  if (process.env.SCREENSHOT) await page.screenshot({ path: process.env.SCREENSHOT });
  await browser?.close();
  server?.close();
});

test("reads every file path from the tree and groups it", async () => {
  const groups = await page.$$eval("#prfg-panel .prfg-group", (els) =>
    els.map((g) => [g.dataset.group, g.querySelectorAll(".prfg-file").length]),
  );
  assert.deepEqual(groups, [["implementation", 5], ["tests", 3], ["config", 2], ["docs", 1], ["generated", 1]]);
  const titles = await page.$$eval("#prfg-panel .prfg-file", (els) => els.map((e) => e.title).sort());
  assert.deepEqual(titles, [...PATHS].sort());
});

test("hides GitHub's tree in grouped view", async () => {
  assert.equal(await page.isVisible('[role="tree"]'), false);
});

test("clicking a file clicks GitHub's tree item", async () => {
  await page.click('#prfg-panel .prfg-file[title$="test_chat_api.py"]');
  await page.waitForTimeout(50);
  assert.equal(await page.evaluate(() => window.lastClicked), "apps/matgpt-backend/tests/test_chat_api.py");
  assert.equal(await page.getAttribute('#prfg-panel .prfg-file[title$="test_chat_api.py"]', "aria-current"), "true");
});

test("a group chip hides that group's files and diffs", async () => {
  const testDiff = `#diff-${digest("apps/matgpt-backend/tests/test_chat_api.py")}`;
  assert.equal(await page.isVisible(testDiff), true);
  await page.click('#prfg-panel .prfg-chip[data-group="tests"]');
  assert.equal(await page.isVisible(testDiff), false);
  assert.equal(await page.$('#prfg-panel .prfg-group[data-group="tests"]'), null);
  await page.click('#prfg-panel .prfg-chip[data-group="tests"]');
  assert.equal(await page.isVisible(testDiff), true);
});

test("GitHub's filter box filters the grouped panel", async () => {
  await page.fill('input[aria-label="Filter files"]', "approval");
  const titles = await page.$$eval("#prfg-panel .prfg-file", (els) => els.map((e) => e.title));
  assert.deepEqual(titles.sort(), ["apps/web/src/components/WebSearchApproval.test.tsx", "apps/web/src/components/WebSearchApproval.tsx"]);
  await page.fill('input[aria-label="Filter files"]', "");
});

test("folder view restores GitHub's tree", async () => {
  await page.click("#prfg-panel .prfg-link");
  assert.equal(await page.isVisible('[role="tree"]'), true);
  assert.equal(await page.$("#prfg-panel .prfg-group"), null);
  await page.click("#prfg-panel .prfg-link");
  assert.equal(await page.isVisible('[role="tree"]'), false);
});

test("collapsing a group keeps the count", async () => {
  await page.click('#prfg-panel .prfg-group[data-group="docs"] .prfg-group-header');
  assert.equal(await page.$('#prfg-panel .prfg-group[data-group="docs"] .prfg-file'), null);
  await page.click('#prfg-panel .prfg-group[data-group="docs"] .prfg-group-header');
});
