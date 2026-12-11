# PR File Groups

A Chrome extension for reviewing GitHub pull requests. On the **Files changed** page it replaces the sidebar file tree with a panel that groups the changed files:

- **Implementation**: everything that is not in another group
- **Tests**: `tests/`, `__tests__/`, `test_*.py`, `*.test.ts`, `*_test.go`, `*Test.java`, `conftest.py`…
- **Configuration**: `package.json`, `tsconfig.json`, `*.yml`, `*.toml`, `Dockerfile`, `.github/`, `*.config.ts`, Terraform…
- **Docs**: Markdown and reStructuredText files, `docs/`, `README`, `CHANGELOG`, `LICENSE`
- **Generated**: lock files, `dist/`, `__generated__/`, protobuf output, snapshots, migration versions

![The grouped panel on a cli/cli pull request, with a test file open](../docs/screenshots/pr-file-groups.png)

## What it does

- Each group keeps the folder structure, with single-child folders merged the way GitHub shows them.
- The chips at the top turn a group off. That hides its files in the panel **and** its diffs on the page, so you can review only implementation files first.
- Clicking a file jumps to its diff through GitHub's own tree, so GitHub's lazy loading and its active-file highlight keep working.
- GitHub's **Filter files** box also filters the panel.
- **Folder view** brings back GitHub's tree, and hidden groups stay hidden there too.
- The chips you turned off, plus collapsed groups and folders, are remembered between pull requests.

The grouping is plain path rules in [`src/classify.js`](src/classify.js). The first matching group wins, checked in this order: Generated, Tests, Docs, Configuration. Anything else is Implementation. To change a rule, edit that file and reload the extension.

## Install

1. Open `chrome://extensions` (or `brave://extensions`, `edge://extensions`).
2. Turn on **Developer mode**.
3. Click **Load unpacked** and select this `pr-file-groups` folder.
4. Open any pull request's **Files changed** tab.

There is no build step. After editing a file, click the reload button on the extension card and refresh the GitHub tab.

## How it hooks into GitHub

GitHub renders this page with React, so the extension does not change GitHub's elements. It only sets a `data-prfg-*` attribute on them. It:

- reads file paths from the `role="tree"` file tree,
- finds each diff at `#diff-<sha256(path)>`, the anchor GitHub uses for file links,
- adds its own panel just before the tree, and syncs again when the page changes (including in-app navigation between pull requests).

It has been checked on real public pull requests (for example [cli/cli#15235](https://github.com/cli/cli/pull/15235/files)) as GitHub serves them to signed-out visitors. Signed-in accounts may get GitHub's newer React page, which uses the same `role="tree"` and `#diff-` anchors but hasn't been checked yet. If GitHub changes the tree markup, check `findTree` and `itemLabel` in [`src/content.js`](src/content.js) first.

## Tests

```bash
npm test              # path rules
npm run test:browser  # loads the extension into mock Files changed pages (React and classic markup) in Chromium (needs Playwright)
```
