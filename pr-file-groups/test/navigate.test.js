// Switching from a pull request's Conversation tab to Files changed without a
// page load, as GitHub does: no frame may show GitHub's diffs before the
// panel is up and the diffs are in the panel's order.
// Run with: npm run test:browser (needs Playwright and Chromium).
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { page as fixturePage } from "./fixture/build.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const root = new URL("../", import.meta.url);
let browser;
after(() => browser?.close());

for (const layout of ["react", "classic"]) {
  test(`switching to Files changed shows no frame without the panel (${layout})`, async () => {
    const files = fixturePage({ classic: layout === "classic" });
    const head = files.slice(files.indexOf("<style>"), files.indexOf("</head>"));
    const body = files.slice(files.indexOf("<body>") + 6, files.indexOf("<script>"));
    const conversation = `<!doctype html><html><head><meta charset="utf-8">${head}<link rel="stylesheet" href="/src/content.css"></head><body>
<main><a id="files-tab" href="/octo/repo/pull/1080/files">Files changed</a><p>Conversation</p></main>
<script>
  document.getElementById("files-tab").addEventListener("click", (e) => {
    e.preventDefault();
    history.pushState({}, "", "/octo/repo/pull/1080/files");
    // GitHub draws the new tab a moment after changing the URL.
    setTimeout(() => { document.body.innerHTML = ${JSON.stringify(body)}; }, 30);
  });
</script>
<script src="/src/classify.js"></script><script src="/src/file-icons.js"></script><script src="/src/content.js"></script></body></html>`;
    const server = createServer(async (req, res) => {
      if (req.url.startsWith("/src/")) {
        res.setHeader("content-type", req.url.endsWith(".css") ? "text/css" : "text/javascript");
        return res.end(await readFile(new URL("." + req.url, root)));
      }
      res.setHeader("content-type", "text/html");
      res.end(conversation);
    });
    await new Promise((r) => server.listen(0, r));
    browser ||= await chromium.launch();
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    await page.goto(`http://localhost:${server.address().port}/octo/repo/pull/1080`);
    await page.waitForTimeout(300);
    // Record, in each frame just before it is painted, what the page shows.
    await page.evaluate(() => {
      window.frames_ = [];
      const tick = () => {
        const diffs = [...document.querySelectorAll('[id^="diff-"]')].filter((d) => d.getClientRects().length);
        const panel = document.getElementById("prfg-panel")?.shadowRoot;
        const rows = panel ? [...panel.querySelectorAll(".prfg-file")].map((r) => r.title) : [];
        const shown = diffs.map((d) => ({ y: d.getBoundingClientRect().top, p: d.querySelector(".file-header").textContent.replace(/.*deletions/, "").trim() }))
          .sort((a, b) => a.y - b.y).map((d) => d.p);
        const treeShown = [...document.querySelectorAll('[role="tree"]')].some((t) => t.checkVisibility?.() ?? t.getClientRects().length);
        if (diffs.length || treeShown) window.frames_.push({ diffs: diffs.length, panel: rows.length, treeShown, inOrder: rows.length > 0 && JSON.stringify(shown) === JSON.stringify(rows.filter((p) => shown.includes(p))) });
        if (window.frames_.length < 60) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
    await page.click("#files-tab");
    await page.waitForTimeout(1500);
    const frames = await page.evaluate(() => window.frames_);
    await page.close();
    server.close();
    assert.ok(frames.length > 5, "the files view was drawn");
    const bad = frames.filter((f) => f.treeShown || !f.panel || !f.inOrder);
    assert.deepEqual(bad, [], "every frame showing diffs already has the panel, in its order");
  });
}
