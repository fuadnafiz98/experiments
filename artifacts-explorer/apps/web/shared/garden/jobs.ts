/**
 * Jobs the Worker hands to the local agent runner. The Worker decides what
 * to write and mints the token; the runner only runs `git` with it.
 */
import type { SeedCommit } from "./seed.ts";

export type RunnerJob =
  /** Replace the repository's history with these commits, tags and branches. */
  | {
      kind: "seed";
      main: SeedCommit[];
      tags: Array<{ name: string; at: number }>;
      branches: Array<{ name: string; from: number; commits: SeedCommit[] }>;
    }
  /** Add commits on top of `base` and push them to `branch`. */
  | { kind: "commit"; base: string; branch: string; commits: SeedCommit[] }
  /** Merge `branch` into `into` with a merge commit, then delete `branch`. */
  | { kind: "merge"; branch: string; into: string; message: string; author: string; date: string }
  | { kind: "delete-branch"; branch: string }
  /** Point a tag at a ref, moving it if it exists. */
  | { kind: "tag"; name: string; ref: string }
  /** Commit the tree of `tag` on top of `branch`, keeping history. */
  | { kind: "rollback"; tag: string; branch: string; message: string; author: string; date: string }
  /** Try to push to another repository with this token; used by the access checks. */
  | { kind: "probe-push"; remote: string };

export interface RunnerRequest {
  /** The repository's git remote, from the binding's `info().remote`. */
  remote: string;
  /** A short-lived repo-scoped token. Never logged or returned. */
  token: string;
  job: RunnerJob;
}

export interface RunnerResult {
  ok: boolean;
  /** Git commands that ran, with the token removed. */
  log: string[];
  /** Commit at the tip of the pushed branch, when there is one. */
  head?: string;
  /** For probe-push: what git answered. */
  status?: number;
  error?: string;
}
