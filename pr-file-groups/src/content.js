// Adds a grouped file panel to the sidebar of a pull request's changed files.
// GitHub renders the page with React, so this script never edits GitHub's
// nodes beyond toggling a data attribute. It reads the file tree, draws its
// own panel next to it, and re-syncs whenever the page changes.
(function () {
  "use strict";

  const { groupPaths } = globalThis.PRFileGroups;

  const PANEL_ID = "prfg-panel";
  const STORAGE_KEY = "prfg-settings";
  const PR_FILES_URL = /\/pull\/\d+\/(files|changes)/;

  const settings = { view: "grouped", hiddenGroups: [], collapsedGroups: [], collapsedDirs: [] };
  let currentPr = null; // "owner/repo/pull/123"
  let knownPaths = new Set(); // every path seen in the tree for this PR
  let digests = new Map(); // path -> sha256 hex
  let activePath = null;
  let query = "";
  let scheduled = false;

  // ---------- settings ----------

  const storage = globalThis.chrome?.storage?.local;

  async function loadSettings() {
    try {
      const saved = storage
        ? (await storage.get(STORAGE_KEY))[STORAGE_KEY]
        : JSON.parse(localStorage.getItem(STORAGE_KEY) || "null");
      if (saved) Object.assign(settings, saved);
    } catch {
      /* keep defaults */
    }
  }

  function saveSettings() {
    if (storage) storage.set({ [STORAGE_KEY]: settings });
    else localStorage.setItem(STORAGE_KEY, JSON.stringify(settings));
  }

  function toggleIn(list, value) {
    const i = list.indexOf(value);
    if (i === -1) list.push(value);
    else list.splice(i, 1);
    saveSettings();
  }

  // ---------- reading GitHub's file tree ----------

  function findTree() {
    return (
      document.querySelector('nav[aria-label*="ile tree" i] [role="tree"]') ||
      document.querySelector('[role="tree"][aria-label*="ile" i]') ||
      document.querySelector('file-tree [role="tree"]') ||
      document.querySelector('[role="tree"]')
    );
  }

  const HIDDEN_TEXT = '.sr-only, .visually-hidden, [class*="VisuallyHidden"], [aria-hidden="true"], svg';

  // Text of the item's own row, without nested children or screen-reader text.
  function itemLabel(item) {
    const row =
      [...item.children].find((c) => c.getAttribute("role") !== "group" && c.tagName !== "UL" && !c.hidden) || item;
    const textEl = row.querySelector('[class*="item-content-text"], .ActionList-item-label') || row;
    let text = "";
    const walker = document.createTreeWalker(textEl, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.parentElement.closest(HIDDEN_TEXT)) continue;
      if (node.parentElement.closest('[role="group"]') !== textEl.closest('[role="group"]')) continue;
      text += node.textContent;
    }
    return text.trim();
  }

  function isFolder(item) {
    return item.hasAttribute("aria-expanded") || !!item.querySelector(':scope > [role="group"], :scope > ul');
  }

  // Returns Map(path -> treeitem element) for every file shown in the tree.
  function readTree(tree) {
    const files = new Map();
    for (const item of tree.querySelectorAll('[role="treeitem"]')) {
      if (isFolder(item)) continue;
      // The classic page keeps the full path in a hidden filter span.
      const fullPath = item.querySelector(":scope > [data-filterable-item-text]")?.textContent.trim();
      if (fullPath) {
        files.set(fullPath, item);
        continue;
      }
      const parts = [itemLabel(item)];
      for (let el = item.parentElement; el && el !== tree; el = el.parentElement) {
        if (el.getAttribute("role") === "treeitem") parts.unshift(itemLabel(el));
      }
      const path = parts.filter(Boolean).join("/").replace(/\/+/g, "/");
      if (path) files.set(path, item);
    }
    return files;
  }

  async function sha256(text) {
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
    return [...new Uint8Array(bytes)].map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  // ---------- diffs ----------

  // GitHub anchors each file's diff at #diff-<sha256(path)>.
  function diffContainer(digest) {
    const target = document.getElementById(`diff-${digest}`);
    if (!target) return null;
    // Some layouts put the id on a small anchor; climb to the block that holds the diff.
    if (target.tagName === "A" || target.offsetHeight < 4) {
      return target.closest('[data-details-container-group="file"], .file, [class*="Diff"]') || target.parentElement;
    }
    return target;
  }

  function applyDiffVisibility(groups) {
    for (const group of groups) {
      const hidden = settings.hiddenGroups.includes(group.id);
      for (const path of group.paths) {
        const digest = digests.get(path);
        const el = digest && diffContainer(digest);
        if (!el) continue;
        if (hidden) el.setAttribute("data-prfg-hidden", "");
        else el.removeAttribute("data-prfg-hidden");
      }
    }
  }

  function openFile(path, treeFiles) {
    activePath = path;
    const item = treeFiles.get(path);
    if (item && item.isConnected) {
      const clickable = item.querySelector('a[href*="#diff-"]') || item.querySelector('[class*="item-content"]') || item;
      clickable.click();
    } else if (digests.has(path)) {
      location.hash = `diff-${digests.get(path)}`;
    }
    scrollToDiff(path);
    render();
  }

  // GitHub skips scrolling while its tree is hidden, and it may still be
  // loading the diff, so wait for the diff to appear and finish the jump.
  let scrollTimer = null;
  function scrollToDiff(path, deadline = performance.now() + 4000) {
    clearTimeout(scrollTimer);
    scrollTimer = setTimeout(() => {
      const target = digests.has(path) && diffContainer(digests.get(path));
      if (!target) {
        if (performance.now() < deadline) scrollToDiff(path, deadline);
        return;
      }
      const top = target.getBoundingClientRect().top;
      if (top < 0 || top > window.innerHeight / 3) target.scrollIntoView({ block: "start", behavior: "instant" });
    }, 150);
  }

  // ---------- panel ----------

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === "onClick") node.addEventListener("click", value);
      else if (key === "text") node.textContent = value;
      else if (value !== false && value != null) node.setAttribute(key, value === true ? "" : value);
    }
    for (const child of [].concat(children)) if (child) node.append(child);
    return node;
  }

  // Builds a folder tree for one group, compacting single-child folders
  // the way GitHub does ("src/apps/chat").
  function buildDirTree(paths) {
    const root = { dirs: new Map(), files: [] };
    for (const path of paths) {
      const parts = path.split("/");
      let node = root;
      for (const dir of parts.slice(0, -1)) {
        if (!node.dirs.has(dir)) node.dirs.set(dir, { dirs: new Map(), files: [] });
        node = node.dirs.get(dir);
      }
      node.files.push({ name: parts.at(-1), path });
    }
    const compact = (name, node) => {
      while (node.files.length === 0 && node.dirs.size === 1) {
        const [childName, child] = [...node.dirs][0];
        name = `${name}/${childName}`;
        node = child;
      }
      return [name, node];
    };
    return { root, compact };
  }

  function renderDir(node, compact, prefix, depth, treeFiles, groupId) {
    const out = [];
    const dirs = [...node.dirs].map(([name, child]) => compact(name, child)).sort((a, b) => a[0].localeCompare(b[0]));
    for (const [name, child] of dirs) {
      const key = `${groupId}:${prefix}${name}`;
      const collapsed = settings.collapsedDirs.includes(key);
      out.push(
        el(
          "button",
          {
            class: "prfg-row prfg-dir",
            style: `--depth:${depth}`,
            "aria-expanded": String(!collapsed),
            title: `${prefix}${name}`,
            onClick: () => {
              toggleIn(settings.collapsedDirs, key);
              render();
            },
          },
          [el("span", { class: "prfg-chevron", "aria-hidden": "true" }), el("span", { class: "prfg-name", text: name })],
        ),
      );
      if (!collapsed) out.push(...renderDir(child, compact, `${prefix}${name}/`, depth + 1, treeFiles, groupId));
    }
    for (const file of node.files.sort((a, b) => a.name.localeCompare(b.name))) {
      out.push(
        el(
          "button",
          {
            class: "prfg-row prfg-file",
            style: `--depth:${depth}`,
            title: file.path,
            "aria-current": file.path === activePath ? "true" : false,
            onClick: () => openFile(file.path, treeFiles),
          },
          el("span", { class: "prfg-name", text: file.name }),
        ),
      );
    }
    return out;
  }

  function render() {
    const tree = findTree();
    const panel = document.getElementById(PANEL_ID);
    if (!tree || !panel) return;
    const treeFiles = readTree(tree);

    const visiblePaths = [...knownPaths].filter((p) => !query || p.toLowerCase().includes(query));
    const groups = groupPaths(visiblePaths);
    const allGroups = groupPaths([...knownPaths]);

    const chips = el(
      "div",
      { class: "prfg-chips", role: "group", "aria-label": "Show file groups" },
      allGroups.map((g) =>
        el(
          "button",
          {
            class: "prfg-chip",
            "aria-pressed": String(!settings.hiddenGroups.includes(g.id)),
            "data-group": g.id,
            disabled: g.paths.length === 0,
            title: settings.hiddenGroups.includes(g.id) ? `Show ${g.label.toLowerCase()} files` : `Hide ${g.label.toLowerCase()} files`,
            onClick: () => {
              toggleIn(settings.hiddenGroups, g.id);
              render();
            },
          },
          [el("span", { text: g.label }), el("span", { class: "prfg-count", text: String(g.paths.length) })],
        ),
      ),
    );

    const viewToggle = el("div", { class: "prfg-toolbar" }, [
      el("span", { class: "prfg-title", text: "Changed files" }),
      el("button", {
        class: "prfg-link",
        text: settings.view === "grouped" ? "Folder view" : "Grouped view",
        onClick: () => {
          settings.view = settings.view === "grouped" ? "tree" : "grouped";
          saveSettings();
          render();
        },
      }),
    ]);

    const body = [];
    if (settings.view === "grouped") {
      for (const group of groups) {
        if (group.paths.length === 0 || settings.hiddenGroups.includes(group.id)) continue;
        const collapsed = settings.collapsedGroups.includes(group.id);
        const { root, compact } = buildDirTree(group.paths);
        body.push(
          el("section", { class: "prfg-group", "data-group": group.id }, [
            el(
              "button",
              {
                class: "prfg-group-header",
                "aria-expanded": String(!collapsed),
                onClick: () => {
                  toggleIn(settings.collapsedGroups, group.id);
                  render();
                },
              },
              [
                el("span", { class: "prfg-chevron", "aria-hidden": "true" }),
                el("span", { class: "prfg-group-label", text: group.label }),
                el("span", { class: "prfg-count", text: String(group.paths.length) }),
              ],
            ),
            collapsed ? null : el("div", { class: "prfg-rows" }, renderDir(root, compact, "", 0, treeFiles, group.id)),
          ]),
        );
      }
      if (body.length === 0) body.push(el("p", { class: "prfg-empty", text: query ? "No files match the filter." : "All groups are hidden." }));
    }

    panel.replaceChildren(viewToggle, chips, ...body);
    panel.dataset.view = settings.view;
    tree.toggleAttribute("data-prfg-replaced", settings.view === "grouped");

    // In folder view, hide GitHub's tree rows for hidden groups.
    const hiddenPaths = new Set(allGroups.filter((g) => settings.hiddenGroups.includes(g.id)).flatMap((g) => g.paths));
    for (const [path, item] of treeFiles) item.toggleAttribute("data-prfg-hidden", hiddenPaths.has(path));

    applyDiffVisibility(allGroups);
  }

  // ---------- lifecycle ----------

  async function sync() {
    scheduled = false;
    const match = location.pathname.match(/^\/([^/]+\/[^/]+\/pull\/\d+)\/(files|changes)/);
    if (!match) {
      document.getElementById(PANEL_ID)?.remove();
      return;
    }
    if (match[1] !== currentPr) {
      currentPr = match[1];
      knownPaths = new Set();
      digests = new Map();
      activePath = null;
    }

    const tree = findTree();
    if (!tree) return;

    let changed = false;
    for (const path of readTree(tree).keys()) {
      if (!knownPaths.has(path)) {
        knownPaths.add(path);
        changed = true;
      }
    }
    await Promise.all([...knownPaths].filter((p) => !digests.has(p)).map(async (p) => digests.set(p, await sha256(p))));

    let panel = document.getElementById(PANEL_ID);
    if (!panel || panel.nextElementSibling !== tree) {
      panel?.remove();
      panel = el("div", { id: PANEL_ID });
      tree.before(panel);
      changed = true;
    }
    if (changed) render();
    else applyDiffVisibility(groupPaths([...knownPaths]));
  }

  function schedule() {
    if (scheduled) return;
    scheduled = true;
    setTimeout(sync, 150);
  }

  // True when the element sits in the same sidebar as the file tree.
  function nearTree(node) {
    let ancestor = findTree()?.parentElement;
    for (let i = 0; ancestor && i < 6; i++, ancestor = ancestor.parentElement) {
      if (ancestor.contains(node)) return true;
    }
    return false;
  }

  // Reuse GitHub's own "Filter files" box for the grouped panel.
  document.addEventListener(
    "input",
    (event) => {
      const input = event.target;
      if (!(input instanceof HTMLInputElement)) return;
      if (!nearTree(input)) return;
      query = input.value.trim().toLowerCase();
      render();
    },
    true,
  );

  // Our own panel's re-renders also trigger mutations; ignore them.
  new MutationObserver((records) => {
    if (records.every((r) => r.target.closest?.(`#${PANEL_ID}`) || r.target.id === PANEL_ID)) return;
    if (PR_FILES_URL.test(location.pathname)) schedule();
  }).observe(document.documentElement, { childList: true, subtree: true });

  let lastUrl = location.href;
  setInterval(() => {
    if (location.href !== lastUrl) {
      lastUrl = location.href;
      schedule();
    }
  }, 500);

  loadSettings().then(schedule);
})();
