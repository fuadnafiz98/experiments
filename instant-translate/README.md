# Instant Translate

A Chrome extension that translates web pages instantly, with Chrome's free on-device translator or with Claude. It starts with the part of the page on screen and streams each paragraph into place as soon as it's ready. Menus, dialogs, tooltips, placeholders and other text that appears later are translated as they show up.

## Translators

| | Chrome's built-in translator (default) | Claude |
| --- | --- | --- |
| Cost | Free | Billed per use to your Claude Console account |
| Setup | One click on **Translate page** in the popup, once. Chrome downloads a language pack the first time you translate a language. | API key in Settings |
| Speed | Runs on your computer, no network round trip | Streams from the API; the first words arrive in about a second |
| Context | Each paragraph on its own | Reads the page title, address and neighbouring text, so forms, letters and official pages read naturally |
| Privacy | Page text never leaves your computer | Page text is sent to the Claude API |
| Requirements | Chrome 138 or later on Windows, macOS, Linux or ChromeOS | Any Chrome 121 or later |

This is not Chrome's own "Translate this page" feature, which sends pages to Google's servers. If Chrome's translator doesn't support a language pair and a Claude key is set, the extension uses Claude for that page.

## How it works

- **On screen first.** The browser's `IntersectionObserver` reports where text is, for all of it at once, so dense pages are never measured element by element. Text on screen goes out at once: with Claude, in small batches over up to twenty parallel requests, and a long paragraph on screen is sent as runs of sentences in parallel, each with the whole paragraph as context, so it shows as fast as a short one. The rest follows by distance from the screen over up to sixteen requests, in batches that grow from 12 to 50 segments. Text that scrolls into view, or a menu that opens, moves to the front.
- **Instant draft (Claude).** Where Chrome's on-device translator is available, every paragraph shows its translation within moments, and Claude's context-aware translation replaces it as it streams in. If Claude fails for some text, the draft stays. **Show Chrome's translation first** in Settings turns this off.
- **No click per site.** Chrome lets a site use its translator only after a click on that site. The extension runs the translator in its own hidden page (an offscreen document), which the first click in the popup sets up for good, so every site translates without waiting for a click. Sites that have used the translator themselves keep using their own copy.
- **Chrome's translator, tuned.** Its language model starts loading while the page is read. The first call takes only the top few lines on screen, so the page visibly changes at once, and the screen then fills in from the top down. Everything waiting for it goes into one pool, text on screen first, and each call takes as many lines as fit, from any part of the page, so the per-call cost is paid once for many lines. Lines are numbered (`[1] …`), since the translator joins lines it is given, and a menu or section that opens goes in one call so it changes language in one step. Text nobody can see yet, such as consent dialogs and closed menus, waits until the visible text is done. Paragraphs go in sentence by sentence, and a sentence the page repeats is translated once. Lines go one at a time only when the translator doesn't keep them or their links apart. Its translations are saved too, so a site's repeated text is instant on the next page.
- **Streaming.** Claude answers one segment per line. Each finished line is written into the page while the rest of the response is still streaming, and long plain paragraphs fill in word by word.
- **Context (Claude).** Each request includes the page title, address and description, and neighbouring segments go together, so terms fit the page (a tax form, a rental listing, a bank). You can add your own instructions in Settings.
- **Text that appears later.** A `MutationObserver` picks up new and changed text, including in shadow DOM and frames, plus tooltip attributes (`title`, `placeholder`, `aria-label`, `alt`, and the `data-*` attributes Bootstrap and Tippy use). Menus and dialogs that open on screen take the quick lane. Content added off screen, such as infinite scroll, joins the ordered queue. Text the page keeps rewriting, such as clocks, is left alone after a few changes.
- **Chrome's Google Translate.** Both would rewrite the same text, and Google Translate wraps text in new elements, which breaks web apps. On sites this extension translates automatically, a small script that runs before the page is built marks it `translate="no"` with `<meta name="google" content="notranslate">`, which Chrome's translator respects, so Chrome's "Always translate" can stay on for every other site. **Turn off Chrome's translation on these sites** in Settings switches this off. While this extension translates any page, it keeps the same marks; if Google Translate translates the page anyway, this extension steps back and says how to switch.
- **Instant repeats.** Pages visited before keep all their translations in one record (the 300 most recent pages), loaded in one read when the page opens. Text that differs only in its numbers ("Nur noch 3 Stück", "Nur noch 7 Stück", footnotes, table rows) is translated once and takes its own numbers, when each number can be found exactly once in the translation. Text already translated on the page is applied before the browser paints, so repeated menus never flash in the original language. When a page opens it loads that site's recent short translations, so menus and tooltips from earlier visits appear immediately too. Hidden content such as closed menus is translated after the visible text, so it's often ready before it opens.
- **Cache.** Translations are saved in IndexedDB by target language, your instructions and source text. Short text such as "Konto" is also keyed by site, because its meaning depends on the site. Lines whose placeholders don't match the source are asked for again and never cached.
- **Resilient.** Rate limits and network errors pause requests, lower parallelism and send the text again. Streams that stall for 20 seconds are retried. The connection to the API is opened while the page is being read.
- **Safe for web apps.** Many page translators break shops and web apps: they wrap text in new elements that React no longer finds, or change text before React has taken over the server-rendered page, which makes React throw the page away. This extension:
  - changes only the values of existing text nodes and attributes, and never creates, removes or re-parents an element;
  - waits to write until React or Vue has taken over a server-rendered page (`page-probe.js` checks from the page's own world), translating in the meantime so everything appears at once;
  - keeps numbers the page updates in place (`Warenkorb (3 Artikel)`, countdowns, prices) in their own text nodes, so a changed count lands inside the translated sentence;
  - translates buttons marked `translate="no"`, which shops such as MediaMarkt put on every button, but leaves other marked text, such as prices, alone;
  - never changes what a form sends: options keep submitting their original text, named buttons keep their values, and form controls are never reordered;
  - turns down empty answers instead of blanking text, and drops a translation if the page changed the text meanwhile.

  Inline elements may move among their own siblings when word order changes. **Show original** puts back exactly what the page shows now, including text the page changed while it was translated.

## Install

Requires Node.js 22 or later and npm.

```sh
cd instant-translate
npm ci
npm run build
```

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Select **Load unpacked** and choose `instant-translate/apps/extension/dist`.
3. Open a page in another language, open the toolbar popup and select **Translate page**. This first click sets up Chrome's translator for every site, and the first time you translate a language Chrome downloads its language pack. Later, <kbd>Alt</kbd>+<kbd>T</kbd> translates or restores a page. If Chrome's own "Translate this page" is on for a page, select **Show original** in the address bar first.

To use Claude, open Settings, choose **Claude** and paste an API key from the [Claude Console](https://platform.claude.com/settings/keys). Usage is billed to that Console account. Turn on **Translate this site automatically** for sites you visit often. To translate every page that isn't in your language, choose **Every page that isn't in English** in Settings.

## Claude models and speed

| Model | Use it for |
| --- | --- |
| Claude Opus 5.5 (default) | Best wording and context. **Fast output** in Settings makes it write up to 2.5 times faster at double the price. |
| Claude Sonnet 5.5 | Quick, with strong quality. |
| Claude Haiku 5.5 | Quickest and lowest cost. |

**Quick model for what's on screen** (Settings, off by default) sends the first screen and newly opened menus, dialogs and tooltips to Claude Haiku 5.5, which starts answering sooner, and keeps your chosen model for the rest of the page.

Requests use low effort, since translation needs little deliberation. Short interface text is sent with its kind (button, menu item, tooltip, placeholder) so it is worded as interface text. With Sonnet 5.5 and Haiku 5.5, thinking is off. For Opus 5.5 and Sonnet 5.5, server-side fallback is on: if the model declines a batch, the API retries it on a fallback model in the same call.

The API key is stored in `chrome.storage.local` and sent only to `api.anthropic.com`. Requests include the page title, description and address without its query string or fragment. Text typed into form fields is never read.

## Development

```sh
npm run dev        # rebuild on change; reload the extension on chrome://extensions
npm run typecheck
npm test           # unit tests for the page reader and the stream parser
npm run build && npm run test:e2e -w @instant-translate/extension
npm run test:tear -w @instant-translate/extension          # model test (Bun)
npm run test:tear:browser -w @instant-translate/extension  # browser model test (Bun, Playwright)
npm run bench -w @instant-translate/extension              # speed, with timed stand-ins
```

### Tests

| Layer | Command | What it checks |
| --- | --- | --- |
| Unit | `npm test` | Page reader, writer and stream parser, plus [tear](https://github.com/anomalyco/tear) property tests: for any generated page and any translation, good or broken (reordered, missing, unknown or unbalanced placeholders, empty), elements stay under their parents, numbers and form values never change, and **Show original** gives back the exact HTML; any split of the stream gives the same lines. |
| Model | `npm run test:tear` | A tear model test: the page (rewriting text, updating numbers, adding and removing blocks, changing tooltips) and the extension (reading, drafts, streamed lines, translations, giving up, **Show original**) take turns in random orders. A twin page gets only the page's changes, and the translated page must match it after every step. Runs as 500 runs of 30 steps; it has passed 2,000 runs of 60 steps on six seeds. |
| Browser | `npm run test:e2e` | Chromium with the built extension: the German test page, and a dense server-rendered React shop used like a shopper would (cart, filters, sorting, menus, load more, the newsletter form, restore), with each translator. A control translator that wraps text in `<font>` elements breaks the same page, and the previous version of this extension fails it with React's hydration error. |
| Browser model | `npm run test:tear:browser` | tear drives the same shop in Chromium in random orders while translation is turned on and off, checking after every step that the cart, filter, sort, counters and form are right and the page is fully in one language. |
| Speed | `npm run bench -- dist [other-dist]` | First text, first screen and whole page on a dense article (1,800 text blocks) and the shop, with stand-ins timed like the real translators. |

### Speed

Measured with `npm run bench` against the previous version, with stand-ins timed like the real services: Claude takes 0.9 s to its first word and writes 320 characters a second per request over HTTP/2; Chrome's translator takes 15 ms a call plus 0.15 ms a character, one call at a time. The numbers compare versions; they aren't real-world speeds.

| Page | Translator | Measure | Previous | Now |
| --- | --- | --- | --- | --- |
| Dense article | On-device | First screen | 3.48 s | 0.91 s (first words at 0.25 s) |
| Dense article | On-device | Repeat visit, whole page | 0.30 s | 0.23 s (page paints at 0.16 s) |
| Dense article | On-device | Whole page | 26.3 s | 14.3 s (calls for text off screen stay short, so a menu that opens never waits long) |
| Dense article | Claude | First screen, Claude's wording | 4.60 s | 2.28 s (Chrome's draft at 0.79 s) |
| Dense article | Claude | Whole page | 102.7 s | 11.7 s |
| Dense article | Claude | Repeat visit, first screen | 0.23 s | 0.21 s (page paints at 0.12 s) |
| React shop | On-device | Whole page | 6.1 s, React threw the page away | 3.1 s |
| React shop | Claude | Whole page | 12.1 s, React threw the page away | draft 1.3 s, Claude 2.6 s |

Measured with the real on-device translator in Chrome 161 on sites not translated before, from the moment the page was ready: a Kaufland category page showed the screen in English after 1.4 s and the whole visible page after 9.8 s, with hidden text last; a DPD page had no German left on screen after 0.8 s. Chrome's translator handles about 2,800 characters a second, one call at a time, so long pages take a few seconds from top to bottom.

Browser tests use Playwright from the dev dependencies; set `CHROMIUM_PATH` to use a Chromium already on your computer. tear model tests need [Bun](https://bun.sh). The end-to-end test loads `dist/` in Chromium and translates a German test page with a mocked Claude API. It opens a menu, loads 120 more items, and checks that the original is restored. It also checks that the default translator either works or asks for a click. Set `SCREENSHOTS=<dir>` to save screenshots. `node --import tsx apps/extension/e2e/record-demo.ts demo.mp4` records a demo video with simulated Claude answers. `node apps/extension/scripts/icons.mjs` redraws the toolbar icons.

| Path | Responsibility |
| --- | --- |
| `apps/extension/src/content` | Reads text blocks, queues them by viewport position, writes translations back, watches for new text |
| `apps/extension/src/content/early.ts` | Runs before the page is built and keeps Chrome's own translation off sites this extension translates automatically |
| `apps/extension/src/content/page-probe.ts` | Runs in the page's own world and reports whether React or Vue has taken over a server-rendered page |
| `apps/extension/src/background` | Claude streaming requests, translation cache, toolbar badge, keyboard shortcut |
| `apps/extension/src/shared` | Settings, message types, the line-based prompt format and its stream parser |
| `apps/extension/src/offscreen` | Hidden extension page that runs Chrome's translator for every site |
| `apps/extension/src/popup`, `src/options` | Toolbar popup and settings page |

## Design system

The popup and settings page use [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). The upstream `@workspace/ui` package is copied into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui). The model picker uses the system's choice cards, and the site list uses its items. Text inside web pages keeps each page's own styling.
