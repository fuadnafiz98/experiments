import { mountStatus, startMount } from "../../../lib/mount";
import { jsonRequest } from "../../../lib/request";

export const runtime = "nodejs";

export async function POST(request: Request) {
  const input = await jsonRequest<{ scale?: unknown }>(request);
  if (input instanceof Response) return input;
  try {
    await startMount(Number(input.scale ?? 1));
    return Response.json({ mount: mountStatus() });
  } catch (problem) {
    return Response.json({ error: problem instanceof Error ? problem.message : "Could not mount the catalog.", mount: mountStatus() }, { status: 503 });
  }
}
