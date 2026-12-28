import { database } from "../../../lib/db";
import { listDrafts } from "../../../lib/drafts";
import { requireViewer, respond } from "../../../lib/route";

export const GET = (request: Request) => respond(() => listDrafts(database(), requireViewer(request).id));
