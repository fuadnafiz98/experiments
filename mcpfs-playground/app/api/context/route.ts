import { contextTable } from "../../../lib/context";

export const runtime = "nodejs";

export async function GET() {
  return Response.json({ rows: await contextTable() });
}
