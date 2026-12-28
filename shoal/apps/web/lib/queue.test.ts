import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { queueStatus, resumeQueue, retryDelay, retryFailed, retryHint } from "./queue";
import { editMessage, pinMessage, postMessage, reactTo, shownMessage } from "./post";
import { startFakeReef } from "./testing/fake-reef";
import { smallCompany } from "./testing/real-reef";

let failure: { status: number; error: string; headers?: Record<string, string> } | undefined;
let fake: Awaited<ReturnType<typeof startFakeReef>>;
before(async () => { fake = await startFakeReef({ rows: () => [], writeFailure: () => failure }); });
after(() => fake.stop());

const problem = (status: number, headers: Record<string, string> = {}) => Object.assign(new Error("x"), { status, headers: new Headers(headers) });
const until = async (done: () => boolean) => { for (let i = 0; i < 200 && !done(); i++) await new Promise(resolve => setTimeout(resolve, 10)); assert.ok(done()); };

test("the wait is what Reef asks for, and longer each time when it does not say", () => {
  assert.equal(retryHint(problem(429, { "retry-after-ms": "250", "retry-after": "1" })), 250);
  assert.equal(retryHint(problem(503, { "retry-after": "2" })), 2_000);
  assert.equal(retryHint(problem(503)), null);
  assert.equal(retryDelay(problem(429, { "retry-after-ms": "250" }), 0), 250);
  assert.ok(retryDelay(problem(503), 3)! > retryDelay(problem(503), 0)!);
  assert.equal(retryDelay(problem(507, { "retry-after": "1" }), 0), 30_000);
  for (const status of [502, 503]) {
    assert.equal(retryDelay(problem(status, { "retry-after": "1" }), 6), 60_000);
    assert.equal(retryDelay(problem(status, { "retry-after": "120" }), 6), 120_000);
  }
  assert.equal(retryDelay(problem(400), 0), null);
});

test("a short pause of Reef is waited for, and the post is indexed when the answer goes out", async () => {
  const db = smallCompany();
  failure = { status: 429, error: "Write backpressure", headers: { "retry-after-ms": "40" } };
  setTimeout(() => { failure = undefined; }, 20);
  const { message, reef } = await postMessage(db, { channelId: "c1", authorId: "p2", text: "The gateway is back.", threadId: null });
  assert.equal(message.state!.indexing, false);
  assert.ok(reef.length > 0);
  assert.equal(queueStatus(db).waiting, 0);
});

test("a post during a longer pause is saved, says that it is being indexed, and is sent later", async () => {
  const db = smallCompany();
  failure = { status: 503, error: "busy", headers: { "retry-after": "2" } };
  const started = performance.now();
  const { message } = await postMessage(db, { channelId: "c1", authorId: "p2", text: "The gateway is down.", threadId: null });
  assert.ok(performance.now() - started < 1_500, "nobody waits for the whole pause");
  assert.equal(message.state!.indexing, true);
  assert.deepEqual([queueStatus(db).waiting, queueStatus(db).problem], [1, "Reef is overloaded."]);
  failure = undefined;
  fake.writes.length = 0;
  db.exec("UPDATE index_jobs SET next_attempt = 0");
  resumeQueue(db);
  await until(() => queueStatus(db).waiting === 0);
  assert.equal(shownMessage(db, message.id).state!.indexing, false);
  assert.ok(JSON.stringify(fake.writes).includes("The gateway is down."));
});

test("a refused write is kept and can be sent again", async t => {
  t.mock.method(console, "error", () => {});
  const db = smallCompany();
  failure = { status: 400, error: "wrong" };
  await postMessage(db, { channelId: "c1", authorId: "p2", text: "Hello", threadId: null });
  assert.equal(queueStatus(db).failed, 1);
  failure = undefined;
  retryFailed(db);
  await until(() => queueStatus(db).waiting + queueStatus(db).failed === 0);
});

test("reactions and pins send no text, so nothing is embedded again", async () => {
  const db = smallCompany();
  fake.writes.length = 0;
  await reactTo(db, "p3", "m1", "agree", true);
  const { message } = await pinMessage(db, "p3", "m1", true);
  assert.deepEqual(message.state!.reactions, [{ name: "agree", personIds: ["p3"] }]);
  assert.ok(message.state!.pinned);
  assert.equal(fake.writes.length, 2);
  for (const { namespace, body } of fake.writes) {
    assert.equal(namespace, "shoal-messages-2024");
    assert.ok(body.patch_rows && body.patch_condition && !body.upsert_rows);
    assert.ok(!JSON.stringify(body).includes("river probes"));
  }
  fake.writes.length = 0;
  await pinMessage(db, "p3", "m1", true);
  assert.equal(fake.writes.length, 0, "nothing changed, so nothing is sent");
});

test("of two edits of the same version one is saved and the other is told", async () => {
  const db = smallCompany();
  const results = await Promise.allSettled(["The gateway is up.", "The gateway is slow."].map(text => editMessage(db, "p2", "m5", { text, version: 1 })));
  assert.deepEqual(results.map(({ status }) => status), ["fulfilled", "rejected"]);
  const { reason } = results[1] as PromiseRejectedResult;
  assert.equal(reason.status, 409);
  assert.match(reason.message, /changed meanwhile/);
  assert.equal(shownMessage(db, "m5").text, "The gateway is up.");
  await assert.rejects(editMessage(db, "p3", "m5", { text: "x", version: 2 }), { status: 403 });
  await assert.rejects(editMessage(db, "p3", "m7", { text: "x", version: 1 }), { status: 404 });
});
