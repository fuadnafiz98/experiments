import { writeFileSync } from "node:fs"
import { join } from "node:path"
import tailwind from "@tailwindcss/vite"
import { defineConfig, type Plugin } from "vite"
import { SCENES } from "./src/scenes/catalog"
import { EXPLORE, HOME, PAGES, SITE, pathOf } from "./src/scenes/pages"

const escape = (text: string) => text.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;")

let ready: string[] = []

const fill = (html: string, id: string) => {
  const page = id === EXPLORE.id ? EXPLORE : PAGES[id]
  const { name } = id === EXPLORE.id ? EXPLORE : SCENES.find((scene) => scene.id === id)!
  const values: Record<string, string> = {
    early: ready.join(""),
    title: escape(page.title), description: escape(page.description), picture: escape(page.picture), name: escape(name),
    address: SITE + pathOf(id), image: `${SITE}/share/${id}.jpg`,
    links: SCENES.map((scene) => `<li><a href="${pathOf(scene.id)}">${escape(PAGES[scene.id].title)}</a></li>`).join(""),
  }
  return html.replace(/\{\{(\w+)\}\}/g, (_, key: string) => values[key])
}

/** Writes one page for each scene, with its own title, description and picture, and a list of them for search engines. */
const pages = (): Plugin => {
  let out = ""
  let template = ""
  return {
    name: "pages",
    configResolved: (config) => void (out = config.build.outDir),
    transformIndexHtml: {
      order: "post",
      handler: (html, { bundle, originalUrl, path }) => {
        if (path === `/${EXPLORE.id}.html`) return fill(html, EXPLORE.id)
        if (bundle) {
          const named = (pattern: RegExp) => Object.keys(bundle).filter((name) => pattern.test(name))
          ready = [
            ...named(/kernels-.*\.wasm$/).map((name) => `<link rel="preload" as="fetch" type="application/wasm" crossorigin href="/${name}">`),
            ...named(/worker-.*\.js$/).map((name) => `<link rel="modulepreload" href="/${name}">`),
          ]
          template = html
        }
        const id = originalUrl?.split(/[?#]/)[0].slice(1) ?? ""
        return fill(html, PAGES[id] ? id : HOME)
      },
    },
    writeBundle() {
      for (const { id } of SCENES) if (id !== HOME) writeFileSync(join(out, id + ".html"), fill(template, id))
      const list = [...SCENES, EXPLORE].map(({ id }) => `  <url><loc>${SITE}${pathOf(id)}</loc></url>`).join("\n")
      writeFileSync(join(out, "sitemap.xml"), `<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${list}\n</urlset>\n`)
      writeFileSync(join(out, "robots.txt"), `User-agent: *\nAllow: /\n\nSitemap: ${SITE}/sitemap.xml\n`)
    },
  }
}

export default defineConfig({
  define: { BUILT_AT: JSON.stringify(new Date().toISOString()) },
  plugins: [tailwind(), pages()],
  worker: { format: "es" },
  build: { target: "es2022", assetsInlineLimit: 0, rollupOptions: { input: ["index.html", "explore.html"] } },
})
