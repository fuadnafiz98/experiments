import { optionSchema } from "../../../../lib/action-requests";
import { database } from "../../../../lib/db";
import { changeOption, schemaView } from "../../../../lib/index-schema";
import { readBody, requireAdministrator, respond } from "../../../../lib/route";

export const GET = (request: Request) => respond(() => { requireAdministrator(request); return schemaView(database()); });

export const POST = (request: Request) => respond(async () => {
  const viewer = requireAdministrator(request);
  return { operation: changeOption(database(), viewer.id, await readBody(request, optionSchema)).operation };
});
