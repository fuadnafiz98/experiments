import { open, realpath } from "node:fs/promises";
import path from "node:path";
import { Readable } from "node:stream";

const contentTypes: Record<string, string> = {
  ".pdf": "application/pdf",
  ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  ".csv": "text/csv; charset=utf-8",
  ".md": "text/plain; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
};

export async function GET(request: Request) {
  const name = new URL(request.url).searchParams.get("name");
  const type = name && contentTypes[path.extname(name).toLowerCase()];
  if (!name || !type) return new Response("Source not found.", { status: 404 });
  try {
    const corpus = await realpath(/*turbopackIgnore: true*/ process.env.RAG_SOURCE_DIR || path.join(process.env.RAG_DATA_DIR || ".rag-data", "files"));
    const target = await realpath(path.resolve(corpus, name));
    if (!target.startsWith(corpus + path.sep)) return new Response("Source not found.", { status: 404 });
    const handle = await open(target, "r");
    const stat = await handle.stat();
    if (!stat.isFile()) {
      await handle.close();
      return new Response("Source not found.", { status: 404 });
    }
    const filename = path.basename(target).replace(/[^a-zA-Z0-9._-]/g, "_");
    return new Response(Readable.toWeb(handle.createReadStream()) as ReadableStream<Uint8Array>, {
      headers: {
        "Content-Type": type,
        "Content-Length": String(stat.size),
        "Content-Disposition": `${type === "application/pdf" ? "inline" : "attachment"}; filename="${filename}"`,
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch {
    return new Response("Source not found.", { status: 404 });
  }
}
