/** Shared request handling for API routes: input checks, the viewer, and errors as JSON. */
import { APIConnectionError, APIError, APIUserAbortError } from "@turbopuffer/turbopuffer";
import { z } from "zod";
import type { Id, Person } from "./contract";
import { database } from "./db";
import { ModelsUnavailableError } from "./fallback-model";
import { reefUrl } from "./reef";
import { canRead, viewer } from "./store";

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

export async function readBody<T>(request: Request, schema: z.ZodType<T>): Promise<T> {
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

export function requireViewer(id: string | null | undefined): Person {
  const found = viewer(database(), id);
  if (!found) throw id ? new RequestError(404, "This person does not exist.") : new RequestError(503, "The app database is empty. Run npm run generate.");
  return found;
}

/** Answers "not found" for channels the viewer may not read, so their existence stays private. */
export function requireChannel(viewerId: Id, channelId: Id, what: string): void {
  if (!canRead(database(), viewerId, channelId)) throw new RequestError(404, `This ${what} does not exist or you cannot read it.`);
}
