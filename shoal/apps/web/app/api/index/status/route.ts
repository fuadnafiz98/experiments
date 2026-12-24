import { requireAdministrator, respond } from "../../../../lib/route";
import { indexStatus } from "../../../../lib/status";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => respond(() => indexStatus(requireAdministrator(request).id));
