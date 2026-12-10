import { runnerStatus } from "../../../lib/runner";

export function GET() {
  return Response.json(runnerStatus(), { headers: { "Cache-Control": "no-store" } });
}
