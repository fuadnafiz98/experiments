import { database } from "../../../lib/db";
import { listMemory } from "../../../lib/memory";
import { memoryQuerySchema, queryOf } from "../../../lib/requests";
import { requireViewer, respond } from "../../../lib/route";
import { viewerFor } from "../../../lib/scoped";

export const GET = (request: Request) => respond(() => {
  const query = queryOf(request);
  return listMemory(database(), viewerFor(database(), requireViewer(query.viewer).id, request.signal), memoryQuerySchema.parse(query));
});
