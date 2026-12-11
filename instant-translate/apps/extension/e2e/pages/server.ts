/**
 * Serves the dense test pages: a server-rendered React shop (/shop) and a long article with tables
 * and footnotes (/article). The shop's script loads after the HTML and is held back for `?script=<ms>` (default 1200) so
 * that translation starts before React has hydrated the page, as on a slow connection.
 */
import { createServer, type Server } from "node:http"
import { resolve } from "node:path"
import * as esbuild from "esbuild"
import { renderToString } from "react-dom/server"
import { createElement } from "react"
import { makeProducts, Shop } from "./shop"

const CSS = `
body { font: 14px/1.4 system-ui, sans-serif; margin: 0; color: #222 }
header { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 8px 16px; background: #eee }
nav { display: flex; gap: 4px; width: 100% } .menu { position: relative }
.flyout { position: absolute; z-index: 5; background: #fff; border: 1px solid #ccc; margin: 0; padding: 8px 16px; width: 200px }
.cart { position: fixed; right: 0; top: 0; width: 320px; background: #fff; border: 1px solid #999; padding: 12px; z-index: 6 }
.layout { display: flex; gap: 16px; padding: 0 16px } .filters { width: 200px; flex: none } .filters label { display: block }
.grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 12px; list-style: none; padding: 0; margin: 0; flex: 1 }
.product { border: 1px solid #ddd; padding: 8px; font-size: 12px } .product h3 { font-size: 13px; margin: 0 }
.features { padding-left: 16px; margin: 4px 0 } .price { font-weight: bold; font-size: 15px; margin: 4px 0 }
.cookies { position: fixed; bottom: 0; left: 0; right: 0; background: #ffd; padding: 8px 16px; z-index: 7 }
footer { display: flex; gap: 32px; padding: 16px } h1 { padding: 0 16px; margin: 8px 0 } .countdown, .breadcrumb { padding: 0 16px; margin: 4px 0 }
.article { display: flex; gap: 24px; padding: 16px } .article nav { display: block; width: 220px; flex: none; font-size: 12px }
.article main { flex: 1 } table { border-collapse: collapse; font-size: 12px } td, th { border: 1px solid #ccc; padding: 2px 6px }
`

export const SHOP_INITIAL = 96

function shopPage(): string {
  const html = renderToString(createElement(Shop, { initial: makeProducts(0, SHOP_INITIAL) }))
  return `<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Elektromarkt – Alle Produkte</title>
<meta name="description" content="Elektronik online kaufen"><style>${CSS}</style>
<script>window.__PRELOADED_STATE__ = { page: "products" }</script>
<script>
// Like a bundler runtime: the page's code arrives in chunks loaded after the HTML, then hydrates.
addEventListener("DOMContentLoaded", () => {
  const script = document.createElement("script")
  script.src = "/shop.js"
  document.head.append(script)
})
</script></head><body><div id="root">${html}</div></body></html>`
}

// Sentences are put together from parts, so (like a real article) almost no two are the same.
const SUBJECTS = ["Die Stadt", "Der Stadtrat", "Die Universität", "Das Theater", "Die Altstadt", "Der Hafen", "Die Kirche im Zentrum", "Der Bahnhof", "Die Bevölkerung", "Das Museum", "Der Marktplatz", "Die Industrie", "Der Verein", "Die Brücke über den Fluss", "Das Rathaus", "Die Bibliothek", "Der Stadtpark"]
const VERBS = ["wurde im Mittelalter gegründet", "wuchs während der Industrialisierung stark an", "wurde nach dem Krieg wieder aufgebaut", "gilt heute als wichtiger Arbeitgeber der Region", "zieht jedes Jahr viele Besucher an", "wurde mehrfach erweitert und modernisiert", "spielte im Handel mit Salz und Holz eine große Rolle", "wird von einer Stiftung verwaltet", "stand lange im Schatten der Nachbarstadt", "erhielt im neunzehnten Jahrhundert ein neues Gesicht", "ist für seine Feste im Herbst bekannt", "verlor im Hochwasser einen großen Teil seiner Bestände", "bietet ein vielfältiges Programm für Familien", "wurde von bekannten Baumeistern gestaltet"]
const TAILS = ["", " und prägt bis heute das Stadtbild", ", obwohl die Mittel knapp waren", " nach langen Verhandlungen mit dem Land", " trotz vieler Proteste aus der Bürgerschaft", " im Rahmen eines großen Förderprogramms", ", wie alte Urkunden belegen", " zur Freude der Einwohnerinnen und Einwohner", " unter der Leitung eines neuen Direktors", " gemeinsam mit den umliegenden Gemeinden"]

const TOPICS = ["Geschichte", "Geographie", "Bevölkerung", "Wirtschaft", "Verkehr", "Kultur", "Bildung", "Politik", "Sport", "Religion", "Architektur", "Persönlichkeiten"]

function articlePage(): string {
  const sentence = (i: number) =>
    `${SUBJECTS[i % SUBJECTS.length]} ${VERBS[(i * 7 + Math.floor(i / SUBJECTS.length)) % VERBS.length]}${TAILS[(i * 3 + Math.floor(i / 5)) % TAILS.length]}.`
  let body = ""
  for (let s = 0; s < 36; s++) {
    const topic = `${TOPICS[s % TOPICS.length]} ${Math.floor(s / TOPICS.length) + 1}`
    body += `<h2 id="s${s}">${topic}</h2>`
    for (let p = 0; p < 5; p++) {
      const n = s * 20 + p * 4
      body += `<p>${sentence(n)} Weitere Informationen finden Sie im Artikel über <a href="#s${(s + 1) % 36}">${TOPICS[(s + p) % TOPICS.length]}</a>. ${sentence(n + 1)} <b>${sentence(n + 2)}</b> ${sentence(n + 3)}<sup><a href="#fn${n}">[${n}]</a></sup></p>`
    }
    body += `<table><caption>Übersicht zu ${topic}</caption><tr><th>Jahr</th><th>Einwohner</th><th>Fläche in Quadratkilometern</th><th>Bemerkung</th></tr>`
    for (let r = 0; r < 10; r++) {
      body += `<tr><td>${1900 + r * 12}</td><td>${(12000 + s * 977 + r * 3110).toLocaleString("de-DE")}</td><td>${40 + r}</td><td>${["Eingemeindung eines Nachbarortes", "Bau des neuen Bahnhofs", "Gründung der Sparkasse", "Hochwasser im Frühjahr", "Eröffnung des Krankenhauses"][(s + r) % 5]} im Bezirk ${r + 1}</td></tr>`
    }
    body += `</table>`
  }
  let notes = ""
  for (let n = 0; n < 240; n++) notes += `<li id="fn${n}">Stadtarchiv, Bestand ${n}, Blatt ${n * 3}: Bericht über die Sitzung des Magistrats.</li>`
  let side = ""
  for (let n = 0; n < 120; n++) side += `<li><a href="#">${TOPICS[n % TOPICS.length]} der Gemeinde ${n + 1}</a></li>`
  return `<!doctype html><html lang="de"><head><meta charset="utf-8"><title>Musterstadt – Artikel</title><style>${CSS}</style></head>
<body><div class="article"><nav><h2>Inhalt</h2><ul>${side}</ul></nav><main><h1>Musterstadt</h1>${body}<h2>Einzelnachweise</h2><ol>${notes}</ol></main></div></body></html>`
}

export async function startPages(): Promise<{ server: Server; origin: string }> {
  const bundle = await esbuild.build({
    entryPoints: [resolve(import.meta.dirname, "shop-client.tsx")],
    bundle: true,
    minify: true,
    write: false,
    jsx: "automatic",
    define: { "process.env.NODE_ENV": '"production"' },
  })
  const script = bundle.outputFiles[0]!.contents
  const shop = shopPage()
  const article = articlePage()
  const server = createServer((req, res) => {
    const url = new URL(req.url ?? "/", "http://localhost")
    if (url.pathname === "/shop.js") {
      const delay = Number(url.searchParams.get("script") ?? 1200)
      setTimeout(() => res.writeHead(200, { "content-type": "text/javascript" }).end(script), delay)
      return
    }
    const page = url.pathname === "/shop" ? shop : url.pathname === "/article" ? article : null
    if (!page) return void res.writeHead(404).end()
    const delay = url.searchParams.get("script")
    const html = delay ? page.replace('"/shop.js"', `"/shop.js?script=${delay}"`) : page
    res.writeHead(200, { "content-type": "text/html; charset=utf-8" }).end(html)
  })
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done))
  const address = server.address()
  return { server, origin: `http://localhost:${typeof address === "object" && address ? address.port : 0}` }
}
