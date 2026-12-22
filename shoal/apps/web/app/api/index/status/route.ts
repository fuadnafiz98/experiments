import { respond } from "../../../../lib/route";
import { indexStatus } from "../../../../lib/status";

export const dynamic = "force-dynamic";

export const GET = () => respond(indexStatus);
