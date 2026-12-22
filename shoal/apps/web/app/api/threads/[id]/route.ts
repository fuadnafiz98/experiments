import { database } from "../../../../lib/db";
import { queryOf } from "../../../../lib/requests";
import { requireChannel, RequestError, requireViewer, respond } from "../../../../lib/route";
import { thread } from "../../../../lib/store";

export const GET = (request: Request, { params }: { params: Promise<{ id: string }> }) => respond(async () => {
  const viewer = requireViewer(queryOf(request).viewer);
  const found = thread(database(), (await params).id);
  if (!found) throw new RequestError(404, "This thread does not exist or you cannot read it.");
  requireChannel(viewer.id, found.channelId, "thread");
  return found;
});
