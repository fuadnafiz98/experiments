/**
 * The memory format and everything computed from it: parsing, the scorecard
 * numbers, the deterministic "dream" consolidation and the link index.
 *
 * A memory repository is a set of small Markdown and JSON files:
 *   facts/*.md, preferences/*.md   front matter with `key` and `value`
 *   lessons/*.md                   lessons the agents should follow
 *   project/decisions/*.md         decisions with their reasons
 *   sessions/s-NN.md               one log per agent session
 *   dreams/<date>.md               reports written by consolidation
 * Files link to each other with relative Markdown links.
 *
 * Everything here is pure, so the Worker, the agent runner and the tests
 * share one implementation.
 */

export type MemoryFiles = Record<string, string>;

/* ------------------------------------------------------------------------ */
/* Front matter                                                              */
/* ------------------------------------------------------------------------ */

export interface ParsedDoc {
  meta: Record<string, string>;
  body: string;
}

export function parseDoc(text: string): ParsedDoc {
  const match = /^---\n([\s\S]*?)\n---\n?/.exec(text);
  if (!match) return { meta: {}, body: text };
  const meta: Record<string, string> = {};
  for (const line of match[1]!.split("\n")) {
    const at = line.indexOf(":");
    if (at <= 0) continue;
    meta[line.slice(0, at).trim()] = line.slice(at + 1).trim();
  }
  return { meta, body: text.slice(match[0].length) };
}

export function formatDoc(meta: Record<string, string | number | undefined>, body: string): string {
  const lines = Object.entries(meta)
    .filter(([, value]) => value !== undefined && value !== "")
    .map(([key, value]) => `${key}: ${value}`);
  return `---\n${lines.join("\n")}\n---\n${body.replace(/^\n+/, "")}`;
}

export function titleOf(path: string, text: string): string {
  const heading = /^#\s+(.+)$/m.exec(parseDoc(text).body)?.[1];
  if (heading) return heading.trim();
  const base = path.split("/").pop() ?? path;
  return base.replace(/\.(md|json)$/, "").replace(/-/g, " ");
}

/* ------------------------------------------------------------------------ */
/* Links                                                                     */
/* ------------------------------------------------------------------------ */

function dirname(path: string): string {
  const at = path.lastIndexOf("/");
  return at < 0 ? "" : path.slice(0, at);
}

/** Resolves a relative link from one file to a repository path. */
export function resolveLink(from: string, href: string): string | null {
  if (/^[a-z]+:/i.test(href) || href.startsWith("#")) return null;
  const clean = href.split("#")[0]!.split("?")[0]!;
  if (!clean) return null;
  const parts = clean.startsWith("/") ? [] : dirname(from).split("/").filter(Boolean);
  for (const part of clean.split("/")) {
    if (part === "" || part === ".") continue;
    if (part === "..") parts.pop();
    else parts.push(part);
  }
  return parts.join("/");
}

/** A relative link from one repository path to another. */
export function relativeLink(from: string, to: string): string {
  const fromParts = dirname(from).split("/").filter(Boolean);
  const toParts = to.split("/");
  let common = 0;
  while (common < fromParts.length && common < toParts.length - 1 && fromParts[common] === toParts[common]) common++;
  const up = fromParts.length - common;
  return [...Array(up).fill(".."), ...toParts.slice(common)].join("/") || to;
}

const LINK = /\[([^\]]*)\]\(([^)\s]+)\)/g;

export function linksIn(path: string, text: string): string[] {
  const out = new Set<string>();
  for (const match of text.matchAll(LINK)) {
    const target = resolveLink(path, match[2]!);
    if (target && target !== path) out.add(target);
  }
  return [...out];
}

/** Points every link to `from` at `to` instead. */
function retarget(path: string, text: string, from: string, to: string): string {
  return text.replace(LINK, (whole, label: string, href: string) =>
    resolveLink(path, href) === from ? `[${label}](${relativeLink(path, to)})` : whole,
  );
}

/* ------------------------------------------------------------------------ */
/* Sessions and analysis                                                     */
/* ------------------------------------------------------------------------ */

export interface SessionInfo {
  path: string;
  number: number;
  date: string;
  agent: string;
  prompt: string;
  mistakes: string[];
}

export function sessionsIn(files: MemoryFiles): SessionInfo[] {
  return Object.entries(files)
    .filter(([path]) => /^sessions\/s-\d+\.md$/.test(path))
    .map(([path, text]) => {
      const { meta } = parseDoc(text);
      return {
        path,
        number: Number(meta.session ?? 0),
        date: meta.date ?? "",
        agent: meta.agent ?? "",
        prompt: meta.prompt ?? "",
        mistakes: (meta.mistakes ?? "").split(",").map((tag) => tag.trim()).filter(Boolean),
      };
    })
    .sort((a, b) => a.number - b.number);
}

/** The date of the newest session, used as "today" so results never depend on the clock. */
export function referenceDate(files: MemoryFiles): string {
  const dates = sessionsIn(files).map((session) => session.date).filter(Boolean).sort();
  return dates.at(-1) ?? "2026-12-01";
}

function daysBetween(a: string, b: string): number {
  return Math.round((Date.parse(b) - Date.parse(a)) / 86_400_000);
}

export interface KeyGroup {
  key: string;
  paths: string[];
  values: string[];
}

export interface MemoryReport {
  fileCount: number;
  factCount: number;
  lessonCount: number;
  sessionCount: number;
  /** Several files that record the same key with the same value. */
  duplicates: KeyGroup[];
  /** Several files that record the same key with different values. */
  contradictions: KeyGroup[];
  /** Files whose `ttl-days` ran out before the newest session. */
  stale: string[];
  /** Mistake tags seen in two or more sessions. */
  repeatedMistakes: Array<{ tag: string; sessions: number[]; hasLesson: boolean }>;
}

const KEYED = /^(facts|preferences)\/.+\.md$/;

function keyGroups(files: MemoryFiles): Map<string, Array<{ path: string; value: string; updated: string }>> {
  const groups = new Map<string, Array<{ path: string; value: string; updated: string }>>();
  for (const [path, text] of Object.entries(files)) {
    if (!KEYED.test(path)) continue;
    const { meta } = parseDoc(text);
    if (!meta.key) continue;
    const list = groups.get(meta.key) ?? [];
    list.push({ path, value: meta.value ?? "", updated: meta.updated ?? "" });
    groups.set(meta.key, list);
  }
  for (const list of groups.values()) list.sort((a, b) => a.path.localeCompare(b.path));
  return groups;
}

export function lessonPath(tag: string): string {
  return `lessons/${tag}.md`;
}

export function analyzeMemory(files: MemoryFiles): MemoryReport {
  const groups = keyGroups(files);
  const duplicates: KeyGroup[] = [];
  const contradictions: KeyGroup[] = [];
  for (const [key, list] of groups) {
    if (list.length < 2) continue;
    const values = [...new Set(list.map((item) => item.value))];
    const group = { key, paths: list.map((item) => item.path), values };
    (values.length === 1 ? duplicates : contradictions).push(group);
  }
  const today = referenceDate(files);
  const stale = Object.entries(files)
    .filter(([, text]) => {
      const { meta } = parseDoc(text);
      const ttl = Number(meta["ttl-days"]);
      return meta.updated && Number.isFinite(ttl) && ttl > 0 && daysBetween(meta.updated, today) > ttl;
    })
    .map(([path]) => path)
    .sort();
  const mistakeSessions = new Map<string, number[]>();
  for (const session of sessionsIn(files)) {
    for (const tag of session.mistakes) mistakeSessions.set(tag, [...(mistakeSessions.get(tag) ?? []), session.number]);
  }
  const repeatedMistakes = [...mistakeSessions]
    .filter(([, sessions]) => sessions.length >= 2)
    .map(([tag, sessions]) => ({ tag, sessions, hasLesson: lessonPath(tag) in files }))
    .sort((a, b) => b.sessions.length - a.sessions.length || a.tag.localeCompare(b.tag));
  const paths = Object.keys(files);
  return {
    fileCount: paths.length,
    factCount: paths.filter((path) => KEYED.test(path)).length,
    lessonCount: paths.filter((path) => path.startsWith("lessons/")).length,
    sessionCount: sessionsIn(files).length,
    duplicates,
    contradictions,
    stale,
    repeatedMistakes,
  };
}

/* ------------------------------------------------------------------------ */
/* Dreaming: deterministic consolidation                                     */
/* ------------------------------------------------------------------------ */

export const STRATEGIES = {
  conservative: {
    label: "Conservative",
    summary: "Merges exact duplicates, promotes mistakes seen three times, keeps stale items.",
  },
  balanced: {
    label: "Balanced",
    summary: "Merges duplicates, keeps the newest value when facts disagree, promotes mistakes seen twice, drops stale items.",
  },
  aggressive: {
    label: "Aggressive",
    summary: "Balanced, then folds all but the last ten session logs into one archive file.",
  },
} as const;

export type Strategy = keyof typeof STRATEGIES;

export function isStrategy(value: unknown): value is Strategy {
  return typeof value === "string" && Object.hasOwn(STRATEGIES, value);
}

/** One commit of a dream: a message and the files it writes (null deletes). */
export interface DreamStep {
  message: string;
  writes: Record<string, string | null>;
}

export interface DreamPlan {
  strategy: Strategy;
  date: string;
  steps: DreamStep[];
  /** Counts shown on the scorecard. */
  merged: number;
  resolved: number;
  promoted: string[];
  dropped: string[];
  archived: number;
}

function apply(files: MemoryFiles, step: DreamStep): MemoryFiles {
  const next = { ...files };
  for (const [path, text] of Object.entries(step.writes)) {
    if (text === null) delete next[path];
    else next[path] = text;
  }
  return next;
}

/** Deletes `from` after merging it into `into`, and repoints links to it. */
function mergeInto(files: MemoryFiles, writes: Record<string, string | null>, from: string, into: string, note: string) {
  const current = (path: string) => (path in writes ? writes[path] : files[path]) ?? "";
  const target = parseDoc(current(into));
  const source = parseDoc(current(from));
  const known = new Set(target.body.split("\n").map((line) => line.trim()));
  const extra = source.body
    .split("\n")
    .filter((line) => line.trim() && !line.startsWith("#") && !known.has(line.trim()));
  const merged = [target.body.trimEnd(), ...(extra.length ? ["", ...extra] : []), "", `> ${note}`, ""].join("\n");
  writes[into] = formatDoc(target.meta, merged);
  writes[from] = null;
  for (const [path] of Object.entries(files)) {
    if (path === from || writes[path] === null) continue;
    const text = current(path);
    const updated = retarget(path, text, from, into);
    if (updated !== text) writes[path] = updated;
  }
}

export function planDream(input: MemoryFiles, strategy: Strategy, date: string): DreamPlan {
  let files = { ...input };
  const steps: DreamStep[] = [];
  const plan: DreamPlan = { strategy, date, steps, merged: 0, resolved: 0, promoted: [], dropped: [], archived: 0 };

  // 1. Duplicates and disagreements.
  {
    const writes: Record<string, string | null> = {};
    const lines: string[] = [];
    for (const [key, list] of keyGroups(files)) {
      if (list.length < 2) continue;
      const values = new Set(list.map((item) => item.value));
      if (values.size === 1) {
        const [keep, ...rest] = list;
        for (const item of rest) {
          mergeInto(files, writes, item.path, keep!.path, `Merged from ${item.path} on ${date}.`);
          plan.merged++;
          lines.push(`- \`${key}\`: merged ${item.path} into ${keep!.path}`);
        }
      } else if (strategy !== "conservative") {
        const newest = [...list].sort((a, b) => b.updated.localeCompare(a.updated) || a.path.localeCompare(b.path))[0]!;
        for (const item of list) {
          if (item.path === newest.path) continue;
          mergeInto(files, writes, item.path, newest.path, `Replaced ${item.path} ("${item.value}", ${item.updated}) on ${date}; this value is newer.`);
          plan.resolved++;
          lines.push(`- \`${key}\`: kept "${newest.value}" from ${newest.path}, dropped "${item.value}" from ${item.path}`);
        }
      }
    }
    if (lines.length) {
      steps.push({ message: `dream: merge duplicate facts\n\n${lines.join("\n")}`, writes });
      files = apply(files, steps.at(-1)!);
    }
  }

  // 2. Repeated mistakes become lessons.
  {
    const threshold = strategy === "conservative" ? 3 : 2;
    const writes: Record<string, string | null> = {};
    const sessions = sessionsIn(files);
    for (const mistake of analyzeMemory(files).repeatedMistakes) {
      if (mistake.hasLesson || mistake.sessions.length < threshold) continue;
      const path = lessonPath(mistake.tag);
      const evidence = sessions
        .filter((session) => mistake.sessions.includes(session.number))
        .map((session) => `- [Session ${session.number}](${relativeLink(path, session.path)}): ${session.prompt}`);
      writes[path] = formatDoc(
        { kind: "lesson", "from-sessions": mistake.sessions.join(", "), promoted: date },
        `# Avoid: ${mistake.tag.replace(/-/g, " ")}\n\nAgents made this mistake in ${mistake.sessions.length} sessions. Check for it before finishing a task.\n\n## Evidence\n\n${evidence.join("\n")}\n`,
      );
      plan.promoted.push(path);
    }
    if (plan.promoted.length) {
      steps.push({ message: `dream: promote repeated mistakes to lessons\n\n${plan.promoted.map((path) => `- ${path}`).join("\n")}`, writes });
      files = apply(files, steps.at(-1)!);
    }
  }

  // 3. Stale items.
  if (strategy !== "conservative") {
    const stale = analyzeMemory(files).stale;
    if (stale.length) {
      const writes = Object.fromEntries(stale.map((path) => [path, null]));
      plan.dropped = stale;
      steps.push({ message: `dream: drop stale items\n\n${stale.map((path) => `- ${path}`).join("\n")}`, writes });
      files = apply(files, steps.at(-1)!);
    }
  }

  // 4. Aggressive only: fold old session logs into one archive.
  if (strategy === "aggressive") {
    const sessions = sessionsIn(files);
    const old = sessions.slice(0, Math.max(0, sessions.length - 10));
    if (old.length) {
      const writes: Record<string, string | null> = {};
      const rows = old.map((session) => `| ${session.number} | ${session.date} | ${session.agent} | ${session.prompt.replace(/\|/g, "/")} |`);
      writes["sessions/archive.md"] = `# Archived sessions\n\nFolded by the aggressive strategy on ${date}.\n\n| Session | Date | Agent | Prompt |\n| --- | --- | --- | --- |\n${rows.join("\n")}\n`;
      for (const session of old) {
        writes[session.path] = null;
        for (const [path, text] of Object.entries(files)) {
          if (writes[path] === null || path === session.path) continue;
          const base = writes[path] ?? text;
          const updated = retarget(path, base, session.path, "sessions/archive.md");
          if (updated !== base) writes[path] = updated;
        }
      }
      plan.archived = old.length;
      steps.push({ message: `dream: archive ${old.length} old session logs`, writes });
      files = apply(files, steps.at(-1)!);
    }
  }

  // 5. The report.
  const report = [
    `# Dream ${date}`,
    "",
    `Strategy: **${STRATEGIES[strategy].label}**. ${STRATEGIES[strategy].summary}`,
    "",
    `- Duplicates merged: ${plan.merged}`,
    `- Disagreements resolved: ${plan.resolved}`,
    `- Lessons added: ${plan.promoted.length}`,
    `- Stale items dropped: ${plan.dropped.length}`,
    `- Session logs archived: ${plan.archived}`,
    "",
    ...plan.promoted.map((path) => `- New lesson: [${path}](${relativeLink(`dreams/${date}.md`, path)})`),
    "",
  ].join("\n");
  steps.push({ message: `dream: write report for ${date}`, writes: { [`dreams/${date}.md`]: report } });
  return plan;
}

/** The files after every step of a plan. */
export function applyPlan(files: MemoryFiles, plan: DreamPlan): MemoryFiles {
  return plan.steps.reduce(apply, files);
}

/* ------------------------------------------------------------------------ */
/* Index: paths, links and keywords                                          */
/* ------------------------------------------------------------------------ */

export interface IndexNode {
  path: string;
  title: string;
  folder: string;
  keywords: string[];
  summary: string;
}

export interface MemoryIndex {
  nodes: IndexNode[];
  edges: Array<{ from: string; to: string }>;
}

const STOP = new Set(
  "about after again agent agents also because been before being both could does doing each from have into just more most must need only other over same should some than that their them then there these they this those through under until very were what when where which while will with would your session sessions should file files".split(
    " ",
  ),
);

function keywordsOf(text: string): string[] {
  const counts = new Map<string, number>();
  for (const word of text.toLowerCase().match(/[a-z][a-z0-9-]{3,}/g) ?? []) {
    if (STOP.has(word)) continue;
    counts.set(word, (counts.get(word) ?? 0) + 1);
  }
  return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0])).slice(0, 10).map(([word]) => word);
}

export function folderOf(path: string): string {
  if (path.startsWith("project/decisions/")) return "decisions";
  const top = path.split("/")[0]!;
  return path.includes("/") ? top : "root";
}

export function buildIndex(files: MemoryFiles): MemoryIndex {
  const nodes: IndexNode[] = [];
  const edges: Array<{ from: string; to: string }> = [];
  for (const [path, text] of Object.entries(files).sort(([a], [b]) => a.localeCompare(b))) {
    if (!/\.(md|json)$/.test(path)) continue;
    const { meta, body } = parseDoc(text);
    const summary =
      body
        .split("\n")
        .map((line) => line.trim())
        .find((line) => line && !line.startsWith("#") && !line.startsWith("|") && !line.startsWith("{")) ?? "";
    nodes.push({
      path,
      title: titleOf(path, text),
      folder: folderOf(path),
      keywords: keywordsOf(`${Object.values(meta).join(" ")} ${body}`),
      summary: summary.slice(0, 160),
    });
    for (const target of linksIn(path, text)) if (target in files) edges.push({ from: path, to: target });
  }
  return { nodes, edges };
}

export interface SearchHit {
  node: IndexNode;
  score: number;
  matched: string[];
}

export function searchIndex(index: MemoryIndex, query: string): SearchHit[] {
  const terms = query.toLowerCase().match(/[a-z0-9-]{2,}/g) ?? [];
  if (!terms.length) return [];
  const hits: SearchHit[] = [];
  for (const node of index.nodes) {
    let score = 0;
    const matched: string[] = [];
    for (const term of terms) {
      let s = 0;
      if (node.path.toLowerCase().includes(term)) s += 3;
      if (node.title.toLowerCase().includes(term)) s += 3;
      if (node.keywords.some((word) => word.includes(term))) s += 2;
      if (node.summary.toLowerCase().includes(term)) s += 1;
      if (s) matched.push(term);
      score += s;
    }
    if (score) hits.push({ node, score, matched });
  }
  return hits.sort((a, b) => b.score - a.score || a.node.path.localeCompare(b.node.path)).slice(0, 20);
}
