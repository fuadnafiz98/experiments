import { pinnedMessages, withState } from "../../../../../lib/changes";
import { database } from "../../../../../lib/db";
import { requireChannel, requireViewer, respond } from "../../../../../lib/route";

export const GET = (request: Request, { params }: { params: Promise<{ id: string }> }) => respond(async () => {
  const viewer = requireViewer(request);
  const { id } = await params;
  requireChannel(viewer.id, id, "channel");
  return { messages: withState(database(), pinnedMessages(database(), id)) };
});
