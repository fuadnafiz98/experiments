// The signed-in page virtualizes large pull requests: only diffs near the
// viewport exist, placed by GitHub's own code. The extension must leave that
// list alone, or scrolling jumps and the page goes blank.
// Run with: npm run test:browser (needs Playwright and Chromium).
import { test, after } from "node:test";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { readFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { virtualPage, virtualPaths } from "./fixture/virtual.mjs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const root = new URL("../", import.meta.url);
let browser;

after(() => browser?.close());

async function scrollThrough(mode, withExtension) {
  const html = virtualPage(virtualPaths(300), mode);
  const server = createServer(async (req, res) => {
    if (req.url.startsWith("/src/")) {
      res.setHeader("content-type", req.url.endsWith(".css") ? "text/css" : "text/javascript");
      return res.end(await readFile(new URL("." + req.url, root)));
    }
    res.setHeader("content-type", "text/html");
    res.end(withExtension
      ? html.replace("</head>", '<link rel="stylesheet" href="/src/content.css"></head>')
          .replace("</body>", '<script src="/src/classify.js"></script><script src="/src/file-icons.js"></script><script src="/src/content.js"></script></body>')
      : html);
  });
  await new Promise((r) => server.listen(0, r));
  browser ||= await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.goto(`http://localhost:${server.address().port}/o/r/pull/1/changes`);
  if (withExtension) await page.waitForFunction(() => document.getElementById("prfg-panel")?.shadowRoot?.querySelector(".prfg-file"));
  await page.waitForTimeout(500);
  const steps = [];
  for (let i = 0; i < 40; i++) {
    await page.mouse.move(800, 400);
    await page.mouse.wheel(0, 400);
    await page.waitForTimeout(60);
    steps.push(await page.evaluate(() => ({
      y: Math.round(scrollY),
      inView: [...document.querySelectorAll('[id^="diff-"]')].filter((d) => { const r = d.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; }).length,
    })));
  }
  const touched = await page.evaluate(() => document.querySelectorAll(".prfg-ordered, .prfg-contents").length + [...document.querySelectorAll("[style]")].filter((e) => e.style.order).length);
  await page.close();
  server.close();
  return { steps, touched };
}

for (const mode of ["absolute", "spacer"]) {
  test(`scrolling a virtualized diff list (${mode}) is the same as without the extension`, async () => {
    const without = await scrollThrough(mode, false);
    const withExt = await scrollThrough(mode, true);
    assert.equal(withExt.touched, 0, "no diff or wrapper is reordered");
    assert.deepEqual(withExt.steps, without.steps);
    assert.ok(withExt.steps.every((s) => s.inView > 0), "diffs stay on screen");
  });
}
