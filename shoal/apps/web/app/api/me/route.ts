import type { Session } from "../../../lib/contract";
import { database } from "../../../lib/db";
import { modelConfig } from "../../../lib/model";
import { embedsPrivateText, sendsPrivateText } from "../../../lib/providers";
import { requireViewer, respond } from "../../../lib/route";
import { channels, isAdministrator, people } from "../../../lib/store";

export const GET = (request: Request) => respond((): Session => {
  const viewer = requireViewer(request);
  const db = database();
  const { mode } = modelConfig();
  return {
    viewer, people: people(db), channels: channels(db, viewer.id), isAdministrator: isAdministrator(db, viewer.id), mode,
    agentReadsPrivate: mode === "demo" || sendsPrivateText(), comparesPrivateMeaning: embedsPrivateText(),
  };
});
