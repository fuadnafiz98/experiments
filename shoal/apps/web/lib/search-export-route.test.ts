/** The export route as the browser meets it: the session decides the person, and the server log stays quiet. */
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { POST } from "../app/api/search/export/route";
import { generateCompany } from "../../../scripts/company/generate";
import { saveCompany } from "../../../scripts/company/save";
import { database } from "./db";
import { createSession, sessionCookieName, setPassphrase } from "./session";
import { startFakeReef } from "./testing/fake-reef";

const folder = mkdtempSync(path.join(tmpdir(), "shoal-export-"));
process.env.SHOAL_DB = path.join(folder, "shoal.db");
const company = generateCompany(7, "small");
const channel = company.channels.find(({ kind }) => kind === "private")!;
const outsider = company.people.find(({ id }) => !channel.memberIds.includes(id))!;
const member = company.people.find(({ id }) => channel.memberIds.includes(id))!;
const hidden = company.messages.find(({ channelId }) => channelId === channel.id)!;
let fake: Awaited<ReturnType<typeof startFakeReef>>;

before(async () => {
  const db = database();
  db.exec("BEGIN");
  saveCompany(db, company);
  db.exec("COMMIT");
  for (const { id } of [outsider, member]) await setPassphrase(db, id, "a passphrase of the test");
  // A hostile index: it returns the private message to everybody.
  fake = await startFakeReef({ rows: ({ namespace }) => namespace.endsWith(hidden.ts.slice(0, 4)) ? [{ id: hidden.id, $dist: 1 }] : [] });
});
after(() => { fake.stop(); database().close(); rmSync(folder, { recursive: true }); });

const send = (person: { id: string } | null, change: object = {}) => POST(new Request("http://127.0.0.1:3000/api/search/export", {
  method: "POST", headers: { "Content-Type": "application/json", ...(person ? { Cookie: `${sessionCookieName}=${createSession(database(), person.id)}` } : {}) },
  body: JSON.stringify({ query: "", scope: "messages", mode: "hybrid", sort: "newest", format: "json", ...change }),
}));

test("an export is a file for the person of the session, without an error in the log", async (context) => {
  const log = context.mock.method(console, "error", () => {});
  const response = await send(member);
  assert.equal(response.status, 200);
  assert.match(response.headers.get("content-disposition")!, /^attachment; filename="shoal-search-[\d-]+\.json"$/);
  assert.equal(response.headers.get("x-shoal-rows"), "1");
  assert.ok((await response.text()).includes(hidden.id));
  const other = await send(outsider, { viewerId: member.id, personId: member.id });
  assert.ok(!(await other.text()).includes(hidden.id));
  assert.equal(log.mock.callCount(), 0);
});

test("without a session or with a wrong format there is no file", async () => {
  assert.equal((await send(null)).status, 401);
  assert.equal((await send(member, { format: "xlsx" })).status, 400);
});
