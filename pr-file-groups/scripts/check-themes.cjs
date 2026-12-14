// Usage: node scripts/check-themes.cjs [theme,theme,...] [screenshot folder]
// Needs network access to github.com and Playwright with Chromium.
// Set PR_URL to check another pull request's Files changed page.
// Applies every GitHub theme to a real PR page with the extension loaded,
// screenshots the panel and reports WCAG contrast for each kind of text.
const { chromium } = require('playwright');
const path = require('path');
const ext = path.resolve(__dirname, '..');
const out = path.resolve(process.argv[3] || 'theme-screenshots');
require('fs').mkdirSync(out, { recursive: true });

(async () => {
  const ctx = await chromium.launchPersistentContext(require('fs').mkdtempSync(path.join(require('os').tmpdir(), 'prfg-')), {
    headless: true, channel: 'chromium', viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2,
    args: [`--disable-extensions-except=${ext}`, `--load-extension=${ext}`],
  });
  const p = await ctx.newPage();
  await p.goto(process.env.PR_URL || 'https://github.com/cli/cli/pull/15235/files', { waitUntil: 'domcontentloaded', timeout: 90000 });
  await p.waitForSelector('#prfg-panel .prfg-group');
  await p.waitForTimeout(4000);
  const files = await p.$$('#prfg-panel .prfg-file');
  await files[1].click(); // active card
  await p.waitForTimeout(500);
  // hide the last group so the hidden-group style is covered too
  const lastGroup = await p.$$('#prfg-panel .prfg-group .prfg-eye');
  if (lastGroup.length > 1) await lastGroup.at(-1).click({ force: true });
  await p.waitForTimeout(300);

  const themes = (process.argv[2] || '').split(',').filter(Boolean);
  const all = themes.length ? themes : await p.$$eval('link[data-color-theme]', (l) => l.map((x) => x.dataset.colorTheme));
  const failures = [];
  for (const theme of all) {
    const mode = theme.startsWith('dark') ? 'dark' : 'light';
    await p.evaluate(async ({ theme, mode }) => {
      const link = document.querySelector(`link[data-color-theme="${theme}"]`);
      if (!link.getAttribute('href')) {
        await new Promise((resolve) => { link.onload = resolve; link.onerror = resolve; link.href = link.dataset.href; });
      }
      const html = document.documentElement;
      html.setAttribute('data-color-mode', mode);
      html.setAttribute(`data-${mode}-theme`, theme);
    }, { theme, mode });
    await p.mouse.move(1000, 500);
    await p.hover('#prfg-panel .prfg-group[data-group="implementation"] .prfg-group-label');
    await p.waitForTimeout(300);

    const report = await p.evaluate(() => {
      const parse = (c) => {
        const m = c.match(/rgba?\(([^)]+)\)/);
        if (m) { const [r, g, b, a = 1] = m[1].split(/[ ,/]+/).filter(Boolean).map(Number); return [r, g, b, a]; }
        // color(srgb r g b / a) form
        const s = c.match(/color\(srgb ([^)]+)\)/);
        if (s) { const [r, g, b, a = 1] = s[1].replace('/', ' ').split(/\s+/).filter(Boolean).map(Number); return [r * 255, g * 255, b * 255, a]; }
        return [0, 0, 0, 0];
      };
      const over = (top, under) => { const a = top[3]; return [0, 1, 2].map((i) => top[i] * a + under[i] * (1 - a)).concat(1); };
      const bgOf = (el) => {
        const chain = [];
        for (let n = el; n; n = n.parentElement || n.getRootNode().host) chain.push(parse(getComputedStyle(n).backgroundColor));
        let color = [255, 255, 255, 1];
        if (getComputedStyle(document.documentElement).colorScheme.includes('dark')) color = [0, 0, 0, 1];
        for (const c of chain.reverse()) color = over(c, color);
        return color;
      };
      const lum = ([r, g, b]) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }; return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b); };
      const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
      const check = (label, sel, min) => {
        const el = document.getElementById('prfg-panel').shadowRoot.querySelector(sel); // the panel is in a shadow root
        if (!el) return { label, missing: true };
        const bg = bgOf(el);
        const fg = over(parse(getComputedStyle(el).color), bg);
        return { label, ratio: Math.round(contrast(fg, bg) * 100) / 100, min };
      };
      return {
        pageBg: getComputedStyle(document.body).backgroundColor,
        checks: [
          check('group label', '.prfg-group[data-group="implementation"] .prfg-group-label', 4.5),
          check('group count', '.prfg-group[data-group="implementation"] .prfg-count', 4.5),
          check('group +total', '.prfg-group-header .prfg-add', 4.5),
          check('folder name', '.prfg-dir .prfg-name', 4.5),
          check('modified file', '.prfg-file[data-status="modified"]:not([aria-current]) .prfg-name', 4.5),
          check('active file', '.prfg-file[aria-current="true"] .prfg-name', 4.5),
          check('file +', '.prfg-file .prfg-add', 4.5),
          check('file −', '.prfg-file .prfg-del', 4.5),
          check('hidden group', '.prfg-group[data-hidden] .prfg-group-label', 4.5),
          check('python icon', '.prfg-icon[data-icon="python"]', 3),
          check('typescript icon', '.prfg-icon[data-icon="typescript"]', 3),
          check('rust icon', '.prfg-icon[data-icon="rust"]', 3),
          check('go icon', '.prfg-icon[data-icon="go"]', 3),
          check('markdown icon', '.prfg-icon[data-icon="markdown"]', 3),
          check('eye (hover)', '.prfg-group[data-group="implementation"] .prfg-eye', 3),
          check('folder tree link', '.prfg-view-link', 4.5),
        ],
      };
    });
    const bad = report.checks.filter((c) => !c.missing && c.ratio < c.min);
    for (const b of bad) failures.push(`${theme}: ${b.label} ${b.missing ? 'missing' : b.ratio + ' < ' + b.min}`);
    console.log(`${theme.padEnd(32)} bg ${report.pageBg.padEnd(20)} ${report.checks.filter((c) => !c.missing).map((c) => `${c.label} ${c.ratio}`).join(' | ')}`);
    const box = await p.$eval('#prfg-panel', (e) => { const r = e.getBoundingClientRect(); return { x: r.x - 12, y: Math.max(r.y - 12, 0), width: r.width + 24, height: Math.min(r.height + 24, 640) }; });
    await p.screenshot({ path: `${out}/${theme}.png`, clip: box });
  }
  console.log(failures.length ? `\nBELOW WCAG:\n${failures.join('\n')}` : '\nall checks meet WCAG minimums');
  await ctx.close();
})();
