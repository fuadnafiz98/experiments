// Loads the content script into a stand-in PR page and drives it in Chromium.
// Run with: npm run test:browser (needs Playwright and Chromium).
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { page as fixturePage, PATHS, digest, statusOf, countsOf } from "./fixture/build.mjs";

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
    res.end(fixturePage({ classic: LAYOUT === "classic" }).replace("</head>", '<link rel="stylesheet" href="/src/content.css"><link rel="stylesheet" href="/src/file-icons.css"></head>')
      .replace("</body>", '<script src="/src/classify.js"></script><script src="/src/file-icons.js"></script><script src="/src/content.js"></script></body>'));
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

test("the eye button hides a group's diffs and collapses it", async () => {
  const testDiff = `#diff-${digest("apps/matgpt-backend/tests/test_chat_api.py")}`;
  const eye = '#prfg-panel .prfg-group[data-group="tests"] .prfg-eye';
  assert.equal(await page.isVisible(testDiff), true);
  await page.click(eye);
  assert.equal(await page.isVisible(testDiff), false);
  assert.equal(await page.$('#prfg-panel .prfg-group[data-group="tests"] .prfg-file'), null);
  assert.equal(await page.getAttribute(eye, "aria-pressed"), "true");
  await page.click(eye);
  assert.equal(await page.isVisible(testDiff), true);
});

test("shows each file's change status and line counts", async () => {
  for (const path of PATHS) {
    const row = `#prfg-panel .prfg-file[title="${path}"]`;
    assert.equal(await page.getAttribute(row, "data-status"), statusOf(path), path);
    const { additions, deletions } = countsOf(path);
    const expected = [additions && `+${additions}`, deletions && `−${deletions}`].filter(Boolean).join("");
    assert.equal((await page.textContent(`${row} .prfg-stats`)).trim(), expected, path);
    assert.ok(await page.$(`${row} .prfg-icon svg use`), `${path} has an icon`);
  }
});

test("a group header sums its files' line counts", async () => {
  const tests = PATHS.filter((p) => p.includes("test"));
  const additions = tests.reduce((n, p) => n + countsOf(p).additions, 0);
  assert.equal(await page.textContent('#prfg-panel .prfg-group[data-group="tests"] .prfg-group-header .prfg-add'), `+${additions}`);
});

test("GitHub's filter box filters the grouped panel", async () => {
  await page.fill('input[aria-label="Filter files"]', "approval");
  const titles = await page.$$eval("#prfg-panel .prfg-file", (els) => els.map((e) => e.title));
  assert.deepEqual(titles.sort(), ["apps/web/src/components/WebSearchApproval.test.tsx", "apps/web/src/components/WebSearchApproval.tsx"]);
  await page.fill('input[aria-label="Filter files"]', "");
});

test("folder view restores GitHub's tree", async () => {
  await page.click("#prfg-panel .prfg-view-link");
  assert.equal(await page.isVisible('[role="tree"]'), true);
  assert.equal(await page.$("#prfg-panel .prfg-group"), null);
  await page.click("#prfg-panel .prfg-view-link");
  assert.equal(await page.isVisible('[role="tree"]'), false);
});

test("collapsing a group keeps the count", async () => {
  await page.click('#prfg-panel .prfg-group[data-group="docs"] .prfg-group-toggle');
  assert.equal(await page.$('#prfg-panel .prfg-group[data-group="docs"] .prfg-file'), null);
  await page.click('#prfg-panel .prfg-group[data-group="docs"] .prfg-group-toggle');
});

test("each file gets its language icon", async () => {
  const icons = Object.fromEntries(
    await page.$$eval("#prfg-panel .prfg-file", (rows) => rows.map((r) => [r.title, r.querySelector(".prfg-icon").dataset.icon])),
  );
  assert.equal(icons["apps/matgpt-backend/src/apps/chat/api/chat_api.py"], "python");
  assert.equal(icons["apps/web/src/components/WebSearchApproval.tsx"], "react");
  assert.equal(icons["docs/checkpointing.md"], "markdown");
  assert.equal(icons["docker-compose.yml"], "docker");
  assert.equal(await page.$$eval("#prfg-icon-sprite symbol", (s) => s.length), 72);
  const color = await page.$eval('#prfg-panel .prfg-icon[data-icon="python"]', (e) => getComputedStyle(e).color);
  assert.equal(color, "rgb(26, 133, 212)"); // Pierre's light-mode blue
});
