// Builds the extension into dist/. Load dist/ with "Load unpacked" on chrome://extensions.
// --watch rebuilds on change; reload the extension afterwards.
import { cp, mkdir, rm } from "node:fs/promises"
import { resolve } from "node:path"
import * as esbuild from "esbuild"
import { build as viteBuild } from "vite"

const root = resolve(import.meta.dirname, "..")
const dist = resolve(root, "dist")
const watch = process.argv.includes("--watch")

await rm(dist, { recursive: true, force: true })
await mkdir(dist, { recursive: true })
await cp(resolve(root, "manifest.json"), resolve(dist, "manifest.json"))
await cp(resolve(root, "public"), dist, { recursive: true })

const scripts = {
  // Content scripts can't be modules, so this one is a self-contained script.
  content: { entryPoints: [resolve(root, "src/content/index.ts")], format: "iife", outfile: resolve(dist, "content.js") },
  // Runs in the page's own world to tell when React or Vue has taken over the page.
  probe: { entryPoints: [resolve(root, "src/content/page-probe.ts")], format: "iife", outfile: resolve(dist, "page-probe.js") },
  // Runs before the page is built to keep Chrome's own translation off sites this extension translates.
  early: { entryPoints: [resolve(root, "src/content/early.ts")], format: "iife", outfile: resolve(dist, "early.js") },
  background: { entryPoints: [resolve(root, "src/background/index.ts")], format: "esm", outfile: resolve(dist, "background.js") },
}

for (const options of Object.values(scripts)) {
  const config = { ...options, bundle: true, target: "chrome121", minify: !watch, sourcemap: watch ? "inline" : false, logLevel: "info" }
  if (watch) await (await esbuild.context(config)).watch()
  else await esbuild.build(config)
}

await viteBuild({ root, configFile: resolve(root, "vite.config.ts"), build: { watch: watch ? {} : null } })
