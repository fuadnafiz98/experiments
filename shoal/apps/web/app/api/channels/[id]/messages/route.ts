import { after } from "next/server";
import { withState } from "../../../../../lib/changes";
import { database } from "../../../../../lib/db";
import { postMessage, readWithModel } from "../../../../../lib/post";
import { messagePageSchema, postMessageSchema, queryOf } from "../../../../../lib/requests";
import { readBody, requireChannel, requireViewer, respond } from "../../../../../lib/route";
import { channelMessages, channelMessagesAround } from "../../../../../lib/store";

type Context = { params: Promise<{ id: string }> };

export const GET = (request: Request, { params }: Context) => respond(async () => {
  const viewer = requireViewer(request);
  const { id } = await params;
  const { before, around, limit } = messagePageSchema.parse(queryOf(request));
  requireChannel(viewer.id, id, "channel");
  const page = around ? channelMessagesAround(database(), id, around, limit) : channelMessages(database(), id, before ?? null, limit);
  return { ...page, messages: withState(database(), page.messages) };
});

export const POST = (request: Request, { params }: Context) => respond(async () => {
  const viewer = requireViewer(request);
  const { id } = await params;
  const { text, threadId } = await readBody(request, postMessageSchema);
  requireChannel(viewer.id, id, "channel");
  const posted = await postMessage(database(), { channelId: id, authorId: viewer.id, text, threadId: threadId ?? null });
  after(() => readWithModel(database(), posted.message.id));
  return posted;
});
