import { replacementSchema } from "../../../../../lib/action-requests";
import { database } from "../../../../../lib/db";
import { replaceDecision } from "../../../../../lib/drafts";
import { readBody, requireViewer, respond } from "../../../../../lib/route";

export const POST = (request: Request, { params }: { params: Promise<{ id: string }> }) => respond(async () => {
  const viewer = requireViewer(request);
  return replaceDecision(database(), viewer.id, (await params).id, await readBody(request, replacementSchema));
});
