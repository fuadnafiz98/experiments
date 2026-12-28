import { explainSchema } from "../../../../lib/action-requests";
import { database } from "../../../../lib/db";
import { explainSearch } from "../../../../lib/index-admin";
import { readBody, requireAdministrator, respond } from "../../../../lib/route";

export const POST = (request: Request) => respond(async () => {
  const viewer = requireAdministrator(request);
  return explainSearch(database(), viewer.id, await readBody(request, explainSchema));
});
