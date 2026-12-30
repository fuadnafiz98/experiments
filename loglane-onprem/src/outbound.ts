import { lookup } from "node:dns/promises";
import { BlockList, isIP } from "node:net";
import { fetch, Headers, type Request, Response } from "miniflare";
import { QueryError, type Store } from "./store.ts";

/** Any host the workers may reach, or null for every host but this machine and the link-local range. */
export type OutboundPolicy = { hosts: string[] | null };

const LAKE_HOST = "api.sql.cloudflarestorage.com";
const ANALYTICS_HOST = "api.cloudflare.com";
const ICON_HOST = "t3.gstatic.com";

const blocked = new BlockList();
blocked.addSubnet("127.0.0.0", 8, "ipv4");
blocked.addSubnet("0.0.0.0", 8, "ipv4");
blocked.addSubnet("169.254.0.0", 16, "ipv4");
blocked.addAddress("::", "ipv6");
blocked.addAddress("::1", "ipv6");
blocked.addSubnet("fe80::", 10, "ipv6");
blocked.addAddress("fd00:ec2::254", "ipv6");

export function isBlockedAddress(address: string): boolean {
  const mapped = /^::ffff:(\d+\.\d+\.\d+\.\d+)$/i.exec(address)?.[1];
  const text = mapped ?? address;
  const family = isIP(text);
  return family === 0 || blocked.check(text, family === 4 ? "ipv4" : "ipv6");
}

export async function refusal(url: URL, policy: OutboundPolicy): Promise<string | null> {
  const host = url.hostname.replace(/^\[|\]$/g, "").toLowerCase();
  if (policy.hosts) return policy.hosts.includes(host) ? null : `${host} is not in OUTBOUND_HOSTS`;
  if (host === ICON_HOST) return "Workspace icons are not fetched";
  const addresses = isIP(host) ? [host] : (await lookup(host, { all: true })).map((entry) => entry.address);
  return addresses.some(isBlockedAddress) ? `${host} is on this machine or its link-local network` : null;
}

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/**
 * Every request the workers make to the outside comes here. Those for Basin SQL and Analytics Engine are
 * answered from the store, given the token this process made at start. The rest follow the policy.
 */
export function outbound(store: Store, token: string, policy: OutboundPolicy) {
  return async (request: Request): Promise<Response> => {
    const url = new URL(request.url);
    if (url.hostname === LAKE_HOST || url.hostname === ANALYTICS_HOST) {
      if (request.headers.get("authorization") !== `Bearer ${token}`) return json({ success: false, errors: [{ message: "Not allowed" }] }, 403);
      return url.hostname === LAKE_HOST ? lake(store, request) : analytics(store, request);
    }
    try {
      const refused = await refusal(url, policy);
      if (refused) return new Response(refused, { status: 403 });
      const headers = new Headers(request.headers);
      for (const name of [...headers.keys()]) if (/^(cf-|mf-|host$)/i.test(name)) headers.delete(name);
      const body = request.method === "GET" || request.method === "HEAD" ? undefined : await request.arrayBuffer();
      return await fetch(url, { method: request.method, headers, body, redirect: "manual" });
    } catch (error) {
      return new Response(`Could not reach ${url.hostname}: ${error instanceof Error ? error.message : error}`, { status: 502 });
    }
  };
}

async function lake(store: Store, request: Request): Promise<Response> {
  const { query } = (await request.json()) as { query: string };
  try {
    const { columns, rows } = await store.queryLake(query);
    return json({ success: true, result: { schema: columns.map(({ name, type }) => ({ name, descriptor: { type: { name: type } } })), rows } });
  } catch (error) {
    return json({ success: false, errors: [{ message: error instanceof Error ? error.message : String(error) }] }, error instanceof QueryError ? error.status : 500);
  }
}

async function analytics(store: Store, request: Request): Promise<Response> {
  try {
    const { rows } = await store.queryPoints(await request.text());
    return json({ data: rows, rows: rows.length });
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error);
    console.error("An analytics query failed:", message);
    return new Response(message, { status: error instanceof QueryError ? error.status : 500 });
  }
}
