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

test("a large pull request opens on the panel's first file, not GitHub's", async () => {
  // GitHub lists a generated lockfile first; the panel starts with implementation.
  const html = virtualPage(["a/uv.lock", ...virtualPaths(300)], "absolute");
  const server = createServer(async (req, res) => {
    if (req.url.startsWith("/src/")) {
      res.setHeader("content-type", req.url.endsWith(".css") ? "text/css" : "text/javascript");
      return res.end(await readFile(new URL("." + req.url, root)));
    }
    res.setHeader("content-type", "text/html");
    res.end(html.replace("</head>", '<link rel="stylesheet" href="/src/content.css"></head>')
      .replace("</body>", '<script src="/src/classify.js"></script><script src="/src/file-icons.js"></script><script src="/src/content.js"></script></body>'));
  });
  await new Promise((r) => server.listen(0, r));
  browser ||= await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  try {
    await page.goto(`http://localhost:${server.address().port}/o/r/pull/1/changes`);
    const first = await page.waitForFunction(() => document.getElementById("prfg-panel")?.shadowRoot?.querySelector(".prfg-file")?.title);
    const panelFirst = await first.jsonValue();
    assert.notEqual(panelFirst, "a/uv.lock");
    // The diff at the top of the page becomes the panel's first file, and it is the one highlighted.
    await page.waitForFunction((p) => {
      const top = [...document.querySelectorAll('[id^="diff-"]')].find((d) => { const r = d.getBoundingClientRect(); return r.bottom > 5 && r.top < 200; });
      return top?.textContent.endsWith(p);
    }, panelFirst, { timeout: 4000 });
    const current = await page.evaluate(() => document.getElementById("prfg-panel").shadowRoot.querySelector('.prfg-file[aria-current="true"]')?.title);
    assert.equal(current, panelFirst);
  } finally {
    await page.close();
    server.close();
  }
});

test("a link to a particular diff is left alone", async () => {
  const paths = ["a/uv.lock", ...virtualPaths(40)];
  const html = virtualPage(paths, "absolute");
  const server = createServer(async (req, res) => {
    if (req.url.startsWith("/src/")) {
      res.setHeader("content-type", req.url.endsWith(".css") ? "text/css" : "text/javascript");
      return res.end(await readFile(new URL("." + req.url, root)));
    }
    res.setHeader("content-type", "text/html");
    res.end(html.replace("</body>", '<script src="/src/classify.js"></script><script src="/src/file-icons.js"></script><script src="/src/content.js"></script></body>'));
  });
  await new Promise((r) => server.listen(0, r));
  browser ||= await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  try {
    await page.goto(`http://localhost:${server.address().port}/o/r/pull/1/changes#diff-0000`);
    await page.waitForFunction(() => document.getElementById("prfg-panel")?.shadowRoot?.querySelector(".prfg-file"));
    await page.waitForTimeout(1200);
    assert.equal(await page.evaluate(() => scrollY), 0);
  } finally {
    await page.close();
    server.close();
  }
});
