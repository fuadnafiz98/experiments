# Instant Translate

A Chrome extension that translates web pages instantly, with Chrome's free on-device translator or with Claude. It starts with the part of the page on screen and streams each paragraph into place as soon as it's ready. Menus, dialogs, tooltips, placeholders and other text that appears later are translated as they show up.

## Translators

| | Chrome's built-in translator (default) | Claude |
| --- | --- | --- |
| Cost | Free | Billed per use to your Claude Console account |
| Setup | None. Chrome downloads a language pack the first time you translate a language. | API key in Settings |
| Speed | Runs on your computer, no network round trip | Streams from the API; the first words arrive in about a second |
| Context | Each paragraph on its own | Reads the page title, address and neighbouring text, so forms, letters and official pages read naturally |
| Privacy | Page text never leaves your computer | Page text is sent to the Claude API |
| Requirements | Chrome 138 or later on Windows, macOS, Linux or ChromeOS | Any Chrome 121 or later |

This is not Chrome's own "Translate this page" feature, which sends pages to Google's servers. If Chrome's translator doesn't support a language pair and a Claude key is set, the extension uses Claude for that page.

## How it works

- **On screen first.** Text that is visible when translation starts goes out at once in small batches over up to six parallel requests, so the whole screen fills in together. The rest of the page follows nearest to the viewport first, in batches that grow from 12 to 50 segments. Scrolling moves text that comes into view to the front.
- **Streaming.** Claude answers one segment per line. Each finished line is written into the page while the rest of the response is still streaming, and long plain paragraphs fill in word by word.
- **Context (Claude).** Each request includes the page title, address and description, and neighbouring segments go together, so terms fit the page (a tax form, a rental listing, a bank). You can add your own instructions in Settings.
- **Text that appears later.** A `MutationObserver` picks up new and changed text, including in shadow DOM and frames, plus tooltip attributes (`title`, `placeholder`, `aria-label`, `alt`, and the `data-*` attributes Bootstrap and Tippy use). Menus and dialogs that open on screen take the quick lane. Content added off screen, such as infinite scroll, joins the ordered queue. Text the page keeps rewriting, such as clocks, is left alone after a few changes.
- **Instant repeats.** Text already translated on the page is applied before the browser paints, so repeated menus never flash in the original language. When a page opens it loads that site's recent short translations, so menus and tooltips from earlier visits appear immediately too. Hidden content such as closed menus is translated after the visible text, so it's often ready before it opens.
- **Cache.** Translations are saved in IndexedDB by target language, your instructions and source text. Short text such as "Konto" is also keyed by site, because its meaning depends on the site. Lines whose placeholders don't match the source are asked for again and never cached.
- **Resilient.** Rate limits and network errors pause requests, lower parallelism and send the text again. Streams that stall for 20 seconds are retried. The connection to the API is opened while the page is being read.
- **Safe for web apps.** The extension changes only the values of existing text nodes and attributes, and moves inline elements among their own siblings when word order changes. It never creates or removes page elements, so links keep their event listeners and React or Vue pages keep working. **Show original** puts everything back.

## Install

Requires Node.js 22 or later and npm.

```sh
cd instant-translate
npm ci
npm run build
```

1. Open `chrome://extensions` and turn on **Developer mode**.
2. Select **Load unpacked** and choose `instant-translate/apps/extension/dist`.
3. Open a page in another language, open the toolbar popup and select **Translate page**. The first time, Chrome downloads its language pack. Later, <kbd>Alt</kbd>+<kbd>T</kbd> translates or restores a page.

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
```

The end-to-end test loads `dist/` in Chromium and translates a German test page with a mocked Claude API. It opens a menu, loads 120 more items, and checks that the original is restored. It also checks that the default translator either works or asks for the language pack download. It needs Playwright with Chromium installed globally. Set `SCREENSHOTS=<dir>` to save screenshots. `node --import tsx apps/extension/e2e/record-demo.ts demo.mp4` records a demo video with simulated Claude answers. `node apps/extension/scripts/icons.mjs` redraws the toolbar icons.

| Path | Responsibility |
| --- | --- |
| `apps/extension/src/content` | Reads text blocks, queues them by viewport position, writes translations back, watches for new text |
| `apps/extension/src/background` | Claude streaming requests, translation cache, toolbar badge, keyboard shortcut |
| `apps/extension/src/shared` | Settings, message types, the line-based prompt format and its stream parser |
| `apps/extension/src/popup`, `src/options` | Toolbar popup and settings page |

## Design system

The popup and settings page use [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). The upstream `@workspace/ui` package is copied into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui). The model picker uses the system's choice cards, and the site list uses its items. Text inside web pages keeps each page's own styling.
