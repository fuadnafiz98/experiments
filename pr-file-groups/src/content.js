// Adds a grouped file panel to the sidebar of a pull request's changed files.
//
// Built to cost GitHub's page as little as possible, even with hundreds of
// files:
// - the panel lives in a shadow root with its own stylesheet, so GitHub's
//   style recalculations never see its rules and its layout is contained;
// - rows are created only as they scroll into view;
// - nothing here reads layout except inside a ResizeObserver callback (where
//   layout is already up to date) and when the user clicks a file;
// - no MutationObserver watches the whole page: only the file tree and the
//   few containers GitHub adds diffs to;
// - nothing slow to start is used on the way in (Intl, localStorage, crypto).
(function () {
  "use strict";

  if (globalThis.PRFileGroupsApp) return; // already loaded into this page

  const { classify, generatedRoots, GROUPS } = globalThis.PRFileGroups;
  const Icons = globalThis.PRFileIcons;

  const PANEL_ID = "prfg-panel";
  const STORAGE_KEY = "prfg-settings";
  const PR_FILES_URL = /^\/([^/]+\/[^/]+\/pull\/\d+)\/(files|changes)/;
  const GROUP_ORDER = ["implementation", "config", "docs", "tests", "generated"];
  const GROUP_LABELS = Object.fromEntries(GROUPS.map((g) => [g.id, g.label]));

  // Classes set on GitHub's elements (see content.css).
  const HIDDEN = "prfg-hidden";
  const ORDERED = "prfg-ordered";
  const PASSTHROUGH = "prfg-contents";
  const GROUPED = "prfg-grouped"; // on <html> while the grouped panel is shown

  const settings = { view: "grouped", hiddenGroups: [], collapsedGroups: [], collapsedDirs: [] };

  // Before anything else, and before GitHub's first diff is drawn: turn on
  // the grouped view's static rules (content.css). The diff list is then
  // laid out once, as the ordered column, instead of being rebuilt when the
  // file tree arrives. Grouped is the default; the saved view is applied as
  // soon as the settings load.
  if (PR_FILES_URL.test(location.pathname)) document.documentElement.classList.add(GROUPED);

  // ---------- sorting and formatting without Intl ----------

  // Names sort the way Intl.Collator sorts them. Creating a collator takes
  // several milliseconds, though, so plain ASCII names (nearly all file names)
  // are compared with this table of the collator's own order for ASCII:
  // punctuation, digits, then letters, with case only breaking ties.
  // prettier-ignore
  const ASCII_ORDER = [0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,1,7,11,23,33,24,22,10,12,13,19,27,4,3,9,20,34,35,36,37,38,39,40,41,42,43,6,5,28,29,30,8,18,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,14,21,15,26,2,25,44,45,46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,16,31,17,32,0];
  const NOT_ASCII = /[^\x20-\x7e]/;
  function asciiCompare(a, b) {
    const shorter = Math.min(a.length, b.length);
    for (let i = 0; i < shorter; i++) {
      const d = ASCII_ORDER[a.charCodeAt(i)] - ASCII_ORDER[b.charCodeAt(i)];
      if (d) return d;
    }
    if (a.length !== b.length) return a.length - b.length;
    for (let i = 0; i < shorter; i++) {
      const d = b.charCodeAt(i) - a.charCodeAt(i); // lower case first
      if (d) return d;
    }
    return 0;
  }
  let byName = asciiCompare; // Intl.Collator's compare once a non-ASCII path turns up
  const formatNumber = (n) => (n < 1000 ? String(n) : String(n).replace(/\B(?=(\d{3})+$)/g, ","));

  // ---------- per pull request state ----------

  // One record per changed file:
  // { path, id, group, index, order, item, el, placed, hidden, status, additions, deletions, queued, misses }
  //   id      "diff-<sha256(path)>", the id GitHub gives the file's diff
  //   index   position in the panel; order is the CSS `order` text for it
  //   item    GitHub's tree item; el the element holding the diff, once seen
  //   placed  the element `order` was last set on
  let files = new Map(); // path -> record, for every path seen in the tree
  let filesById = new Map(); // diff id -> record
  let model = { groups: [], totals: new Map() }; // every file, in panel order
  let currentPr = null; // "owner/repo/pull/123"
  let activePath = null;
  let query = "";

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

  // Searches the whole document, so it only runs when the tree is not known.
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
    let row = item;
    for (let c = item.firstElementChild; c; c = c.nextElementSibling) {
      if (c.getAttribute("role") !== "group" && c.tagName !== "UL" && !c.hidden) {
        row = c;
        break;
      }
    }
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
    const type = item.getAttribute("data-tree-entry-type"); // the classic page says
    if (type) return type !== "file";
    if (item.hasAttribute("aria-expanded")) return true;
    for (let c = item.firstElementChild; c; c = c.nextElementSibling) {
      if (c.tagName === "UL" || c.getAttribute("role") === "group") return true;
    }
    return false;
  }

  // Calls found(path, item) for every file shown in the tree. Reads
  // attributes and text only, never layout.
  function readTree(tree, found) {
    const labels = new Map(); // folder item -> label
    const items = tree.querySelectorAll('[role="treeitem"]');
    for (let i = 0; i < items.length; i++) {
      const item = items[i];
      if (isFolder(item)) continue;
      // The classic page keeps the full path in a hidden filter span.
      const first = item.firstElementChild;
      const filterText = first?.hasAttribute("data-filterable-item-text")
        ? first
        : item.querySelector(":scope > [data-filterable-item-text]");
      const fullPath = filterText?.textContent.trim();
      if (fullPath) {
        found(fullPath, item);
        continue;
      }
      const parts = [itemLabel(item)];
      for (let el = item.parentElement; el && el !== tree; el = el.parentElement) {
        if (el.getAttribute("role") !== "treeitem") continue;
        let label = labels.get(el);
        if (label === undefined) labels.set(el, (label = itemLabel(el)));
        parts.unshift(label);
      }
      const path = parts.filter(Boolean).join("/").replace(/\/+/g, "/");
      if (path) found(path, item);
    }
  }

  // GitHub anchors each file's diff at #diff-<sha256(path)>. The tree item
  // usually carries that id already, in its own id or its link.
  const DIFF_ID = /diff-[0-9a-f]{64}$/;
  function diffIdOf(item, path) {
    const id = item.id;
    if (id.length >= 69 && id.endsWith("diff-", id.length - 64)) return id.slice(-69);
    const href = item.querySelector('a[href*="#diff-"]')?.getAttribute("href");
    const match = href && DIFF_ID.exec(href);
    return match ? match[0] : `diff-${sha256(path)}`;
  }

  // Synchronous SHA-256 for trees without links. Hashing a few hundred short
  // paths here is faster than as many crypto.subtle promises, and keeps the
  // whole sync in one task.
  let SHA_K = null;
  let SHA_W = null;
  let encoder = null;
  // prettier-ignore
  const shaConstants = () => new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
    0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
    0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
    0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);
  function sha256(text) {
    if (!SHA_K) {
      SHA_K = shaConstants();
      SHA_W = new Int32Array(64);
      encoder = new TextEncoder();
    }
    const bytes = encoder.encode(text);
    const total = ((bytes.length + 72) >> 6) << 6;
    const buffer = new Uint8Array(total);
    buffer.set(bytes);
    buffer[bytes.length] = 0x80;
    const view = new DataView(buffer.buffer);
    view.setUint32(total - 4, bytes.length * 8);
    const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    const W = SHA_W;
    for (let offset = 0; offset < total; offset += 64) {
      for (let i = 0; i < 16; i++) W[i] = view.getInt32(offset + i * 4);
      for (let i = 16; i < 64; i++) {
        const x = W[i - 15];
        const y = W[i - 2];
        const s0 = ((x >>> 7) | (x << 25)) ^ ((x >>> 18) | (x << 14)) ^ (x >>> 3);
        const s1 = ((y >>> 17) | (y << 15)) ^ ((y >>> 19) | (y << 13)) ^ (y >>> 10);
        W[i] = (W[i - 16] + s0 + W[i - 7] + s1) | 0;
      }
      let [a, b, c, d, e, f, g, h] = H;
      for (let i = 0; i < 64; i++) {
        const S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        const t1 = (h + S1 + ((e & f) ^ (~e & g)) + SHA_K[i] + W[i]) | 0;
        const S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        const t2 = (S0 + ((a & b) ^ (a & c) ^ (b & c))) | 0;
        h = g;
        g = f;
        f = e;
        e = (d + t1) | 0;
        d = c;
        c = b;
        b = a;
        a = (t1 + t2) | 0;
      }
      H[0] = (H[0] + a) | 0;
      H[1] = (H[1] + b) | 0;
      H[2] = (H[2] + c) | 0;
      H[3] = (H[3] + d) | 0;
      H[4] = (H[4] + e) | 0;
      H[5] = (H[5] + f) | 0;
      H[6] = (H[6] + g) | 0;
      H[7] = (H[7] + h) | 0;
    }
    let hex = "";
    for (const word of H) hex += (word >>> 0).toString(16).padStart(8, "0");
    return hex;
  }

  // ---------- the panel's model ----------

  // Lists one group's folders and files in display order: folders first,
  // then files, each sorted by name, with single-child folders merged the
  // way GitHub does ("apps / web / src"; long names wrap in the panel
  // instead of being shortened).
  function buildEntries(groupId, groupFiles) {
    const root = { dirs: new Map(), files: [] };
    for (const file of groupFiles) {
      const parts = file.path.split("/");
      let node = root;
      for (let i = 0; i < parts.length - 1; i++) {
        let next = node.dirs.get(parts[i]);
        if (!next) node.dirs.set(parts[i], (next = { dirs: new Map(), files: [] }));
        node = next;
      }
      node.files.push({ name: parts[parts.length - 1], file });
    }
    const entries = [];
    const ordered = [];
    const walk = (node, prefix, depth) => {
      const dirs = [];
      for (let [name, child] of node.dirs) {
        const parts = [name];
        while (child.files.length === 0 && child.dirs.size === 1) {
          const [childName, grandchild] = child.dirs.entries().next().value;
          parts.push(childName);
          child = grandchild;
        }
        dirs.push({ joined: parts.join("/"), label: parts.join(" / "), child });
      }
      if (dirs.length > 1) dirs.sort((a, b) => byName(a.joined, b.joined));
      for (const dir of dirs) {
        const fullName = prefix + dir.joined;
        entries.push({ dir: true, key: `${groupId}:${fullName}`, fullName, label: dir.label, depth, collapsed: false });
        walk(dir.child, `${fullName}/`, depth + 1);
      }
      if (node.files.length > 1) node.files.sort((a, b) => byName(a.name, b.name));
      for (const { name, file } of node.files) {
        entries.push({ dir: false, file, name, depth });
        ordered.push(file);
      }
    };
    walk(root, "", 0);
    return { entries, ordered };
  }

  function sum(groupFiles, key) {
    let total = 0;
    for (const file of groupFiles) total += file[key] || 0;
    return total;
  }

  // Groups in display order, each { id, label, files, entries }, and the
  // line counts known so far per group.
  function buildModel(list) {
    if (byName === asciiCompare) {
      for (const file of list) {
        if (!NOT_ASCII.test(file.path)) continue;
        byName = new Intl.Collator(undefined).compare;
        break;
      }
    }
    const byGroup = new Map(GROUP_ORDER.map((id) => [id, []]));
    for (const file of list) byGroup.get(file.group).push(file);
    const groups = [];
    const totals = new Map();
    for (const id of GROUP_ORDER) {
      const { entries, ordered } = buildEntries(id, byGroup.get(id));
      groups.push({ id, label: GROUP_LABELS[id], files: ordered, entries });
      totals.set(id, { additions: sum(ordered, "additions"), deletions: sum(ordered, "deletions") });
    }
    return { groups, totals };
  }

  // The model of every file also decides where each diff goes on the page.
  function buildFullModel() {
    model = buildModel([...files.values()]);
    let index = 0;
    for (const group of model.groups) {
      const hidden = settings.hiddenGroups.includes(group.id);
      for (const file of group.files) {
        file.index = index++;
        file.order = String(file.index - 100000);
        file.hidden = hidden;
      }
    }
  }

  // ---------- diffs ----------

  // Never reads layout: on a PR with hundreds of diffs that would make the
  // browser lay out the whole page.
  function containerOf(target) {
    // Some layouts put the id on a small anchor; climb to the block that holds the diff.
    const tag = target.tagName;
    if (tag === "A" || tag === "SPAN" || (tag !== "DIV" && target.childElementCount === 0)) {
      return target.closest('[data-details-container-group="file"], .file, [class*="Diff"]') || target.parentElement;
    }
    return target;
  }

  function liveDiff(file) {
    if (file.el?.isConnected) return file.el;
    const target = document.getElementById(file.id);
    if (!target) return null;
    gotDiff(file, containerOf(target));
    return file.el;
  }

  // Diffs are shown in the panel's order (grouped view only) with CSS
  // `order`, so GitHub's elements never move. Elements between the diffs and
  // the container that holds them all get `display: contents`, so diffs from
  // different loading chunks are ordered together. Ordered diffs get negative
  // values, so anything GitHub adds without one (its "load more"
  // placeholders) sorts after them.
  const KNOWN_LIST = ".js-diff-container";
  // Wrappers content.css gives `display: contents` by itself in grouped view.
  const staticPassthrough = (n) => n.localName === "copilot-diff-entry" || n.className === "js-diff-progressive-container";
  let shared = null; // the lowest element that holds every diff seen so far
  let first = null; // the only file whose diff has been seen; it takes two to find `shared`
  let orderShared = null; // `shared`, once it is laid out as the ordered column
  const passthroughs = new Set();
  let needsPlacement = false; // every diff should be placed again
  // Set when the diffs cannot be reordered safely, for the rest of this pull
  // request: GitHub's signed-in page virtualizes large pull requests, placing
  // each diff itself (absolutely positioned, removed when far off screen).
  // Changing those boxes blanks the page and makes scrolling jump.
  let orderOff = false;
  // Outside the classic page, diffs are reordered only once every file's
  // diff is on the page: a virtualized list never gets there.
  let allPresent = false;
  const safeBoxes = new WeakSet(); // elements already checked
  const knownList = () => !!shared && shared.matches(KNOWN_LIST);
  // Diffs that left the page outside the classic list. React may redraw a
  // diff (it comes straight back); a virtualized list keeps it out.
  let goneDiffs = [];
  function checkGoneDiffs() {
    if (!goneDiffs.length) return;
    const stillGone = goneDiffs.some((file) => !document.getElementById(file.id));
    goneDiffs = [];
    if (stillGone && !orderOff) disableOrder();
  }

  function checkAllPresent() {
    if (allPresent || knownList()) return true;
    if (!shared || !files.size) return false;
    for (const file of files.values()) if (!file.el?.isConnected || !shared.contains(file.el)) return false;
    return (allPresent = true);
  }

  function disableOrder() {
    orderOff = true;
    clearDiffOrder();
  }

  // Reordering only works when every box from the diff up to the shared list
  // is in normal flow. The classic page's list is known to be.
  function safeToOrder(diff) {
    if (diff.closest(KNOWN_LIST)) return true;
    for (let n = diff; n && n !== shared; n = n.parentElement) {
      if (safeBoxes.has(n)) break;
      const style = getComputedStyle(n);
      if (style.position === "absolute" || style.position === "fixed" || style.position === "sticky") return false;
      if (style.transform !== "none" || style.translate !== "none") return false;
      if (n !== diff && (style.overflowY === "auto" || style.overflowY === "scroll")) return false;
      safeBoxes.add(n);
    }
    return true;
  }

  function clearDiffOrder() {
    orderShared?.classList.remove(ORDERED);
    for (const node of passthroughs) node.classList.remove(PASSTHROUGH);
    for (const file of files.values()) {
      file.placed?.style.removeProperty("order");
      file.placed = null;
    }
    orderShared = null;
    passthroughs.clear();
  }

  function commonAncestor(a, b) {
    let node = a.parentElement;
    for (let i = 0; node && i < 8; i++, node = node.parentElement) if (node.contains(b)) return node;
    return null;
  }

  // Makes sure `shared` holds this file's diff too; false when it cannot (yet).
  function shareWith(file) {
    const diff = file.el;
    if (shared) {
      if (shared.contains(diff)) return true;
      if (!shared.isConnected) {
        // GitHub replaced the diff list; start over at the next sync.
        clearDiffOrder();
        shared = first = null;
        needsPlacement = true;
        schedule();
      }
    }
    // The classic page's diff list is known (content.css already lays it out
    // as the ordered column, before the first diff is drawn).
    let next = shared ? null : diff.closest(KNOWN_LIST);
    if (!next) {
      const from = shared || first?.el;
      if (!from || !from.isConnected || from === diff) {
        first = file;
        return false;
      }
      // GitHub nests loading chunks, so this can be several levels up; it
      // must never be a layout container around the sidebar.
      next = commonAncestor(from, diff);
    }
    if (!next || (host && next.contains(host))) return false;
    shared = next;
    listsStale = true;
    schedule();
    return true;
  }

  // Puts one diff in its place. Runs before the browser styles a new diff,
  // so it is styled and laid out once, already in place.
  function placeDiff(file) {
    const diff = file.el;
    if (orderShared !== shared) {
      if (orderShared) {
        orderShared.classList.remove(ORDERED);
        for (let n = orderShared; n && n !== shared; n = n.parentElement) {
          n.classList.add(PASSTHROUGH);
          passthroughs.add(n);
        }
      }
      shared.classList.remove(PASSTHROUGH);
      passthroughs.delete(shared);
      shared.classList.add(ORDERED);
      orderShared = shared;
    }
    for (let n = diff.parentElement; n && n !== shared && !passthroughs.has(n); n = n.parentElement) {
      if (!staticPassthrough(n)) n.classList.add(PASSTHROUGH);
      passthroughs.add(n);
    }
    if (file.placed && file.placed !== diff) file.placed.style.removeProperty("order");
    diff.style.order = file.order;
    file.placed = diff;
    file.placedOrder = file.order;
  }

  // Called for every diff found, new or seen before.
  function gotDiff(file, el) {
    if (file.el !== el) {
      file.el = el;
      // A diff GitHub loaded in place of a placeholder: read its counts afresh.
      file.misses = 0;
    }
    if (file.hidden) el.classList.add(HIDDEN);
    spyOn(file, el);
    const lonely = !shared && first && first !== file ? first : null;
    if (shareWith(file)) {
      if (watchedTop) watchAncestors(el);
      const wasAllPresent = allPresent;
      if (settings.view === "grouped" && !orderOff && !checkAllPresent()) {
        needsPlacement = true;
        schedule();
      } else if (settings.view === "grouped" && !orderOff && !wasAllPresent && !knownList()) {
        // The last diff just arrived: put them all in place before the next paint.
        placeAllDiffs();
      } else if (settings.view === "grouped" && !orderOff) {
        if (!safeToOrder(el) || (lonely?.el?.isConnected && !safeToOrder(lonely.el))) disableOrder();
        else {
          if (lonely?.el?.isConnected && shared.contains(lonely.el)) placeDiff(lonely);
          placeDiff(file);
        }
      }
    }
    if (file.additions === null && !file.queued && file.misses < MAX_MISSES) {
      // A row on screen in the panel gets its numbers in the same frame.
      if (rows.has(file) && readCountNow(file)) return;
      queueCount(file);
    }
  }

  function placeAllDiffs() {
    needsPlacement = false;
    if (settings.view !== "grouped" || orderOff) return clearDiffOrder();
    if (!shared || !checkAllPresent()) return;
    for (const file of files.values()) {
      const el = file.el;
      if (!el || (file.placed === el && file.placedOrder === file.order)) continue;
      if (el.isConnected && shared.contains(el)) {
        if (!safeToOrder(el)) return disableOrder();
        placeDiff(file);
      }
    }
  }

  let anyHidden = false;
  function applyHidden() {
    const hiddenGroups = new Set(settings.hiddenGroups);
    const some = model.groups.some((g) => hiddenGroups.has(g.id) && g.files.length);
    if (!anyHidden && !some) return;
    anyHidden = some;
    for (const file of files.values()) {
      file.hidden = hiddenGroups.has(file.group);
      file.el?.classList.toggle(HIDDEN, file.hidden);
      // In folder view, hide GitHub's tree rows for hidden groups too.
      file.item?.classList.toggle(HIDDEN, file.hidden);
    }
  }

  // Looks up, by id, the diffs not seen yet: an id lookup costs far less
  // than looking at the elements GitHub added. `missing` is in the tree's
  // order, which is the order GitHub adds diffs in, so after an addition the
  // new diffs are normally the first ones in it: a quick sweep stops after a
  // run of misses, and only a sweep that finds nothing goes through them all.
  // With `verify`, diffs that left the page are looked up again too.
  let missing = []; // files whose diff has not been seen
  let lastFullSweep = 0;
  const QUICK_MISSES = 12;
  function sweepDiffs(verify, quick) {
    if (verify) {
      // Diffs that left the page go first: their replacements are the likely additions.
      const gone = [];
      const unseen = [];
      for (const file of files.values()) {
        if (file.el?.isConnected) continue;
        if (file.el) {
          gone.push(file);
          // The classic page swaps a diff for its loaded version; any other
          // page dropping diffs is a virtualized list.
          if (!orderOff && !knownList()) {
            goneDiffs.push(file);
            schedule();
          }
        } else unseen.push(file);
        file.el = null;
      }
      missing = gone.length ? gone.concat(unseen) : unseen;
    }
    const count = missing.length;
    let found = 0;
    let kept = 0;
    let misses = 0;
    let i = 0;
    while (i < count) {
      const file = missing[i++];
      if (file.el) continue;
      const target = document.getElementById(file.id);
      if (target) {
        gotDiff(file, containerOf(target));
        found++;
        misses = 0;
      } else {
        missing[kept++] = file;
        if (quick && ++misses > QUICK_MISSES) break;
      }
    }
    if (kept < i) {
      missing.copyWithin(kept, i);
      missing.length = count - (i - kept);
    }
    if (!quick) {
      lastFullSweep = performance.now();
    } else if (!found && missing.length > QUICK_MISSES) {
      // Out of order, or nothing new: look through them all, but not on every addition.
      if (performance.now() - lastFullSweep > 500) return sweepDiffs(false, false);
      sweepWanted = true;
      schedule();
    }
    return found > 0;
  }

  // ---------- watching for new diffs ----------

  // GitHub streams diffs in: into the list, into chunk containers inside it,
  // and into a wrapper per file. Rather than watch the whole page, this
  // watches only the direct children of those few elements: the ancestors of
  // every diff seen (up to a little above the list), and anything added to
  // them that is not a diff itself. When something is added, the missing
  // diffs are looked up by id; nothing ever looks inside a diff.
  const MAX_LIST_DEPTH = 10;
  const LIST_TAGS = new Set(["div", "section", "main", "article"]); // and custom elements
  const FILE_WRAPPER = "copilot-diff-entry"; // the classic page's wrapper, one per diff
  let watched = new WeakMap(); // element -> depth below the watched top (-1: its parent)
  let watchedTop = null;
  let listsStale = false;
  const listObserver = new MutationObserver((records) => {
    let sweep = false;
    let verify = false;
    for (const record of records) {
      const depth = watched.get(record.target);
      if (depth === undefined) continue;
      if (depth < 0) {
        // The parent of everything watched: notice the diff list being replaced.
        if (watchedTop && !watchedTop.isConnected) {
          needsPlacement = true;
          schedule();
        }
        continue;
      }
      if (record.removedNodes.length) verify = true;
      const added = record.addedNodes;
      for (let i = 0; i < added.length; i++) {
        const node = added[i];
        if (node.nodeType !== 1) continue;
        const id = node.id;
        if (typeof id === "string" && id.length === 69 && id.startsWith("diff-")) {
          // A diff for a file not read from the tree yet is picked up when the tree is.
          const file = filesById.get(id);
          if (file) gotDiff(file, containerOf(node));
        } else {
          watchList(node, depth + 1);
          if (node.childElementCount) sweep = true;
        }
      }
    }
    if (sweep || verify) sweepDiffs(verify, true);
  });

  const listLike = (node) => LIST_TAGS.has(node.localName) || node.localName.includes("-");

  // Watches an element diffs may be added to, and the placeholder GitHub
  // usually leaves at its end for the next chunk.
  function watchList(node, depth) {
    for (let i = 0; node && i < 3 && depth <= MAX_LIST_DEPTH && listLike(node); i++, depth++) {
      // A per-file wrapper that already holds its diff gets nothing more.
      if (node.localName === FILE_WRAPPER && node.childElementCount) return;
      if (!watched.has(node)) {
        watched.set(node, depth);
        listObserver.observe(node, { childList: true });
      }
      node = node.lastElementChild;
    }
  }

  // Watches the elements between a diff and the list, where GitHub may add more.
  function watchAncestors(diff) {
    for (let n = diff.parentElement; n && n !== shared; n = n.parentElement) {
      if (n.localName === FILE_WRAPPER) continue;
      if (watched.has(n)) return;
      watched.set(n, 1);
      listObserver.observe(n, { childList: true });
    }
  }

  // Starts from up to three levels above the diffs' shared container (chunks
  // can arrive as its siblings), but never from an element around the sidebar.
  function watchLists() {
    listsStale = false;
    if (!shared?.isConnected) return stopWatchingLists();
    let top = shared;
    const chain = [shared];
    for (let i = 0; i < 3; i++) {
      const parent = top.parentElement;
      if (!parent || parent === document.body || (host && parent.contains(host))) break;
      chain.push((top = parent));
    }
    if (top !== watchedTop) {
      stopWatchingLists();
      watchedTop = top;
      if (top.parentElement) {
        watched.set(top.parentElement, -1);
        listObserver.observe(top.parentElement, { childList: true });
      }
    }
    for (let i = 0; i < chain.length; i++) {
      const node = chain[i];
      const depth = chain.length - 1 - i;
      if (!watched.has(node)) {
        watched.set(node, depth);
        listObserver.observe(node, { childList: true });
      }
      // Containers and placeholders already there, still waiting for their diffs.
      for (let c = node.firstElementChild; c; c = c.nextElementSibling) {
        const id = c.id;
        if (typeof id === "string" && id.length === 69 && id.startsWith("diff-")) continue;
        watchList(c, depth + 1);
      }
    }
    for (const file of files.values()) if (file.el?.isConnected) watchAncestors(file.el);
  }

  function stopWatchingLists() {
    listObserver.disconnect();
    watched = new WeakMap();
    watchedTop = null;
  }

  // ---------- file status and line counts ----------

  const STATUS_WORDS = { added: "added", modified: "modified", removed: "removed", deleted: "removed", renamed: "renamed" };
  const STATUS_IN_TEXT = /(?:diff-|\b)(added|modified|removed|deleted|renamed)\b/;

  // GitHub marks each tree file with an added/modified/removed/renamed icon.
  function readStatus(item) {
    for (const node of item.querySelectorAll("svg, [title], [aria-label]")) {
      const text = `${node.getAttribute("class") || ""} ${node.getAttribute("title") || ""} ${node.getAttribute("aria-label") || ""}`.toLowerCase();
      const match = STATUS_IN_TEXT.exec(text);
      if (match) return STATUS_WORDS[match[1]];
    }
    return null;
  }

  // Read when a file's row is first drawn, not for every file up front.
  function statusOf(file) {
    // Every changed file is added, removed, renamed or modified; GitHub's
    // signed-in tree only marks some of them.
    if (!file.status && file.item) file.status = readStatus(file.item) || "modified";
    return file.status;
  }

  const toNumber = (text) => Number(text.includes(",") ? text.replace(/,/g, "") : text);
  const COUNTS_LONG = /([\d,]+)\s+additions?\s+(?:&|and)\s+([\d,]+)\s+deletions?/i;
  const COUNTS_SHORT = /\+([\d,]+)\s*[−-]([\d,]+)/;

  // Diff headers say "12 changes: 9 additions & 3 deletions" (screen-reader
  // text). Returns the regex match, null when the counts are not there yet,
  // or false when the header says something else (a binary file).
  function readLineCounts(container) {
    const first = container.firstElementChild;
    if (!first) return null;
    const firstClass = first.className;
    const header = typeof firstClass === "string" && firstClass.includes("header") ? first : container.querySelector('.file-header, [class*="header" i]') || first;
    // Usually the header's first screen-reader span, a few words long.
    const label = header.querySelector(".sr-only")?.textContent.trim();
    if (label) return COUNTS_LONG.exec(label) || false; // "Binary file added" has none
    const text = header.textContent;
    return COUNTS_LONG.exec(text) || COUNTS_SHORT.exec(text);
  }

  // Counts are read while the page is idle, a batch at a time. A diff still
  // loading has no counts yet, so misses are tried again a few times, later.
  const MAX_MISSES = 6;
  const idle = (fn) => (globalThis.requestIdleCallback ? requestIdleCallback(fn, { timeout: 500 }) : setTimeout(fn, 50));
  let countQueue = [];
  let countMissed = [];
  let countIdle = 0;
  let countRetry = 0;
  let countRound = 0;

  function readCountNow(file) {
    const match = readLineCounts(file.el);
    if (!match) return false;
    file.additions = toNumber(match[1]);
    file.deletions = toNumber(match[2]);
    const total = model.totals.get(file.group);
    total.additions += file.additions;
    total.deletions += file.deletions;
    pendingShown.push(file);
    showSoon ||= requestAnimationFrame(flushShown);
    return true;
  }
  let pendingShown = [];
  let showSoon = 0;
  function flushShown() {
    showSoon = 0;
    const learned = pendingShown;
    pendingShown = [];
    if (learned.length) showCounts(learned);
  }

  function queueCount(file) {
    file.queued = true;
    countQueue.push(file);
    countIdle ||= idle(readQueuedCounts);
  }

  function readQueuedCounts(deadline) {
    countIdle = 0;
    const learned = [];
    for (let n = 0; countQueue.length && (n < 50 || (n < 400 && deadline?.timeRemaining?.() > 4)); n++) {
      const file = countQueue.pop();
      file.queued = false;
      if (file.additions !== null || !file.el?.isConnected) continue;
      const match = readLineCounts(file.el);
      if (match) {
        file.additions = toNumber(match[1]);
        file.deletions = toNumber(match[2]);
        const total = model.totals.get(file.group);
        total.additions += file.additions;
        total.deletions += file.deletions;
        learned.push(file);
      } else if (match === false) {
        file.misses = MAX_MISSES; // nothing to read unless GitHub replaces the diff
      } else if (++file.misses < MAX_MISSES) {
        countMissed.push(file);
      }
    }
    if (learned.length) showCounts(learned);
    if (countQueue.length) countIdle = idle(readQueuedCounts);
    else if (countMissed.length && !countRetry) countRetry = setTimeout(retryCounts, 300 * 2 ** Math.min(countRound++, 6));
  }

  function retryCounts() {
    countRetry = 0;
    const again = countMissed;
    countMissed = [];
    for (const file of again) if (file.additions === null && !file.queued) queueCount(file);
  }

  function resetCounts() {
    clearTimeout(countRetry);
    countRetry = 0;
    countRound = 0;
    countQueue = [];
    countMissed = [];
    cancelAnimationFrame(showSoon);
    showSoon = 0;
    pendingShown = [];
    clearTimeout(totalsTimer);
    totalsTimer = 0;
  }

  // ---------- panel ----------

  const PANEL_CSS = `
:host {
  /* Colors come from GitHub's Primer variables, which inherit into the
     shadow root, so the panel follows the page theme. */
  --prfg-fg: var(--fgColor-default, var(--color-fg-default, #1f2328));
  --prfg-muted: var(--fgColor-muted, var(--color-fg-muted, #59636e));
  --prfg-header: var(--bgColor-muted, var(--color-canvas-subtle, #f6f8fa));
  /* The same fills GitHub's own tree uses for hovered and current items. */
  --prfg-hover: var(--control-transparent-bgColor-hover, var(--color-action-list-item-default-hover-bg, #818b981a));
  --prfg-selected: var(--control-transparent-bgColor-selected, var(--color-action-list-item-default-selected-bg, #818b9826));
  --prfg-success: var(--fgColor-success, var(--color-success-fg, #1a7f37));
  --prfg-danger: var(--fgColor-danger, var(--color-danger-fg, #d1242f));
  --prfg-attention: var(--fgColor-attention, var(--color-attention-fg, #9a6700));
  --prfg-accent: var(--fgColor-accent, var(--color-accent-fg, #0969da));
  --prfg-radius: var(--borderRadius-medium, 6px);
  /* Strong ease-out: motion starts at once and settles softly. */
  --prfg-ease-out: cubic-bezier(0.23, 1, 0.32, 1);
  ${Icons.PALETTE}
  color: var(--prfg-fg);
  font-size: 14px;
  line-height: 20px;
}
button {
  font: inherit;
  color: inherit;
  background: none;
  border: 0;
  margin: 0;
  cursor: pointer;
  text-align: left;
}
.prfg-group + .prfg-group { margin-top: 16px; }
.prfg-group-header {
  display: flex;
  align-items: center;
  gap: 6px;
  min-height: 32px;
  padding: 0 8px 0 0;
  border-radius: var(--prfg-radius);
  background: var(--prfg-header);
}
.prfg-group-toggle {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  align-self: stretch;
  padding: 0 0 0 8px;
}
.prfg-group-toggle:disabled { cursor: default; }
.prfg-group-label {
  font-weight: 600;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.prfg-count {
  flex: none;
  color: var(--prfg-muted);
  font-variant-numeric: tabular-nums;
}
.prfg-eye {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: var(--prfg-radius);
  color: var(--prfg-muted);
  opacity: 0;
}
/* The eye takes no room until the header is hovered or focused, so the
   group's name has the space it needs. */
.prfg-eye:not([aria-pressed="true"]) { width: 0; overflow: hidden; }
.prfg-group-header:hover .prfg-eye,
.prfg-group-header:focus-within .prfg-eye,
.prfg-eye[aria-pressed="true"] { opacity: 1; width: 24px; }
.prfg-eye:hover {
  color: var(--prfg-fg);
  background: var(--prfg-hover);
}
.prfg-eye[aria-pressed="false"] .prfg-slash { display: none; }
.prfg-group[data-hidden] .prfg-group-label,
.prfg-group[data-hidden] .prfg-count {
  color: var(--prfg-muted);
  font-weight: 400;
}
.prfg-rows { padding-top: 4px; }
.prfg-row {
  /* Rows scrolled out of view are skipped for style, layout and paint. */
  content-visibility: auto;
  contain-intrinsic-size: auto 32px;
  display: flex;
  align-items: flex-start;
  gap: 6px;
  width: 100%;
  min-height: 32px;
  padding: 6px 8px;
  border-radius: var(--prfg-radius);
}
.prfg-row:hover { background: var(--prfg-hover); }
/* Rows clip their own painting (content-visibility), so keep the focus ring inside. */
.prfg-row:focus-visible { outline-offset: -2px; }
.prfg-dir { color: var(--prfg-muted); }
/* The current file's highlight is one layer that slides between rows: it
   moves with transform only, on the compositor, so nothing is repainted. */
.prfg-list {
  position: relative;
  isolation: isolate;
}
.prfg-marker {
  position: absolute;
  top: 0;
  left: 0;
  z-index: -1;
  visibility: hidden;
  border-radius: var(--prfg-radius);
  background: var(--prfg-selected);
  pointer-events: none;
}

/* Rolling numbers: each digit is a 0-9 strip (CSS-generated, so the text
   stays "+36" for screen readers and copying) seen through a one-digit
   window. Changing a digit moves its strip; units and separators stay put. */
.prfg-sr {
  position: absolute;
  width: 1px;
  height: 1px;
  overflow: hidden;
  clip-path: inset(50%);
  white-space: nowrap;
}
.prfg-roll { display: inline-flex; }
.prfg-g::before {
  content: attr(data-c);
  white-space: pre;
}
.prfg-w {
  display: inline-block;
  width: 1ch;
  height: 1lh;
  overflow: hidden;
  mask-image: linear-gradient(transparent, #000 18%, #000 82%, transparent);
}
.prfg-s {
  display: block;
  transition: transform 240ms var(--prfg-ease-out);
}
.prfg-s::before {
  content: "0\\00000A1\\00000A2\\00000A3\\00000A4\\00000A5\\00000A6\\00000A7\\00000A8\\00000A9";
  display: block;
  white-space: pre;
  text-align: center;
}
@media (prefers-reduced-motion: reduce) {
  .prfg-s { transition: none; }
}
.prfg-icon {
  flex: none;
  display: inline-flex;
  width: 16px;
  color: var(--prfg-muted);
}
.prfg-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
/* Folder names wrap rather than being cut, so the full path stays readable. */
.prfg-dir .prfg-name {
  white-space: normal;
  overflow-wrap: anywhere;
}
.prfg-file[data-status="added"] .prfg-name { color: var(--prfg-success); }
.prfg-file[data-status="modified"] .prfg-name { color: var(--prfg-attention); }
.prfg-file[data-status="removed"] .prfg-name {
  color: var(--prfg-danger);
  text-decoration: line-through;
}
.prfg-file[data-status="renamed"] .prfg-name { color: var(--prfg-accent); }
.prfg-stats {
  flex: none;
  display: inline-flex;
  gap: 6px;
  font-size: 13px;
  font-variant-numeric: tabular-nums;
}
.prfg-add { color: var(--prfg-success); }
.prfg-del { color: var(--prfg-danger); }
.prfg-add:empty, .prfg-del:empty { display: none; }
/* Numbers that arrive after their row is drawn fade in. A CSS transition
   (not script) so a row scrolled out of view, which the browser skips,
   costs nothing; rows drawn with their numbers do not fade. */
.prfg-arrive > * {
  transition: opacity 150ms var(--prfg-ease-out);
  @starting-style { opacity: 0; }
}
.prfg-chevron {
  flex: none;
  display: inline-flex;
  margin-top: 2px;
  color: var(--prfg-muted);
}
[aria-expanded="false"] > .prfg-chevron { transform: rotate(-90deg); }
/* Stands in for the rows not drawn yet (see fillGroup). It reaches up over
   the last drawn rows so the next ones are drawn before they are needed. */
.prfg-tail {
  margin-top: -240px;
  padding-top: 240px;
  pointer-events: none;
}
.prfg-view-link {
  display: block;
  margin: 12px 0 0;
  padding: 0 8px;
  color: var(--prfg-muted);
  font-size: 12px;
}
:host([data-view="tree"]) .prfg-view-link { margin: 0 0 8px; }
.prfg-view-link:hover {
  color: var(--prfg-accent);
  text-decoration: underline;
}
.prfg-empty {
  color: var(--prfg-muted);
  padding: 8px;
  margin: 0;
}
`;

  const EYE_PATH =
    "M8 2c1.981 0 3.671.992 4.933 2.078 1.27 1.091 2.187 2.345 2.637 3.023a1.62 1.62 0 0 1 0 1.798c-.45.678-1.367 1.932-2.637 3.023C11.67 13.008 9.981 14 8 14c-1.981 0-3.671-.992-4.933-2.078C1.797 10.83.88 9.576.43 8.898a1.62 1.62 0 0 1 0-1.798c.45-.677 1.367-1.931 2.637-3.022C4.33 2.992 6.019 2 8 2ZM1.679 7.932a.12.12 0 0 0 0 .136c.411.622 1.241 1.75 2.366 2.717C5.176 11.758 6.527 12.5 8 12.5c1.473 0 2.825-.742 3.955-1.715 1.124-.967 1.954-2.096 2.366-2.717a.12.12 0 0 0 0-.136c-.412-.621-1.242-1.75-2.366-2.717C10.824 4.242 9.473 3.5 8 3.5c-1.473 0-2.825.742-3.955 1.715-1.124.967-1.954 2.096-2.366 2.717ZM8 10a2 2 0 1 1-.001-3.999A2 2 0 0 1 8 10Z";
  // GitHub's chevron-down octicon; CSS turns it right when collapsed.
  const CHEVRON =
    '<span class="prfg-chevron" aria-hidden="true"><svg viewBox="0 0 16 16" width="16" height="16"><path fill="currentColor" d="M12.78 5.22a.749.749 0 0 1 0 1.06l-4.25 4.25a.749.749 0 0 1-1.06 0L3.22 6.28a.749.749 0 1 1 1.06-1.06L8 8.939l3.72-3.719a.749.749 0 0 1 1.06 0Z"/></svg></span>';
  const STATS = '<span class="prfg-stats"><span class="prfg-add"></span><span class="prfg-del"></span></span>';

  // Rows and groups are cloned from these, then filled in.
  let templates = null;
  function template(name) {
    if (!templates) {
      const holder = document.createElement("template");
      holder.innerHTML =
        `<button class="prfg-row prfg-file"><span class="prfg-icon" aria-hidden="true"><svg viewBox="0 0 16 16" width="16" height="16"><use/></svg></span><span class="prfg-name"></span>${STATS}</button>` +
        `<button class="prfg-row prfg-dir">${CHEVRON}<span class="prfg-name"></span></button>` +
        `<section class="prfg-group"><div class="prfg-group-header"><button class="prfg-group-toggle">${CHEVRON}<span class="prfg-group-label"></span><span class="prfg-count"></span></button>` +
        `<button class="prfg-eye"><svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><path fill="currentColor" d="${EYE_PATH}"/><path class="prfg-slash" d="M2 1.5 14 14.5" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg></button>${STATS}</div></section>`;
      const [file, dir, group] = holder.content.children;
      templates = { file, dir, group };
    }
    return templates[name];
  }

  let host = null; // #prfg-panel, in GitHub's sidebar
  let shadow = null;
  let list = null; // holds the groups
  let sprite = null; // <svg> with one <symbol> per icon in use
  let spriteHas = new Set();
  let sheet = null;

  function mountPanel(tree) {
    if (!host) {
      host = document.createElement("div");
      host.id = PANEL_ID;
      // Styled inline so no document rule is needed; containment keeps the
      // panel's layout and painting separate from the page's.
      host.style.cssText = "display:block;contain:content;margin-bottom:8px";
      shadow = host.attachShadow({ mode: "open" });
      try {
        if (!sheet) (sheet = new CSSStyleSheet()).replaceSync(PANEL_CSS);
        shadow.adoptedStyleSheets = [sheet];
      } catch {
        const style = document.createElement("style");
        style.textContent = PANEL_CSS;
        shadow.append(style);
      }
      sprite = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      sprite.id = "prfg-icon-sprite";
      sprite.setAttribute("aria-hidden", "true");
      sprite.setAttribute("width", "0");
      sprite.setAttribute("height", "0");
      sprite.setAttribute("style", "position:absolute");
      spriteHas = new Set();
      list = document.createElement("div");
      list.className = "prfg-list";
      marker = document.createElement("div");
      marker.className = "prfg-marker";
      markerRO.observe(list);
      shadow.append(sprite, list);
      shadow.addEventListener("click", onPanelClick);
    }
    const arriving = !host.isConnected;
    tree.before(host);
    watchScroller();
    guardHost();
    if (arriving && introducedFor !== currentPr) {
      introducedFor = currentPr;
      fadeIn(host, 150);
    }
  }

  // GitHub's scripts can replace the sidebar after the panel is up (for
  // example when the page finishes starting up), throwing the panel away
  // with it. Each element above the panel is watched for its direct children
  // only, so the panel is put back in the same task, before the browser
  // paints a frame without it.
  const hostGuard = new MutationObserver(() => {
    if (!active || !host) return hostGuard.disconnect();
    if (host.isConnected) return guardHost();
    mayFindTree = true;
    sync();
  });
  function guardHost() {
    hostGuard.disconnect();
    for (let n = host?.parentNode; n && n !== document; n = n.parentNode) hostGuard.observe(n, { childList: true });
  }

  // A short, opacity-only fade (run by the compositor) for the panel's first
  // appearance on a PR. Kept with reduced motion: it does not move anything.
  let introducedFor = null;
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const EASE_OUT = "cubic-bezier(0.23, 1, 0.32, 1)"; // entering
  const EASE_IN_OUT = "cubic-bezier(0.77, 0, 0.175, 1)"; // moving on screen
  function fadeIn(el, duration) {
    el.animate?.([{ opacity: 0 }, { opacity: 1 }], { duration, easing: EASE_OUT });
  }

  // GitHub's sidebar element that scrolls the panel gets a thin scrollbar in
  // the theme's colours, shown only while it scrolls (content.css). Rather
  // than measure which ancestor scrolls, every ancestor of the panel is
  // marked (the rule does nothing on elements that do not scroll), and the
  // one that scrolls is learned from its first scroll event.
  const SCROLLER = "prfg-scroller";
  const SCROLLING = "prfg-scrolling";
  let marked = [];
  let scroller = null;
  let scrollTimer = 0;

  function watchScroller() {
    for (let n = host?.parentElement; n && n !== document.body && n !== document.documentElement; n = n.parentElement) {
      if (!n.classList.contains(SCROLLER)) {
        n.classList.add(SCROLLER);
        marked.push(n);
      }
    }
  }

  // One listener for every scroll on the page (scroll events do not bubble,
  // but they can be captured).
  function onAnyScroll(event) {
    const target = event.target;
    if (target === document) return onPageScroll();
    if (!target.classList?.contains(SCROLLER) || !host || !target.contains(host)) return;
    scroller = target;
    if (scrollTimer) clearTimeout(scrollTimer);
    else target.classList.add(SCROLLING);
    scrollTimer = setTimeout(() => {
      scrollTimer = 0;
      target.classList.remove(SCROLLING);
    }, 900);
  }

  // The reader scrolling the sidebar themselves: wheel, touch or a press on
  // it (its scrollbar included). Following the page pauses for a moment.
  function onSidebarInput(event) {
    const box = marked.length ? sidebarScroller() : null;
    if (!box) return;
    const target = event.target;
    // A press counts only on the scrollbar itself (the scroller is the target), not on a row.
    if (event.type === "pointerdown" ? target === box : box.contains(target)) readerScrolledAt = performance.now();
  }

  // The panel's scrolling ancestor; measured once, the first time it is needed.
  let scrollerCheckedAt = -Infinity; // not found yet: look again at most once a second
  function sidebarScroller() {
    if (!scroller && performance.now() - scrollerCheckedAt > 1000) {
      scrollerCheckedAt = performance.now();
      scroller = marked.find((n) => n.scrollHeight > n.clientHeight + 1 && /auto|scroll/.test(getComputedStyle(n).overflowY)) || null;
    }
    return scroller;
  }

  function releaseScroller() {
    for (const n of marked) n.classList.remove(SCROLLER, SCROLLING);
    marked = [];
    scroller = null;
    scrollerCheckedAt = -Infinity;
    clearTimeout(scrollTimer);
    scrollTimer = 0;
  }

  function unmountPanel() {
    hostGuard.disconnect();
    markerRO.disconnect();
    markerAnim = markerWant = null;
    releaseScroller();
    host?.remove();
    host = shadow = list = sprite = marker = null;
    views = [];
    rows.clear();
  }

  // One prototype row per icon, so a file row is a single clone.
  const fileProtos = new Map();
  let newIcons = [];
  function fileProto(token) {
    let proto = fileProtos.get(token);
    if (!proto) {
      proto = template("file").cloneNode(true);
      const icon = proto.firstChild;
      icon.setAttribute("data-icon", token);
      const color = Icons.COLORS[token];
      if (color) icon.style.color = color;
      icon.firstChild.firstChild.setAttribute("href", `#prfg-icon-${token}`);
      fileProtos.set(token, proto);
    }
    if (!spriteHas.has(token)) {
      spriteHas.add(token);
      newIcons.push(token);
    }
    return proto;
  }

  const indent = (depth) => `padding-left:${8 + (depth + 1) * 12}px`;

  // Group totals of 10,000 or more read "14.1k", so the header keeps room for its name.
  const compactNumber = (n) => (n < 10000 ? formatNumber(n) : `${(Math.round(n / 100) / 10).toFixed(n < 100000 ? 1 : 0).replace(/\.0$/, "")}k`);

  function setStats(stats, additions, deletions, compact) {
    const add = stats.firstChild;
    const del = stats.lastChild;
    const format = compact ? compactNumber : formatNumber;
    const addText = additions ? `+${format(additions)}` : "";
    const delText = deletions ? `−${format(deletions)}` : "";
    const title = compact && (additions >= 10000 || deletions >= 10000) ? `+${formatNumber(additions)} −${formatNumber(deletions)}` : "";
    if (stats.title !== title) stats.title = title;
    setNumber(add, addText, compact);
    setNumber(del, delText, compact);
  }

  // A number that appears fades in (CSS, see .prfg-arrive); a group total
  // that changes rolls to its new value, the rightmost digit first.
  const ROLL_MS = 240;
  const ROLL_STAGGER = 18;
  const isDigit = (c) => c >= "0" && c <= "9";
  // Only group totals roll. A file row that is scrolled out of the sidebar is
  // skipped by the browser (content-visibility), and Chrome cannot run an
  // animation there off the main thread; a row's numbers rarely change anyway.
  function setNumber(span, text, canRoll) {
    const old = span.textContent;
    if (old === text) return;
    if (!canRoll || !text || !old || reducedMotion.matches || !span.animate) {
      span.textContent = text;
      return;
    }
    let roll = span.lastChild;
    if (!roll?.classList?.contains("prfg-roll")) {
      const sr = document.createElement("span");
      sr.className = "prfg-sr";
      roll = document.createElement("span");
      roll.className = "prfg-roll";
      roll.setAttribute("aria-hidden", "true");
      span.replaceChildren(sr, roll);
    }
    span.firstChild.textContent = text;
    // Cells are matched from the right, so "999" -> "1,000" keeps the last
    // three wheels and only adds the new ones on the left.
    const was = [...old];
    const now = [...text];
    const cells = [...roll.children];
    const lead = [];
    for (let r = 0; r < now.length; r++) {
      const c = now[now.length - 1 - r];
      const p = was[was.length - 1 - r];
      const cell = cells[cells.length - 1 - r];
      const digit = isDigit(c);
      if (cell && digit && cell.classList.contains("prfg-w")) {
        spin(cell.firstChild, c, r);
        continue;
      }
      if (cell && !digit && cell.dataset.c === c) continue;
      const made = digit ? wheel(p !== undefined && isDigit(p) ? p : c, r, c) : glyph(c);
      if (cell) cell.replaceWith(made);
      else lead.unshift(made);
      // A digit that is new on the left fades in; signs and separators just stay.
      if (digit && !(p !== undefined && isDigit(p))) made.animate([{ opacity: 0 }, { opacity: 1 }], { duration: ROLL_MS, easing: EASE_OUT });
    }
    for (let k = 0; k < cells.length - now.length; k++) cells[k].remove();
    if (lead.length) roll.prepend(...lead);
  }
  const rolls = new WeakMap(); // strip -> its first roll (Web Animations)
  function glyph(c) {
    const g = document.createElement("span");
    g.className = "prfg-g";
    g.dataset.c = c;
    return g;
  }
  // A new wheel showing `from`, rolled (on the compositor) to `to`.
  function wheel(from, r, to) {
    const cell = document.createElement("span");
    cell.className = "prfg-w";
    const strip = document.createElement("span");
    strip.className = "prfg-s";
    strip.dataset.d = to;
    strip.style.transform = `translateY(${-10 * to}%)`;
    cell.append(strip);
    if (from !== to) {
      rolls.set(strip, strip.animate([{ transform: `translateY(${-10 * from}%)` }, { transform: `translateY(${-10 * to}%)` }], { duration: ROLL_MS, easing: EASE_OUT, delay: r * ROLL_STAGGER, fill: "backwards" }));
    }
    return cell;
  }
  // An existing wheel: a CSS transition, which picks up from wherever the
  // strip is if the number changes again mid-roll.
  function spin(strip, d, r) {
    if (strip.dataset.d === d) return;
    // Our own reference: getAnimations() would make the browser restyle the page.
    rolls.get(strip)?.cancel();
    rolls.delete(strip);
    strip.dataset.d = d;
    strip.style.transitionDelay = `${r * ROLL_STAGGER}ms`;
    strip.style.transform = `translateY(${-10 * d}%)`;
  }

  const rows = new Map(); // file record -> its row, for the rows drawn so far

  function fileRow(entry) {
    const file = entry.file;
    const row = fileProto(Icons.iconFor(entry.name)).cloneNode(true);
    row.setAttribute("style", indent(entry.depth));
    row.title = file.path;
    row.children[1].textContent = entry.name;
    const status = statusOf(file);
    if (status) row.setAttribute("data-status", status);
    if (file.additions !== null) setStats(row.lastChild, file.additions, file.deletions);
    if (file.path === activePath) row.setAttribute("aria-current", "true");
    rows.set(file, row);
    return row;
  }

  function dirRow(entry) {
    const row = template("dir").cloneNode(true);
    row.setAttribute("style", indent(entry.depth));
    row.title = entry.fullName;
    row.setAttribute("data-key", entry.key);
    row.setAttribute("aria-expanded", String(!entry.collapsed));
    row.lastChild.textContent = entry.label;
    return row;
  }

  // The groups on screen: { group, totals, section, visible, drawn, rowsEl, tail, stats, step }.
  let views = [];
  const FIRST_ROWS = 30; // drawn at once, across all groups; about one screen
  const ROW_HEIGHT = 32;
  const drawnBefore = new Map(); // group id -> rows drawn, kept when the panel is redrawn

  // Rows are drawn a screenful at a time: each group ends with a spacer as
  // tall as its missing rows, and more rows are drawn when it comes near
  // the visible part of the sidebar.
  const tailObserver = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        const view = views.find((v) => v.tail === entry.target);
        if (!view) continue;
        fillGroup(view, view.step);
        view.step = Math.min(view.step * 2, 480);
        drawnBefore.set(view.group.id, view.drawn);
        // Ask again next frame, in case the user jumped far down the list.
        if (view.tail) {
          tailObserver.unobserve(view.tail);
          tailObserver.observe(view.tail);
        }
      }
    },
    { rootMargin: "200px 0px" },
  );

  function fillGroup(view, count) {
    const end = Math.min(view.visible.length, view.drawn + count);
    const fragment = document.createDocumentFragment();
    for (let i = view.drawn; i < end; i++) {
      const entry = view.visible[i];
      fragment.append(entry.dir ? dirRow(entry) : fileRow(entry));
    }
    view.drawn = end;
    const left = view.visible.length - end;
    if (left) {
      if (!view.tail) {
        view.tail = document.createElement("div");
        view.tail.className = "prfg-tail";
        view.rowsEl.append(view.tail);
        tailObserver.observe(view.tail);
      }
      view.tail.style.height = `${left * ROW_HEIGHT}px`;
      view.tail.before(fragment);
    } else {
      if (view.tail) {
        tailObserver.unobserve(view.tail);
        view.tail.remove();
        view.tail = null;
      }
      view.rowsEl.append(fragment);
    }
    if (newIcons.length) {
      sprite.insertAdjacentHTML("beforeend", newIcons.map((token) => Icons.SYMBOLS[token] || "").join(""));
      newIcons = [];
    }
  }

  // Updates line counts in place on the rows drawn so far and on the group
  // headers, without rebuilding anything.
  function showCounts(learned) {
    for (const file of learned) {
      const row = rows.get(file);
      if (!row) continue;
      const stats = row.lastChild;
      const wasEmpty = !stats.textContent;
      setStats(stats, file.additions, file.deletions);
      if (wasEmpty && stats.textContent) stats.classList.add("prfg-arrive");
    }
    // Group totals change with every batch of counts while a big PR loads:
    // a total that is showing is updated at most twice a second, so it rolls
    // once per burst instead of restarting with each batch.
    if (views.some((view) => view.stats && !view.stats.textContent)) showTotals();
    else totalsTimer ||= setTimeout(showTotals, 500);
  }
  let totalsTimer = 0;
  function showTotals() {
    clearTimeout(totalsTimer);
    totalsTimer = 0;
    for (const view of views) {
      if (!view.stats) continue;
      // A filtered panel has its own, smaller groups: add those up again.
      if (view.totals !== model.totals.get(view.group.id)) {
        view.totals.additions = sum(view.group.files, "additions");
        view.totals.deletions = sum(view.group.files, "deletions");
      }
      const wasEmpty = !view.stats.textContent;
      setStats(view.stats, view.totals.additions, view.totals.deletions, true);
      if (wasEmpty && view.stats.textContent) view.stats.classList.add("prfg-arrive");
    }
  }

  function groupSection(group, totals, budget) {
    const hidden = settings.hiddenGroups.includes(group.id);
    const collapsed = hidden || settings.collapsedGroups.includes(group.id);
    const label = group.label.toLowerCase();
    const section = template("group").cloneNode(true);
    section.setAttribute("data-group", group.id);
    if (hidden) section.setAttribute("data-hidden", "");
    const [toggle, eye, stats] = section.firstChild.children;
    toggle.setAttribute("aria-expanded", String(!collapsed));
    toggle.disabled = hidden;
    toggle.children[1].textContent = group.label;
    toggle.children[2].textContent = String(group.files.length);
    eye.setAttribute("aria-pressed", String(hidden));
    eye.setAttribute("aria-label", hidden ? `Show ${label} diffs` : `Hide ${label} diffs`);
    eye.title = hidden ? `Show ${label} diffs` : `Hide ${label} diffs`;
    const view = { group, totals, section, visible: [], drawn: 0, rowsEl: null, tail: null, stats: null, step: 60 };
    if (hidden) stats.remove();
    else setStats((view.stats = stats), totals.additions, totals.deletions, true);
    if (!collapsed) {
      // Leave out everything inside collapsed folders.
      let skipBelow = Infinity;
      for (const entry of group.entries) {
        if (entry.depth > skipBelow) continue;
        skipBelow = Infinity;
        if (entry.dir) {
          entry.collapsed = settings.collapsedDirs.includes(entry.key);
          if (entry.collapsed) skipBelow = entry.depth;
        }
        view.visible.push(entry);
      }
      view.rowsEl = document.createElement("div");
      view.rowsEl.className = "prfg-rows";
      section.append(view.rowsEl);
      fillGroup(view, Math.max(budget, drawnBefore.get(group.id) || 0));
    }
    return view;
  }

  function matching(text) {
    const out = [];
    for (const file of files.values()) if (file.path.toLowerCase().includes(text)) out.push(file);
    return out;
  }

  function render() {
    if (!host) return;
    rows.clear();
    tailObserver.disconnect();
    views = [];
    const grouped = settings.view === "grouped";
    const viewLink = document.createElement("button");
    viewLink.className = "prfg-view-link";
    viewLink.textContent = grouped ? "Show folder tree" : "Group files by type";

    if (grouped) {
      const shown = query ? buildModel(matching(query)) : model;
      let budget = FIRST_ROWS;
      for (const group of shown.groups) {
        if (!group.files.length) continue;
        const view = groupSection(group, shown.totals.get(group.id), budget);
        budget = Math.max(0, budget - view.drawn);
        views.push(view);
      }
      if (views.length) {
        list.replaceChildren(marker, ...views.map((v) => v.section), viewLink);
      } else {
        const empty = document.createElement("p");
        empty.className = "prfg-empty";
        empty.textContent = "No files match the filter.";
        list.replaceChildren(marker, empty, viewLink);
      }
    } else {
      list.replaceChildren(marker, viewLink);
    }
    if (host.dataset.view !== settings.view) host.dataset.view = settings.view;
    trackMarker(false, false);
  }

  // Shows or hides GitHub's own tree. While the panel is grouped, the class
  // on <html> keeps a tree GitHub renders later from being laid out at all.
  function showView() {
    const grouped = settings.view === "grouped";
    document.documentElement.classList.toggle(GROUPED, grouped);
    treeEl?.classList.toggle(HIDDEN, grouped);
  }

  function onPanelClick(event) {
    const button = event.target.closest?.("button");
    if (!button) return;
    const classes = button.classList;
    if (classes.contains("prfg-file")) return openFile(files.get(button.title));
    if (classes.contains("prfg-dir")) {
      toggleIn(settings.collapsedDirs, button.dataset.key);
    } else if (classes.contains("prfg-view-link")) {
      settings.view = settings.view === "grouped" ? "tree" : "grouped";
      saveSettings();
      showView();
      placeAllDiffs();
    } else {
      const id = button.closest(".prfg-group")?.dataset.group;
      if (!id) return;
      if (classes.contains("prfg-eye")) {
        toggleIn(settings.hiddenGroups, id);
        applyHidden();
      } else {
        toggleIn(settings.collapsedGroups, id);
      }
    }
    render();
  }

  function openFile(file) {
    if (!file) return;
    setActive(file, false);
    const item = file.item;
    if (item && item.isConnected) {
      const clickable = item.querySelector('a[href*="#diff-"]') || item.querySelector('[class*="item-content"]') || item;
      clickable.click();
    } else {
      location.hash = file.id;
    }
    scrollToDiff(file);
  }

  // Opening a PR shows the panel's first file. Where GitHub keeps its own diff
  // order (its list for large pull requests), the page would otherwise open on
  // GitHub's first file, such as a generated one, while the panel starts
  // elsewhere. Done once per PR, once the file list stops growing, and only
  // if the reader has not scrolled or opened a link to a particular diff.
  const OPEN_FIRST_WITHIN = 8000;
  let openFirstTimer = 0;
  let openFirstUntil = 0;
  let readerMoved = false;
  const onReaderMove = () => {
    readerMoved = true;
  };
  for (const type of ["wheel", "keydown", "touchstart", "mousedown"]) window.addEventListener(type, onReaderMove, { capture: true, passive: true });
  function resetOpenFirst() {
    clearTimeout(openFirstTimer);
    openFirstTimer = 0;
    openFirstUntil = performance.now() + OPEN_FIRST_WITHIN;
    readerMoved = false;
  }
  function queueOpenFirst() {
    if (!openFirstUntil) return;
    clearTimeout(openFirstTimer);
    openFirstTimer = setTimeout(openFirst, 50);
  }
  function openFirst() {
    openFirstTimer = 0;
    const until = openFirstUntil;
    openFirstUntil = 0;
    if (performance.now() > until || readerMoved || /^#(diff-|r\d)/.test(location.hash)) return;
    if (settings.view !== "grouped" || !host?.isConnected) return;
    let firstFile = null;
    for (const group of model.groups) {
      firstFile = group.files.find((file) => !file.hidden);
      if (firstFile) break;
    }
    if (!firstFile) return;
    // Already the first diff on the page, because the diffs follow the panel
    // or GitHub lists this file first anyway: stay put.
    const githubFirst = files.values().next().value;
    if ((orderShared && firstFile.placed) || firstFile === githubFirst) return setActive(firstFile, true);
    openFile(firstFile);
  }

  // Brings the clicked file's diff to the top and keeps it there for a
  // moment. GitHub may still be loading the diff, and with the diffs
  // reordered its own click handler can scroll to the wrong place after we
  // do. Any scroll, wheel, key or touch from the user ends this right away.
  // The one place that reads layout, and only after a click.
  let stopFollowing = null;
  // ---------- following the page as it scrolls ----------

  // The file whose diff is at the top of the page is highlighted in the
  // panel, and the panel scrolls to keep it in view. An IntersectionObserver
  // reports diffs entering and leaving a band near the top of the window, so
  // scrolling costs no layout reads; the panel is only measured when the
  // highlighted file changes.
  let spyPaused = false; // while a click on a file scrolls the page to it
  let spyFrame = 0;
  // The highlight follows the page live. The observer only reports a diff
  // crossing the band, so this runs a few times a second at most while
  // scrolling, never once per frame.
  function queueSpy() {
    spyFrame ||= requestAnimationFrame(updateSpy);
  }
  const spyFiles = new WeakMap(); // diff element -> file
  const spyVisible = new Set(); // diff elements in the band
  const spy = new IntersectionObserver(
    (entries) => {
      for (const entry of entries) {
        if (entry.isIntersecting) spyVisible.add(entry.target);
        else spyVisible.delete(entry.target);
      }
      queueSpy();
    },
    // Below GitHub's sticky header and the file header, down to a third of the window.
    { rootMargin: "-120px 0px -66% 0px" },
  );

  // At the very end of the page the last files can never reach the top: there
  // the last file is highlighted. Only the last diff is watched for that, and
  // the page end is measured only while it is on screen.
  let endEl = null; // the last diff in the panel's order
  let endDirty = false;
  let endOnScreen = false;
  const screenSpy = new IntersectionObserver((entries) => {
    for (const entry of entries) if (entry.target === endEl) endOnScreen = entry.isIntersecting;
    queueSpy();
  });
  let atEnd = false;

  function findEnd() {
    endDirty = false;
    let last = null;
    if (orderShared) for (const file of files.values()) if (file.placed && (!last || Number(file.order) > Number(last.order))) last = file;
    const el = last?.placed || null;
    if (el === endEl) return;
    if (endEl) screenSpy.unobserve(endEl);
    endEl = el;
    endOnScreen = false;
    if (el) screenSpy.observe(el);
  }

  function onPageScroll() {
    if (endOnScreen) queueSpy();
  }

  function spyOn(file, el) {
    if (file.spied === el) return;
    if (file.spied) {
      spy.unobserve(file.spied);
      spyVisible.delete(file.spied);
    }
    file.spied = el;
    spyFiles.set(el, file);
    spy.observe(el);
    endDirty = true;
  }

  function stopSpy() {
    spy.disconnect();
    screenSpy.disconnect();
    atEnd = endOnScreen = endDirty = false;
    endEl = null;
    spyVisible.clear();
    cancelAnimationFrame(spyFrame);
    spyFrame = 0;
  }

  // The topmost diff in the band: by its place in the panel's order when the
  // diffs are ordered, otherwise by its place in the page.
  function updateSpy() {
    spyFrame = 0;
    if (spyPaused || !host?.isConnected) return;
    if (endDirty) findEnd();
    if (endOnScreen) {
      const page = document.scrollingElement || document.documentElement;
      atEnd = page.scrollTop + innerHeight >= page.scrollHeight - 2;
    } else atEnd = false;
    const endFile = atEnd && spyFiles.get(endEl);
    if (endFile && !endFile.hidden && endFile.el === endEl) return setActive(endFile, true);
    let best = null;
    for (const el of spyVisible) {
      const file = spyFiles.get(el);
      if (!file || !el.isConnected || file.el !== el || file.hidden) continue;
      // Near the top: the topmost diff in the band; at the end: the last on screen.
      if (!best || above(el, file, best)) best = { el, file };
    }
    if (best) setActive(best.file, true);
  }

  function above(el, file, best) {
    if (file.placed === el && best.file.placed === best.el) return Number(file.order) < Number(best.file.order);
    return !!(el.compareDocumentPosition(best.el) & Node.DOCUMENT_POSITION_FOLLOWING);
  }

  function setActive(file, reveal) {
    if (file.path === activePath) return;
    const previous = files.get(activePath);
    if (previous) rows.get(previous)?.removeAttribute("aria-current");
    activePath = file.path;
    let row = rows.get(file);
    if (!row && reveal) row = drawUpTo(file);
    row?.setAttribute("aria-current", "true");
    trackMarker(true, reveal && !!row);
  }

  // The highlight is measured only in a ResizeObserver callback, which runs
  // right after the browser's own layout: reading positions there forces no
  // extra layout of GitHub's page. Observing the current row (and the list,
  // whose size changes when rows above it change) delivers that callback.
  let marker = null;
  let markerAnim = null;
  let markerWant = null; // { animate, reveal } for the next measurement
  const MARKER_MS = 150;
  const markerRO = new ResizeObserver(() => {
    const want = markerWant;
    markerWant = null;
    const row = activeRow();
    // A jump of more than half the sidebar is shown at once: sliding or
    // scrolling that far reads as a delay, not as a connection.
    const far = want?.reveal && row ? revealRow(row) : false;
    placeMarker(row, !!want?.animate && !far);
  });
  function activeRow() {
    const file = files.get(activePath);
    const row = file && rows.get(file);
    return row?.isConnected ? row : null;
  }
  function trackMarker(animate, reveal) {
    if (!list || !marker) return;
    markerWant = { animate: animate || !!markerWant?.animate, reveal: reveal || !!markerWant?.reveal };
    markerRO.disconnect();
    markerRO.observe(list);
    const row = activeRow();
    if (row) markerRO.observe(row);
  }
  function placeMarker(row, animate) {
    if (!marker || !list) return;
    const box = row?.getClientRects().length ? row.getBoundingClientRect() : null;
    if (!box) {
      markerAnim?.cancel();
      markerAnim = null;
      marker.style.visibility = "hidden";
      return;
    }
    const origin = list.getBoundingClientRect();
    const to = `translate(${box.left - origin.left}px, ${box.top - origin.top}px)`;
    const width = `${box.width}px`;
    const height = `${box.height}px`;
    if (marker.style.width !== width) marker.style.width = width;
    if (marker.style.height !== height) marker.style.height = height;
    const shown = marker.style.visibility === "visible";
    if (shown && marker.style.transform === to) return;
    // Interrupted mid-slide: continue from where the highlight is now.
    const from = !shown ? null : markerAnim?.playState === "running" ? getComputedStyle(marker).transform : marker.style.transform;
    markerAnim?.cancel();
    markerAnim = null;
    marker.style.transform = to;
    if (!shown) marker.style.visibility = "visible";
    if (animate && from && from !== to && !reducedMotion.matches) {
      markerAnim = marker.animate([{ transform: from }, { transform: to }], { duration: MARKER_MS, easing: EASE_IN_OUT });
    }
  }

  // Draws a lazily drawn group's rows down to this file (not if its group or
  // folder is collapsed).
  function drawUpTo(file) {
    const view = views.find((v) => v.group.id === file.group);
    if (!view) return null;
    const index = view.visible.findIndex((entry) => entry.file === file);
    if (index < 0) return null;
    if (index >= view.drawn) fillGroup(view, index - view.drawn + 20);
    return rows.get(file) || null;
  }

  // Scrolls the sidebar just enough to show the row, unless the reader has
  // been scrolling the sidebar themselves.
  let readerScrolledAt = -Infinity;
  function revealRow(row) {
    if (performance.now() - readerScrolledAt < 1500) return false;
    if (!sidebarScroller()) return false;
    const box = scroller.getBoundingClientRect();
    const rowBox = row.getBoundingClientRect();
    const margin = 48;
    let delta = 0;
    if (rowBox.top < box.top + margin) delta = rowBox.top - box.top - margin;
    else if (rowBox.bottom > box.bottom - margin) delta = rowBox.bottom - box.bottom + margin;
    if (Math.abs(delta) < 1) return false;
    // An instant scroll: a smooth one runs at the browser's own, longer pace.
    scroller.scrollTop += delta;
    return Math.abs(delta) > box.height / 2;
  }

  function scrollToDiff(file) {
    stopFollowing?.();
    const started = performance.now();
    let placedAt = 0;
    let wanted = null;
    let frame = 0;
    spyPaused = true;
    const stop = () => {
      spyPaused = false;
      cancelAnimationFrame(frame);
      for (const type of ["wheel", "keydown", "touchstart", "mousedown"]) window.removeEventListener(type, stop, true);
      stopFollowing = null;
    };
    for (const type of ["wheel", "keydown", "touchstart", "mousedown"]) window.addEventListener(type, stop, true);
    stopFollowing = stop;

    const step = () => {
      const now = performance.now();
      if (now - started > 5000 || (placedAt && now - placedAt > 1500)) return stop();
      const target = liveDiff(file);
      if (target) {
        const top = target.getBoundingClientRect().top;
        if (wanted == null || Math.abs(top - wanted) > 2) {
          target.scrollIntoView({ block: "start", behavior: "instant" });
          wanted = target.getBoundingClientRect().top;
          placedAt ||= now;
        }
      }
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  }

  // ---------- alignment with GitHub's filter row ----------

  // Lines the panel's edges up with GitHub's "Filter files" row, whose
  // container is narrower than the tree's on the signed-in page. A
  // ResizeObserver calls back right after layout, so the boxes read here are
  // already computed: this never makes the browser lay out the page early.
  let alignRow = null;
  let alignTries = 0;
  const alignObserver = new ResizeObserver(() => {
    if (!host?.isConnected || !alignRow?.isConnected) return;
    const rowBox = alignRow.getBoundingClientRect();
    const panelBox = host.getBoundingClientRect();
    if (!rowBox.width || !panelBox.width) return;
    // Measure against the panel's box without its current margins.
    const currentLeft = parseFloat(host.style.marginLeft) || 0;
    const currentRight = parseFloat(host.style.marginRight) || 0;
    const left = rowBox.left - (panelBox.left - currentLeft);
    const right = panelBox.right + currentRight - rowBox.right;
    const marginLeft = left > 0.5 && left < 48 ? `${left}px` : "";
    const marginRight = right > 0.5 && right < 48 ? `${right}px` : "";
    if (host.style.marginLeft !== marginLeft) host.style.marginLeft = marginLeft;
    if (host.style.marginRight !== marginRight) host.style.marginRight = marginRight;
  });

  const TEXT_INPUT = 'input[type="text"], input[type="search"], input:not([type])';

  function watchFilterRow() {
    if (!host || alignRow?.isConnected || alignTries >= 6) return;
    alignTries++;
    // The filter box sits in the same sidebar as the tree. Each level up,
    // only the branches not searched yet are looked into.
    let input = null;
    let from = treeEl;
    for (let i = 0; from?.parentElement && i < 6 && !input; i++, from = from.parentElement) {
      for (let c = from.parentElement.firstElementChild; c && !input; c = c.nextElementSibling) {
        if (c !== from && c !== host) input = c.matches(TEXT_INPUT) ? c : c.querySelector(TEXT_INPUT);
      }
    }
    if (!input) return;
    let row = input;
    for (let i = 0, node = input.parentElement; i < 4 && node && !node.contains(host); i++, node = node.parentElement) {
      row = node;
      if (node.querySelector("button")) break;
    }
    alignRow = row;
    alignObserver.disconnect();
    alignObserver.observe(row);
    alignObserver.observe(host);
  }

  // True when the element sits in the same sidebar as the file tree.
  function nearTree(node) {
    let ancestor = treeEl?.parentElement;
    for (let i = 0; ancestor && i < 6; i++, ancestor = ancestor.parentElement) {
      if (ancestor.contains(node)) return true;
    }
    return false;
  }

  // Reuse GitHub's own "Filter files" box for the grouped panel.
  function onInput(event) {
    const input = event.target;
    if (!(input instanceof HTMLInputElement) || !nearTree(input)) return;
    const next = input.value.trim().toLowerCase();
    if (next === query) return;
    query = next;
    drawnBefore.clear();
    render();
  }

  // ---------- lifecycle ----------

  let active = false; // on a pull request's changed files
  let treeEl = null;
  let treeHint = null; // a tree the animationstart listener saw
  let treeDirty = false;
  let mayFindTree = false; // allow one search of the whole document
  let sweepWanted = false; // look for diffs the observers may have missed
  let scheduled = 0;
  let checkTimers = [];

  function schedule() {
    scheduled ||= setTimeout(sync, 150);
  }

  // A few late looks, in case something was missed: a tree the animation
  // did not announce, a diff added where nothing was watching.
  function checkLater() {
    for (const timer of checkTimers) clearTimeout(timer);
    checkTimers = [3000, 10000, 30000].map((ms) =>
      setTimeout(() => {
        if (!treeEl?.isConnected) mayFindTree = true;
        alignTries = Math.min(alignTries, 5);
        sweepWanted = listsStale = true;
        schedule();
      }, ms),
    );
  }

  // A click may make GitHub load or replace a diff where nothing is watched
  // ("Load diff"); look for unseen diffs shortly after.
  let clickTimer = 0;
  function onPageClick() {
    clickTimer ||= setTimeout(() => {
      clickTimer = 0;
      sweepWanted = true;
      schedule();
    }, 1200);
  }

  function resetPr(pr) {
    stopSpy();
    resetOpenFirst();
    clearDiffOrder();
    for (const file of files.values()) {
      file.el?.classList.remove(HIDDEN);
      file.item?.classList.remove(HIDDEN);
    }
    currentPr = pr;
    files = new Map();
    filesById = new Map();
    model = { groups: [], totals: new Map() };
    activePath = null;
    treeDirty = true;
    anyHidden = false;
    shared = first = null;
    missing = [];
    needsPlacement = false;
    orderOff = false;
    allPresent = false;
    goneDiffs = [];
    stopWatchingLists();
    resetCounts();
    drawnBefore.clear();
  }

  function sync() {
    clearTimeout(scheduled);
    scheduled = 0;
    const match = PR_FILES_URL.exec(location.pathname);
    if (!match) return deactivate();
    if (match[1] !== currentPr) {
      resetPr(match[1]);
      checkLater();
    }

    let tree = treeEl?.isConnected ? treeEl : treeHint?.isConnected ? treeHint : null;
    if (!tree && mayFindTree) tree = findTree();
    mayFindTree = false;
    if (!tree) return;
    if (tree !== treeEl) {
      treeEl = tree;
      treeObserver.disconnect();
      treeObserver.observe(tree, { childList: true, subtree: true });
      treeDirty = true;
      alignRow = null;
      alignTries = 0;
      checkLater();
    }

    let newPaths = false;
    if (treeDirty) {
      treeDirty = false;
      readTree(tree, (path, item) => {
        let file = files.get(path);
        if (file) {
          file.item = item;
          return;
        }
        const id = diffIdOf(item, path);
        // prettier-ignore
        file = { path, id, group: classify(path), index: 0, order: "", item, el: null, placed: null, placedOrder: "", hidden: false, status: null, additions: null, deletions: null, queued: false, misses: 0 };
        files.set(path, file);
        filesById.set(id, file);
        newPaths = true;
      });
      if (newPaths) {
        // A generator's marker folder can arrive after the files it covers.
        const roots = generatedRoots(files.keys());
        for (const file of files.values()) file.group = classify(file.path, roots);
        buildFullModel();
      } else {
        // GitHub may have redrawn its items: fill in any status still missing.
        for (const [file, row] of rows) {
          if (row.hasAttribute("data-status")) continue;
          const status = statusOf(file);
          if (status) row.setAttribute("data-status", status);
        }
      }
      applyHidden();
    }

    const mounted = host?.isConnected && host.nextElementSibling === tree;
    if (!mounted) mountPanel(tree);
    if (newPaths || !mounted) render();
    showView();

    if (newPaths || sweepWanted || needsPlacement) {
      sweepWanted = false;
      sweepDiffs(true, false);
    }
    checkGoneDiffs();
    if (newPaths || needsPlacement) placeAllDiffs();
    if (newPaths) queueOpenFirst();
    if (listsStale || (shared && !watchedTop?.isConnected)) watchLists();
    watchFilterRow();
  }

  // Watches the file tree only; changes there mean files to (re)read.
  const treeObserver = new MutationObserver(() => {
    treeDirty = true;
    schedule();
  });

  // content.css gives every tree a one-off animation, so the browser tells
  // us when GitHub renders one. No observer on the whole page is needed, and
  // the panel takes the tree's place within the same frame.
  function onAnimationStart(event) {
    if (event.animationName !== "prfg-tree") return;
    const tree = event.target;
    if (treeEl?.isConnected || tree.getAttribute?.("role") !== "tree") return;
    treeHint = tree;
    sync();
  }

  function activate() {
    if (active) return;
    active = true;
    mayFindTree = true;
    document.addEventListener("animationstart", onAnimationStart, true);
    document.addEventListener("input", onInput, true);
    document.addEventListener("scroll", onAnyScroll, { capture: true, passive: true });
    for (const type of ["wheel", "touchmove", "pointerdown"]) document.addEventListener(type, onSidebarInput, { capture: true, passive: true });
    document.addEventListener("click", onPageClick, true);
    document.documentElement.classList.toggle(GROUPED, settings.view === "grouped");
    startArrival();
    sync();
    if (arrived()) endArrival();
  }

  function deactivate() {
    document.documentElement.classList.remove(GROUPED);
    endArrival();
    if (!active) return;
    active = false;
    clearTimeout(scheduled);
    clearTimeout(clickTimer);
    scheduled = clickTimer = 0;
    for (const timer of checkTimers) clearTimeout(timer);
    checkTimers = [];
    document.removeEventListener("animationstart", onAnimationStart, true);
    document.removeEventListener("input", onInput, true);
    document.removeEventListener("scroll", onAnyScroll, { capture: true });
    for (const type of ["wheel", "touchmove", "pointerdown"]) document.removeEventListener(type, onSidebarInput, { capture: true });
    document.removeEventListener("click", onPageClick, true);
    treeObserver.disconnect();
    alignObserver.disconnect();
    tailObserver.disconnect();
    alignRow = null;
    treeEl?.classList.remove(HIDDEN);
    resetPr(null);
    treeEl = treeHint = null;
    unmountPanel();
  }

  // ---------- arriving on the page without a flash ----------

  // From a click on "Files changed" (or a fresh load) until the panel is up
  // and the diffs are in place, watch the whole page and handle every change
  // right away. MutationObserver callbacks run after GitHub inserts its nodes
  // and before the browser paints them, so the first frame shown already has
  // the panel and the panel's order. Then it disconnects: from there on only
  // the tree and the diff list are watched.
  const ARRIVAL_MS = 8000;
  let arrivalTimer = 0;
  let panelUpAt = 0;
  const arrivalObserver = new MutationObserver(() => {
    if (!active) return endArrival();
    if (!host?.isConnected || !treeEl?.isConnected) {
      mayFindTree = true;
      sync();
    } else {
      // Panel is up: only look for diffs that just arrived (each is placed as found).
      sweepDiffs(false, true);
      if (listsStale) watchLists();
    }
    if (arrived()) endArrival();
  });

  function arrived() {
    if (!host?.isConnected || !treeEl?.isConnected) return false;
    panelUpAt ||= performance.now();
    if (settings.view !== "grouped" || orderOff || knownList() || allPresent) return true;
    // A virtualized list never has every diff: stop watching the page soon.
    return performance.now() - panelUpAt > 1000;
  }

  function startArrival() {
    if (document.readyState === "loading") {
      // A fresh load: the tree is found as it is parsed (see onAnimationStart);
      // watch only for what GitHub's scripts draw after that.
      document.addEventListener("DOMContentLoaded", startArrival, { once: true });
      return;
    }
    panelUpAt = 0;
    arrivalObserver.disconnect();
    arrivalObserver.observe(document.body, { childList: true, subtree: true });
    clearTimeout(arrivalTimer);
    arrivalTimer = setTimeout(endArrival, ARRIVAL_MS);
  }

  function endArrival() {
    arrivalObserver.disconnect();
    clearTimeout(arrivalTimer);
    arrivalTimer = 0;
  }

  // The Navigation API's "navigate" event fires as GitHub changes the URL,
  // before it draws the new tab: get ready then rather than after.
  function onNavigate(event) {
    let url;
    try {
      url = new URL(event.destination.url);
    } catch {
      return;
    }
    if (url.origin !== location.origin) return;
    const match = PR_FILES_URL.exec(url.pathname);
    if (!match) return;
    if (settings.view === "grouped") document.documentElement.classList.add(GROUPED);
    if (match[1] === currentPr && treeEl?.isConnected) return; // a click on a file
    // Run once the URL has changed (GitHub's code may still be in the middle of navigating).
    queueMicrotask(() => {
      if (!PR_FILES_URL.test(location.pathname)) return;
      if (!active) activate();
      else mayFindTree = true;
      startArrival();
      sync();
    });
  }
  globalThis.navigation?.addEventListener("navigate", onNavigate);

  // Called by boot.js on every same-page navigation.
  function navigate() {
    const match = PR_FILES_URL.exec(location.pathname);
    if (!match) return deactivate();
    if (!active) return activate();
    // Usually just the hash changing after a click on a file.
    if (match[1] !== currentPr || !treeEl?.isConnected) {
      mayFindTree = true;
      startArrival();
      sync();
    }
  }

  globalThis.PRFileGroupsApp = { navigate };
  loadSettings().then(navigate);
})();
