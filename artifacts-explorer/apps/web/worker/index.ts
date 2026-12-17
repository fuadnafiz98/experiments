import { createArtifactsHandler } from "@cloudflare/artifacts/server";
import type { ArtifactsWorkerBinding } from "@cloudflare/artifacts/server";
import { createMockArtifactsTransport } from "@cloudflare/artifacts/mock";
import { FIXTURE_NAMESPACE, fixtureRepos, fixtureUsers, isFixtureUserId } from "../shared/fixtures.ts";
import { accessToken, verifyAccessToken } from "./access.ts";
import { handleGarden } from "./garden/index.ts";
import { parseReaders, readCheck, readOnlyRules, repoFilter, type Viewer } from "./policy.ts";

export { GardenActivity, PushListener } from "./garden/activity.ts";

const LIVE_BASE_PATH = "/api/artifacts";
const FIXTURE_BASE_PATH = "/api/fixture/artifacts";
const FIXTURE_COOKIE = "artifacts_fixture_user";

type Handler = (request: Request) => Promise<Response>;

/* ---------------------------------------------------------------------------
   Live repositories: the ARTIFACTS binding behind Cloudflare Access.
   Every request is refused until ACCESS_TEAM_DOMAIN, ACCESS_AUD and
   ARTIFACTS_READERS are all set.
--------------------------------------------------------------------------- */

function livePolicyConfigured(env: Env): boolean {
  return Boolean(env.ACCESS_TEAM_DOMAIN && env.ACCESS_AUD && parseReaders(env.ARTIFACTS_READERS).size > 0);
}

async function liveViewer(request: Request, env: Env): Promise<Viewer | null> {
  if (!livePolicyConfigured(env)) return null;
  const token = accessToken(request);
  if (!token) return null;
  const identity = await verifyAccessToken(token, env.ACCESS_TEAM_DOMAIN, env.ACCESS_AUD).catch((error: unknown) => {
    console.error("Access token check failed", error);
    return null;
  });
  if (!identity) return null;
  const repos = parseReaders(env.ARTIFACTS_READERS).get(identity.email);
  return repos ? { id: identity.sub, namespace: env.ARTIFACTS_NAMESPACE, repos } : null;
}

// One handler per binding, built once, so its tree-listing cache survives requests.
const liveHandlers = new WeakMap<object, Handler>();

function liveHandler(env: Env): Handler {
  const binding = env.ARTIFACTS as unknown as ArtifactsWorkerBinding;
  let handler = liveHandlers.get(binding);
  if (!handler) {
    const lookup = (request: Request) => liveViewer(request, env);
    handler = createArtifactsHandler({
      namespaces: { [env.ARTIFACTS_NAMESPACE]: binding },
      basePath: LIVE_BASE_PATH,
      authorize: readOnlyRules(
        readCheck(lookup, "Live access is off. Configure Cloudflare Access and ARTIFACTS_READERS, then sign in."),
      ),
      filterRepos: repoFilter(lookup),
    });
    liveHandlers.set(binding, handler);
  }
  return handler;
}

/* ---------------------------------------------------------------------------
   Worker fixture: the SDK's in-memory mock behind the same rule map, with
   two demo identities chosen by a cookie. The data is fake; the cookie only
   demonstrates how authorize sees a session.
--------------------------------------------------------------------------- */

function fixtureViewer(request: Request): Viewer | null {
  const cookie = request.headers.get("cookie") ?? "";
  const id = new RegExp(`(?:^|;\\s*)${FIXTURE_COOKIE}=([^;]+)`).exec(cookie)?.[1];
  if (!isFixtureUserId(id)) return null;
  return { id, namespace: FIXTURE_NAMESPACE, repos: fixtureUsers[id].repos };
}

const fixtureHandler: Handler = createArtifactsHandler({
  transport: createMockArtifactsTransport({ repos: fixtureRepos, latencyMs: 60 }),
  basePath: FIXTURE_BASE_PATH,
  authorize: readOnlyRules(readCheck(fixtureViewer, "Choose a fixture user to read repositories.")),
  filterRepos: repoFilter(fixtureViewer),
});

/* ---------------------------------------------------------------------------
   Session endpoints
--------------------------------------------------------------------------- */

async function session(request: Request, env: Env): Promise<Response> {
  const live = await liveViewer(request, env);
  const fixture = fixtureViewer(request);
  return Response.json(
    {
      live: {
        configured: livePolicyConfigured(env),
        namespace: env.ARTIFACTS_NAMESPACE,
        viewer: live ? { id: live.id, repos: live.repos } : null,
      },
      fixture: {
        namespace: FIXTURE_NAMESPACE,
        viewer: fixture ? fixtureUsers[fixture.id as keyof typeof fixtureUsers] : null,
        users: Object.values(fixtureUsers),
      },
    },
    { headers: { "cache-control": "private, no-store" } },
  );
}

async function fixtureSession(request: Request): Promise<Response> {
  const sameSite = request.headers.get("sec-fetch-site");
  if (sameSite && sameSite !== "same-origin") return new Response("Cross-site request refused", { status: 403 });
  const secure = new URL(request.url).protocol === "https:" ? "; Secure" : "";
  if (request.method === "DELETE") {
    return new Response(null, {
      status: 204,
      headers: { "set-cookie": `${FIXTURE_COOKIE}=; Path=/api; Max-Age=0; HttpOnly; SameSite=Strict${secure}` },
    });
  }
  const body = (await request.json().catch(() => null)) as { user?: unknown } | null;
  if (!isFixtureUserId(body?.user)) return Response.json({ error: "Unknown fixture user" }, { status: 400 });
  return new Response(null, {
    status: 204,
    headers: {
      "set-cookie": `${FIXTURE_COOKIE}=${body.user}; Path=/api; Max-Age=86400; HttpOnly; SameSite=Strict${secure}`,
    },
  });
}

export default {
  async fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    const garden = await handleGarden(request, env, ctx);
    if (garden) return garden;
    if (pathname === LIVE_BASE_PATH || pathname.startsWith(`${LIVE_BASE_PATH}/`)) {
      return liveHandler(env)(request);
    }
    if (pathname === FIXTURE_BASE_PATH || pathname.startsWith(`${FIXTURE_BASE_PATH}/`)) {
      return fixtureHandler(request);
    }
    if (pathname === "/api/session" && request.method === "GET") return session(request, env);
    if (pathname === "/api/fixture/session" && (request.method === "POST" || request.method === "DELETE")) {
      return fixtureSession(request);
    }
    return Response.json({ error: "Not found" }, { status: 404 });
  },
} satisfies ExportedHandler<Env>;
