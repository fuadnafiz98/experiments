/** What is remembered between two reads of the app database is never something that a rollback took back. */
import assert from "node:assert/strict";
import { test } from "node:test";
import { transaction } from "./db";
import { waitingIn } from "./outdated";
import { viewerFor } from "./scoped";
import * as store from "./store";
import { smallCompany } from "./testing/real-reef";

const namespace = "shoal-messages-2025";

/** What a person may search, what waits, whose names are known and how many texts there are, after a transaction that failed. */
function afterFailure(change: (db: ReturnType<typeof smallCompany>) => void, { readBefore }: { readBefore: boolean }) {
  const db = smallCompany();
  const read = () => ({ channels: [...store.searchedChannelIds(db, "p3")], viewer: viewerFor(db, "p3").channelIds, waiting: [...waitingIn(db, namespace).ids], texts: store.textStatistics(db, "messages", namespace, ["c1", "c2"]).rows });
  if (readBefore) read();
  let inside: ReturnType<typeof read> | undefined;
  assert.throws(() => transaction(db, () => { change(db); inside = read(); throw new Error("The request failed."); }), /The request failed/);
  const after = read();
  db.close();
  return { inside: inside!, after };
}

test("a membership that was rolled back grants nothing", () => {
  for (const readBefore of [false, true]) {
    const { inside, after } = afterFailure(db => db.prepare("INSERT INTO memberships (channel_id, person_id) VALUES ('c3', 'p3')").run(), { readBefore });
    assert.deepEqual(inside.channels, ["c1", "c2", "c3"], "the transaction itself sees it");
    assert.deepEqual([after.channels, after.viewer], [["c1", "c2"], ["c1", "c2"]]);
  }
});

test("a membership whose removal was rolled back is still there, and one that was removed is gone at once", () => {
  const db = smallCompany();
  const remove = () => db.prepare("DELETE FROM memberships WHERE channel_id = 'c3' AND person_id = 'p2'").run();
  assert.ok(store.searchedChannelIds(db, "p2").includes("c3"));
  assert.throws(() => transaction(db, () => { remove(); assert.ok(!store.searchedChannelIds(db, "p2").includes("c3")); throw new Error("no"); }));
  assert.ok(store.searchedChannelIds(db, "p2").includes("c3"));
  transaction(db, () => { store.searchedChannelIds(db, "p2"); remove(); });
  assert.ok(!store.searchedChannelIds(db, "p2").includes("c3"));
  db.close();
});

test("a write or a text that was rolled back does not wait and is not counted", () => {
  const { inside, after } = afterFailure(db => {
    store.insertMessage(db, { id: "m9", channelId: "c1", authorId: "p2", ts: "2025-07-01T09:00:00.000Z", text: "Never sent.", threadId: null, isRoot: false, replyCount: 0, kind: "message", topic: null, documentId: null });
    db.prepare("INSERT INTO index_jobs (lane, priority, work, created) VALUES (?, 0, ?, 0)").run(namespace, JSON.stringify({ type: "rows", ids: ["m9"] }));
  }, { readBefore: false });
  assert.deepEqual([inside.waiting, inside.texts], [["m9"], 3]);
  assert.deepEqual([after.waiting, after.texts], [[], 2]);
});

test("outside a transaction nothing is read twice until something changes", () => {
  const db = smallCompany();
  let reads = 0;
  const read = () => store.unlessChanged(db, "a test", () => ++reads);
  assert.deepEqual([read(), read()], [1, 1]);
  db.prepare("UPDATE channels SET topic = 'new' WHERE id = 'c1'").run();
  assert.deepEqual([read(), read()], [2, 2]);
  db.close();
});
