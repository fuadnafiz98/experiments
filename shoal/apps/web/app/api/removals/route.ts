import { removalSchema, ruleOf } from "../../../lib/action-requests";
import { applyRemoval } from "../../../lib/channels";
import { database } from "../../../lib/db";
import { readBody, requireViewer, respond } from "../../../lib/route";

export const POST = (request: Request) => respond(async () => {
  const viewer = requireViewer(request);
  const { rule, messages } = await readBody(request, removalSchema);
  return applyRemoval(database(), viewer.id, ruleOf(rule, viewer.id), messages);
});
