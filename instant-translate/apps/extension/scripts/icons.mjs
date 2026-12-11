// Renders the toolbar icons into public/icons with the design system's Allo font and ink colour.
// Run with: node scripts/icons.mjs
import { resolve } from "node:path"
import { readFile } from "node:fs/promises"
import { createRequire } from "node:module"

// Uses the Playwright that is installed with the browser (CommonJS resolution also searches NODE_PATH).
const { chromium } = createRequire(import.meta.url)("playwright")

const root = resolve(import.meta.dirname, "..")
const fontFile = await readFile(resolve(root, "../../packages/ui/src/fonts/AlloVariableFriendly.woff2"))
const font = `data:font/woff2;base64,${fontFile.toString("base64")}`
const browser = await chromium.launch()
const page = await browser.newPage()
for (const size of [16, 32, 48, 128]) {
  await page.setViewportSize({ width: size, height: size })
  await page.setContent(`<!doctype html><style>
    @font-face { font-family: Allo; src: url("${font}"); font-weight: 100 900; }
    html, body { margin: 0; background: transparent; }
    div { width: ${size}px; height: ${size}px; border-radius: ${size * 0.28}px; corner-shape: squircle;
      background: #1a1a1a; color: #fafafa; display: grid; place-items: center;
      font: 650 ${size * 0.56}px/1 Allo; letter-spacing: -0.04em; }
  </style><div>Aa</div>`)
  await page.evaluate(() => document.fonts.ready)
  await page.screenshot({ path: resolve(root, `public/icons/icon-${size}.png`), omitBackground: true })
}
await browser.close()
