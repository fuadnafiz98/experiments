import { randomUUID } from "node:crypto";
import { Effect } from "effect";
import { exportJWK, generateKeyPair, importJWK, jwtVerify, SignJWT, type JWK } from "jose";

export const grantType = "urn:ietf:params:oauth:grant-type:jwt-bearer";
export const scopes = ["workspace:read", "workspace:write"] as const;
export type Scope = (typeof scopes)[number];
export type Identity = { id: string; name: string };
export type Audit = { action: string; detail: string; time: string };
export class Denied extends Error {}

export type AuthorityState = {
  policy(id: string): Scope[] | undefined;
  setPolicy(id: string, allowed: Scope[]): void;
  deletePolicy(id: string): void;
  claim(jti: string, expires: number, now: number): boolean;
};

function memoryAuthorityState(): AuthorityState {
  const policies = new Map<string, Scope[]>();
  const replay = new Map<string, number>();
  return {
    policy: id => policies.get(id),
    setPolicy: (id, allowed) => { policies.set(id, [...allowed]); },
    deletePolicy: id => { policies.delete(id); },
    claim(jti, expires, now) {
      for (const [id, expiry] of replay) if (expiry <= now) replay.delete(id);
      if (replay.has(jti)) return false;
      replay.set(jti, expires);
      return true;
    },
  };
}

export async function generateAuthorityKeys() {
  const [signer, tokens] = await Promise.all([
    generateKeyPair("ES256", { extractable: true }),
    generateKeyPair("ES256", { extractable: true }),
  ]);
  return { signer: await exportJWK(signer.privateKey), tokens: await exportJWK(tokens.privateKey), kid: randomUUID() };
}

export type AuthorityKeys = Awaited<ReturnType<typeof generateAuthorityKeys>>;

function publicPart(key: JWK): JWK {
  return { kty: key.kty, crv: key.crv, x: key.x, y: key.y };
}

export async function makeAuthority(origin: string, state = memoryAuthorityState(), keys?: AuthorityKeys) {
  const issuer = origin;
  const authorizationServer = origin + "/oauth";
  const tokenEndpoint = origin + "/oauth/token";
  const resource = origin + "/api/workspace";
  const signingKeys = keys ?? await generateAuthorityKeys();
  const publicKey = { ...publicPart(signingKeys.signer), alg: "ES256", use: "sig", kid: signingKeys.kid };
  const [grantSigner, grantVerifier, tokenSigner, tokenVerifier] = await Promise.all([
    importJWK(signingKeys.signer, "ES256"),
    importJWK(publicKey, "ES256"),
    importJWK(signingKeys.tokens, "ES256"),
    importJWK(publicPart(signingKeys.tokens), "ES256"),
  ]);

  async function issue(subject: Identity) {
    if (!state.policy(subject.id)) throw new Denied("Agent access is revoked");
    return new SignJWT({ name: subject.name, namespace: "coding-workspace", roles: ["coding-agent"] })
      .setProtectedHeader({ alg: "ES256", kid: publicKey.kid, typ: "JWT" })
      .setIssuer(issuer).setSubject(subject.id).setAudience([authorizationServer, tokenEndpoint])
      .setIssuedAt().setExpirationTime("60s").setJti(randomUUID()).sign(grantSigner);
  }

  async function exchange(form: URLSearchParams) {
    if (form.get("grant_type") !== grantType || form.getAll("resource").length !== 1 || form.get("resource") !== resource) {
      throw new Denied("Unsupported grant or resource");
    }
    const assertion = form.get("assertion");
    if (!assertion || assertion.length > 8192) throw new Denied("Missing or invalid assertion");
    const { payload, protectedHeader } = await jwtVerify(assertion, grantVerifier, {
      issuer, audience: [authorizationServer, tokenEndpoint], algorithms: ["ES256"],
      requiredClaims: ["sub", "exp", "iat", "jti"], maxTokenAge: "60s",
    }).catch(() => { throw new Denied("Invalid or expired assertion"); });
    const now = Math.floor(Date.now() / 1000);
    if (protectedHeader.kid !== publicKey.kid || !payload.jti || !payload.sub || !payload.exp || payload.exp > now + 60) {
      throw new Denied("Invalid assertion claims");
    }
    const allowed = state.policy(payload.sub);
    const requested = (form.get("scope") ?? "workspace:read").split(" ");
    if (requested.some(scope => !allowed?.includes(scope as Scope))) throw new Denied("Scope denied");
    if (!state.claim(payload.jti, payload.exp, now)) throw new Denied("Assertion already exchanged");
    const scope = [...new Set(requested)].join(" ");
    const access_token = await new SignJWT({ scope, workload_issuer: issuer, name: payload.name, namespace: payload.namespace, roles: payload.roles })
      .setProtectedHeader({ alg: "ES256", typ: "at+jwt" })
      .setIssuer(authorizationServer).setAudience(resource).setSubject(payload.sub)
      .setIssuedAt().setExpirationTime("120s").setJti(randomUUID()).sign(tokenSigner);
    return { access_token, token_type: "Bearer", expires_in: 120, scope };
  }

  return {
    issuer, authorizationServer, tokenEndpoint, resource,
    jwks: { keys: [publicKey] },
    register: (identity: Identity) => state.setPolicy(identity.id, [...scopes]),
    unregister: (id: string) => state.deletePolicy(id),
    update: (id: string, allowed: Scope[]) => state.setPolicy(id, allowed),
    allowed: (id: string) => [...(state.policy(id) ?? [])],
    issue, exchange,
    async verify(token: string, id: string, scope: Scope) {
      const { payload, protectedHeader } = await jwtVerify(token, tokenVerifier, {
        issuer: authorizationServer, audience: resource, algorithms: ["ES256"], requiredClaims: ["exp", "sub"],
      }).catch(() => { throw new Denied("Invalid access token"); });
      if (protectedHeader.typ !== "at+jwt" || payload.sub !== id || payload.workload_issuer !== issuer ||
          typeof payload.scope !== "string" || !payload.scope.split(" ").includes(scope) || !state.policy(id)?.includes(scope)) {
        throw new Denied("Resource access denied");
      }
    },
    authorize(identity: Identity, scope: Scope, audit: (action: string, detail: string) => void) {
      return Effect.tryPromise({
        try: async () => {
          try {
            const assertion = await issue(identity);
            audit("Grant signed", "ES256 · 60s lifetime");
            const token = await exchange(new URLSearchParams({ grant_type: grantType, assertion, resource, scope }));
            audit("Token exchanged", scope + " · 120s lifetime");
            await this.verify(token.access_token, identity.id, scope);
          } catch (error) {
            audit("Access denied", scope);
            throw error;
          }
        },
        catch: error => error instanceof Error ? error : new Denied("Authorization failed"),
      });
    },
  };
}

export type Authority = Awaited<ReturnType<typeof makeAuthority>>;
