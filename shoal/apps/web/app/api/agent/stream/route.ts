import { createUIMessageStreamResponse } from "ai";
import { configuredMode, streamAgent } from "../../../../lib/agent";
import { database } from "../../../../lib/db";
import { agentSchema } from "../../../../lib/requests";
import { describeError, readBody, requireViewer } from "../../../../lib/route";

export async function POST(request: Request): Promise<Response> {
  try {
    const viewer = requireViewer(request);
    const question = await readBody(request, agentSchema);
    return createUIMessageStreamResponse({ stream: streamAgent(database(), { ...question, viewerId: viewer.id }, configuredMode(), request.signal) });
  } catch (error) {
    const { status, message } = describeError(error);
    return Response.json({ error: message }, { status });
  }
}
