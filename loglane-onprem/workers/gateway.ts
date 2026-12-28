interface Service {
  fetch(request: Request): Promise<Response>;
}

interface Env {
  WEB: Service;
  INGEST: Service;
  STORE: Service;
  PUBLIC_URL: string;
  TRUST_PROXY: string;
}

const INGEST_PATHS = ["/events/", "/otel/", "/hb/"];
const INGEST_HOSTS = ["events.", "otel.", "otel-grpc."];
const INTERNAL_HEADER = /^(cf-|mf-|x-forwarded-)/i;

export function isIngest(url: URL, contentType: string): boolean {
  return (
    INGEST_HOSTS.some((prefix) => url.hostname.startsWith(prefix)) || INGEST_PATHS.some((prefix) => url.pathname.startsWith(prefix)) || contentType.startsWith("application/grpc")
  );
}

export function clientIp(headers: Headers, trustProxy: boolean): string | null {
  if (!trustProxy) return null;
  return headers.get("x-forwarded-for")?.split(",").at(-1)?.trim() || null;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === "/healthz") return env.STORE.fetch(new Request("http://store/health"));

    const ip = clientIp(request.headers, env.TRUST_PROXY === "true");
    const headers = new Headers();
    for (const [name, value] of request.headers) if (!INTERNAL_HEADER.test(name)) headers.set(name, value);
    if (ip) headers.set("cf-connecting-ip", ip);

    if (isIngest(url, headers.get("content-type") ?? "")) return env.INGEST.fetch(new Request(new Request(url, request), { headers }));
    const publicUrl = new URL(url.pathname + url.search, "http://local");
    const { protocol, host } = new URL(env.PUBLIC_URL);
    publicUrl.protocol = protocol;
    publicUrl.host = host;
    return env.WEB.fetch(new Request(new Request(publicUrl, request), { headers, redirect: "manual" }));
  },
};
