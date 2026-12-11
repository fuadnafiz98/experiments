# Instant Translate

A Chrome extension that translates web pages with Claude. It starts with the part of the page on screen and streams each paragraph into place as soon as it's ready. Menus, dialogs, tooltips, placeholders and other text that appears later are translated as they show up.

## How it works

- **Viewport first.** The content script reads the page's text blocks, orders them by distance from what's on screen, and sends a small first batch so the top of the page comes back quickly. Up to four batches stream in parallel, and scrolling moves the remaining text up the queue.
- **Streaming.** Claude answers one segment per line. Each finished line is written into the page while the rest of the response is still streaming.
- **Context.** Each request includes the page title, address and description, and neighbouring segments go together, so terms fit the page (a tax form, a rental listing, a bank). You can add your own instructions in Settings.
- **Text that appears later.** A `MutationObserver` picks up new and changed text, plus `title`, `placeholder`, `aria-label`, `alt` and `data-tooltip` attributes. Text already translated on the page is applied before the browser paints, so repeated menus never flash in the original language. Hidden content such as closed menus is translated after the visible text, so it's often ready before it opens.
- **Cache.** Translations are saved in IndexedDB by target language and source text. Phrases seen before (navigation, cookie banners) appear without an API call.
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
3. The settings page opens. Paste a Claude API key from the [Claude Console](https://platform.claude.com/settings/keys). Usage is billed to that Console account.

Open the toolbar popup and select **Translate page**, or press <kbd>Alt</kbd>+<kbd>T</kbd>. Turn on **Translate this site automatically** for sites you visit often. To translate every page that isn't in your language, choose **Every page that isn't in English** in Settings.

## Models and speed

| Model | Use it for |
| --- | --- |
| Claude Opus 5.5 (default) | Best wording and context. **Fast output** in Settings makes it write up to 2.5 times faster at double the price. |
| Claude Sonnet 5.5 | Quick, with strong quality. |
| Claude Haiku 5.5 | Quickest and lowest cost. |

Requests use low effort, since translation needs little deliberation. With Sonnet 5.5 and Haiku 5.5, thinking is off. For Opus 5.5 and Sonnet 5.5, server-side fallback is on: if the model declines a batch, the API retries it on a fallback model in the same call.

The API key is stored in `chrome.storage.local` and sent only to `api.anthropic.com`. Requests include the page title, description and address without its query string or fragment.

## Development

```sh
npm run dev        # rebuild on change; reload the extension on chrome://extensions
npm run typecheck
npm test           # unit tests for the page reader and the stream parser
npm run build && npm run test:e2e -w @instant-translate/extension
```

The end-to-end test loads `dist/` in Chromium, translates a German test page with a mocked Claude API, opens a menu, and checks that the original is restored. It needs Playwright with Chromium installed globally. Set `SCREENSHOTS=<dir>` to save screenshots. `node apps/extension/scripts/icons.mjs` redraws the toolbar icons.

| Path | Responsibility |
| --- | --- |
| `apps/extension/src/content` | Reads text blocks, queues them by viewport position, writes translations back, watches for new text |
| `apps/extension/src/background` | Claude streaming requests, translation cache, toolbar badge, keyboard shortcut |
| `apps/extension/src/shared` | Settings, message types, the line-based prompt format and its stream parser |
| `apps/extension/src/popup`, `src/options` | Toolbar popup and settings page |

## Design system

The popup and settings page use [Nafiz Design System](https://github.com/fuadnafiz98/nafiz-design-system). The upstream `@workspace/ui` package is copied into `packages/ui` from [revision `49ba808`](https://github.com/fuadnafiz98/nafiz-design-system/tree/49ba8081eb9b03226da79e345ae1c7d0775fc54f/packages/ui). The model picker uses the system's choice cards, and the site list uses its items. Text inside web pages keeps each page's own styling.
