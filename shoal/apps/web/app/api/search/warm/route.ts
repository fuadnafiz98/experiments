import { database } from "../../../../lib/db";
import { hintWarm } from "../../../../lib/index-admin";
import { refuseOtherSites, requireViewer, respond } from "../../../../lib/route";

/** Somebody opened the search. Answers at once, whether or not Reef does anything about it. */
export const POST = (request: Request) => respond(() => {
  refuseOtherSites(request);
  requireViewer(request);
  void hintWarm(database());
  return {};
});
