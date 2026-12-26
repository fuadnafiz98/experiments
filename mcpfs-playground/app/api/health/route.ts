import { availableModels } from "../../../lib/models";
import { mountStatus } from "../../../lib/mount";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  return Response.json({ mount: mountStatus(), models: await availableModels() });
}
