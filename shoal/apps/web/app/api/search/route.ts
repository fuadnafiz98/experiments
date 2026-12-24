import { database } from "../../../lib/db";
import { searchSchema } from "../../../lib/requests";
import { readBody, requireViewer, respond } from "../../../lib/route";
import { viewerFor } from "../../../lib/scoped";
import { search } from "../../../lib/search";

export const POST = (request: Request) => respond(async () => {
  const viewer = requireViewer(request);
  const body = await readBody(request, searchSchema);
  return search(database(), viewerFor(database(), viewer.id, request.signal), body, { facets: body.facets !== false, correct: true, wordsInstead: true });
});
