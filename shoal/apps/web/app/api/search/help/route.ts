import { database } from "../../../../lib/db";
import { searchHelpSchema } from "../../../../lib/requests";
import { configuredRewriter } from "../../../../lib/rewrite";
import { readBody, requireViewer, respond } from "../../../../lib/route";
import { viewerFor } from "../../../../lib/scoped";
import { searchHelp } from "../../../../lib/search-help";

export const POST = (request: Request) => respond(async () => {
  const viewer = viewerFor(database(), requireViewer(request).id, request.signal);
  const { rewrite = false, ...body } = await readBody(request, searchHelpSchema);
  return searchHelp(database(), viewer, body, { rewriter: configuredRewriter(database(), viewer), rewrite });
});
