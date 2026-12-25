/** Types of sign-in.mjs, for the scripts that are checked by TypeScript. */
import type { Person } from "../apps/web/lib/contract";

export interface SignedIn {
  viewer: Person;
  headers: { Cookie: string };
  /** For Playwright's `addCookies`. */
  cookie: { name: string; value: string; url: string; httpOnly: boolean; sameSite: "Lax" };
}

/** `person` is an id or a full name. */
export function signIn(base: string, person: string, passphrase?: string): Promise<SignedIn>;
