// Builds a stand-in for GitHub's "Files changed" page: a Primer-style
// TreeView (role="tree"/"treeitem"/"group") and diffs at #diff-<sha256(path)>.
import { createHash } from "node:crypto";

export const PATHS = [
  "apps/materialsx-backend/src/apps/superadmin/api/user_delete.py",
  "apps/matgpt-backend/src/apps/chat/api/chat_api.py",
  "apps/matgpt-backend/src/apps/chat/api/delete_conversation_api.py",
  "apps/matgpt-backend/src/apps/chat/services/checkpointing.py",
  "apps/matgpt-backend/tests/test_checkpointing.py",
  "apps/matgpt-backend/tests/test_chat_api.py",
  "apps/matgpt-backend/pyproject.toml",
  "apps/web/src/components/WebSearchApproval.tsx",
  "apps/web/src/components/WebSearchApproval.test.tsx",
  "docker-compose.yml",
  "docs/checkpointing.md",
  "uv.lock",
];

const digest = (p) => createHash("sha256").update(p).digest("hex");

const STATUSES = ["modified", "added", "removed", "renamed"];
export const statusOf = (p) => STATUSES[PATHS.indexOf(p) % STATUSES.length];
export const countsOf = (p) => ({ additions: (PATHS.indexOf(p) + 1) * 3, deletions: PATHS.indexOf(p) % 3 });
const fileIcon = '<svg aria-label="File" class="octicon octicon-file" width="16" height="16" viewBox="0 0 16 16"><rect x="3" y="1" width="10" height="14" rx="2" fill="currentColor"/></svg>';
const statusIcon = (p) => `<svg title="${statusOf(p)}" class="octicon octicon-diff-${statusOf(p)}" width="16" height="16"></svg>`;

function tree(paths, classic) {
  const root = { dirs: new Map(), files: [] };
  for (const p of paths) {
    const parts = p.split("/");
    let n = root;
    for (const d of parts.slice(0, -1)) {
      if (!n.dirs.has(d)) n.dirs.set(d, { dirs: new Map(), files: [] });
      n = n.dirs.get(d);
    }
    n.files.push([parts.at(-1), p]);
  }
  const render = (n) => {
    let html = "";
    for (let [name, c] of n.dirs) {
      while (!c.files.length && c.dirs.size === 1) {
        const [cn, cc] = [...c.dirs][0];
        name += "/" + cn;
        c = cc;
      }
      html += classic
        ? `<li class="ActionList-item" role="treeitem" data-tree-entry-type="directory"><button class="ActionList-content" aria-expanded="true"><span class="ActionList-item-label">${name}</span></button><ul class="ActionList--subGroup" role="group">${render(c)}</ul></li>`
        : `<li role="treeitem" aria-expanded="true"><div class="PRIVATE_TreeView-item-content"><svg aria-hidden="true"></svg><span class="PRIVATE_TreeView-item-content-text"><span>${name}</span></span></div><ul role="group">${render(c)}</ul></li>`;
    }
    for (const [name, p] of n.files) {
      html += classic
        ? `<li class="ActionList-item" role="treeitem" data-tree-entry-type="file" data-path="${p}"><span data-filterable-item-text hidden>${p}</span><a class="ActionList-content" href="#diff-${digest(p)}"><span class="ActionList-item-visual ActionList-item-visual--leading">${fileIcon}</span><span class="ActionList-item-label">${name}</span><span class="ActionList-item-visual--trailing">${statusIcon(p)}</span></a></li>`
        : `<li role="treeitem" data-path="${p}"><div class="PRIVATE_TreeView-item-content"><span class="PRIVATE_TreeView-item-content-text"><span>${name}</span></span><span class="leadingVisual">${fileIcon}</span>${statusOf(p) === "modified" ? "" : statusIcon(p)}</div></li>`;
    }
    return html;
  };
  return `<ul role="tree" aria-label="File tree">${render(root)}</ul>`;
}

// classic: the server-rendered page GitHub serves when logged out.
export function page({ classic = false } = {}) {
  const diffList = PATHS.map(
    (p) => `<div id="diff-${digest(p)}" class="Diff-module__file" style="border:1px solid #d1d9e0;border-radius:6px;margin:0 0 16px">
      <div class="file-header" style="padding:8px 16px;background:#f6f8fa;font:12px monospace"><span class="sr-only">${countsOf(p).additions + countsOf(p).deletions} changes: ${countsOf(p).additions} additions &amp; ${countsOf(p).deletions} deletions</span>${p}</div>
      <pre style="margin:0;padding:16px;height:260px">+ changes in ${p}</pre></div>`,
  );
  // The classic page loads diffs in chunks, each in its own container.
  const diffs = classic
    ? (() => {
        // Each file sits in a <copilot-diff-entry>, and each loading chunk is
        // nested inside the previous one, as on github.com.
        const wrap = (d) => `<copilot-diff-entry>${d}</copilot-diff-entry>`;
        const chunks = [diffList.slice(0, 4), diffList.slice(4, 8), diffList.slice(8)];
        return chunks.reduceRight((inner, chunk) => `<div class="js-diff-progressive-container">${chunk.map(wrap).join("")}${inner}</div>`, "");
      })()
    : diffList.join("");
  return `<!doctype html><html data-color-mode="light"><head><meta charset="utf-8"><title>PR</title>
<style>
  :root { --fgColor-default:#1f2328; --fgColor-muted:#59636e; --borderColor-default:#d1d9e0; --bgColor-neutral-muted:#818b981f; --bgColor-accent-muted:#ddf4ff; --fgColor-accent:#0969da; }
  body { margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif; display:flex; }
  aside { width:300px; padding:16px; border-right:1px solid #d1d9e0; height:100vh; overflow:auto; box-sizing:border-box; position:sticky; top:0 }
  main { flex:1; padding:16px }
  ul[role] { list-style:none; padding-left:12px; margin:0 } li > div { padding:4px 0; cursor:pointer }
  .sr-only { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0,0,0,0) }
</style></head><body>
<aside><div class="filter-row" style="display:flex;gap:8px;margin-bottom:8px"><input placeholder="Filter files…" aria-label="Filter files" style="flex:1;padding:4px 8px"><button type="button">Filter</button></div>
<nav aria-label="File tree" style="margin-right:-12px"><div>${tree(PATHS, classic)}</div></nav></aside>
<main><div id="files">${diffs}</div></main>
<script>
  for (const li of document.querySelectorAll('li[data-path]')) li.addEventListener('click', async () => {
    window.lastClicked = li.dataset.path;
  });
</script></body></html>`;
}

export { digest };
