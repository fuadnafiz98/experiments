import { database } from "../../../../lib/db";
import { rankedText } from "../../../../lib/query-syntax";
import { searchHelpSchema } from "../../../../lib/requests";
import { configuredRewriter } from "../../../../lib/rewrite";
import { readBody, requireViewer, respond } from "../../../../lib/route";
import { viewerFor } from "../../../../lib/scoped";
import { understand } from "../../../../lib/search-box";
import { searchHelp } from "../../../../lib/search-help";

export const POST = (request: Request) => respond(async () => {
  const viewer = viewerFor(database(), requireViewer(request).id, request.signal);
  const { rewrite = false, ...body } = await readBody(request, searchHelpSchema);
  // Help looks for meaning, so it takes the words out of the operators. Only a minus keeps its own.
  const { request: read } = understand(database(), viewer, body);
  return searchHelp(database(), viewer, { ...body, query: rankedText(read.query, read.conditions), conditions: read.conditions, channelIds: read.channelIds, authorIds: read.authorIds, from: read.from, to: read.to }, { rewriter: configuredRewriter(database(), viewer), rewrite });
});
