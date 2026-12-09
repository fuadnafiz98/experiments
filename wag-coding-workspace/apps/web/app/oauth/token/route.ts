import { state } from "../../../lib/server";

export async function POST(request: Request) {
  const headers = { "Cache-Control": "no-store", Pragma: "no-cache" };
  if (request.headers.get("content-type")?.split(";")[0] !== "application/x-www-form-urlencoded") {
    return Response.json({ error: "invalid_request" }, { status: 400, headers });
  }
  const body = await request.text();
  if (body.length > 12000) return Response.json({ error: "invalid_request" }, { status: 400, headers });
  try {
    return Response.json(await (await state.authority).exchange(new URLSearchParams(body)), { headers });
  } catch {
    return Response.json({ error: "invalid_grant" }, { status: 400, headers });
  }
}
