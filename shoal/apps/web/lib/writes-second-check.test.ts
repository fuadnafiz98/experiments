/** What a wrong index can do to the write and admin features: it ignores filters, and returns rows and counts of a channel the person cannot read. */
import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { auditEntries } from "./audit";
import { changeChannel, previewRemoval } from "./channels";
import { transaction, useDatabase } from "./db";
import { decideDraft, listDrafts, replaceDecision } from "./drafts";
import { explainSearch, measureRecall } from "./index-admin";
import { editMessage, moveThreadTo, pinMessage, reactTo, removeMessage } from "./post";
import { recentCalls } from "./reef";
import { saveRoute } from "./routing";
import { viewerFor } from "./scoped";
import { search } from "./search";
import * as store from "./store";
import { type RecordedQuery, startFakeReef } from "./testing/fake-reef";
import { smallCompany } from "./testing/real-reef";

const db = smallCompany();
/** p3 can read c1 and c2. c3 and c4 are hidden, and only their messages have this word. */
const outsider = "p3";
const hiddenWord = "zebrafinch";
const hiddenCount = 77_777;
transaction(db, () => {
  const draft = db.prepare("INSERT INTO memory (id, kind, statement, status, channel_id, thread_id, owner_id, ts, topic, source_message_id, drafted_by) VALUES (?, 'decision', ?, 'resolved', ?, NULL, 'p1', '2025-03-01T09:00:00.000Z', ?, ?, ?)");
  draft.run("r-m7", `The ${hiddenWord} budget is approved.`, "c3", hiddenWord, "m7", "p1");
  draft.run("r-m3", "Agreed to measure every thirty minutes then.", "c1", "river probes", "m3", "p2");
  draft.run("r-m2", "Every ten minutes drains the battery.", "c1", "river probes", "m2", null);
});
saveRoute(db, "shoal-sandbox", { open: "shoal-sandbox-1", sealed: null });

const lies = { channel_id: "c3", statement: hiddenWord, text: hiddenWord, topic: hiddenWord };
const rows = ({ namespace }: RecordedQuery) => (namespace.startsWith("shoal-sandbox") ? ["r-m7", "r-m2"] : ["m7", "m8", "m4"]).map((id, index) => ({ ...lies, id, $dist: 3 - index, embed_text: id === "m4" ? [0, 1] : [1, 0], embed_statement: [0, 1], embed_summary: [0, 1] }));
const groups = ({ query }: RecordedQuery) => [{ channel_id: "c3", count: hiddenCount }, { count: hiddenCount }, { channel_id: "c1", count: 2 }].filter(() => query.group_by);

let fake: Awaited<ReturnType<typeof startFakeReef>>;
before(async () => { fake = await startFakeReef({ rows, groups, namespaces: ["shoal-messages-2024", "shoal-messages-2025", "shoal-decisions"] }); });
after(() => { fake.stop(); useDatabase(undefined); });

function assertNothingHidden(answer: unknown, what: string): void {
  const text = JSON.stringify(answer);
  for (const trace of ['"c3"', '"c4"', "leadership", hiddenWord, String(hiddenCount), "m7", "m8"]) assert.ok(!text.includes(trace), `${what} shows ${trace}`);
}

test("drafts and what is similar to them are only from channels that the person can read", async () => {
  fake.queries.length = 0;
  const list = await listDrafts(db, outsider);
  assert.deepEqual(list.drafts.map(({ record, similar }) => [record.id, similar.map(({ id }) => id)]), [["r-m3", ["r-m2"]]]);
  assertNothingHidden(list, "the list of drafts");
  assert.ok(fake.queries.length > 0 && fake.queries.every(({ query }) => JSON.stringify(query.filters).includes('["channel_id","In",["c1","c2"]]')));
  await assert.rejects(decideDraft(db, outsider, "r-m7", { accept: true, revision: 1 }), { status: 404 });
});

test("a preview counts only what may be read, and says so", async () => {
  fake.queries.length = 0;
  // An administrator who is in no private channel.
  db.exec("UPDATE people SET is_admin = 1 WHERE id = 'p3'");
  const preview = await previewRemoval(db, outsider, { kind: "person", personId: "p1" });
  assertNothingHidden(preview, "the preview");
  assert.deepEqual([preview.messages, preview.indexed, preview.elsewhere], [1, 2, true]);
  for (const { query } of fake.queries) assert.ok(query.group_by?.includes("channel_id") && JSON.stringify(query.filters).includes('["channel_id","In",["c1","c2"]]'));
  await assert.rejects(previewRemoval(db, outsider, { kind: "channel", channelId: "c3" }), { status: 404 });
  await assert.rejects(changeChannel(db, outsider, "c3", { name: "found" }), { status: 404 });
  await assert.rejects(changeChannel(db, "p1", "c4", { name: "found" }), { status: 403 });
});

test("a plan is made with the channels of the administrator and shows none of the others", async () => {
  fake.writes.length = 0;
  assertNothingHidden(await explainSearch(db, outsider, { query: "budget", scope: "messages" }), "the explanation");
  assertNothingHidden(recentCalls(outsider), "the recent requests");
  for (const { body } of fake.writes) assert.deepEqual(body.filters, ["channel_id", "In", ["c1", "c2"]]);
  db.exec("UPDATE people SET is_admin = 0 WHERE id = 'p3'");
});

test("a new name is compared only with channels that the administrator can read", async () => {
  db.exec("UPDATE people SET is_admin = 1 WHERE id = 'p3'");
  await assert.rejects(changeChannel(db, outsider, "c2", { name: "general" }), { status: 409 });
  await changeChannel(db, outsider, "c2", { name: "leadership" });
  await assert.rejects(changeChannel(db, "p1", "c1", { name: "leadership" }), { status: 409 });
  await changeChannel(db, outsider, "c2", { name: "support" });
  db.exec("UPDATE people SET is_admin = 0 WHERE id = 'p3'; DELETE FROM audit");
});

test("recall is measured with vectors of channels that the administrator can read, and only in those", async () => {
  fake.queries.length = 0;
  fake.writes.length = 0;
  await measureRecall(db, outsider, () => {});
  assert.ok(fake.queries.length > 0 && fake.queries.every(({ query }) => JSON.stringify(query.filters).includes('["channel_id","In",["c1","c2"]]')));
  const asked = fake.writes.map(({ body }) => body as { rank_by: [string, string, number[]]; filters: unknown });
  assert.ok(asked.length > 0);
  // The index also returned the vectors of m7 and m8.
  for (const { rank_by: [, , vector], filters } of asked) assert.deepEqual([vector, filters], [[0, 1], ["channel_id", "In", ["c1", "c2"]]]);
});

test("messages of hidden channels answer every change as if they did not exist", async () => {
  for (const change of [
    () => editMessage(db, outsider, "m7", { text: "x", version: 1 }), () => removeMessage(db, outsider, "m7"), () => reactTo(db, outsider, "m7", "agree", true),
    () => pinMessage(db, outsider, "m7", true), () => moveThreadTo(db, outsider, "m7", "c1"), () => moveThreadTo(db, outsider, "m4", "c3"),
    () => replaceDecision(db, outsider, "r-m7", { text: "x", revision: 1 }),
  ]) await assert.rejects(change(), { status: 404 });
});

test("the audit hides what happened in private channels from other administrators", async () => {
  await changeChannel(db, "p1", "c3", { retentionDays: 1_000 });
  const entries = auditEntries(db, outsider);
  assertNothingHidden(entries, "the audit");
  assert.deepEqual(entries.map(({ hidden, detail }) => [hidden, detail]), [[true, {}]]);
  assert.equal(auditEntries(db, "p2")[0]!.channel!.name, "leadership");
});

test("a namespace in two parts is checked like any other, and each part is asked only for its channels", async () => {
  for (const year of ["2024", "2025"]) saveRoute(db, `shoal-messages-${year}`, { open: `shoal-messages-${year}`, sealed: `shoal-messages-${year}-private` });
  fake.queries.length = 0;
  for (const sort of ["relevance", "newest"] as const) for (const mode of ["text", "hybrid", "semantic"] as const) {
    assertNothingHidden(await search(db, viewerFor(db, outsider), { query: "budget", scope: "messages", mode, sort }), `${mode} by ${sort}`);
  }
  assert.ok(fake.queries.length > 0 && fake.queries.every(({ namespace }) => !namespace.endsWith("-private")), "somebody without private channels never asks the encrypted part");
  fake.queries.length = 0;
  const { hits } = await search(db, viewerFor(db, "p2"), { query: "budget", scope: "messages", mode: "text", sort: "relevance" });
  assert.ok(hits.some(({ id }) => id === "m7") && fake.queries.some(({ namespace }) => namespace.endsWith("-private")));
  assert.equal(store.canRead(db, "p2", "c3"), true);
});
