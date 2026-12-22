import { database } from "../../../lib/db";
import { requireViewer, respond } from "../../../lib/route";
import { queryOf } from "../../../lib/requests";
import { channels, people } from "../../../lib/store";

export const GET = (request: Request) => respond(() => {
  const viewer = requireViewer(queryOf(request).viewer);
  return { viewer, people: people(database()), channels: channels(database(), viewer.id) };
});
