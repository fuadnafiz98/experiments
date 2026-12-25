import { database } from "../../../lib/db";
import { listMemory } from "../../../lib/memory";
import { memoryQuerySchema, queryOf } from "../../../lib/requests";
import { requireViewer, respond } from "../../../lib/route";
import { viewerFor } from "../../../lib/scoped";

export const GET = (request: Request) => respond(() => {
  const viewer = viewerFor(database(), requireViewer(request).id, request.signal);
  return listMemory(database(), viewer, memoryQuerySchema.parse(queryOf(request)));
});
