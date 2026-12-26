import assert from "node:assert/strict";
import { after, before, beforeEach, test } from "node:test";
import { moveThread } from "./changes";
import { useDatabase } from "./db";
import { matchesOf, type Query, scopedQuery, viewerFor, within } from "./scoped";
import { countMessages } from "./search";
import { startFakeReef } from "./testing/fake-reef";
import { smallCompany } from "./testing/real-reef";

const namespace = "shoal-messages-2024";
const newest: Query = { rank_by: [["ts", "desc"], ["id", "asc"]] as unknown as Query["rank_by"], limit: 10 };
const byChannel: Query = { aggregate_by: { count: ["Count"] }, group_by: ["channel_id"], limit: 10 };
const thread = ["m1", "m2", "m3"];

let db: ReturnType<typeof smallCompany>;
let duringRequest: (() => void) | undefined;
let fake: Awaited<ReturnType<typeof startFakeReef>>;

before(async () => {
  fake = await startFakeReef({ rows: () => [], groups: () => [], failure: () => { duringRequest?.(); duringRequest = undefined; return undefined; } });
});
beforeEach(() => {
  db = smallCompany();
  const wait = db.prepare("INSERT INTO index_jobs (lane, priority, work, created) VALUES (?, 0, ?, 0)");
  wait.run(namespace, JSON.stringify({ type: "rows", ids: thread }));
  wait.run("shoal-documents", JSON.stringify({ type: "rows", ids: ["d1"] }));
});
after(() => { fake.stop(); useDatabase(undefined); });

const placesOf = async (personId: string, query: Query, name = namespace, channels?: string[]) =>
  matchesOf(await scopedQuery([], within(viewerFor(db, personId), channels), name, [query])).map(({ id, row }) => [id, row.channel_id]);

test("a waiting row that moves during the request is returned under its new channel", async () => {
  duringRequest = () => moveThread(db, "m1", "c2");
  assert.deepEqual(await placesOf("p3", newest), [["m3", "c2"], ["m2", "c2"], ["m1", "c2"]]);
});

test("a waiting row that moves into a hidden channel during the request is returned only to its members", async () => {
  const best: Query = { rank_by: ["text", "BM25", "battery"], limit: 10 };
  for (const [query, ids] of [[newest, ["m3", "m2", "m1"]], [best, ["m2"]]] as const) {
    moveThread(db, "m1", "c1");
    duringRequest = () => moveThread(db, "m1", "c3");
    assert.deepEqual(await placesOf("p3", query), []);
    moveThread(db, "m1", "c1");
    duringRequest = () => moveThread(db, "m1", "c3");
    assert.deepEqual(await placesOf("p2", query), ids.map(id => [id, "c3"]));
  }
});

test("a search in one channel leaves out a waiting row that moves away during the request", async () => {
  duringRequest = () => moveThread(db, "m1", "c2");
  assert.deepEqual(await placesOf("p3", newest, namespace, ["c1"]), []);
});

test("passages of a waiting document that moves during the request are returned under its new channel", async () => {
  const move = (channelId: string) => () => { db.prepare("UPDATE documents SET channel_id = ? WHERE id = 'd1'").run(channelId); };
  duringRequest = move("c2");
  assert.deepEqual(await placesOf("p3", newest, "shoal-documents"), [["d1-0", "c2"]]);
  duringRequest = move("c3");
  assert.deepEqual(await placesOf("p3", newest, "shoal-documents"), []);
});

test("a waiting message that is removed during the request is not returned", async () => {
  duringRequest = () => { db.exec("UPDATE messages SET removed_ts = '2026-01-01' WHERE id = 'm2'"); };
  assert.deepEqual(await placesOf("p3", newest), [["m3", "c1"], ["m1", "c1"]]);
});

test("waiting rows that move during the request are counted under their new channel", async () => {
  duringRequest = () => moveThread(db, "m1", "c2");
  const [result] = await scopedQuery([], viewerFor(db, "p3"), namespace, [byChannel]);
  assert.deepEqual(result!.aggregation_groups, [{ channel_id: "c2", count: 3 }]);
  duringRequest = () => moveThread(db, "m1", "c3");
  const { counts } = await countMessages(db, viewerFor(db, "p3"), "channel", {});
  assert.deepEqual(counts.filter(({ value }) => value !== "c2"), []);
});
