/**
 * Who is signed in. A session is a signed token in an HttpOnly cookie. It names the person, and is valid until it expires, the person
 * signs out or their passphrase changes. The app database keeps salted hashes of passphrases and nothing else about them.
 */
import { createHmac, randomBytes, randomUUID, scrypt, timingSafeEqual } from "node:crypto";
import { linkSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { DatabaseSync } from "node:sqlite";
import { promisify } from "node:util";
import type { Id, Person } from "./contract";
import { databasePath } from "./db";
import { person } from "./store";

export const sessionCookieName = "shoal_session";
/** The passphrase of everybody in the generated company. `npm run generate` sets it. */
export const samplePassphrase = "shoal-sample";

const sessionSeconds = 7 * 24 * 60 * 60;
const secretLength = 32;

let storedSecret: string | undefined;

/** The key that signs sessions: SHOAL_SESSION_SECRET, or a random one in a file next to the app database. */
function signingKey(): string {
  const configured = process.env.SHOAL_SESSION_SECRET?.trim();
  if (configured) {
    if (configured.length < secretLength) throw new Error(`SHOAL_SESSION_SECRET needs at least ${secretLength} characters.`);
    return configured;
  }
  return storedSecret ??= readOrCreateSecret(path.join(path.dirname(databasePath()), "session-secret"));
}

export function readOrCreateSecret(file: string): string {
  const read = () => {
    const secret = readFileSync(file, "utf8").trim();
    if (secret.length < secretLength) throw new Error(`${file} does not hold a session secret. Delete it to create a new one.`);
    return secret;
  };
  try {
    return read();
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
  }
  mkdirSync(path.dirname(file), { recursive: true });
  const draft = `${file}.${randomUUID()}`;
  writeFileSync(draft, randomBytes(32).toString("base64url"), { mode: 0o600 });
  try {
    // Linking fails if another process was faster, and never shows a half-written file. Both then use the same secret.
    linkSync(draft, file);
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code !== "EEXIST") throw error;
  } finally {
    rmSync(draft);
  }
  return read();
}

interface Credential { salt: string; hash: string }
interface Payload { person: Id; id: string; expires: number }

const credentialOf = (db: DatabaseSync, personId: Id) => db.prepare("SELECT salt, hash FROM credentials WHERE person_id = ?").get(personId) as Credential | undefined;

const derive = promisify<string, string, number, Buffer>(scrypt);
const hashOf = async (passphrase: string, salt: string) => (await derive(passphrase.normalize("NFKC"), salt, 32)).toString("base64url");

/** Setting a passphrase also ends the person's sessions. */
export async function setPassphrase(db: DatabaseSync, personId: Id, passphrase: string, { sample } = { sample: false }): Promise<void> {
  const salt = randomBytes(16).toString("base64url");
  db.prepare("INSERT OR REPLACE INTO credentials (person_id, salt, hash, is_sample) VALUES (?, ?, ?, ?)").run(personId, salt, await hashOf(passphrase, salt), Number(sample));
}

/** Whether everybody who can sign in does it with the sample passphrase. Once one person has their own, real people may use this Shoal. */
export const everybodyUsesSamplePassphrase = (db: DatabaseSync): boolean => (db.prepare("SELECT MIN(is_sample) AS sample FROM credentials").get() as { sample: number | null }).sample === 1;

export async function passphraseMatches(db: DatabaseSync, personId: Id, passphrase: string): Promise<boolean> {
  const known = credentialOf(db, personId);
  // The work is done in either case, so that the time does not tell who has a passphrase.
  const hash = await hashOf(passphrase, known?.salt ?? "nobody");
  return known !== undefined && equal(hash, known.hash);
}

function equal(a: string, b: string): boolean {
  const [left, right] = [Buffer.from(a), Buffer.from(b)];
  return left.length === right.length && timingSafeEqual(left, right);
}

/** The person's hash is part of what is signed, so a new passphrase ends all sessions that began with the old one. */
const signature = (body: string, { salt, hash }: Credential) => createHmac("sha256", signingKey()).update([body, salt, hash].join("\n")).digest("base64url");

export function createSession(db: DatabaseSync, personId: Id, now = Date.now()): string {
  const credential = credentialOf(db, personId);
  if (!credential) throw new Error("A person without a passphrase cannot have a session.");
  const body = Buffer.from(JSON.stringify({ person: personId, id: randomUUID(), expires: now + sessionSeconds * 1_000 } satisfies Payload)).toString("base64url");
  return `${body}.${signature(body, credential)}`;
}

function readSession(db: DatabaseSync, token: string | null, now: number): Payload | null {
  const [body, signed, ...rest] = token?.split(".") ?? [];
  if (!body || !signed || rest.length) return null;
  let payload: Partial<Payload> | null;
  try {
    payload = JSON.parse(Buffer.from(body, "base64url").toString("utf8")) as Partial<Payload> | null;
  } catch {
    return null;
  }
  const { person: personId, id, expires } = payload ?? {};
  if (typeof personId !== "string" || typeof id !== "string" || typeof expires !== "number") return null;
  const credential = credentialOf(db, personId);
  if (!credential || !equal(signed, signature(body, credential)) || expires <= now) return null;
  return db.prepare("SELECT 1 FROM ended_sessions WHERE id = ?").get(id) ? null : { person: personId, id, expires };
}

export function sessionPerson(db: DatabaseSync, token: string | null, now = Date.now()): Person | undefined {
  const session = readSession(db, token, now);
  return session ? person(db, session.person) : undefined;
}

/** A copy of the cookie is worthless afterwards. */
export function endSession(db: DatabaseSync, token: string | null, now = Date.now()): void {
  const session = readSession(db, token, now);
  if (!session) return;
  db.prepare("DELETE FROM ended_sessions WHERE expires <= ?").run(now);
  db.prepare("INSERT OR IGNORE INTO ended_sessions (id, expires) VALUES (?, ?)").run(session.id, session.expires);
}

export const sessionToken = (cookies: string | null): string | null =>
  cookies?.split(";").map(part => part.trim()).find(part => part.startsWith(`${sessionCookieName}=`))?.slice(sessionCookieName.length + 1) ?? null;

/** The Set-Cookie header for a session, or for none. Over HTTPS, also behind a proxy, the browser never sends it in the clear. */
export function sessionCookie(request: Request, token: string | null): string {
  const secure = new URL(request.url).protocol === "https:" || request.headers.get("x-forwarded-proto")?.split(",")[0]?.trim() === "https";
  return [`${sessionCookieName}=${token ?? ""}`, "Path=/", "HttpOnly", "SameSite=Lax", `Max-Age=${token ? sessionSeconds : 0}`, ...(secure ? ["Secure"] : [])].join("; ");
}

/** Failed attempts per person. They are kept in memory, so they start over with the server. */
const mostAttempts = 5;
const attemptWindowMs = 5 * 60_000;
const attempts = new Map<Id, { count: number; until: number }>();

/** Counts an attempt before the passphrase is checked, so that attempts at the same time count too. False when there were too many. */
export function mayAttempt(personId: Id, now = Date.now()): boolean {
  const known = attempts.get(personId);
  const current = known && known.until > now ? known : { count: 0, until: now + attemptWindowMs };
  if (current.count >= mostAttempts) return false;
  attempts.set(personId, { ...current, count: current.count + 1 });
  return true;
}

export const forgetAttempts = (personId: Id): void => { attempts.delete(personId); };
