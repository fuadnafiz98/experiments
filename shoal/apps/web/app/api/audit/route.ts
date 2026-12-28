import { auditEntries } from "../../../lib/audit";
import { database } from "../../../lib/db";
import { requireAdministrator, respond } from "../../../lib/route";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => respond(() => ({ entries: auditEntries(database(), requireAdministrator(request).id) }));
