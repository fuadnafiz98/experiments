import { Effect } from "effect";
import { grantType, scopes, type Authority, type Scope } from "@wag-workspace/workload";
import { createWorkspace, workspaceTools, type Workspace } from "@wag-workspace/workspace";
import { streamChat } from "./chat";
import { modelConfig } from "./model";

export type WorkspaceStore = {
  get(id: string): Workspace | undefined;
  save(id: string, workspace: Workspace): void;
  prune(cutoff: number, locked: ReadonlyMap<string, Promise<void>>): string[];
  count(): number;
};

const sessionAge = 86400;
const cookieName = "coding_workspace_session";
const noCache = { "Cache-Control": "no-store" };

const routes = {
  "/api/health": ["GET"],
  "/api/session": ["GET", "PATCH"],
  "/api/workspace": ["GET"],
  "/api/changes": ["POST"],
  "/api/chat": ["POST"],
  "/oauth/issuer": ["GET"],
  "/oauth/jwks": ["GET"],
  "/oauth/metadata": ["GET"],
  "/oauth/token": ["POST"],
  "/.well-known/openid-configuration": ["GET"],
  "/.well-known/jwks.json": ["GET"],
  "/.well-known/oauth-authorization-server/oauth": ["GET"],
} as const;

export function isBackendPath(path: string) {
  return Object.hasOwn(routes, path);
}

function activeSession(request: Request) {
  const match = request.headers.get("cookie")?.match(new RegExp(`(?:^|;\\s*)${cookieName}=([a-f0-9-]{36})(?:;|$)`));
  return match?.[1];
}

function acceptsJson(request: Request) {
  return request.headers.get("sec-fetch-site") !== "cross-site"
    && request.headers.get("content-type")?.split(";")[0] === "application/json";
}

function snapshot(workspace: Workspace, authority: Authority) {
  const config = modelConfig();
  return {
    identity: workspace.identity, allowed: authority.allowed(workspace.identity.id),
    paths: [...workspace.files.keys()], changes: [...workspace.changes.values()], audit: workspace.audit,
    mode: config.mode, model: config.mode === "live" ? config.modelId : undefined,
  };
}

export function makeBackend(origin: string, authorityPromise: Promise<Authority>, store: WorkspaceStore) {
  const activeRuns = new Set<string>();
  const locks = new Map<string, Promise<void>>();

  async function withWorkspace<A>(id: string, use: (workspace: Workspace) => Promise<A> | A) {
    const previous = locks.get(id);
    let release!: () => void;
    const lock = new Promise<void>(resolve => { release = resolve; });
    locks.set(id, lock);
    await previous;
    try {
      const workspace = store.get(id);
      if (!workspace || workspace.touched <= Date.now() - sessionAge * 1000) return undefined;
      try {
        return await use(workspace);
      } finally {
        workspace.touched = Date.now();
        store.save(id, workspace);
      }
    } finally {
      if (locks.get(id) === lock) locks.delete(id);
      release();
    }
  }

  return async function handle(request: Request): Promise<Response> {
    const url = new URL(request.url);
    const path = url.pathname;
    if (!isBackendPath(path)) return new Response(null, { status: 404 });
    const methods: readonly string[] = routes[path as keyof typeof routes];
    if (!methods.includes(request.method)) return new Response(null, { status: 405, headers: { Allow: methods.join(", ") } });

    const authority = await authorityPromise;
    switch (path) {
      case "/api/health":
        return Response.json({ status: "ok" }, { headers: noCache });
      case "/oauth/issuer":
      case "/.well-known/openid-configuration":
        return Response.json({ issuer: authority.issuer, jwks_uri: authority.issuer + "/.well-known/jwks.json" });
      case "/oauth/jwks":
      case "/.well-known/jwks.json":
        return Response.json(authority.jwks);
      case "/oauth/metadata":
      case "/.well-known/oauth-authorization-server/oauth":
        return Response.json({ issuer: authority.authorizationServer, token_endpoint: authority.tokenEndpoint,
          grant_types_supported: [grantType], scopes_supported: scopes,
          response_types_supported: [], token_endpoint_auth_methods_supported: ["none"] });
      case "/oauth/token": {
        const headers = { ...noCache, Pragma: "no-cache" };
        if (request.headers.get("content-type")?.split(";")[0] !== "application/x-www-form-urlencoded") {
          return Response.json({ error: "invalid_request" }, { status: 400, headers });
        }
        const body = await request.text();
        if (body.length > 12000) return Response.json({ error: "invalid_request" }, { status: 400, headers });
        try {
          return Response.json(await authority.exchange(new URLSearchParams(body)), { headers });
        } catch {
          return Response.json({ error: "invalid_grant" }, { status: 400, headers });
        }
      }
    }

    const id = activeSession(request);
    if (path === "/api/session" && request.method === "GET") {
      const existing = id && await withWorkspace(id, workspace => snapshot(workspace, authority));
      if (existing) return Response.json(existing, { headers: noCache });

      for (const subject of store.prune(Date.now() - sessionAge * 1000, locks)) authority.unregister(subject);
      if (store.count() >= 300) return Response.json({ error: "Workspace capacity reached" }, { status: 503 });
      const newId = crypto.randomUUID();
      const workspace = createWorkspace();
      authority.register(workspace.identity);
      store.save(newId, workspace);
      const cookie = `${cookieName}=${newId}; Path=/; Max-Age=${sessionAge}; HttpOnly; SameSite=Strict${origin.startsWith("https:") ? "; Secure" : ""}`;
      return Response.json(snapshot(workspace, authority), { headers: { ...noCache, "Set-Cookie": cookie } });
    }

    if (request.method !== "GET" && !acceptsJson(request)) return new Response("Expected JSON", { status: 415 });
    if (!id) return new Response("Workspace session expired", { status: 401 });

    if (path === "/api/chat") {
      if (!(await withWorkspace(id, () => true))) return new Response("Workspace session expired", { status: 401 });
      return streamChat(request, async operation => {
        const result = await withWorkspace(id, workspace => Effect.runPromise(
          Effect.result(operation(workspaceTools(workspace, authority))), { signal: request.signal },
        ));
        if (!result) throw new Error("Workspace session expired");
        if (result._tag === "Failure") throw result.failure;
        return result.success;
      }, () => {
        if (activeRuns.has(id)) return undefined;
        activeRuns.add(id);
        return () => { activeRuns.delete(id); };
      });
    }

    const body = request.method === "GET" ? null :
      await request.json().catch(() => null) as { allowed?: unknown; id?: unknown; apply?: unknown } | null;
    const response = await withWorkspace(id, async workspace => {
      if (path === "/api/workspace") {
        const file = url.searchParams.get("path") ?? "";
        const contents = workspace.files.get(file);
        return contents === undefined
          ? Response.json({ error: "File not found" }, { status: 404 })
          : Response.json({ path: file, contents }, { headers: noCache });
      }
      if (path === "/api/session") {
        if (!Array.isArray(body?.allowed) || body.allowed.length > scopes.length ||
            !body.allowed.every((scope: Scope) => scopes.includes(scope))) {
          return Response.json({ error: "Invalid scopes" }, { status: 400 });
        }
        authority.update(workspace.identity.id, body.allowed);
        workspace.audit = [{ action: "Policy updated", detail: body.allowed.join(", ") || "All scopes revoked",
          time: new Date().toISOString() }, ...workspace.audit].slice(0, 60);
        return Response.json(snapshot(workspace, authority));
      }
      if (typeof body?.id !== "string" || typeof body?.apply !== "boolean") {
        return Response.json({ error: "Invalid review request" }, { status: 400 });
      }
      const result = await Effect.runPromise(Effect.result(workspaceTools(workspace, authority).review(body.id, body.apply)));
      if (result._tag === "Failure") return Response.json({ error: result.failure.message }, { status: 409 });
      return Response.json(snapshot(workspace, authority));
    });
    return response ?? new Response("Workspace session expired", { status: 401 });
  };
}
