import { DurableAlert as UpstreamAlert } from "../.upstream/packages/durable-alerts/index";
import { DurableUser as UpstreamUser } from "../.upstream/packages/durable-users/index";
import { DurableWorkspace as UpstreamWorkspace } from "../.upstream/packages/durable-workspaces/index";
import api from "./api";
import { gateway, type HeaderRule } from "./gateway";
import ingest from "./ingest";
import { rateLimiter } from "./limits";
import type { StoreBinding } from "./store-client";

type Env = Parameters<typeof api.fetch>[1] & Parameters<typeof ingest.fetch>[1] & { STORE: StoreBinding; FILES: StoreBinding; PUBLIC_URL: string; TRUST_PROXY: string; HEADER_RULES: HeaderRule[] };

const LIMITERS = {
  TOKEN_RATE_LIMITER: rateLimiter(10_000),
  LOGIN_RATE_LIMITER: rateLimiter(10),
  SHARE_RATE_LIMITER: rateLimiter(300),
  API_RATE_LIMITER: rateLimiter(5000),
};
const limited = <T extends object>(env: T): T => ({ ...env, ...LIMITERS });

const INGESTED = '{"level":"info","message":"Ingested"';
const print = console.log.bind(console);
console.log = (...values: unknown[]) => {
  if (!String(values[0]).startsWith(INGESTED)) print(...values);
};

const named = <T extends object>(env: T, name: string): T & { WORKER_NAME: string } => ({ ...env, WORKER_NAME: name });

export class DurableWorkspace extends UpstreamWorkspace {
  constructor(ctx: DurableObjectState, env: ConstructorParameters<typeof UpstreamWorkspace>[1]) {
    super(ctx, named(limited(env), "loglane-workspace-objects"));
  }
}

export class DurableUser extends UpstreamUser {
  constructor(ctx: DurableObjectState, env: ConstructorParameters<typeof UpstreamUser>[1]) {
    super(ctx, named(limited(env), "loglane-user-objects"));
  }
}

export class DurableAlert extends UpstreamAlert {
  constructor(ctx: DurableObjectState, env: ConstructorParameters<typeof UpstreamAlert>[1]) {
    super(ctx, named(limited(env), "loglane-alert-objects"));
  }
}

async function files(request: Request, env: Env): Promise<Response> {
  const response = await env.FILES.fetch(new Request(request.url, { method: request.method === "HEAD" ? "HEAD" : "GET", headers: request.headers }));
  const encoding = response.headers.get("x-file-encoding");
  if (!encoding) return response;
  const headers = new Headers(response.headers);
  headers.delete("x-file-encoding");
  headers.set("content-encoding", encoding);
  return new Response(response.body, { status: response.status, headers, encodeBody: "manual" });
}

/** All of Loglane in one worker, which shares one JavaScript heap where Cloudflare's deployment has six. The log line for
 * each ingest request is left out. */
export default {
  fetch: (request: Request, env: Env, ctx: ExecutionContext) =>
    gateway(
      request,
      {
        api: async (forwarded) => api.fetch(forwarded, limited(env), ctx),
        ingest: (forwarded) => ingest.fetch(forwarded, limited(env), ctx),
        files: (original) => files(original, env),
        health: () => env.STORE.fetch(new Request("http://store/health")),
      },
      { publicUrl: env.PUBLIC_URL, trustProxy: env.TRUST_PROXY === "true", headerRules: env.HEADER_RULES },
    ),
  scheduled: (controller: ScheduledController, env: Env, ctx: ExecutionContext) => api.scheduled(controller, limited(env), ctx),
  queue: (batch: MessageBatch<never>, env: Env, ctx: ExecutionContext) => (batch.queue === "loglane-alerts" ? api.queue(batch, limited(env), ctx) : ingest.queue(batch, limited(env), ctx)),
};
