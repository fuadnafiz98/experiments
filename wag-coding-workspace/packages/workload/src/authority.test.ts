import assert from "node:assert/strict";
import { test } from "node:test";
import { decodeJwt, jwtVerify, importJWK } from "jose";
import { generateAuthorityKeys, grantType, makeAuthority, type AuthorityState, type Scope } from "./index";

test("grants are signed, single-use, resource-bound and scoped", async () => {
  const authority = await makeAuthority("https://workspace.example");
  const agent = { id: "agent-1", name: "Coding Agent" };
  const other = { id: "agent-2", name: "Coding Agent" };
  authority.register(agent);
  authority.register(other);
  const assertion = await authority.issue(agent);
  const key = await importJWK(authority.jwks.keys[0]);
  const { payload } = await jwtVerify(assertion, key, {
    issuer: authority.issuer, audience: authority.tokenEndpoint,
  });
  assert.equal(payload.sub, agent.id);
  assert.equal(payload.exp! - payload.iat!, 60);
  const form = new URLSearchParams({ grant_type: grantType, assertion, resource: authority.resource });
  const invalid = new URLSearchParams(form);
  invalid.set("resource", "https://other.example/files");
  await assert.rejects(authority.exchange(invalid), /resource/);
  const token = await authority.exchange(form);
  assert.equal(token.expires_in, 120);
  assert.equal(decodeJwt(token.access_token).aud, authority.resource);
  assert.ok(!("refresh_token" in token));
  await assert.rejects(authority.exchange(form), /already exchanged/);
  await authority.verify(token.access_token, agent.id, "workspace:read");
  await assert.rejects(authority.verify(token.access_token, agent.id, "workspace:write"), /denied/);
  await assert.rejects(authority.verify(token.access_token, other.id, "workspace:read"), /denied/);
  authority.update(agent.id, []);
  await assert.rejects(authority.verify(token.access_token, agent.id, "workspace:read"), /denied/);
});

test("restoring issuer keys and state preserves token verification and replay protection", async () => {
  const policies = new Map<string, Scope[]>();
  const replay = new Set<string>();
  const state: AuthorityState = {
    policy: id => policies.get(id),
    setPolicy: (id, scopes) => { policies.set(id, scopes); },
    deletePolicy: id => { policies.delete(id); },
    claim: id => {
      if (replay.has(id)) return false;
      replay.add(id);
      return true;
    },
  };
  const keys = await generateAuthorityKeys();
  const origin = "https://workspace.example";
  const first = await makeAuthority(origin, state, keys);
  const agent = { id: "agent-1", name: "Coding Agent" };
  first.register(agent);
  const form = new URLSearchParams({ grant_type: grantType, assertion: await first.issue(agent), resource: first.resource });
  const token = await first.exchange(form);

  const restored = await makeAuthority(origin, state, keys);
  assert.deepEqual(restored.jwks, first.jwks);
  assert.ok(!("d" in restored.jwks.keys[0]));
  await restored.verify(token.access_token, agent.id, "workspace:read");
  await assert.rejects(restored.exchange(form), /already exchanged/);
});
