import { configuredMode, runAgent } from "../../../lib/agent";
import { database } from "../../../lib/db";
import { agentSchema } from "../../../lib/requests";
import { readBody, requireViewer, respond } from "../../../lib/route";

export const POST = (request: Request) => respond(async () => {
  const body = await readBody(request, agentSchema);
  requireViewer(body.viewerId);
  return runAgent(database(), body, configuredMode(), { signal: request.signal });
});
