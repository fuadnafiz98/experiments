import { reactionSchema } from "../../../../../lib/action-requests";
import { database } from "../../../../../lib/db";
import { reactTo } from "../../../../../lib/post";
import { readBody, requireViewer, respond } from "../../../../../lib/route";

export const PUT = (request: Request, { params }: { params: Promise<{ id: string }> }) => respond(async () => {
  const viewer = requireViewer(request);
  const { name, on } = await readBody(request, reactionSchema);
  return reactTo(database(), viewer.id, (await params).id, name, on);
});
