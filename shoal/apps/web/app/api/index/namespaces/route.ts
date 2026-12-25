import { namespaceListSchema } from "../../../../lib/action-requests";
import { database } from "../../../../lib/db";
import { listNamespaces } from "../../../../lib/index-admin";
import { queryOf } from "../../../../lib/requests";
import { requireAdministrator, respond } from "../../../../lib/route";

export const GET = (request: Request) => respond(() => { requireAdministrator(request); return listNamespaces(database(), namespaceListSchema.parse(queryOf(request))); });
