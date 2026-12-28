import { removalPreviewSchema, ruleOf } from "../../../../lib/action-requests";
import { previewRemoval } from "../../../../lib/channels";
import { database } from "../../../../lib/db";
import { readBody, requireViewer, respond } from "../../../../lib/route";

/** Counts what a removal would delete, and changes nothing. */
export const POST = (request: Request) => respond(async () => {
  const viewer = requireViewer(request);
  return previewRemoval(database(), viewer.id, ruleOf(await readBody(request, removalPreviewSchema), viewer.id));
});
