/**
 * Verifies a Cloudflare Access application token (RS256) with WebCrypto:
 * signature against the team's published keys, issuer, audience and expiry.
 * https://developers.cloudflare.com/cloudflare-one/identity/authorization-cookie/validating-json/
 */

// Derived from crypto.subtle so this file type-checks with Workers types (the Worker) and Node types (the tests).
type VerifyKey = Awaited<ReturnType<typeof crypto.subtle.importKey>>;
/** The RSA public key fields Access publishes; structurally a JsonWebKey in both type libraries. */
interface PublicJwk {
  kty: string;
  kid?: string;
  alg?: string;
  n?: string;
  e?: string;
}

interface AccessKeys {
  keys: Map<string, VerifyKey>;
  fetchedAt: number;
}

const KEY_TTL_MS = 10 * 60 * 1000;
const keyCache = new Map<string, AccessKeys>();

const decoder = new TextDecoder();

function base64UrlBytes(value: string): Uint8Array<ArrayBuffer> {
  const base64 = value.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(value.length / 4) * 4, "=");
  const binary = atob(base64);
  const bytes = new Uint8Array(new ArrayBuffer(binary.length));
  for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
  return bytes;
}

function decodePart<T>(value: string): T | null {
  try {
    return JSON.parse(decoder.decode(base64UrlBytes(value))) as T;
  } catch {
    return null;
  }
}

async function loadKeys(teamDomain: string, force = false): Promise<Map<string, VerifyKey>> {
  const cached = keyCache.get(teamDomain);
  if (cached && !force && Date.now() - cached.fetchedAt < KEY_TTL_MS) return cached.keys;
  const response = await fetch(`https://${teamDomain}/cdn-cgi/access/certs`);
  if (!response.ok) throw new Error(`Access keys answered ${response.status}`);
  const body = (await response.json()) as { keys?: PublicJwk[] };
  const keys = new Map<string, VerifyKey>();
  for (const jwk of body.keys ?? []) {
    if (!jwk.kid || jwk.kty !== "RSA") continue;
    keys.set(
      jwk.kid,
      await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]),
    );
  }
  keyCache.set(teamDomain, { keys, fetchedAt: Date.now() });
  return keys;
}

export interface AccessIdentity {
  email: string;
  sub: string;
}

export function accessToken(request: Request): string | null {
  const header = request.headers.get("cf-access-jwt-assertion");
  if (header) return header;
  const cookie = request.headers.get("cookie") ?? "";
  const match = /(?:^|;\s*)CF_Authorization=([^;]+)/.exec(cookie);
  return match?.[1] ?? null;
}

export async function verifyAccessToken(
  token: string,
  teamDomain: string,
  audience: string,
): Promise<AccessIdentity | null> {
  const [headerPart, payloadPart, signaturePart] = token.split(".");
  if (!headerPart || !payloadPart || !signaturePart) return null;
  const header = decodePart<{ alg?: string; kid?: string }>(headerPart);
  const payload = decodePart<{ iss?: string; aud?: string | string[]; exp?: number; nbf?: number; email?: string; sub?: string }>(payloadPart);
  if (!header || !payload || header.alg !== "RS256" || !header.kid) return null;

  let key = (await loadKeys(teamDomain)).get(header.kid);
  if (!key) key = (await loadKeys(teamDomain, true)).get(header.kid);
  if (!key) return null;

  const valid = await crypto.subtle.verify(
    "RSASSA-PKCS1-v1_5",
    key,
    base64UrlBytes(signaturePart),
    new TextEncoder().encode(`${headerPart}.${payloadPart}`),
  );
  if (!valid) return null;

  const nowSeconds = Math.floor(Date.now() / 1000);
  const audiences = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
  if (payload.iss !== `https://${teamDomain}`) return null;
  if (!audiences.includes(audience)) return null;
  if (typeof payload.exp !== "number" || payload.exp <= nowSeconds) return null;
  if (typeof payload.nbf === "number" && payload.nbf > nowSeconds + 60) return null;
  if (!payload.email || !payload.sub) return null;
  return { email: payload.email.toLowerCase(), sub: payload.sub };
}
