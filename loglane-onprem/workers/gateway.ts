export type Handler = (request: Request) => Promise<Response>;
export type Services = { api: Handler; ingest: Handler; files: Handler; health: () => Promise<Response> };
export type Settings = { publicUrl: string; trustProxy: boolean; headerRules: HeaderRule[] };
export type HeaderRule = { path: string; headers: Record<string, string> };

const INGEST_PATHS = ["/events/", "/otel/", "/hb/"];
const INGEST_HOSTS = ["events.", "otel.", "otel-grpc."];
const INTERNAL_HEADER = /^(cf-|mf-|x-forwarded-)/i;
const HOP_BY_HOP = new Set(["connection", "keep-alive", "transfer-encoding", "upgrade", "proxy-connection", "te", "trailer", "host"]);

export function isIngest(url: URL, contentType: string): boolean {
  return (
    INGEST_HOSTS.some((prefix) => url.hostname.startsWith(prefix)) || INGEST_PATHS.some((prefix) => url.pathname.startsWith(prefix)) || contentType.startsWith("application/grpc")
  );
}

export function clientIp(headers: Headers, trustProxy: boolean): string | null {
  if (!trustProxy) return null;
  return headers.get("x-forwarded-for")?.split(",").at(-1)?.trim() || null;
}

/** The headers Loglane's web build asks for on a path. Its rules go from specific to general, and the first to name a header wins. */
export function pageHeaders(rules: HeaderRule[], path: string): Record<string, string> {
  const found: Record<string, string> = {};
  for (const rule of rules) {
    const prefix = rule.path.endsWith("*") ? rule.path.slice(0, -1) : null;
    if (prefix === null ? path === rule.path : path.startsWith(prefix) || `${path}/` === prefix) for (const [name, value] of Object.entries(rule.headers)) found[name] ??= value;
  }
  if (path === "/share" || path.startsWith("/share/")) delete found["x-frame-options"];
  return found;
}

function forwarded(request: Request, url: URL, trustProxy: boolean, dropped: Set<string>): Request {
  const unchanged = !trustProxy && url.href === request.url && ![...request.headers.keys()].some((name) => INTERNAL_HEADER.test(name) || dropped.has(name));
  if (unchanged) return request;
  const headers = new Headers();
  for (const [name, value] of request.headers) if (!INTERNAL_HEADER.test(name) && !dropped.has(name)) headers.set(name, value);
  const ip = clientIp(request.headers, trustProxy);
  if (ip) headers.set("cf-connecting-ip", ip);
  const { method, body, signal } = request;
  return new Request(url, { method, headers, body, signal, redirect: "manual" });
}

/** Sends each request to ingest, the API or the web app's files, in place of Loglane's web server and Cloudflare's router. */
export async function gateway(request: Request, services: Services, settings: Settings): Promise<Response> {
  const url = new URL(request.url);
  if (url.pathname === "/healthz") return services.health();
  if (isIngest(url, request.headers.get("content-type") ?? "")) return services.ingest(forwarded(request, url, settings.trustProxy, new Set()));

  const isApi = (url.pathname.startsWith("/api/") && !url.pathname.startsWith("/api/_nuxt_icon/")) || url.pathname === "/mcp";
  const answer = isApi
    ? await services.api(forwarded(request, new URL(url.pathname + url.search, settings.publicUrl), settings.trustProxy, HOP_BY_HOP))
    : await services.files(request);
  if (answer.status === 101) return answer;
  const response = new Response(answer.body, answer);
  for (const [name, value] of Object.entries(pageHeaders(settings.headerRules, url.pathname)))
    if (name !== "cache-control" || (!isApi && answer.status < 400 && !response.headers.has(name))) response.headers.set(name, value);
  return response;
}
