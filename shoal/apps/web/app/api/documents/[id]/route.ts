import { database } from "../../../../lib/db";
import { requireChannel, RequestError, requireViewer, respond } from "../../../../lib/route";
import { sharedDocument } from "../../../../lib/store";

export const GET = (request: Request, { params }: { params: Promise<{ id: string }> }) => respond(async () => {
  const viewer = requireViewer(request);
  const found = sharedDocument(database(), (await params).id);
  if (!found) throw new RequestError(404, "This document does not exist or you cannot read it.");
  requireChannel(viewer.id, found.channelId, "document");
  return found;
});
