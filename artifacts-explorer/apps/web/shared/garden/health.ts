import { parseDoc } from "./memory.ts";

/** One commit's changes, oldest commit first, as the health check reads them. */
export interface HistoryCommit {
  hash: string;
  message: string;
  date: string;
  files: Array<{ path: string; status: "added" | "modified" | "deleted" | "renamed"; before: string; after: string }>;
}

export interface ChurnEntry {
  path: string;
  changes: number;
  rewrites: number;
  lastCommit: string;
}

export interface RevertedLesson {
  path: string;
  added: string;
  removed: string;
  message: string;
}

export interface ValueHistory {
  key: string;
  path: string;
  values: Array<{ value: string; commit: string; date: string }>;
  /** A value came back after being replaced. */
  flipFlop: boolean;
}

export interface HealthReport {
  commitsRead: number;
  churn: ChurnEntry[];
  revertedLessons: RevertedLesson[];
  valueChanges: ValueHistory[];
}

/** Paths rewritten this often are flagged as churning. */
export const CHURN_LIMIT = 4;

function subject(message: string): string {
  return message.split("\n")[0] ?? "";
}

export function analyzeHistory(commits: HistoryCommit[]): HealthReport {
  const churn = new Map<string, ChurnEntry>();
  const added = new Map<string, HistoryCommit>();
  const revertedLessons: RevertedLesson[] = [];
  const values = new Map<string, ValueHistory>();

  for (const commit of commits) {
    for (const file of commit.files) {
      if (file.path.startsWith("sessions/") || file.path.startsWith("dreams/")) continue;
      const entry = churn.get(file.path) ?? { path: file.path, changes: 0, rewrites: 0, lastCommit: commit.hash };
      entry.changes++;
      if (file.status === "modified") entry.rewrites++;
      entry.lastCommit = commit.hash;
      churn.set(file.path, entry);

      if (file.path.startsWith("lessons/")) {
        if (file.status === "added") added.set(file.path, commit);
        if (file.status === "deleted" && added.has(file.path)) {
          revertedLessons.push({ path: file.path, added: added.get(file.path)!.hash, removed: commit.hash, message: subject(commit.message) });
        }
      }

      if (file.status !== "deleted") {
        const { meta } = parseDoc(file.after);
        if (meta.key && meta.value !== undefined) {
          const history = values.get(file.path) ?? { key: meta.key, path: file.path, values: [], flipFlop: false };
          if (history.values.at(-1)?.value !== meta.value) {
            if (history.values.some((item) => item.value === meta.value)) history.flipFlop = true;
            history.values.push({ value: meta.value, commit: commit.hash, date: commit.date });
          }
          values.set(file.path, history);
        }
      }
    }
  }

  return {
    commitsRead: commits.length,
    churn: [...churn.values()].filter((entry) => entry.changes >= 2).sort((a, b) => b.changes - a.changes || a.path.localeCompare(b.path)),
    revertedLessons,
    valueChanges: [...values.values()]
      .filter((history) => history.values.length >= 2)
      .sort((a, b) => Number(b.flipFlop) - Number(a.flipFlop) || b.values.length - a.values.length),
  };
}
