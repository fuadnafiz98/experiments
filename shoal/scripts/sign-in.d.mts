import type { Person } from "../apps/web/lib/contract";

export interface SignedIn {
  viewer: Person;
  headers: { Cookie: string };
  cookie: { name: string; value: string; url: string; httpOnly: boolean; sameSite: "Lax" };
}

/** Signs a person in to a running Shoal. `person` is an id or a full name. */
export function signIn(base: string, person: string, passphrase?: string): Promise<SignedIn>;
