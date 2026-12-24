import assert from "node:assert/strict";
import { globSync, mkdtempSync, readFileSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { unstable_doesMiddlewareMatch as reachesProxy } from "next/experimental/testing/server";
import { NextRequest } from "next/server";
import { config as proxyConfig, proxy } from "../proxy";
import { DELETE, GET, POST } from "../app/api/session/route";
import { database } from "./db";
import { createSession, forgetAttempts, mayAttempt, readOrCreateSecret, samplePassphrase, sessionCookie, sessionCookieName, sessionPerson, setPassphrase } from "./session";
import * as store from "./store";
import { type Company, generateCompany } from "../../../scripts/company/generate";
import { saveCompany } from "../../../scripts/company/save";
import { startFakeReef } from "./testing/fake-reef";

const folder = mkdtempSync(path.join(tmpdir(), "shoal-session-"));
process.env.SHOAL_DB = path.join(folder, "shoal.db");
delete process.env.SHOAL_SESSION_SECRET;

const company: Company = generateCompany(7, "small");
const administrator = company.people.find(person => person.isAdmin)!;
const secret = company.groundTruth.find(item => item.category === "private fact")!;
const outsider = company.people.find(person => person.id === secret.viewerId && !person.isAdmin) ?? company.people.find(person => !person.isAdmin)!;
const hidden = company.channels.find(channel => channel.kind === "private" && !channel.memberIds.includes(outsider.id) && !channel.memberIds.includes(administrator.id))!;
let fake: Awaited<ReturnType<typeof startFakeReef>>;

before(async () => {
  // Routes use the shared connection to this file.
  const db = database();
  db.exec("BEGIN");
  saveCompany(db, company);
  db.exec("COMMIT");
  await setPassphrase(db, administrator.id, "administrator passphrase");
  await setPassphrase(db, outsider.id, "outsider passphrase");
  fake = await startFakeReef({ rows: () => [] });
});
after(() => { fake.stop(); database().close(); rmSync(folder, { recursive: true }); });

const address = "http://127.0.0.1:3000";
const send = (body: unknown, headers: Record<string, string> = {}) => new Request(`${address}/api/session`, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
const cookieFor = (personId: string) => `other=1; ${sessionCookieName}=${createSession(database(), personId)}`;
const tokenOf = (response: Response) => response.headers.getSetCookie()[0]!.split(";")[0]!.slice(sessionCookieName.length + 1);

test("signing in sets a cookie that scripts of a page cannot read, and it names the person", async () => {
  const response = await POST(send({ personId: outsider.id, passphrase: "outsider passphrase" }));
  assert.equal(response.status, 200);
  assert.match(response.headers.getSetCookie()[0]!, /; Path=\/; HttpOnly; SameSite=Lax; Max-Age=\d+$/);
  assert.equal(sessionPerson(database(), tokenOf(response))?.id, outsider.id);
  assert.match(sessionCookie(new Request(address, { headers: { "x-forwarded-proto": "https" } }), "x"), /; Secure$/);
});

test("a wrong passphrase, an unknown person and one without a passphrase get the same answer", async () => {
  const nobody = company.people.find(person => person.id !== administrator.id && person.id !== outsider.id)!;
  const answers = [];
  for (const [personId, passphrase] of [[outsider.id, "wrong"], ["p9999", "wrong"], [nobody.id, "wrong"]]) {
    const response = await POST(send({ personId, passphrase }));
    assert.equal(response.headers.getSetCookie().length, 0);
    answers.push([response.status, await response.text()]);
  }
  assert.deepEqual(new Set(answers.map(answer => JSON.stringify(answer))).size, 1);
  assert.equal(answers[0]![0], 401);
  forgetAttempts(outsider.id);
});

test("attempts are limited per person, also when they come at the same time", async () => {
  const wrong = await Promise.all(Array.from({ length: 9 }, () => POST(send({ personId: outsider.id, passphrase: "wrong" }))));
  assert.deepEqual(wrong.map(response => response.status).sort(), [401, 401, 401, 401, 401, 429, 429, 429, 429]);
  assert.equal((await POST(send({ personId: outsider.id, passphrase: "outsider passphrase" }))).status, 429);
  assert.equal((await POST(send({ personId: administrator.id, passphrase: "administrator passphrase" }))).status, 200);
  assert.equal(mayAttempt(outsider.id, Date.now() + 6 * 60_000), true);
  forgetAttempts(outsider.id);
});

test("a changed, forged or expired token is worth nothing", () => {
  const db = database();
  const token = createSession(db, outsider.id);
  const [body, signature] = token.split(".") as [string, string];
  const payload = JSON.parse(Buffer.from(body, "base64url").toString());
  const forged = Buffer.from(JSON.stringify({ ...payload, person: administrator.id })).toString("base64url");
  for (const wrong of [null, "", ".", "x", outsider.id, `${body}.`, `${forged}.${signature}`, `${token}.x`, `${body}.${"A".repeat(signature.length)}`, `${Buffer.from("null").toString("base64url")}.${signature}`]) {
    assert.equal(sessionPerson(db, wrong), undefined, String(wrong));
  }
  assert.equal(sessionPerson(db, token)?.id, outsider.id);
  assert.equal(sessionPerson(db, token, Date.now() + 8 * 24 * 60 * 60_000), undefined);
});

test("signing out ends the session for copies of the cookie too, and a new passphrase ends all", async () => {
  const db = database();
  const [first, second] = [createSession(db, outsider.id), createSession(db, outsider.id)];
  const response = await DELETE(new Request(`${address}/api/session`, { method: "DELETE", headers: { Cookie: `${sessionCookieName}=${first}` } }));
  assert.match(response.headers.getSetCookie()[0]!, /Max-Age=0/);
  assert.equal(sessionPerson(db, first), undefined);
  assert.equal(sessionPerson(db, second)?.id, outsider.id);
  await setPassphrase(db, outsider.id, "another passphrase");
  assert.equal(sessionPerson(db, second), undefined);
});

test("the database and the secret file hold no passphrase, and only the owner can read the secret", () => {
  const stored = JSON.stringify(database().prepare("SELECT * FROM credentials").all());
  assert.ok(!stored.includes("passphrase"));
  const file = path.join(folder, "session-secret");
  assert.equal(statSync(file).mode & 0o777, 0o600);
  assert.equal(readOrCreateSecret(file), readFileSync(file, "utf8"));
});

test("the sign-in page learns names only", async () => {
  const options = await (await GET()).json();
  assert.deepEqual(Object.keys(options.people[0]).sort(), ["id", "name"]);
  assert.equal(options.samplePassphrase, null);
});

test("the sample passphrase is shown only while nobody has one of their own", async () => {
  const db = database();
  const shown = async () => (await (await GET()).json()).samplePassphrase;
  db.exec("BEGIN");
  try {
    for (const { id } of [administrator, outsider]) await setPassphrase(db, id, samplePassphrase, { sample: true });
    assert.equal(await shown(), samplePassphrase);
    await setPassphrase(db, outsider.id, "one of their own");
    assert.equal(await shown(), null);
    db.exec("DELETE FROM credentials");
    assert.equal(await shown(), null);
  } finally {
    db.exec("ROLLBACK");
  }
});

test("requests from other sites are refused, also when the browser sends only an origin", async () => {
  const statusWith = async (headers: Record<string, string>) => (await POST(send({ personId: administrator.id, passphrase: "administrator passphrase" }, headers))).status;
  const host = "chat.example:3000";
  const refused: Record<string, string>[] = [
    { "Sec-Fetch-Site": "cross-site" },
    { "Sec-Fetch-Site": "same-site", Host: host, Origin: `http://${host}` },
    { Host: host, Origin: "http://evil.example" },
    { Host: host, Origin: "http://chat.example:4000" },
    { Host: host, Origin: "null" },
    { Origin: "http://evil.example" },
  ];
  for (const headers of refused) assert.equal(await statusWith(headers), 403, JSON.stringify(headers));
  const accepted: Record<string, string>[] = [
    {},
    { Host: host, Origin: `http://${host}` },
    // A proxy in front changed the host, and says what it was.
    { Host: "127.0.0.1:3000", "X-Forwarded-Host": "chat.example", Origin: "https://chat.example" },
    { "Sec-Fetch-Site": "same-origin", Host: "127.0.0.1:3000", Origin: "https://chat.example" },
  ];
  for (const headers of accepted) assert.equal(await statusWith(headers), 200, JSON.stringify(headers));
  const signOut = await DELETE(new Request(`${address}/api/session`, { method: "DELETE", headers: { Host: host, Origin: "http://evil.example" } }));
  assert.equal(signOut.status, 403);
});

test("every page asks for a session, also when its address ends like a file name", () => {
  const asks = (url: string) => reachesProxy({ config: proxyConfig, nextConfig: {}, url });
  for (const page of ["/", "/c/c1", "/c/c1.txt", "/t/m1.json", "/search.html", "/c/favicon.ico", "/sign-in.txt"]) {
    assert.ok(asks(page), page);
    const answer = proxy(new NextRequest(`${address}${page}`));
    assert.equal(answer.status, 307, page);
    assert.equal(new URL(answer.headers.get("location")!).pathname, "/sign-in");
  }
  for (const other of ["/sign-in", "/sign-in?next=%2Fc%2Fc1", "/api/me", "/_next/static/chunks/a.js", "/favicon.ico"]) assert.ok(!asks(other), other);
  const signedIn = new NextRequest(`${address}/c/c1.txt`, { headers: { Cookie: cookieFor(outsider.id) } });
  assert.equal(proxy(signedIn).status, 200);
});

type Handler = (request: Request, context: { params: Promise<{ id: string }> }) => Promise<Response>;
const routes = globSync("**/route.ts", { cwd: path.join(import.meta.dirname, "../app/api") }).filter(file => file !== "session/route.ts");
const call = async (file: string, method: "GET" | "POST", { cookie, query = "", body = {}, id = hidden.id }: { cookie?: string; query?: string; body?: object; id?: string }) => {
  const handler = (await import(`../app/api/${file}`))[method] as Handler | undefined;
  if (!handler) return null;
  const request = new Request(`${address}/api/${path.dirname(file)}${query}`, { method, headers: cookie ? { Cookie: cookie } : {}, ...(method === "POST" ? { body: JSON.stringify(body) } : {}) });
  return handler(request, { params: Promise.resolve({ id }) });
};

test("every route answers 401 without a session, whoever the request names", async () => {
  assert.ok(routes.length >= 9, routes.join());
  let asked = 0;
  for (const file of routes) for (const method of ["GET", "POST"] as const) {
    for (const query of ["", `?viewer=${administrator.id}&viewerId=${administrator.id}`]) {
      const response = await call(file, method, { query, body: { viewerId: administrator.id, authorId: administrator.id, question: "x", text: "x", query: "x", scope: "messages", mode: "text", sort: "relevance" } });
      if (!response) continue;
      asked += 1;
      assert.equal(response.status, 401, `${method} ${file}`);
    }
  }
  assert.ok(asked >= 18);
});

test("a session cannot be overruled by a parameter or a body", async () => {
  const cookie = cookieFor(outsider.id);
  const member = hidden.memberIds[0]!;
  const me = await call("me/route.ts", "GET", { cookie, query: `?viewer=${administrator.id}` });
  const session = await me!.json();
  assert.equal(session.viewer.id, outsider.id);
  assert.equal(session.isAdministrator, false);
  assert.ok(!session.channels.some((channel: { id: string }) => channel.id === hidden.id));
  assert.equal((await call("channels/[id]/messages/route.ts", "GET", { cookie, query: `?viewer=${member}` }))!.status, 404);
  assert.equal((await call("channels/[id]/messages/route.ts", "POST", { cookie, body: { authorId: member, text: "hello" } }))!.status, 404);
  fake.queries.length = 0;
  await call("search/route.ts", "POST", { cookie, body: { viewerId: member, query: "pay", scope: "messages", mode: "text", sort: "relevance" } });
  const readable = store.readableChannelIds(database(), outsider.id);
  assert.ok(fake.queries.length > 0);
  for (const { query } of fake.queries) {
    const [field, , channels] = query.filters as [string, string, string | string[]];
    assert.ok(field === "channel_id" && [channels].flat().every(id => readable.includes(id)));
  }
});

test("the index status is for administrators", async () => {
  assert.equal((await call("index/status/route.ts", "GET", { cookie: cookieFor(outsider.id) }))!.status, 403);
  const response = await call("index/status/route.ts", "GET", { cookie: cookieFor(administrator.id) });
  assert.equal(response!.status, 200);
  // The outsider searched in an earlier test.
  assert.deepEqual((await response!.json()).recent, []);
});
