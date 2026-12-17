import { afterEach, describe, expect, test, vi } from "vitest";
import { accessToken, verifyAccessToken } from "../worker/access.ts";

const team = "acme.cloudflareaccess.com";
const aud = "aud-tag";
const pair = await crypto.subtle.generateKey(
  { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
  true,
  ["sign", "verify"],
);
const jwk = { ...(await crypto.subtle.exportKey("jwk", pair.publicKey)), kid: "key-1" };

const b64 = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const part = (value: unknown) => b64(new TextEncoder().encode(JSON.stringify(value)));

async function sign(payload: Record<string, unknown>, kid = "key-1") {
  const unsigned = `${part({ alg: "RS256", kid })}.${part(payload)}`;
  const signature = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", pair.privateKey, new TextEncoder().encode(unsigned));
  return `${unsigned}.${b64(new Uint8Array(signature))}`;
}

const now = Math.floor(Date.now() / 1000);
const claims = { iss: `https://${team}`, aud: [aud], exp: now + 600, email: "Maya@Acme.com", sub: "user-1" };

describe("Cloudflare Access token verification", () => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ keys: [jwk] })));
  afterEach(() => vi.clearAllMocks());

  test("accepts a valid token and lower-cases the email", async () => {
    expect(await verifyAccessToken(await sign(claims), team, aud)).toEqual({ email: "maya@acme.com", sub: "user-1" });
  });

  test.each([
    ["another audience", { ...claims, aud: ["other"] }],
    ["another issuer", { ...claims, iss: "https://evil.example" }],
    ["an expired token", { ...claims, exp: now - 1 }],
    ["no email", { ...claims, email: undefined }],
  ])("rejects %s", async (_name, payload) => {
    expect(await verifyAccessToken(await sign(payload), team, aud)).toBeNull();
  });

  test("rejects a tampered payload", async () => {
    const [header, , signature] = (await sign(claims)).split(".");
    const forged = `${header}.${part({ ...claims, email: "admin@acme.com" })}.${signature}`;
    expect(await verifyAccessToken(forged, team, aud)).toBeNull();
  });

  test("rejects an unknown key id", async () => {
    expect(await verifyAccessToken(await sign(claims, "other-key"), team, aud)).toBeNull();
  });

  test("reads the token from the header or the cookie", () => {
    expect(accessToken(new Request("https://x", { headers: { "cf-access-jwt-assertion": "a.b.c" } }))).toBe("a.b.c");
    expect(accessToken(new Request("https://x", { headers: { cookie: "x=1; CF_Authorization=d.e.f" } }))).toBe("d.e.f");
    expect(accessToken(new Request("https://x"))).toBeNull();
  });
});
