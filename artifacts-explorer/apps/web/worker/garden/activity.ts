import { DurableObject, WorkflowEntrypoint, type WorkflowEvent, type WorkflowStep } from "cloudflare:workers";

/** One line of Memory Garden's activity log. Tokens are recorded by id only, never their secret. */
export interface ActivityEntry {
  seq: number;
  at: string;
  kind: "token.minted" | "token.revoked" | "job" | "push" | "denied" | "fork" | "experiment" | "seed";
  namespace: string;
  repo: string;
  user: string | null;
  summary: string;
  detail: Record<string, unknown>;
}

export type NewActivity = Omit<ActivityEntry, "seq" | "at">;

/**
 * The activity log, one SQLite-backed Durable Object for the demo. The Worker
 * writes token mints and agent jobs; the push listener Workflow writes the
 * push events Artifacts delivers.
 */
export class GardenActivity extends DurableObject<Env> {
  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    ctx.storage.sql.exec(`create table if not exists log (
      seq integer primary key autoincrement,
      at text not null,
      kind text not null,
      namespace text not null,
      repo text not null,
      user text,
      summary text not null,
      detail text not null
    )`);
  }

  add(entry: NewActivity): ActivityEntry {
    const at = new Date().toISOString();
    const row = this.ctx.storage.sql
      .exec<{ seq: number }>(
        "insert into log (at, kind, namespace, repo, user, summary, detail) values (?, ?, ?, ?, ?, ?, ?) returning seq",
        at,
        entry.kind,
        entry.namespace,
        entry.repo,
        entry.user,
        entry.summary,
        JSON.stringify(entry.detail),
      )
      .one();
    return { ...entry, seq: row.seq, at };
  }

  list(after: number, limit = 300): ActivityEntry[] {
    return this.ctx.storage.sql
      .exec<{ seq: number; at: string; kind: string; namespace: string; repo: string; user: string | null; summary: string; detail: string }>(
        "select * from log where seq > ? order by seq desc limit ?",
        after,
        limit,
      )
      .toArray()
      .reverse()
      .map((row) => ({ ...row, kind: row.kind as ActivityEntry["kind"], detail: JSON.parse(row.detail) as Record<string, unknown> }));
  }
}

/** The Artifacts event a push delivers to the Workflow. */
interface PushEvent {
  type: string;
  source: { namespace: string; repoName: string };
  payload: {
    ref?: string;
    before?: string;
    after?: string;
    totalCommitsCount?: number;
    commits?: Array<{ id: string; message: string; author?: { name: string } }>;
  };
}

export function activityLog(exports: Cloudflare.Exports) {
  return exports.GardenActivity.getByName("memory-garden");
}

/**
 * Started by `cf.artifacts.repo.pushed` events in the three memory
 * namespaces (see cloudflare.config.ts). Locally the simulator delivers
 * them too, so the browser can refresh on real pushes instead of guessing.
 */
export class PushListener extends WorkflowEntrypoint<Env, PushEvent> {
  async run(event: WorkflowEvent<PushEvent>, step: WorkflowStep) {
    const push = event.payload;
    await step.do("record push", async () => {
      const commits = push.payload.commits ?? [];
      const deleted = /^0+$/.test(push.payload.after ?? "");
      await activityLog(this.ctx.exports).add({
        kind: "push",
        namespace: push.source.namespace,
        repo: push.source.repoName,
        user: null,
        summary: deleted
          ? `${push.payload.ref ?? "a ref"} deleted`
          : `${push.payload.totalCommitsCount ?? commits.length} commit(s) pushed to ${push.payload.ref ?? "a ref"}`,
        detail: {
          type: push.type,
          ref: push.payload.ref,
          before: push.payload.before,
          after: push.payload.after,
          commits: commits.slice(0, 5).map((commit) => ({ id: commit.id, message: commit.message.split("\n")[0], author: commit.author?.name })),
        },
      });
      return "recorded";
    });
  }
}
