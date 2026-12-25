import type { SignInOptions } from "../../../lib/contract";
import { database } from "../../../lib/db";
import { hintWarm } from "../../../lib/index-admin";
import { signInSchema } from "../../../lib/requests";
import { readBody, refuseOtherSites, RequestError, respond } from "../../../lib/route";
import { createSession, endSession, everybodyUsesSamplePassphrase, forgetAttempts, mayAttempt, passphraseMatches, samplePassphrase, sessionCookie, sessionToken } from "../../../lib/session";
import { people, person } from "../../../lib/store";

export const dynamic = "force-dynamic";

/** What the sign-in page needs. The only route besides signing in that answers without a session. */
export const GET = () => respond((): SignInOptions => {
  const db = database();
  return { people: people(db).map(({ id, name }) => ({ id, name })), samplePassphrase: everybodyUsesSamplePassphrase(db) ? samplePassphrase : null };
});

export async function POST(request: Request): Promise<Response> {
  let token: string | null = null;
  const response = await respond(async () => {
    const { personId, passphrase } = await readBody(request, signInSchema);
    const db = database();
    const viewer = person(db, personId);
    if (viewer && !mayAttempt(personId)) throw new RequestError(429, "Too many attempts for this person. Try again in five minutes.");
    // One answer for every reason, so that it does not tell who has a passphrase.
    if (!viewer || !await passphraseMatches(db, personId, passphrase)) throw new RequestError(401, "This passphrase is not correct.");
    forgetAttempts(personId);
    token = createSession(db, personId);
    // Most people search soon after.
    void hintWarm(db);
    return { viewer };
  });
  if (token) response.headers.append("Set-Cookie", sessionCookie(request, token));
  return response;
}

export async function DELETE(request: Request): Promise<Response> {
  const response = await respond(() => {
    refuseOtherSites(request);
    endSession(database(), sessionToken(request.headers.get("cookie")));
    return { signedOut: true };
  });
  if (response.ok) response.headers.append("Set-Cookie", sessionCookie(request, null));
  return response;
}
