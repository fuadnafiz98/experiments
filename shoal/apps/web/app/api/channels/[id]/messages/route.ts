import { after } from "next/server";
import { database } from "../../../../../lib/db";
import { postMessage, readWithModel } from "../../../../../lib/post";
import { messagePageSchema, postMessageSchema, queryOf } from "../../../../../lib/requests";
import { readBody, requireChannel, requireViewer, respond } from "../../../../../lib/route";
import { channelMessages, channelMessagesAround } from "../../../../../lib/store";

type Context = { params: Promise<{ id: string }> };

export const GET = (request: Request, { params }: Context) => respond(async () => {
  const { id } = await params;
  const query = queryOf(request);
  const { before, around, limit } = messagePageSchema.parse(query);
  requireChannel(requireViewer(query.viewer).id, id, "channel");
  return around ? channelMessagesAround(database(), id, around, limit) : channelMessages(database(), id, before ?? null, limit);
});

export const POST = (request: Request, { params }: Context) => respond(async () => {
  const { id } = await params;
  const { authorId, text, threadId } = await readBody(request, postMessageSchema);
  requireChannel(requireViewer(authorId).id, id, "channel");
  const posted = await postMessage(database(), { channelId: id, authorId, text, threadId: threadId ?? null });
  after(() => readWithModel(database(), posted.message.id));
  return posted;
});
