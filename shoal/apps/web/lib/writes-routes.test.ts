import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import * as audit from "../app/api/audit/route";
import * as channel from "../app/api/channels/[id]/route";
import * as pins from "../app/api/channels/[id]/pins/route";
import * as draft from "../app/api/drafts/[id]/route";
import * as drafts from "../app/api/drafts/route";
import * as explain from "../app/api/index/explain/route";
import * as namespaces from "../app/api/index/namespaces/route";
import * as indexWork from "../app/api/index/operations/route";
import * as attributes from "../app/api/index/schema/route";
import * as status from "../app/api/index/status/route";
import * as replacement from "../app/api/memory/[id]/replacement/route";
import * as pin from "../app/api/messages/[id]/pin/route";
import * as reaction from "../app/api/messages/[id]/reaction/route";
import * as message from "../app/api/messages/[id]/route";
import * as preview from "../app/api/removals/preview/route";
import * as removal from "../app/api/removals/route";
import * as warm from "../app/api/search/warm/route";
import * as threadDrafts from "../app/api/threads/[id]/drafts/route";
import * as thread from "../app/api/threads/[id]/route";
import { capabilities, forgetCapabilities } from "./capabilities";
import type { ReefCall } from "./contract";
import { openDatabase, useDatabase } from "./db";
import { operations } from "./operations";
import { editMessage } from "./post";
import { measured } from "./reef";
import { createSession, sessionCookieName, setPassphrase } from "./session";
import { startFakeReef } from "./testing/fake-reef";
import { smallCompany } from "./testing/real-reef";

type Handler = (request: Request, context: { params: Promise<{ id: string }> }) => Promise<Response>;
let fake: Awaited<ReturnType<typeof startFakeReef>>;
let db: DatabaseSync;
const folder = mkdtempSync(path.join(tmpdir(), "shoal-routes-"));

before(async () => {
  process.env.SHOAL_SESSION_SECRET = "a-secret-for-the-tests-of-the-routes-only";
  fake = await startFakeReef({ rows: () => [] });
  db = smallCompany();
  for (const id of ["p1", "p2", "p3"]) await setPassphrase(db, id, "a passphrase of the test");
});
after(() => { fake.stop(); db.close(); useDatabase(undefined); rmSync(folder, { recursive: true, force: true }); });

const call = (module: object, method: string, person: string | null, id = "", body?: unknown) => (module as Record<string, Handler>)[method]!(new Request("http://127.0.0.1:3000/api/test", {
  method, headers: { "Content-Type": "application/json", ...(person ? { Cookie: `${sessionCookieName}=${createSession(db, person)}` } : {}) }, ...(method === "GET" ? {} : { body: JSON.stringify(body ?? {}) }),
}), { params: Promise.resolve({ id }) });

const forEverybody: [string, object, string, string, unknown?][] = [
  ["message", message, "GET", "m1"], ["edit", message, "PATCH", "m1", { text: "x", version: 1 }], ["remove", message, "DELETE", "m1"],
  ["pin", pin, "PUT", "m1", { pinned: true }], ["reaction", reaction, "PUT", "m1", { name: "agree", on: true }], ["pins", pins, "GET", "c1"],
  ["thread", thread, "GET", "m1"], ["thread change", thread, "PATCH", "m1", { status: "resolved" }], ["thread drafts", threadDrafts, "POST", "m1"],
  ["drafts", drafts, "GET", ""], ["draft", draft, "POST", "r-m1", { accept: true, revision: 1 }], ["replacement", replacement, "POST", "r-m1", { text: "x", revision: 1 }],
  ["preview", preview, "POST", "", { kind: "person" }], ["removal", removal, "POST", "", { rule: { kind: "person" }, messages: 0 }],
  ["warm", warm, "POST", ""],
];
const forAdministrators: [string, object, string, string, unknown?][] = [
  ["channel", channel, "PATCH", "c1", { topic: "x" }], ["audit", audit, "GET", ""],
  ["namespaces", namespaces, "GET", ""], ["schema", attributes, "GET", ""],
  ["option", attributes, "POST", "", { scope: "messages", attribute: "text", option: "fuzzy", value: false }], ["explain", explain, "POST", "", { query: "x", scope: "messages" }],
  ["operations", indexWork, "GET", ""], ["status", status, "GET", ""],
  ...["rebuild", "backup", "incremental", "export", "recall", "warm", "retry"].map((kind): [string, object, string, string, unknown] => [`operation ${kind}`, indexWork, "POST", "", { kind }]),
];

test("without a session nothing is shown or changed", async () => {
  for (const [name, module, method, id, body] of [...forEverybody, ...forAdministrators]) assert.equal((await call(module, method, null, id, body)).status, 401, name);
});

test("people who are no administrators cannot look after channels or the index", async () => {
  for (const [name, module, method, id, body] of forAdministrators) assert.equal((await call(module, method, "p3", id, body)).status, 403, name);
  assert.equal((await call(preview, "POST", "p3", "", { kind: "person", ofPersonId: "p2" })).status, 403);
  assert.equal((await call(removal, "POST", "p3", "", { rule: { kind: "person", ofPersonId: "p2" }, messages: 1 })).status, 403);
  assert.equal((await call(preview, "POST", "p3", "", { kind: "channel", channelId: "c1" })).status, 403);
  assert.deepEqual(operations(db), [], "nothing was started");
});

test("everybody who is signed in may say that the search was opened, and learns nothing from it", async () => {
  for (const person of ["p1", "p3"]) {
    const answer = await call(warm, "POST", person);
    assert.deepEqual([answer.status, await answer.json()], [200, {}]);
  }
  const elsewhere = new Request("http://127.0.0.1:3000/api/search/warm", { method: "POST", headers: { Cookie: `${sessionCookieName}=${createSession(db, "p3")}`, "Sec-Fetch-Site": "cross-site" } });
  assert.equal((await warm.POST(elsewhere)).status, 403);
});

test("Shoal finds out what Reef can do without reading anything", async () => {
  const url = process.env.REEF_URL;
  const newer = await startFakeReef({ rows: () => [], fromIndex: true, namespaces: ["shoal-messages-2025"] });
  forgetCapabilities();
  try {
    assert.deepEqual(await capabilities(), { fromIndex: true, maxDistance: true, patterns: false });
    assert.equal(newer.queries.length, 1);
    assert.deepEqual(newer.queries[0]!.query.filters, ["id", "In", []], "a condition that no row meets");
  } finally {
    newer.stop();
    process.env.REEF_URL = url;
    forgetCapabilities();
  }
});

test("a Reef that still builds its index of patterns is asked again, and one that has it is remembered", async () => {
  const url = process.env.REEF_URL;
  try {
    for (const [patterns, asked] of [["updating", 4], ["up-to-date", 2]] as const) {
      const newer = await startFakeReef({ rows: () => [], fromIndex: true, namespaces: ["shoal-messages-2025"], patterns });
      forgetCapabilities();
      await capabilities();
      assert.equal((await capabilities()).patterns, patterns === "up-to-date");
      assert.equal(newer.queries.length, asked, patterns);
      newer.stop();
    }
  } finally {
    process.env.REEF_URL = url;
    forgetCapabilities();
  }
});

test("how Reef worked is told only when the caller says that the person may see it", async () => {
  const shown = async (person?: { id: string; showsWork: boolean }) => {
    const calls: ReefCall[] = [];
    await measured(calls, { namespace: "shoal-decisions", operation: "query", description: "test" }, async () => ({ performance: { server_total_ms: 1, exhaustive_search_count: 7 } }), () => ({ value: null, rows: 0 }), person);
    return calls[0]!.exhaustiveSearchCount;
  };
  assert.equal(await shown(), null, "nobody named");
  assert.equal(await shown({ id: "p3", showsWork: false }), null);
  assert.equal(await shown({ id: "p1", showsWork: true }), 7);
});

test("a person id in a request does not change who asks", async () => {
  const claim = { personId: "p2", viewerId: "p2", authorId: "p2" };
  assert.equal((await call(message, "PATCH", "p3", "m1", { text: "Mine now.", version: 1, ...claim })).status, 403);
  assert.equal((await call(reaction, "PUT", "p3", "m1", { name: "agree", on: true, ...claim })).status, 200);
  assert.deepEqual(db.prepare("SELECT person_id FROM reactions WHERE message_id = 'm1'").all().map(entry => entry.person_id), ["p3"]);
  const counted = await (await call(preview, "POST", "p3", "", { kind: "person", ...claim })).json() as { messages: number };
  assert.equal(counted.messages, 3, "the messages of p3, not of p2");
});

test("messages of hidden channels look as if they did not exist", async () => {
  for (const [module, method, body] of [[message, "GET"], [message, "PATCH", { text: "x", version: 1 }], [message, "DELETE"], [pin, "PUT", { pinned: true }], [reaction, "PUT", { name: "agree", on: true }]] as const) {
    assert.equal((await call(module, method, "p3", "m7", body)).status, 404);
  }
  assert.equal((await call(pins, "GET", "p3", "c3")).status, 404);
});

test("the second of two edits is refused and changes nothing", async () => {
  await editMessage(db, "p3", "m4", { text: "First edit.", version: 1 });
  const second = await call(message, "PATCH", "p3", "m4", { text: "Second edit.", version: 1 });
  assert.equal(second.status, 409);
  assert.match(await second.text(), /changed meanwhile/);
  assert.equal(db.prepare("SELECT text FROM messages WHERE id = 'm4'").get()!.text, "First edit.");
});

test("a database of the version before gets the new columns and keeps its rows", () => {
  const file = path.join(folder, "old.db");
  const old = new DatabaseSync(file);
  old.exec(`CREATE TABLE channels (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, topic TEXT NOT NULL);
    CREATE TABLE messages (id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, author_id TEXT NOT NULL, ts TEXT NOT NULL, text TEXT NOT NULL, thread_id TEXT, is_root INTEGER NOT NULL DEFAULT 0, reply_count INTEGER NOT NULL DEFAULT 0, kind TEXT NOT NULL DEFAULT 'message', topic TEXT, document_id TEXT);
    CREATE TABLE threads (id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, started_ts TEXT NOT NULL, last_ts TEXT NOT NULL, message_count INTEGER NOT NULL, participants TEXT NOT NULL, summary TEXT NOT NULL, status TEXT NOT NULL);
    CREATE TABLE memory (id TEXT PRIMARY KEY, kind TEXT NOT NULL, statement TEXT NOT NULL, status TEXT NOT NULL, channel_id TEXT NOT NULL, thread_id TEXT, owner_id TEXT, ts TEXT NOT NULL, topic TEXT NOT NULL, source_message_id TEXT NOT NULL);
    INSERT INTO messages (id, channel_id, author_id, ts, text) VALUES ('m1', 'c1', 'p1', '2024-03-01T09:00:00.000Z', 'Written before.');`);
  old.close();
  for (let time = 0; time < 2; time++) {
    const now = openDatabase(file);
    assert.deepEqual({ ...now.prepare("SELECT text, version, revision, removed_ts FROM messages").get() }, { text: "Written before.", version: 1, revision: 1, removed_ts: null });
    now.close();
  }
  useDatabase(db);
});
