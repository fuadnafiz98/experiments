import { lstat, open, readdir } from "node:fs/promises";
import { join, normalize } from "node:path";
import { isMounted } from "../../../lib/mount";
import { mountPoint } from "../../../lib/paths";
import { runShell } from "../../../lib/shell";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

/** Browse the mount: ?path=tools lists a directory, ?path=tools/x reads a file, ?search=text runs search. */
export async function GET(request: Request) {
  if (!isMounted()) return Response.json({ error: "Mount the catalog first." }, { status: 409 });
  const url = new URL(request.url);
  const query = url.searchParams.get("search");
  if (query !== null) {
    const scope = url.searchParams.get("scope");
    const flag = scope === "tools" || scope === "resources" || scope === "skills" ? `--${scope} ` : "";
    const quoted = "'" + query.slice(0, 200).replace(/'/g, "") + "'";
    const { output } = await runShell(`search ${flag}${quoted}`);
    const paths = output.split("\n").filter(Boolean);
    return Response.json({ paths: paths.slice(0, 500), total: paths.length });
  }
  const relative = normalize(url.searchParams.get("path") || ".").replace(/^\/+/, "");
  if (relative.startsWith("..")) return Response.json({ error: "Stay inside the mount." }, { status: 400 });
  const path = join(mountPoint, relative);
  try {
    const info = await lstat(path);
    if (info.isDirectory()) {
      const names = (await readdir(path, { withFileTypes: true })).map(entry => ({ name: entry.name, directory: entry.isDirectory() }));
      names.sort((a, b) => Number(b.directory) - Number(a.directory) || a.name.localeCompare(b.name));
      return Response.json({ type: "directory", path: relative, entries: names.slice(0, 5000), total: names.length });
    }
    const executable = (info.mode & 0o111) !== 0;
    const handle = await open(path, "r");
    try {
      const buffer = Buffer.alloc(64 * 1024);
      const { bytesRead } = await handle.read(buffer, 0, buffer.length, 0);
      return Response.json({ type: "file", path: relative, executable, text: buffer.subarray(0, bytesRead).toString("utf8"), truncated: bytesRead === buffer.length });
    } finally {
      await handle.close();
    }
  } catch {
    return Response.json({ error: "That path does not exist." }, { status: 404 });
  }
}
