import { createUIMessageStreamResponse } from "ai";
import { configuredMode, streamAgent } from "../../../../lib/agent";
import { database } from "../../../../lib/db";
import { agentSchema } from "../../../../lib/requests";
import { describeError, readBody, requireViewer } from "../../../../lib/route";

export async function POST(request: Request): Promise<Response> {
  try {
    const body = await readBody(request, agentSchema);
    requireViewer(body.viewerId);
    return createUIMessageStreamResponse({ stream: streamAgent(database(), body, configuredMode(), request.signal) });
  } catch (error) {
    const { status, message } = describeError(error);
    return Response.json({ error: message }, { status });
  }
}
