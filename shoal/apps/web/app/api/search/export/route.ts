import { APIUserAbortError } from "@turbopuffer/turbopuffer";
import { database } from "../../../../lib/db";
import { searchExportSchema } from "../../../../lib/requests";
import { readBody, requireViewer, respond } from "../../../../lib/route";
import { exportSearch, toCsv, toJson } from "../../../../lib/search-export";

const types = { csv: "text/csv; charset=utf-8", json: "application/json; charset=utf-8" };

export async function POST(request: Request): Promise<Response> {
  let file: Response | undefined;
  const answer = await respond(async () => {
    const viewer = requireViewer(request);
    const { format, ...body } = await readBody(request, searchExportSchema);
    const found = await exportSearch(database(), viewer.id, body, { signal: request.signal });
    if (request.signal.aborted) throw new APIUserAbortError();
    file = new Response(format === "csv" ? toCsv(found.rows) : toJson(found), {
      headers: {
        "Content-Type": types[format], "Content-Disposition": `attachment; filename="shoal-search-${new Date().toISOString().slice(0, 10)}.${format}"`,
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Shoal-Rows": String(found.rows.length), "X-Shoal-Truncated": String(found.truncated),
      },
    });
    return null;
  });
  // Errors are answered like everywhere else.
  return file ?? answer;
}
