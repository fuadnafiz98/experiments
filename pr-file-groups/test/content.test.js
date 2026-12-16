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
    res.end(fixturePage({ classic: LAYOUT === "classic" }).replace("</head>", '<link rel="stylesheet" href="/src/content.css"></head>')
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
  assert.deepEqual(groups, [["implementation", 5], ["config", 2], ["docs", 1], ["tests", 3], ["generated", 1]]);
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
  // The sprite holds exactly the icons the panel uses, not all 72.
  const used = [...new Set(Object.values(icons))].map((t) => `prfg-icon-${t}`).sort();
  assert.deepEqual(await page.$$eval("#prfg-icon-sprite symbol", (s) => s.map((x) => x.id).sort()), used);
  const color = await page.$eval('#prfg-panel .prfg-icon[data-icon="python"]', (e) => getComputedStyle(e).color);
  assert.equal(color, "rgb(26, 133, 212)"); // Pierre's light-mode blue
});

test("the panel lines up with GitHub's filter row", async () => {
  const [row, panel] = await page.evaluate(() =>
    [document.querySelector(".filter-row"), document.querySelector("#prfg-panel")].map((e) => {
      const r = e.getBoundingClientRect();
      return [Math.round(r.left), Math.round(r.right)];
    }),
  );
  assert.deepEqual(panel, row);
});

const diffOrder = () =>
  page.$$eval(".Diff-module__file", (diffs) =>
    diffs
      .filter((d) => d.offsetParent !== null)
      .sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top)
      .map((d) => d.querySelector(".file-header").textContent.replace(/^\d+ changes: .*? deletions/, "").trim()),
  );

test("diffs follow the panel's order, and folder view restores GitHub's", async () => {
  const panel = await page.$$eval("#prfg-panel .prfg-file", (rows) => rows.map((r) => r.title));
  assert.deepEqual(await diffOrder(), panel);
  assert.notDeepEqual(panel, PATHS);
  await page.click("#prfg-panel .prfg-view-link");
  assert.deepEqual(await diffOrder(), PATHS);
  await page.click("#prfg-panel .prfg-view-link");
  assert.deepEqual(await diffOrder(), panel);
});

test("a diff GitHub streams in later is put in place before it is styled", async () => {
  const panel = await page.$$eval("#prfg-panel .prfg-file", (rows) => rows.map((r) => r.title));
  const path = panel[1];
  const id = `diff-${digest(path)}`;
  const orderSetBeforeStyle = await page.evaluate(async (id) => {
    // GitHub adds each diff as a new element: on the classic page inside its
    // own <copilot-diff-entry>, on the React page directly in the list.
    const old = document.getElementById(id);
    const box = old.closest("copilot-diff-entry") || old;
    const parent = box.parentElement;
    const next = box.nextSibling;
    const copy = box.cloneNode(true);
    const diff = copy.id === id ? copy : copy.querySelector(`[id="${id}"]`);
    diff.style.removeProperty("order");
    box.remove();
    await new Promise((r) => requestAnimationFrame(() => r()));
    parent.insertBefore(copy, next);
    await Promise.resolve(); // MutationObserver callbacks run here, before the next style pass
    return diff.style.order;
  }, id);
  assert.equal(orderSetBeforeStyle, String(1 - 100000));
  assert.deepEqual(await diffOrder(), panel);
});

test("changes inside a diff do not rebuild the panel", async () => {
  const before = await page.evaluate(() => {
    window.__firstGroup = document.querySelector("#prfg-panel").shadowRoot.querySelector(".prfg-group");
    const diff = document.querySelector('[id^="diff-"]');
    for (let i = 0; i < 50; i++) diff.append(document.createElement("span"));
    return true;
  });
  assert.ok(before);
  assert.equal(await page.evaluate(() => document.querySelector("#prfg-panel").shadowRoot.querySelector(".prfg-group") === window.__firstGroup), true);
});

test("a tree GitHub renders later gets the panel, and is never laid out", async () => {
  const result = await page.evaluate(async () => {
    const old = document.querySelector('[role="tree"]');
    const parent = old.parentElement;
    const copy = old.cloneNode(true);
    copy.classList.remove("prfg-hidden");
    old.remove();
    document.querySelector("#prfg-panel")?.remove();
    await new Promise((r) => setTimeout(r, 50));
    parent.append(copy);
    // One frame for the browser to style the tree, one for the script to react.
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 0))));
    const panel = document.querySelector("#prfg-panel");
    return {
      panelBeforeTree: panel?.nextElementSibling === copy,
      groups: panel?.shadowRoot.querySelectorAll(".prfg-group").length,
      treeHidden: copy.classList.contains("prfg-hidden"),
    };
  });
  assert.deepEqual(result, { panelBeforeTree: true, groups: 5, treeHidden: true });
});

test("the panel follows the page: the file at the top is highlighted and kept in view", async () => {
  const panel = await page.$$eval("#prfg-panel .prfg-file", (rows) => rows.map((r) => r.title));
  for (const path of [panel[7], panel[2], panel.at(-1)]) {
    await page.evaluate((id) => {
      const diff = document.getElementById(id);
      diff.scrollIntoView({ block: "start", behavior: "instant" });
      window.scrollBy(0, 50);
    }, `diff-${digest(path)}`);
    await page.waitForFunction((p) => document.getElementById("prfg-panel").shadowRoot.querySelector('.prfg-file[aria-current="true"]')?.title === p, path, { timeout: 3000 });
    // The sidebar scrolls smoothly and the highlight slides: wait for both to settle.
    const settled = await page
      .waitForFunction((p) => {
        const root = document.getElementById("prfg-panel").shadowRoot;
        const row = [...root.querySelectorAll(".prfg-file")].find((r) => r.title === p);
        const marker = root.querySelector(".prfg-marker");
        const aside = document.querySelector("aside").getBoundingClientRect();
        const box = row.getBoundingClientRect();
        const m = marker.getBoundingClientRect();
        const inView = box.top >= aside.top && box.bottom <= aside.bottom;
        const covers = marker.style.visibility === "visible" && Math.abs(m.top - box.top) < 1 && Math.abs(m.height - box.height) < 1 && !marker.getAnimations().length;
        return inView && covers;
      }, path, { timeout: 3000 })
      .then(() => true, () => false);
    assert.ok(settled, `${path} is scrolled into view in the sidebar, with the highlight on it`);
  }
});

test("files beside a code generator's marker folder move to Generated, even when it arrives later", async () => {
  const dir = "apps/web/src/api/data-platform";
  const classic = LAYOUT === "classic";
  const file = (name, p) => classic
    ? `<li class="ActionList-item" role="treeitem" data-tree-entry-type="file" data-path="${p}"><span data-filterable-item-text hidden>${p}</span><a class="ActionList-content" href="#diff-${digest(p)}"><span class="ActionList-item-label">${name}</span></a></li>`
    : `<li role="treeitem" data-path="${p}"><div class="PRIVATE_TreeView-item-content"><span class="PRIVATE_TreeView-item-content-text"><span>${name}</span></span></div></li>`;
  const folder = (name, inner) => classic
    ? `<li class="ActionList-item" role="treeitem" data-tree-entry-type="directory"><button class="ActionList-content" aria-expanded="true"><span class="ActionList-item-label">${name}</span></button><ul class="ActionList--subGroup" role="group">${inner}</ul></li>`
    : `<li role="treeitem" aria-expanded="true"><div class="PRIVATE_TreeView-item-content"><span class="PRIVATE_TreeView-item-content-text"><span>${name}</span></span></div><ul role="group">${inner}</ul></li>`;
  const groupOf = () => page.evaluate(() => {
    const out = {};
    for (const g of document.querySelector("#prfg-panel").shadowRoot.querySelectorAll(".prfg-group")) {
      const label = g.querySelector(".prfg-group-label, .prfg-label")?.textContent.trim() || g.dataset.group;
      for (const r of g.querySelectorAll(".prfg-file")) out[r.title] = g.dataset.group || label;
    }
    return out;
  });
  const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 50)))));
  // The generated code first, with nothing yet saying it is generated.
  await page.evaluate((html) => document.querySelector('[role="tree"]').insertAdjacentHTML("beforeend", html),
    folder(dir, folder("apis", file("FoldersApi.ts", `${dir}/apis/FoldersApi.ts`)) + folder("models", file("DriveEventKind.ts", `${dir}/models/DriveEventKind.ts`))));
  await page.waitForFunction((p) => document.querySelector("#prfg-panel").shadowRoot.querySelector(`.prfg-file[title="${p}"]`), `${dir}/models/DriveEventKind.ts`);
  let groups = await groupOf();
  assert.equal(groups[`${dir}/apis/FoldersApi.ts`], groups[PATHS[0]], "ordinary code before the marker arrives");
  // Then GitHub adds the generator's marker folder.
  await page.evaluate(([html, d]) => [...document.querySelectorAll('[role="tree"] li')].find((li) => li.textContent.startsWith(d) && !li.dataset.path).querySelector('[role="group"]').insertAdjacentHTML("afterbegin", html),
    [folder(".openapi-generator", file("FILES", `${dir}/.openapi-generator/FILES`)), dir]);
  await page.waitForFunction((p) => document.querySelector("#prfg-panel").shadowRoot.querySelector(`.prfg-file[title="${p}"]`), `${dir}/.openapi-generator/FILES`);
  await settle();
  groups = await groupOf();
  const generated = groups["uv.lock"];
  for (const p of ["apis/FoldersApi.ts", "models/DriveEventKind.ts", ".openapi-generator/FILES"]) assert.equal(groups[`${dir}/${p}`], generated, p);
  assert.notEqual(groups[PATHS[0]], generated);
});
