import { configuredMode, runAgent } from "../../../lib/agent";
import { database } from "../../../lib/db";
import { agentSchema } from "../../../lib/requests";
import { readBody, requireViewer, respond } from "../../../lib/route";

export const POST = (request: Request) => respond(async () => {
  const viewer = requireViewer(request);
  const question = await readBody(request, agentSchema);
  return runAgent(database(), { ...question, viewerId: viewer.id }, configuredMode(), { signal: request.signal });
});
