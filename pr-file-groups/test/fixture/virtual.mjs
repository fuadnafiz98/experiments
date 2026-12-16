// A stand-in for GitHub's signed-in "Files changed" page on a large pull
// request ("This page has been optimized for large pull requests"): only the
// diffs near the viewport exist, each absolutely positioned by a virtualizer
// that re-renders on scroll, like react-virtual.
import { createHash } from "node:crypto";

const digest = (p) => createHash("sha256").update(p).digest("hex");

export function virtualPaths(count = 300) {
  const kinds = ["src/app/page.tsx", "src/lib/util.ts", "tests/util.test.ts", "docs/guide.md", "package.json"];
  return Array.from({ length: count }, (_, i) => `pkg${String(i % 17).padStart(2, "0")}/${i}-${kinds[i % kinds.length].replace(/\//g, `/m${i % 5}/`)}`);
}

// mode "absolute": each diff's wrapper is absolutely positioned (react-virtual);
// mode "spacer": diffs stay in normal flow between two spacer elements.
export function virtualPage(paths, mode = "absolute") {
  const items = paths.map((p, i) => ({ p, id: `diff-${digest(p)}`, h: 120 + (i % 7) * 40, adds: (i % 9) + 1, dels: i % 4 }));
  const treeHtml = `<ul role="tree" aria-label="File tree">${paths
    .map((p) => `<li role="treeitem" data-path="${p}"><div class="PRIVATE_TreeView-item-content"><span class="PRIVATE_TreeView-item-content-text"><span>${p}</span></span></div></li>`)
    .join("")}</ul>`;
  return `<!doctype html><html data-color-mode="light"><head><meta charset="utf-8"><title>PR</title>
<style>
  body { margin:0; font-family:sans-serif; display:flex; }
  aside { width:300px; padding:16px; height:100vh; overflow:auto; box-sizing:border-box; position:sticky; top:0 }
  main { flex:1; padding:16px }
  ul[role] { list-style:none; padding-left:12px; margin:0 }
  .sr-only { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0,0,0,0) }
</style></head><body>
<aside><div class="filter-row" style="display:flex;gap:8px;margin-bottom:8px"><input placeholder="Filter files…" aria-label="Filter files" style="flex:1"><button type="button">Filter</button></div>
<nav aria-label="File tree"><div>${treeHtml}</div></nav></aside>
<main><p>This page has been optimized for large pull requests.</p><div id="list" style="position:relative"></div></main>
<script>
  const items = ${JSON.stringify(items)};
  let y = 0; for (const it of items) { it.top = y; y += it.h + 16; }
  const list = document.getElementById('list');
  list.style.height = y + 'px';
  const mounted = new Map();
  const MODE = ${JSON.stringify(mode)};
  const before = document.createElement('div'), after = document.createElement('div');
  if (MODE === 'spacer') { list.style.height = ''; list.append(before, after); }
  window.virtualRenders = 0;
  function renderWindow() {
    window.virtualRenders++;
    const top = window.scrollY - list.offsetTop - 600, bottom = window.scrollY + innerHeight + 600;
    const want = new Set(items.filter((it) => it.top + it.h > top && it.top < bottom));
    for (const [it, el] of mounted) if (!want.has(it)) { el.remove(); mounted.delete(it); }
    if (MODE === 'spacer') {
      const shown = items.filter((it) => want.has(it));
      for (const [it, el] of mounted) el.remove();
      mounted.clear();
      before.style.height = (shown[0]?.top ?? 0) + 'px';
      const end = shown.at(-1); after.style.height = (y - (end ? end.top + end.h + 16 : 0)) + 'px';
      for (const it of shown) {
        const wrap = document.createElement('div');
        wrap.style.marginBottom = '16px';
        wrap.innerHTML = '<div id="' + it.id + '" class="Diff-module__file" style="border:1px solid #ccc;height:' + it.h + 'px"><div class="file-header"><span class="sr-only">' + (it.adds + it.dels) + ' changes: ' + it.adds + ' additions &amp; ' + it.dels + ' deletions</span>' + it.p + '</div></div>';
        after.before(wrap); mounted.set(it, wrap);
      }
      return;
    }
    for (const it of want) if (!mounted.has(it)) {
      const wrap = document.createElement('div');
      wrap.style.cssText = 'position:absolute;left:0;right:0;transform:translateY(' + it.top + 'px)';
      wrap.dataset.index = items.indexOf(it);
      wrap.innerHTML = '<div id="' + it.id + '" class="Diff-module__file" style="border:1px solid #ccc;height:' + it.h + 'px"><div class="file-header"><span class="sr-only">' + (it.adds + it.dels) + ' changes: ' + it.adds + ' additions &amp; ' + it.dels + ' deletions</span>' + it.p + '</div></div>';
      list.append(wrap); mounted.set(it, wrap);
    }
  }
  // Like GitHub, a click on a file in the tree scrolls the list to its diff.
  document.querySelector('[role="tree"]').addEventListener('click', (e) => {
    const it = items.find((x) => x.p === e.target.closest('[data-path]')?.dataset.path);
    if (it) scrollTo(0, list.offsetTop + it.top);
  });
  addEventListener('scroll', renderWindow, { passive: true });
  renderWindow();
</script></body></html>`;
}
