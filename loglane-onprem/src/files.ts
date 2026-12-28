import { readFileSync } from "node:fs";
import { join } from "node:path";
import { gunzipSync } from "node:zlib";
import { type Request, Response } from "miniflare";

export type FileEntry = { type: string; etag: string; gzip: boolean };
type Icons = { prefix: string; width?: number; height?: number; icons: Record<string, object>; aliases?: Record<string, { parent: string }> };

const ICONS = /^\/api\/_nuxt_icon\/([a-z0-9-]+)\.json$/;
const IMMUTABLE = ["/_nuxt/", "/_fonts/", "/fonts/"];

/** The part of an icon set that the page asked for, as Nuxt's icon server answers. */
export function pickIcons(set: Icons, names: string[]) {
  const icons: Icons["icons"] = {};
  const aliases: NonNullable<Icons["aliases"]> = {};
  const missing: string[] = [];
  const add = (name: string): boolean => {
    if (Object.hasOwn(set.icons, name)) {
      icons[name] = set.icons[name] as object;
      return true;
    }
    const alias = set.aliases && Object.hasOwn(set.aliases, name) ? set.aliases[name] : undefined;
    if (!alias || !add(alias.parent)) return false;
    aliases[name] = alias;
    return true;
  };
  for (const name of names) if (!add(name)) missing.push(name);
  const { prefix, width, height } = set;
  return { prefix, icons, ...(Object.keys(aliases).length ? { aliases } : {}), ...(missing.length ? { not_found: missing } : {}), width, height };
}

/** Serves the web app: its built files, compressed at build time, and the one page that every other address shows. */
export function fileService(distDir: string) {
  const entries = new Map(Object.entries(JSON.parse(readFileSync(join(distDir, "files.json"), "utf8")) as Record<string, FileEntry>));
  const read = (path: string) => readFileSync(join(distDir, "files", path));
  return async (request: Request): Promise<Response> => {
    const url = new URL(request.url);
    const collection = ICONS.exec(url.pathname)?.[1];
    if (collection) {
      const path = `/icons/${collection}.json`;
      if (!entries.has(path)) return new Response(null, { status: 404 });
      const set = JSON.parse(gunzipSync(read(path)).toString()) as Icons;
      return Response.json(pickIcons(set, (url.searchParams.get("icons") ?? "").split(",").filter(Boolean)), { headers: { "cache-control": "max-age=604800" } });
    }
    const known = !url.pathname.startsWith("/icons/") && entries.has(url.pathname);
    if (!known && IMMUTABLE.some((prefix) => url.pathname.startsWith(prefix))) return new Response(null, { status: 404, headers: { "cache-control": "no-store" } });
    const path = known ? url.pathname : "/index.html";
    const entry = entries.get(path) as FileEntry;
    const headers: Record<string, string> = { "content-type": entry.type, etag: entry.etag, vary: "accept-encoding" };
    if (!IMMUTABLE.some((prefix) => path.startsWith(prefix))) headers["cache-control"] = "no-cache";
    if (request.headers.get("if-none-match")?.replaceAll("W/", "").split(", ").includes(entry.etag)) return new Response(null, { status: 304, headers });
    const compressed = entry.gzip && /\bgzip\b/.test(request.headers.get("accept-encoding") ?? "");
    if (compressed) headers["x-file-encoding"] = "gzip";
    if (request.method === "HEAD") return new Response(null, { headers });
    const body = read(path);
    return new Response(entry.gzip && !compressed ? gunzipSync(body) : body, { headers });
  };
}
