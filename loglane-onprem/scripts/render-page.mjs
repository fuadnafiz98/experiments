import { readdirSync, readFileSync, realpathSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";

/**
 * Saves the page of Loglane's web server. Its routes are all rendered in the browser, so every address gets the same
 * page. The build stops if that changes, because the server would then have to run.
 */
const [wrangler, entry, output] = process.argv.slice(2);
const { convertV4MiniflareOptions, Miniflare } = createRequire(realpathSync(wrangler))("miniflare");
const root = dirname(entry);
const names = readdirSync(root, { recursive: true }).filter((name) => /\.(m?js|wasm)$/.test(name) && name !== "index.js");
const module = (name) => ({ type: name.endsWith(".wasm") ? "CompiledWasm" : "ESModule", path: join(root, name), contents: readFileSync(join(root, name)) });
const web = new Miniflare(convertV4MiniflareOptions({
  modulesRoot: root, modules: ["index.js", ...names].map(module), compatibilityDate: "2026-11-01", compatibilityFlags: ["nodejs_compat"], cf: false,
  serviceBindings: { ASSETS: () => new Response(null, { status: 404 }) },
}));
const pages = new Set();
for (const path of ["/", "/login", "/acme/explore", "/acme/traces/1", "/share/x", "/snapshot/x"]) {
  const response = await web.dispatchFetch(`http://localhost${path}`);
  if (response.status !== 200) throw new Error(`${path} answered ${response.status}`);
  pages.add(await response.text());
}
await web.dispose();
if (pages.size !== 1) throw new Error("Loglane's web server no longer sends the same page for every address");
writeFileSync(output, [...pages][0]);
process.exit(0);
