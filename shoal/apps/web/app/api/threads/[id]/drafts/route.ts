import { database } from "../../../../../lib/db";
import { draftFromThread } from "../../../../../lib/drafts";
import { refuseOtherSites, requireViewer, respond } from "../../../../../lib/route";

export const POST = (request: Request, { params }: { params: Promise<{ id: string }> }) => respond(async () => {
  refuseOtherSites(request);
  return draftFromThread(database(), requireViewer(request).id, (await params).id);
});
