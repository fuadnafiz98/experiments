/** Shared request handling for API routes: input checks, the person of the session, and errors as JSON. */
import { APIConnectionError, APIError, APIUserAbortError } from "@turbopuffer/turbopuffer";
import { z } from "zod";
import type { Id, Person } from "./contract";
import { database } from "./db";
import { ModelsUnavailableError } from "./fallback-model";
import { reefUrl } from "./reef";
import { sessionPerson, sessionToken } from "./session";
import { canRead, isAdministrator } from "./store";

export class RequestError extends Error {
  constructor(readonly status: number, message: string) {
    super(message);
  }
}

export async function respond(work: () => unknown): Promise<Response> {
  try {
    return Response.json(await work());
  } catch (error) {
    // The browser left before the answer was ready, so nobody reads this one.
    if (error instanceof APIUserAbortError) return new Response(null, { status: 499 });
    const { status, message } = describeError(error);
    if (status >= 500) console.error(error);
    return Response.json({ error: message }, { status });
  }
}

export function describeError(error: unknown): { status: number; message: string } {
  if (error instanceof RequestError) return { status: error.status, message: error.message };
  if (error instanceof ModelsUnavailableError) return { status: 503, message: error.message };
  if (error instanceof z.ZodError) return { status: 400, message: error.issues.map(describeIssue).join("; ") };
  if (error instanceof APIConnectionError) return { status: 502, message: `Reef does not answer at ${reefUrl()}. Start it and try again.` };
  if (error instanceof APIError) {
    if (error.status === 401 || error.status === 403) return { status: 502, message: "Reef rejected the API key. Check REEF_API_KEY." };
    if (error.status === 404) return { status: 503, message: "The search index is missing. Run npm run index." };
    if (error.status === 429) return { status: 503, message: "Reef is busy. Try again in a moment." };
    if (error.status === 503) return { status: 504, message: "The search took too long. Try fewer or rarer words." };
    if (error.status === 502 && error.message.includes("Model request failed")) return { status: 502, message: "The embedding model does not answer. Search for the exact words instead, or try again later." };
    return { status: 502, message: `Reef could not run the request (status ${error.status}).` };
  }
  return { status: 500, message: "Something went wrong on the server." };
}

/** Full sentences stand alone, everything else needs the name of the field. */
const describeIssue = ({ path, message }: { path: PropertyKey[]; message: string }) => message.endsWith(".") || !path.length ? message : `${path.join(".")}: ${message}`;

/**
 * Browsers say where a request comes from. A page of another site must not act for the person who is signed in here. Older browsers,
 * and all of them without HTTPS, send only the origin. A request with neither is not from a page.
 */
export function refuseOtherSites({ headers }: Request): void {
  const from = headers.get("sec-fetch-site");
  if (from ? from !== "same-origin" && from !== "none" : !isOwnOrigin(headers)) throw new RequestError(403, "Requests from other sites are not allowed.");
}

function isOwnOrigin(headers: Headers): boolean {
  const origin = headers.get("origin");
  if (origin === null) return true;
  // A page cannot set the second header, a proxy in front that changes the host does.
  const hosts = [headers.get("host"), headers.get("x-forwarded-host")?.split(",")[0]?.trim()];
  return URL.canParse(origin) && hosts.includes(new URL(origin).host);
}

export async function readBody<T>(request: Request, schema: z.ZodType<T>): Promise<T> {
  refuseOtherSites(request);
  const text = await request.text();
  if (text.length > 200_000) throw new RequestError(413, "The request is too large.");
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    throw new RequestError(400, "The request body is not valid JSON.");
  }
  return schema.parse(body);
}

/** The person who is signed in. The session cookie is the only thing that decides this, nothing else in a request does. */
export function requireViewer(request: Request): Person {
  const found = sessionPerson(database(), sessionToken(request.headers.get("cookie")));
  if (!found) throw new RequestError(401, "Sign in first.");
  return found;
}

export function requireAdministrator(request: Request): Person {
  const viewer = requireViewer(request);
  if (!isAdministrator(database(), viewer.id)) throw new RequestError(403, "Only administrators can see this page.");
  return viewer;
}

/** Answers "not found" for channels the viewer may not read, so their existence stays private. */
export function requireChannel(viewerId: Id, channelId: Id, what: string): void {
  if (!canRead(database(), viewerId, channelId)) throw new RequestError(404, `This ${what} does not exist or you cannot read it.`);
}
