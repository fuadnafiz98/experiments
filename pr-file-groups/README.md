# PR File Groups

A Chrome extension for reviewing GitHub pull requests. On the **Files changed** page it replaces the sidebar file tree with a panel that groups the changed files:

- **Implementation**: everything that is not in another group
- **Tests**: `tests/`, `__tests__/`, `test_*.py`, `*.test.ts`, `*_test.go`, `*Test.java`, `conftest.py`…
- **Configuration**: `package.json`, `tsconfig.json`, `*.yml`, `*.toml`, `Dockerfile`, `.github/`, `*.config.ts`, Terraform…
- **Docs**: Markdown and reStructuredText files, `docs/`, `README`, `CHANGELOG`, `LICENSE`
- **Generated**: lock files, `dist/`, `__generated__/`, protobuf output, snapshots, migration versions

![The grouped panel on a cli/cli pull request, with a test file open](../docs/screenshots/pr-file-groups.png)

## What it does

- Each group shows its file count and total added and deleted lines. Inside a group, files keep their folders, and long merged folder names are shortened to `a… / b… / last-folder`.
- Each file has a language icon (Python, Go, TypeScript, React, Markdown, Docker, YAML, Terraform and about 60 more) in that language's color.
- File names are colored by change type: green for added, amber for modified, red for removed, blue for renamed. Each file shows its own `+`/`−` line counts.
- Hover over a group header and click the eye to hide that group's diffs on the page, for example to review implementation before tests. Click it again to bring them back.
- Clicking a file jumps to its diff through GitHub's own tree, so GitHub's lazy loading and its active-file highlight keep working.
- GitHub's **Filter files** box also filters the panel.
- **Show folder tree** at the bottom of the panel brings back GitHub's tree. Hidden groups stay hidden there too.
- Hidden groups, plus collapsed groups and folders, are remembered between pull requests.

Change types come from GitHub's tree icons. Line counts come from each diff's header, so a diff GitHub hasn't loaded yet shows its counts once it loads.

The grouping is plain path rules in [`src/classify.js`](src/classify.js). The first matching group wins, checked in this order: Generated, Tests, Docs, Configuration. Anything else is Implementation. To change a rule, edit that file and reload the extension.

## Themes

The panel uses GitHub's own color variables, so it follows whichever theme is active, including when GitHub switches between light and dark with your system. It has been checked in all 14 GitHub themes: light and dark, dark dimmed, high contrast, and the colorblind and tritanopia variants. In the colorblind themes, `+` counts turn blue the same way GitHub's own counts do.

All text meets the WCAG 4.5:1 contrast minimum except deletion counts in **Dark dimmed** (4.0:1). That is GitHub's own red on its own dimmed background, the same color GitHub uses for deletion counts.

## File icons

The file icons, the rules that pick an icon for each file name and extension, and their colors come from [@pierre/trees](https://www.npmjs.com/package/@pierre/trees), the file tree used on [diffs.com](https://diffs.com), by The Pierre Computer Company (Apache-2.0). They are copied into [`src/file-icons.js`](src/file-icons.js). The license, notice and version used are in [`vendor/pierre-trees/`](vendor/pierre-trees/). To update them:

```bash
npm run vendor:icons            # the pinned version
npm run vendor:icons -- 1.3.0   # another version
```

Icon colors switch between light and dark with the GitHub theme.

## Install

1. Open `chrome://extensions` (or `brave://extensions`, `edge://extensions`).
2. Turn on **Developer mode**.
3. Click **Load unpacked** and select this `pr-file-groups` folder.
4. Open any pull request's **Files changed** tab.

There is no build step. After editing a file, click the reload button on the extension card and refresh the GitHub tab.

## How it hooks into GitHub

The extension does not move or rewrite GitHub's elements. It only adds a `prfg-*` class to some of them and an inline `order` to each diff. It:

- reads file paths from the `role="tree"` file tree,
- finds each diff at `#diff-<sha256(path)>`, the anchor GitHub uses for file links,
- adds its own panel just before the tree, and syncs again when the page changes (including in-app navigation between pull requests).

## Cost on GitHub's page

The panel is built to be close to free, even on a pull request with hundreds of files:

- The panel lives in a shadow root with its own stylesheet, so its rules are never matched against GitHub's elements, and its layout is contained. [`src/content.css`](src/content.css) holds the few rules that do apply to the page.
- Only the rows near the visible part of the sidebar exist. More are drawn as you scroll, so the browser's find-in-page only sees the rows drawn so far.
- In grouped view GitHub's own tree is never laid out, and the classic page's diff list is laid out as the ordered column from the start instead of being rearranged later.
- Nothing reads layout while the page loads, and no `MutationObserver` watches the whole page: only the tree and the containers GitHub adds diffs to. A one-off CSS animation on `ul[role="tree"]` tells the script when a tree appears.
- Line counts are read in idle time, in batches, and written into the existing rows.
- Opening a pull request's files directly loads the panel from the manifest; arriving by in-page navigation loads it on demand, and other GitHub pages only run the tiny [`src/boot.js`](src/boot.js).

It has been checked on real public pull requests (for example [cli/cli#15235](https://github.com/cli/cli/pull/15235/files)) as GitHub serves them to signed-out visitors. Signed-in accounts may get GitHub's newer React page, which uses the same `role="tree"` and `#diff-` anchors but hasn't been checked yet. If GitHub changes the tree markup, check `findTree` and `itemLabel` in [`src/content.js`](src/content.js) first.

## Tests

```bash
npm test              # path rules
npm run check:themes  # applies every GitHub theme to a real pull request, measures contrast and saves screenshots to theme-screenshots/ (needs network)
npm run test:browser  # loads the extension into mock Files changed pages (React and classic markup) in Chromium (needs Playwright)
```
