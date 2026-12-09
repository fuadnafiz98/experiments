import { state } from "../../../lib/server";

export async function GET() {
  await state.authority;
  return Response.json({ status: "ok" }, { headers: { "Cache-Control": "no-store" } });
}
