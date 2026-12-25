/** Sends people without a session to the sign-in page. It only saves them an empty page: every API route checks the session itself. */
import { type NextRequest, NextResponse } from "next/server";
import { database } from "./lib/db";
import { sessionCookieName, sessionPerson } from "./lib/session";

export function proxy(request: NextRequest): NextResponse {
  // Pages with sample data ask no server.
  if (process.env.NEXT_PUBLIC_SHOAL_FIXTURES === "1") return NextResponse.next();
  if (sessionPerson(database(), request.cookies.get(sessionCookieName)?.value ?? null)) return NextResponse.next();
  const address = new URL("/sign-in", request.url);
  const { pathname, search } = request.nextUrl;
  if (pathname !== "/") address.searchParams.set("next", pathname + search);
  return NextResponse.redirect(address);
}

/** Everything but the API, the sign-in page, files of the framework, and the icon that browsers ask for by themselves. */
export const config = { matcher: ["/((?!api/|_next/|sign-in$|favicon\\.ico$).*)"] };
