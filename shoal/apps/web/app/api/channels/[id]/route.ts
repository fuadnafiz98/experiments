import { channelChangeSchema } from "../../../../lib/action-requests";
import { database } from "../../../../lib/db";
import { changeChannel } from "../../../../lib/channels";
import { readBody, requireViewer, respond } from "../../../../lib/route";

export const PATCH = (request: Request, { params }: { params: Promise<{ id: string }> }) => respond(async () => {
  const viewer = requireViewer(request);
  return changeChannel(database(), viewer.id, (await params).id, await readBody(request, channelChangeSchema));
});
