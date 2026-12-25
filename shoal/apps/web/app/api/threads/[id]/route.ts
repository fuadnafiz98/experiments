import { threadChangeSchema } from "../../../../lib/action-requests";
import { withState } from "../../../../lib/changes";
import { database } from "../../../../lib/db";
import { markThread, moveThreadTo } from "../../../../lib/post";
import { readBody, requireChannel, RequestError, requireViewer, respond } from "../../../../lib/route";
import { thread } from "../../../../lib/store";

type Context = { params: Promise<{ id: string }> };

export const GET = (request: Request, { params }: Context) => respond(async () => {
  const viewer = requireViewer(request);
  const found = thread(database(), (await params).id);
  if (!found) throw new RequestError(404, "This thread does not exist or you cannot read it.");
  requireChannel(viewer.id, found.channelId, "thread");
  const [root, ...replies] = withState(database(), [found.root, ...found.replies]);
  return { ...found, root, replies };
});

export const PATCH = (request: Request, { params }: Context) => respond(async () => {
  const viewer = requireViewer(request);
  const { id } = await params;
  const change = await readBody(request, threadChangeSchema);
  return "status" in change ? markThread(database(), viewer.id, id, change.status) : moveThreadTo(database(), viewer.id, id, change.channelId);
});
