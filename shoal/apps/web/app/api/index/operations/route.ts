import { operationSchema } from "../../../../lib/action-requests";
import { database } from "../../../../lib/db";
import { startWork } from "../../../../lib/index-admin";
import { operations } from "../../../../lib/operations";
import { retryFailed } from "../../../../lib/queue";
import { readBody, requireAdministrator, respond } from "../../../../lib/route";

export const dynamic = "force-dynamic";

export const GET = (request: Request) => respond(() => { requireAdministrator(request); return { operations: operations(database()) }; });

/** Starts an index operation and answers at once. The list of operations shows its progress. */
export const POST = (request: Request) => respond(async () => {
  const viewer = requireAdministrator(request);
  const { kind } = await readBody(request, operationSchema);
  if (kind !== "retry") return { operation: startWork(database(), viewer.id, kind).operation };
  retryFailed(database());
  return { operation: null };
});
