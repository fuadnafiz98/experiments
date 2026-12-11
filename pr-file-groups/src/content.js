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
  let fileInfo = new Map(); // path -> { status, additions, deletions }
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

  // ---------- file status and line counts ----------

  const STATUS_WORDS = { added: "added", modified: "modified", removed: "removed", deleted: "removed", renamed: "renamed" };

  // GitHub marks each tree file with an added/modified/removed/renamed icon.
  function readStatus(item) {
    for (const node of item.querySelectorAll("svg, [title], [aria-label]")) {
      const text = `${node.getAttribute("class") || ""} ${node.getAttribute("title") || ""} ${node.getAttribute("aria-label") || ""}`.toLowerCase();
      const match = text.match(/(?:diff-|\b)(added|modified|removed|deleted|renamed)\b/);
      if (match) return STATUS_WORDS[match[1]];
    }
    return null;
  }

  const toNumber = (text) => Number(text.replace(/,/g, ""));

  // Diff headers say "12 changes: 9 additions & 3 deletions" (screen-reader text).
  function readLineCounts(container) {
    const header = container.querySelector('.file-header, [class*="header" i]') || container.firstElementChild || container;
    const text = header.textContent.replace(/\s+/g, " ");
    let match = text.match(/([\d,]+) additions? (?:&|and) ([\d,]+) deletions?/i);
    if (match) return { additions: toNumber(match[1]), deletions: toNumber(match[2]) };
    match = text.match(/\+([\d,]+)\s*[−-]([\d,]+)/);
    if (match) return { additions: toNumber(match[1]), deletions: toNumber(match[2]) };
    return null;
  }

  // Returns true when anything new was learned.
  function updateFileInfo(treeFiles) {
    let changed = false;
    for (const path of knownPaths) {
      const info = fileInfo.get(path) || {};
      const item = treeFiles.get(path);
      if (item && !info.status) {
        const status = readStatus(item);
        if (status) Object.assign(info, { status }), (changed = true);
      }
      if (info.additions == null && digests.has(path)) {
        const container = diffContainer(digests.get(path));
        const counts = container && readLineCounts(container);
        if (counts) Object.assign(info, counts), (changed = true);
      }
      fileInfo.set(path, info);
    }
    return changed;
  }

  // ---------- panel ----------

  const SVG_NS = "http://www.w3.org/2000/svg";
  const EYE_PATH =
    "M8 2c1.981 0 3.671.992 4.933 2.078 1.27 1.091 2.187 2.345 2.637 3.023a1.62 1.62 0 0 1 0 1.798c-.45.678-1.367 1.932-2.637 3.023C11.67 13.008 9.981 14 8 14c-1.981 0-3.671-.992-4.933-2.078C1.797 10.83.88 9.576.43 8.898a1.62 1.62 0 0 1 0-1.798c.45-.677 1.367-1.931 2.637-3.022C4.33 2.992 6.019 2 8 2ZM1.679 7.932a.12.12 0 0 0 0 .136c.411.622 1.241 1.75 2.366 2.717C5.176 11.758 6.527 12.5 8 12.5c1.473 0 2.825-.742 3.955-1.715 1.124-.967 1.954-2.096 2.366-2.717a.12.12 0 0 0 0-.136c-.412-.621-1.242-1.75-2.366-2.717C10.824 4.242 9.473 3.5 8 3.5c-1.473 0-2.825.742-3.955 1.715-1.124.967-1.954 2.096-2.366 2.717ZM8 10a2 2 0 1 1-.001-3.999A2 2 0 0 1 8 10Z";

  function eyeIcon(closed) {
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("width", "16");
    svg.setAttribute("height", "16");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", EYE_PATH);
    path.setAttribute("fill", "currentColor");
    svg.append(path);
    if (closed) {
      const slash = document.createElementNS(SVG_NS, "path");
      slash.setAttribute("d", "M2 1.5 14 14.5");
      slash.setAttribute("stroke", "currentColor");
      slash.setAttribute("stroke-width", "1.5");
      slash.setAttribute("stroke-linecap", "round");
      svg.append(slash);
    }
    return svg;
  }

  // File-type icons from @pierre/trees (see src/file-icons.js), drawn from
  // one hidden sprite added to the page.
  function ensureIconSprite() {
    if (document.getElementById("prfg-icon-sprite")) return;
    const holder = document.createElement("div");
    holder.innerHTML = globalThis.PRFileIcons.SPRITE;
    document.body.append(holder.firstElementChild);
  }

  function fileIcon(fileName) {
    const token = globalThis.PRFileIcons.iconFor(fileName);
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("width", "16");
    svg.setAttribute("height", "16");
    const use = document.createElementNS(SVG_NS, "use");
    use.setAttribute("href", `#prfg-icon-${token}`);
    svg.append(use);
    return el("span", { class: "prfg-icon", "data-icon": token, "aria-hidden": "true" }, svg);
  }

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

  function lineCounts(additions, deletions) {
    return el("span", { class: "prfg-stats" }, [
      additions ? el("span", { class: "prfg-add", text: `+${additions.toLocaleString()}` }) : null,
      deletions ? el("span", { class: "prfg-del", text: `−${deletions.toLocaleString()}` }) : null,
    ]);
  }

  // Builds a folder tree for one group, merging single-child folders the
  // way GitHub does.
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
    return root;
  }

  function mergeSingleChild(name, node) {
    const parts = [name];
    while (node.files.length === 0 && node.dirs.size === 1) {
      const [childName, child] = [...node.dirs][0];
      parts.push(childName);
      node = child;
    }
    return [parts, node];
  }

  // "materials/matgpt/models/matgpt_backend" -> "m… / m… / m… / matgpt_backend"
  // once the merged name is too long; the last folder stays whole.
  function shortFolderName(parts, max = 30) {
    const shown = [...parts];
    for (let i = 0; i < shown.length - 1 && shown.join(" / ").length > max; i++) {
      if (shown[i].length > 2) shown[i] = `${shown[i][0]}…`;
    }
    return shown.join(" / ");
  }

  function renderDir(node, prefix, depth, treeFiles, groupId) {
    const out = [];
    const dirs = [...node.dirs].map(([name, child]) => mergeSingleChild(name, child)).sort((a, b) => a[0].join("/").localeCompare(b[0].join("/")));
    for (const [parts, child] of dirs) {
      const fullName = `${prefix}${parts.join("/")}`;
      const key = `${groupId}:${fullName}`;
      const collapsed = settings.collapsedDirs.includes(key);
      out.push(
        el(
          "button",
          {
            class: "prfg-row prfg-dir",
            style: `--depth:${depth}`,
            "aria-expanded": String(!collapsed),
            title: fullName,
            onClick: () => {
              toggleIn(settings.collapsedDirs, key);
              render();
            },
          },
          [el("span", { class: "prfg-chevron", "aria-hidden": "true" }), el("span", { class: "prfg-name", text: shortFolderName(parts) })],
        ),
      );
      if (!collapsed) out.push(...renderDir(child, `${fullName}/`, depth + 1, treeFiles, groupId));
    }
    for (const file of node.files.sort((a, b) => a.name.localeCompare(b.name))) {
      const info = fileInfo.get(file.path) || {};
      out.push(
        el(
          "button",
          {
            class: "prfg-row prfg-file",
            style: `--depth:${depth}`,
            title: file.path,
            "data-status": info.status || false,
            "aria-current": file.path === activePath ? "true" : false,
            onClick: () => openFile(file.path, treeFiles),
          },
          [
            fileIcon(file.name),
            el("span", { class: "prfg-name", text: file.name }),
            lineCounts(info.additions, info.deletions),
          ],
        ),
      );
    }
    return out;
  }

  function sum(paths, key) {
    return paths.reduce((total, path) => total + (fileInfo.get(path)?.[key] || 0), 0);
  }

  function renderGroup(group, treeFiles) {
    const hidden = settings.hiddenGroups.includes(group.id);
    const collapsed = hidden || settings.collapsedGroups.includes(group.id);
    const label = group.label.toLowerCase();
    return el("section", { class: "prfg-group", "data-group": group.id, "data-hidden": hidden }, [
      el("div", { class: "prfg-group-header" }, [
        el(
          "button",
          {
            class: "prfg-group-toggle",
            "aria-expanded": String(!collapsed),
            disabled: hidden,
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
        el(
          "button",
          {
            class: "prfg-eye",
            "aria-pressed": String(hidden),
            "aria-label": hidden ? `Show ${label} diffs` : `Hide ${label} diffs`,
            title: hidden ? `Show ${label} diffs` : `Hide ${label} diffs`,
            onClick: () => {
              toggleIn(settings.hiddenGroups, group.id);
              render();
            },
          },
          eyeIcon(hidden),
        ),
        hidden ? null : lineCounts(sum(group.paths, "additions"), sum(group.paths, "deletions")),
      ]),
      collapsed ? null : el("div", { class: "prfg-rows" }, renderDir(buildDirTree(group.paths), "", 0, treeFiles, group.id)),
    ]);
  }

  function render() {
    const tree = findTree();
    const panel = document.getElementById(PANEL_ID);
    if (!tree || !panel) return;
    const treeFiles = readTree(tree);
    updateFileInfo(treeFiles);
    ensureIconSprite();

    const allGroups = groupPaths([...knownPaths]);
    const grouped = settings.view === "grouped";
    const viewLink = el("button", {
      class: "prfg-view-link",
      text: grouped ? "Show folder tree" : "Group files by type",
      onClick: () => {
        settings.view = grouped ? "tree" : "grouped";
        saveSettings();
        render();
      },
    });

    if (grouped) {
      const visible = groupPaths([...knownPaths].filter((p) => !query || p.toLowerCase().includes(query)));
      const sections = visible.filter((g) => g.paths.length).map((g) => renderGroup(g, treeFiles));
      if (!sections.length) sections.push(el("p", { class: "prfg-empty", text: "No files match the filter." }));
      panel.replaceChildren(...sections, viewLink);
    } else {
      panel.replaceChildren(viewLink);
    }
    panel.dataset.view = settings.view;
    tree.toggleAttribute("data-prfg-replaced", grouped);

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
      fileInfo = new Map();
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
    if (changed || updateFileInfo(readTree(tree))) render();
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
