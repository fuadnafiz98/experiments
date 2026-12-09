import { DurableObject } from "cloudflare:workers";
import { generateAuthorityKeys, makeAuthority, type AuthorityKeys, type Scope } from "@wag-workspace/workload";
import type { Change, Workspace } from "@wag-workspace/workspace";
import { isBackendPath, makeBackend } from "./lib/backend";

interface Bindings {
  WAG_WORKSPACE: DurableObjectNamespace<WorkspaceState>;
  ASSETS: Fetcher;
  WORKSPACE_ORIGIN?: string;
}

type WorkspaceRecord = Omit<Workspace, "files" | "changes"> & {
  files: [string, string][];
  changes: [string, Change][];
};

function workspaceOrigin(request: Request, env: Bindings) {
  return new URL(env.WORKSPACE_ORIGIN || request.url).origin;
}

export class WorkspaceState extends DurableObject<Bindings> {
  private backend?: ReturnType<typeof makeBackend>;

  constructor(ctx: DurableObjectState, env: Bindings) {
    super(ctx, env);
    const sql = ctx.storage.sql;
    sql.exec(`
      CREATE TABLE IF NOT EXISTS workspaces (
        id TEXT PRIMARY KEY, subject TEXT NOT NULL, touched INTEGER NOT NULL, data TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS workspace_expiry ON workspaces (touched);
      CREATE TABLE IF NOT EXISTS scopes (subject TEXT PRIMARY KEY, allowed TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS consumed_grants (id TEXT PRIMARY KEY, expires INTEGER NOT NULL);
      CREATE INDEX IF NOT EXISTS grant_expiry ON consumed_grants (expires);
    `);
  }

  private async authority(origin: string) {
    const storage = this.ctx.storage;
    const keys = await this.ctx.blockConcurrencyWhile(async () => {
      const current = await storage.get<AuthorityKeys>("authority-keys");
      if (current) return current;
      const created = await generateAuthorityKeys();
      await storage.put("authority-keys", created);
      return created;
    });
    const sql = storage.sql;
    return makeAuthority(origin, {
      policy: subject => {
        const row = sql.exec<{ allowed: string }>("SELECT allowed FROM scopes WHERE subject = ?", subject).toArray()[0];
        return row ? JSON.parse(row.allowed) as Scope[] : undefined;
      },
      setPolicy: (subject, allowed) => {
        sql.exec("INSERT OR REPLACE INTO scopes VALUES (?, ?)", subject, JSON.stringify(allowed));
      },
      deletePolicy: subject => {
        sql.exec("DELETE FROM scopes WHERE subject = ?", subject);
      },
      claim: (jti, expires, now) => {
        sql.exec("DELETE FROM consumed_grants WHERE expires <= ?", now);
        return sql.exec("INSERT OR IGNORE INTO consumed_grants VALUES (?, ?) RETURNING id", jti, expires).toArray().length === 1;
      },
    }, keys);
  }

  async fetch(request: Request): Promise<Response> {
    if (!this.backend) {
      const origin = workspaceOrigin(request, this.env);
      const sql = this.ctx.storage.sql;
      this.backend = makeBackend(origin, this.authority(origin), {
        get(id) {
          const row = sql.exec<{ data: string }>("SELECT data FROM workspaces WHERE id = ?", id).toArray()[0];
          if (!row) return undefined;
          const data = JSON.parse(row.data) as WorkspaceRecord;
          return { ...data, files: new Map(data.files), changes: new Map(data.changes) };
        },
        save(id, workspace) {
          const data = JSON.stringify({ ...workspace, files: [...workspace.files], changes: [...workspace.changes] });
          sql.exec("INSERT OR REPLACE INTO workspaces VALUES (?, ?, ?, ?)", id, workspace.identity.id, workspace.touched, data);
        },
        prune(cutoff, locked) {
          const expired = sql.exec<{ id: string; subject: string }>(
            "SELECT id, subject FROM workspaces WHERE touched <= ?", cutoff,
          ).toArray();
          const subjects: string[] = [];
          for (const { id, subject } of expired) {
            if (locked.has(id)) continue;
            sql.exec("DELETE FROM workspaces WHERE id = ?", id);
            subjects.push(subject);
          }
          return subjects;
        },
        count: () => sql.exec<{ count: number }>("SELECT COUNT(*) AS count FROM workspaces").one().count,
      });
    }
    return this.backend(request);
  }
}

export default {
  fetch(request, env) {
    if (isBackendPath(new URL(request.url).pathname)) {
      return env.WAG_WORKSPACE.getByName(workspaceOrigin(request, env)).fetch(request);
    }
    return env.ASSETS.fetch(request);
  },
} satisfies ExportedHandler<Bindings>;
