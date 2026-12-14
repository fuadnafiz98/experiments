// GitHub's scripts can replace the sidebar (and the diffs) after the panel is
// up, as when its React page finishes starting up. No frame may be drawn
// without the panel, and line counts must come back without waiting.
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

for (const how of ["replaces the sidebar", "removes only the panel"]) test(`the panel survives when GitHub ${how}, and when it redraws the diffs`, async () => {
  const html = fixturePage({ classic: false })
    .replace("</head>", '<link rel="stylesheet" href="/src/content.css"></head>')
    .replace("</body>", '<script src="/src/classify.js"></script><script src="/src/file-icons.js"></script><script src="/src/content.js"></script></body>');
  const server = createServer(async (req, res) => {
    if (req.url.startsWith("/src/")) {
      res.setHeader("content-type", req.url.endsWith(".css") ? "text/css" : "text/javascript");
      return res.end(await readFile(new URL("." + req.url, root)));
    }
    res.setHeader("content-type", "text/html");
    res.end(html);
  });
  await new Promise((r) => server.listen(0, r));
  browser ||= await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  await page.goto(`http://localhost:${server.address().port}/octo/repo/pull/1080/files`);
  await page.waitForFunction(() => document.getElementById("prfg-panel")?.shadowRoot?.querySelector(".prfg-file .prfg-stats")?.textContent);
  // Past the first seconds, when the extension stops watching the whole page.
  await page.waitForTimeout(8500);
  const result = await page.evaluate(async (how) => {
    const frames = [];
    let stop = false;
    const tick = () => {
      const host = document.getElementById("prfg-panel");
      const rows = host?.isConnected ? host.shadowRoot.querySelectorAll(".prfg-file").length : 0;
      const counted = host?.isConnected ? [...host.shadowRoot.querySelectorAll(".prfg-file .prfg-stats")].filter((s) => s.textContent).length : 0;
      frames.push({ rows, counted });
      if (!stop) requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    await new Promise((r) => setTimeout(r, 100));
    // Like a React render: fresh copies of the sidebar and of every diff.
    if (how === "replaces the sidebar") {
      const nav = document.querySelector("aside nav");
      const fresh = nav.cloneNode(true);
      fresh.querySelector("#prfg-panel")?.remove();
      nav.replaceWith(fresh);
    } else {
      // React dropping a node it did not render, keeping its own tree.
      document.getElementById("prfg-panel").remove();
    }
    await new Promise((r) => setTimeout(r, 200));
    for (const diff of document.querySelectorAll('[id^="diff-"]')) {
      const copy = diff.cloneNode(true);
      copy.className = "";
      diff.replaceWith(copy);
    }
    await new Promise((r) => setTimeout(r, 400));
    stop = true;
    return { frames, sameHost: document.getElementById("prfg-panel")?.isConnected };
  }, how);
  await page.close();
  server.close();
  assert.ok(result.sameHost, "the panel is back");
  assert.ok(result.frames.length > 10, "frames were recorded");
  assert.deepEqual(result.frames.filter((f) => !f.rows), [], "every frame shows the panel");
  const before = result.frames[0].counted;
  assert.ok(before > 0, "rows had counts before");
  assert.deepEqual(result.frames.filter((f) => f.counted < before), [], "counts never disappear");
});
