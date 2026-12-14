// Measures what the extension costs on a real pull request, by loading the
// Files changed page with and without it, then scrolling to the bottom.
//
//   node scripts/benchmark.cjs https://github.com/oven-sh/bun/pull/44968/files
//
// Needs network access to github.com and Playwright with Chromium.
const { chromium } = require('playwright');
const fs = require('fs');
const os = require('os');
const path = require('path');

const ext = path.resolve(__dirname, '..');
const url = process.argv[2];
if (!url) throw new Error('Pass a pull request Files changed URL.');

const METRICS = ['ScriptDuration', 'LayoutDuration', 'RecalcStyleDuration', 'TaskDuration', 'LayoutCount', 'RecalcStyleCount', 'JSHeapUsedSize', 'Nodes'];

async function run(withExtension) {
  const ctx = await chromium.launchPersistentContext(fs.mkdtempSync(path.join(os.tmpdir(), 'prfg-bench-')), {
    headless: true,
    channel: 'chromium',
    viewport: { width: 1440, height: 1000 },
    args: withExtension ? [`--disable-extensions-except=${ext}`, `--load-extension=${ext}`] : ['--disable-extensions'],
  });
  const page = await ctx.newPage();
  await page.addInitScript(() => {
    try { localStorage.setItem('prfg-debug', '1'); } catch {}
    window.__longTasks = [];
    new PerformanceObserver((list) => { for (const e of list.getEntries()) window.__longTasks.push(Math.round(e.duration)); }).observe({ type: 'longtask', buffered: true });
  });
  const cdp = await ctx.newCDPSession(page);
  await cdp.send('Performance.enable');
  const metrics = async () => Object.fromEntries((await cdp.send('Performance.getMetrics')).metrics.filter((m) => METRICS.includes(m.name)).map((m) => [m.name, m.value]));

  const start = Date.now();
  await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 120000 });
  // Wait until the tree is in and GitHub has stopped adding diffs.
  let last = -1, stable = 0, panelAt = null;
  for (let i = 0; i < 120 && stable < 4; i++) {
    await page.waitForTimeout(1000);
    const state = await page.evaluate(() => ({
      diffs: document.querySelectorAll('.file-header[data-path], [id^="diff-"][data-details-container-group]').length,
      tree: document.querySelectorAll('[role="tree"] [role="treeitem"]').length,
      panel: !!document.querySelector('#prfg-panel')?.shadowRoot.querySelector('.prfg-group'),
    }));
    if (state.panel && panelAt == null) panelAt = Date.now() - start;
    const key = state.diffs * 100000 + state.tree;
    stable = key === last && state.tree > 0 ? stable + 1 : 0;
    last = key;
  }
  const loaded = await metrics();
  const loadedAt = Date.now() - start;

  // Scroll through the whole page the way a reviewer would.
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  let steps = 0;
  for (let y = 0; y < height && steps < 400; y += 900, steps++) {
    await page.evaluate((top) => window.scrollTo(0, top), y);
    await page.waitForTimeout(60);
  }
  await page.waitForTimeout(1000);
  const scrolled = await metrics();
  const result = await page.evaluate(() => ({
    files: document.querySelector('#prfg-panel')?.shadowRoot.querySelectorAll('.prfg-file').length, // rows drawn so far, not every file
    treeFiles: document.querySelectorAll('[role="tree"] [role="treeitem"]:not([aria-expanded]):not(:has(> [role="group"]))').length,
    diffs: document.querySelectorAll('.file-header[data-path]').length,
    longTasks: window.__longTasks,
    perf: JSON.parse(document.documentElement.dataset.prfgPerf || '{}'),
  }));
  await ctx.close();
  return { withExtension, loaded, scrolled, loadedAt, panelAt, height, steps, ...result };
}

const ms = (s) => `${Math.round(s * 1000)}ms`;
(async () => {
  console.log(url);
  const runs = [await run(false), await run(true)];
  for (const r of runs) {
    const scroll = Object.fromEntries(METRICS.map((m) => [m, r.scrolled[m] - r.loaded[m]]));
    console.log(`\n${r.withExtension ? 'WITH extension' : 'WITHOUT extension'}: ${r.diffs} diffs on the page, page ${r.height}px, loaded in ${r.loadedAt}ms${r.panelAt ? `, panel shown at ${r.panelAt}ms with ${r.files} files` : ''}`);
    console.log(`  loading:   script ${ms(r.loaded.ScriptDuration)}, layout ${ms(r.loaded.LayoutDuration)} (${r.loaded.LayoutCount}x), style ${ms(r.loaded.RecalcStyleDuration)} (${r.loaded.RecalcStyleCount}x), heap ${Math.round(r.loaded.JSHeapUsedSize / 1e6)}MB, DOM nodes ${r.loaded.Nodes}`);
    console.log(`  scrolling: script ${ms(scroll.ScriptDuration)}, layout ${ms(scroll.LayoutDuration)} (${scroll.LayoutCount}x), style ${ms(scroll.RecalcStyleDuration)} (${scroll.RecalcStyleCount}x)`);
    const lt = r.longTasks;
    console.log(`  tasks over 50ms: ${lt.length}, longest ${lt.length ? Math.max(...lt) : 0}ms, total ${lt.reduce((a, b) => a + b, 0)}ms`);
    if (r.withExtension) {
      for (const [name, e] of Object.entries(r.perf)) console.log(`  extension ${name}: ${e.calls} calls, ${Math.round(e.ms)}ms total, slowest ${Math.round(e.max)}ms`);
    }
  }
})();
