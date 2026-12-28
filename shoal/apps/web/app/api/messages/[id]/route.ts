import { after } from "next/server";
import { editSchema } from "../../../../lib/action-requests";
import { database } from "../../../../lib/db";
import { editMessage, readableMessage, readWithModel, removeMessage, shownMessage } from "../../../../lib/post";
import { readBody, refuseOtherSites, requireViewer, respond } from "../../../../lib/route";

type Context = { params: Promise<{ id: string }> };

export const GET = (request: Request, { params }: Context) => respond(async () => {
  const viewer = requireViewer(request);
  const { id } = readableMessage(database(), viewer.id, (await params).id);
  return { message: shownMessage(database(), id) };
});

export const PATCH = (request: Request, { params }: Context) => respond(async () => {
  const viewer = requireViewer(request);
  const edited = await editMessage(database(), viewer.id, (await params).id, await readBody(request, editSchema));
  after(() => readWithModel(database(), edited.message.id));
  return edited;
});

export const DELETE = (request: Request, { params }: Context) => respond(async () => {
  refuseOtherSites(request);
  return removeMessage(database(), requireViewer(request).id, (await params).id);
});
