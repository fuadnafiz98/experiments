/** The write and admin features against a real Reef. */
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { after, before, test } from "node:test";
import { Turbopuffer } from "@turbopuffer/turbopuffer";
import { auditEntries } from "./audit";
import { applyRemoval, applyRetention, changeChannel, previewRemoval } from "./channels";
import { decideDraft, draftFromThread, listDrafts, replaceDecision } from "./drafts";
import { canRun, exportNamespaces, makeBackup, makeIncrementalBackup } from "./backups";
import { capabilities } from "./capabilities";
import { explainSearch, hintWarm, listNamespaces, measureRecall, warmIndex } from "./index-admin";
import { languages, saveOptions, schemaFor, withOptions } from "./index-options";
import { changeOption, schemaView } from "./index-schema";
import { upsertRows } from "./index-writes";
import { lastFinished, operations } from "./operations";
import { editMessage, markThread, moveThreadTo, pinMessage, postMessage, reactTo, removeMessage } from "./post";
import { drainQueue } from "./queue";
import { rebuildIndex } from "./rebuild";
import { reef } from "./reef";
import { reefFolder, reefPython } from "./reef-folder";
import { routeOf, routes } from "./routing";
import { viewerFor } from "./scoped";
import { search } from "./search";
import * as store from "./store";
import { indexAll, smallCompany, startRealReef, withoutReef } from "./testing/real-reef";

const skip = withoutReef;
let real: Awaited<ReturnType<typeof startRealReef>>;
before(async () => { if (!skip) real = await startRealReef(); });
after(async () => { delete process.env.SHOAL_PRIVATE_KEY_NAME; if (!skip) await real.stop(); });

async function fresh(key?: string): Promise<DatabaseSync> {
  if (key) process.env.SHOAL_PRIVATE_KEY_NAME = key; else delete process.env.SHOAL_PRIVATE_KEY_NAME;
  for await (const { id } of reef().namespaces()) await reef().namespace(id).deleteAll();
  const db = smallCompany();
  await indexAll(db);
  return db;
}

const found = async (db: DatabaseSync, person: string, query: string, scope: "messages" | "memory" | "threads" | "documents" = "messages") =>
  (await search(db, viewerFor(db, person), { query, scope, mode: "text", sort: "relevance" })).hits.map(({ id }) => id).sort();
const row = async (namespace: string, id: string) => (await reef().namespace(namespace).query({ rank_by: ["id", "asc"], filters: ["id", "Eq", id], limit: 1, include_attributes: true })).rows![0]!;

test("an edit is found by its new text, and an older write that arrives late changes nothing", { skip }, async () => {
  const db = await fresh();
  const [old] = [await row("shoal-messages-2024", "m5")];
  await editMessage(db, "p2", "m5", { text: "Fixed by a larger parcel limit.", version: 1 });
  assert.deepEqual(await found(db, "p3", "parcel"), ["m5"]);
  const { embed_text: _vector, ...late } = old;
  await upsertRows(db, "shoal-messages-2024", [late as never]);
  assert.deepEqual(await found(db, "p3", "parcel"), ["m5"]);
});

test("reactions, pins, a rename and a moved thread keep the vectors", { skip }, async () => {
  const db = await fresh();
  const before = await row("shoal-messages-2024", "m1");
  await reactTo(db, "p2", "m1", "agree", true);
  await pinMessage(db, "p2", "m1", true);
  await changeChannel(db, "p1", "c1", { name: "everyone" });
  await drainQueue(db, 5_000);
  let now = await row("shoal-messages-2024", "m1");
  assert.deepEqual([now.pinned, now.reactions, now.channel_name], [true, ["agree"], "everyone"]);
  assert.deepEqual(now.embed_text, before.embed_text);
  await moveThreadTo(db, "p2", "m1", "c2");
  now = await row("shoal-messages-2024", "m1");
  assert.deepEqual([now.channel_id, (await row("shoal-messages-2024", "m3")).channel_id, (await row("shoal-threads", "m1")).channel_id], ["c2", "c2", "c2"]);
  assert.deepEqual(now.embed_text, before.embed_text);
  await markThread(db, "p3", "m1", "resolved");
  assert.equal((await row("shoal-threads", "m1")).status, "resolved");
  await assert.rejects(moveThreadTo(db, "p3", "m1", "c1"), { status: 403 });
  await assert.rejects(moveThreadTo(db, "p1", "m7", "c1"), { status: 403 });
});

test("a removed message is gone everywhere, and the first of a thread leaves an empty place", { skip }, async () => {
  const db = await fresh();
  await removeMessage(db, "p2", "m1");
  assert.deepEqual(await found(db, "p3", "river"), []);
  assert.equal(store.message(db, "m1")!.text, "This message was removed.");
  assert.equal(store.threadMessages(db, "m1").length, 3);
  await assert.rejects(removeMessage(db, "p3", "m2"), { status: 403 });
});

test("retention, a person's messages and a channel are counted first, then deleted by filter and recorded", { skip }, async () => {
  const db = await fresh();
  const rule = { kind: "expired", channelId: "c1", days: 60 } as const;
  const preview = await previewRemoval(db, "p1", rule);
  assert.deepEqual([preview.messages, preview.indexed, preview.threads], [4, 4, 1]);
  assert.deepEqual(await found(db, "p1", "river"), ["m1"], "counting deletes nothing");
  await assert.rejects(applyRemoval(db, "p1", rule, 3), { status: 409 });
  await applyRemoval(db, "p1", rule, 4);
  await drainQueue(db, 5_000);
  assert.deepEqual(await found(db, "p1", "river"), []);

  const mine = { kind: "person", personId: "p2" } as const;
  await assert.rejects(previewRemoval(db, "p3", mine), { status: 403 });
  const own = await previewRemoval(db, "p2", mine);
  assert.deepEqual([own.messages, own.indexed, own.elsewhere], [2, 2, false]);
  await applyRemoval(db, "p2", mine, 2);
  await drainQueue(db, 5_000);
  assert.deepEqual([await found(db, "p2", "lunch"), await found(db, "p2", "customer")], [[], ["m6"]]);

  await assert.rejects(previewRemoval(db, "p1", { kind: "channel", channelId: "c4" }), { status: 403 });
  const all = await previewRemoval(db, "p1", { kind: "channel", channelId: "c1" });
  assert.deepEqual([all.messages, all.documents], [0, 1]);
  await applyRemoval(db, "p1", { kind: "channel", channelId: "c1" }, 0);
  await drainQueue(db, 5_000);
  assert.deepEqual(await found(db, "p1", "probe", "documents"), []);
  assert.deepEqual(auditEntries(db, "p1").map(({ action }) => action), ["channel deleted", "person's messages removed", "retention applied"]);
});

test("a retention rule is applied without anybody asking", { skip }, async () => {
  const db = await fresh();
  await changeChannel(db, "p1", "c2", { retentionDays: 90 });
  assert.equal(await applyRetention(db), 2);
  await drainQueue(db, 5_000);
  assert.deepEqual(await found(db, "p1", "photo"), []);
  assert.equal(await applyRetention(db), 0);
});

test("an archived channel leaves the index, takes no posts and comes back complete", { skip }, async () => {
  const db = await fresh();
  await changeChannel(db, "p1", "c2", { archived: true });
  await drainQueue(db, 5_000);
  assert.deepEqual(await found(db, "p1", "photo"), []);
  await assert.rejects(postMessage(db, { channelId: "c2", authorId: "p1", text: "x", threadId: null }), { status: 409 });
  await changeChannel(db, "p1", "c2", { archived: false });
  await drainQueue(db, 5_000);
  assert.deepEqual(await found(db, "p1", "photo"), ["m5", "m6"]);
  await assert.rejects(changeChannel(db, "p2", "c2", { archived: true }), { status: 403 });
});

test("a rebuild in a branch keeps vectors, takes posts meanwhile, removes strays and switches at once", { skip }, async () => {
  const db = await fresh();
  await reef().namespace("shoal-messages-2025").write({ upsert_rows: [{ id: "stray", text: "photo stray", channel_id: "c1", ts: "2025-01-01T00:00:00Z", month: "2025-01" }] });
  const { open: old } = routeOf(db, "shoal-messages-2025");
  let posted: Promise<unknown> | undefined;
  const searches: number[] = [];
  const result = await rebuildIndex(db, ({ stage }) => {
    if (!stage) return;
    posted ??= postMessage(db, { channelId: "c1", authorId: "p3", text: "Posted during the rebuild.", threadId: null });
    void found(db, "p3", "photo").then(ids => searches.push(ids.length));
  });
  await posted;
  assert.ok(result.branched >= 4 && result.vectorsKept >= 8 && result.removed === 1, JSON.stringify(result));
  assert.notEqual(routeOf(db, "shoal-messages-2025").open, old);
  assert.deepEqual(await found(db, "p3", "photo"), ["m5", "m6"]);
  assert.equal((await found(db, "p3", "rebuild")).length, 1);
  assert.ok(searches.length > 0 && searches.every(count => count >= 2), "every search found the messages");
  db.exec("UPDATE index_jobs SET next_attempt = 0");
  await drainQueue(db, 5_000);
  const { namespaces } = await listNamespaces(db, { prefix: "shoal-", pageSize: 50 });
  assert.ok(!namespaces.some(({ namespace }) => namespace === old));
  assert.ok(namespaces.every(({ use }) => use === "live"));
});

test("the agent drafts in a branch of the memory, and only an accepted draft becomes known", { skip }, async () => {
  const db = await fresh();
  const { drafted } = await draftFromThread(db, "p3", "m1");
  assert.equal(drafted, 1);
  assert.deepEqual(await found(db, "p3", "thirty", "memory"), []);
  const { drafts: [draft] } = await listDrafts(db, "p2");
  assert.deepEqual([draft!.record.id, draft!.record.kind, draft!.draftedBy], ["r-m3", "decision", "p3"]);
  const sandbox = routeOf(db, "shoal-sandbox").open;
  assert.equal((await row(sandbox, "r-m3")).kind, "decision");
  await decideDraft(db, "p2", "r-m3", { accept: true, revision: draft!.record.revision! });
  await assert.rejects(decideDraft(db, "p1", "r-m3", { accept: false, revision: 1 }), { status: 404 });
  assert.deepEqual(await found(db, "p3", "thirty", "memory"), ["r-m3"]);
  await drainQueue(db, 5_000);
  assert.equal(await reef().namespace(sandbox).exists(), false);
  assert.equal((await draftFromThread(db, "p3", "m1")).drafted, 0);
});

test("drafts and documents go with their thread, and what is removed leaves the agent's branch too", { skip }, async () => {
  const db = await fresh();
  db.exec("UPDATE messages SET document_id = 'd1' WHERE id = 'm2'");
  await draftFromThread(db, "p3", "m1");
  await moveThreadTo(db, "p1", "m1", "c3");
  assert.deepEqual((await listDrafts(db, "p3")).drafts, []);
  assert.equal((await listDrafts(db, "p2")).drafts.length, 1);
  const sandbox = routeOf(db, "shoal-sandbox").open;
  assert.equal((await row(sandbox, "r-m3")).channel_id, "c3");
  assert.deepEqual([await found(db, "p3", "probes", "documents"), (await found(db, "p2", "probes", "documents")).length], [[], 1]);
  await removeMessage(db, "p1", "m3");
  await drainQueue(db, 5_000);
  assert.equal(await reef().namespace(sandbox).exists(), false);
});

test("of two replacements of a decision one is saved, and the old one is found as superseded", { skip }, async () => {
  const db = await fresh();
  await postMessage(db, { channelId: "c1", authorId: "p2", text: "Decision: we ship on Mondays.", threadId: null });
  const [id] = await found(db, "p2", "Mondays", "memory");
  const { revision } = store.memoryByIds(db, [id!]).get(id!)!;
  const results = await Promise.allSettled(["We ship on Tuesdays.", "We ship on Fridays."].map((text, index) => replaceDecision(db, index ? "p3" : "p1", id!, { text, revision: revision! })));
  assert.deepEqual(results.map(({ status }) => status), ["fulfilled", "rejected"]);
  assert.equal((results[1] as PromiseRejectedResult).reason.status, 409);
  assert.equal((await row("shoal-decisions", id!)).status, "superseded");
  assert.equal((await found(db, "p2", "Tuesdays", "memory")).length, 1);
});

test("an administrator removes what a person wrote in the channels they both can read, and nothing else", { skip }, async () => {
  const db = await fresh();
  db.exec("INSERT INTO channels (id, name, kind, topic) VALUES ('c5', 'union', 'private', ''); INSERT INTO memberships (channel_id, person_id) VALUES ('c5', 'p2'), ('c5', 'p3')");
  const { message } = await postMessage(db, { channelId: "c5", authorId: "p3", text: "The capybara vote is on Friday.", threadId: null });
  const rule = { kind: "person", personId: "p3" } as const;
  const preview = await previewRemoval(db, "p1", rule);
  assert.deepEqual([preview.messages, preview.indexed, preview.elsewhere], [3, 3, true]);
  assert.equal((await applyRemoval(db, "p1", rule, 3)).messages, 3);
  await drainQueue(db, 5_000);
  assert.deepEqual([await found(db, "p2", "capybara"), await found(db, "p2", "coffee")], [[message.id], []]);
  assert.equal(store.message(db, message.id)!.text, "The capybara vote is on Friday.");
  assert.deepEqual(auditEntries(db, "p1")[0]!.detail, { messages: 3, of: "p3", onlyReadable: true });
});

test("a person removes everything they wrote, and the count has what was moved out of their sight too", { skip }, async () => {
  const db = await fresh();
  await moveThreadTo(db, "p1", "m1", "c3");
  const rule = { kind: "person", personId: "p3" } as const;
  const preview = await previewRemoval(db, "p3", rule);
  assert.deepEqual([preview.messages, preview.indexed, preview.channels.map(({ id }) => id).sort()], [3, 2, ["c1", "c2"]]);
  await assert.rejects(applyRemoval(db, "p3", rule, 2), { status: 409 });
  assert.equal((await applyRemoval(db, "p3", rule, 3)).messages, 3);
  await drainQueue(db, 5_000);
  assert.deepEqual([await found(db, "p2", "thirty"), await found(db, "p2", "battery"), store.message(db, "m3")], [[], ["m2"], undefined]);
});

test("the record of a retention rule has every message, also when the person who set it has left the channel", { skip }, async () => {
  const db = await fresh();
  await changeChannel(db, "p1", "c3", { retentionDays: 30 });
  db.exec("DELETE FROM memberships WHERE channel_id = 'c3' AND person_id = 'p1'");
  assert.equal(await applyRetention(db), 1);
  assert.equal(auditEntries(db, "p2").find(({ action }) => action === "retention applied")!.detail.messages, 1);
});

test("a public thread goes to a private channel only if everybody who wrote in it can read it there", { skip }, async () => {
  const db = await fresh();
  await assert.rejects(moveThreadTo(db, "p2", "m1", "c3"), { status: 403 });
  assert.equal(store.message(db, "m1")!.channelId, "c1");
  assert.deepEqual(await found(db, "p3", "river"), ["m1"]);
  db.exec("INSERT INTO memberships (channel_id, person_id) VALUES ('c3', 'p3')");
  await moveThreadTo(db, "p2", "m1", "c3");
  assert.deepEqual([await found(db, "p2", "river"), store.canRead(db, "p3", store.message(db, "m3")!.channelId)], [["m1"], true]);
});

test("nothing that search needs can be switched off, and with everything else changed it still answers", { skip }, async () => {
  const db = await fresh();
  const needed = [["messages", "text", "regex"], ["messages", "text", "glob"], ["messages", "text", "fuzzy"], ["messages", "kind", "filterable"], ["messages", "conversation_id", "filterable"], ["memory", "status", "filterable"], ["memory", "topic", "filterable"], ["threads", "status", "filterable"]] as const;
  for (const [scope, attribute, option] of needed) {
    assert.throws(() => changeOption(db, "p1", { scope, attribute, option, value: false }), { status: 400 }, `${option} of ${attribute} in ${scope}`);
  }
  const { attributes } = await schemaView(db);
  for (const { scope, name, options, changeable } of attributes) for (const option of changeable) {
    if (option === "language" || option === "precision" || option === "stemming") continue;
    await changeOption(db, "p1", { scope, attribute: name, option: option as "fuzzy", value: !options[option as "fuzzy"] }).finished;
    assert.equal(operations(db)[0]!.state, "done", `${option} of ${name} in ${scope}: ${operations(db)[0]!.error}`);
  }
  await postMessage(db, { channelId: "c1", authorId: "p2", text: "OPS-1423 is about gateway.yaml and the spare trailer.", threadId: null });
  const viewer = viewerFor(db, "p2");
  for (const query of ["OPS-1423", "gateway.yaml", "OPS-1423 *way.y*", "\"spare trailer\"", "trailar"]) {
    assert.ok((await search(db, viewer, { query, scope: "messages", mode: "hybrid", sort: "relevance" }, { facets: true, correct: true })).hits.length > 0, query);
  }
  for (const scope of ["messages", "threads", "memory", "documents"] as const) {
    await search(db, viewer, { query: "", scope, mode: "text", sort: "newest", ...(scope === "messages" ? { kinds: ["decision"], onePerThread: true } : {}) });
  }
});

test("an option that an earlier version let somebody switch off can be switched on again", { skip }, async () => {
  const db = await fresh();
  saveOptions(db, "messages", "text", { glob: false });
  await rebuildIndex(db, () => {});
  await reef().namespace(routeOf(db, "shoal-messages-2025").open).updateSchema({ schema: { text: schemaFor(db, "messages").text! } });
  const text = async () => (await schemaView(db)).attributes.find(({ scope, name }) => scope === "messages" && name === "text")!;
  assert.deepEqual([(await text()).options.glob, (await text()).changeable.includes("glob")], [false, true]);
  await changeOption(db, "p1", { scope: "messages", attribute: "text", option: "glob", value: true }).finished;
  assert.deepEqual([(await text()).options.glob, (await text()).changeable.includes("glob")], [true, false]);
});

test("the list of namespaces has pages, and the year and size of each", { skip }, async () => {
  const db = await fresh();
  const first = await listNamespaces(db, { prefix: "shoal-messages-", pageSize: 1 });
  const second = await listNamespaces(db, { prefix: "shoal-messages-", pageSize: 1, cursor: first.nextCursor! });
  assert.deepEqual([...first.namespaces, ...second.namespaces].map(({ namespace, documents }) => [namespace, documents]), [["shoal-messages-2024", 4], ["shoal-messages-2025", 4]]);
  await assert.rejects(listNamespaces(db, { prefix: "other" }), { status: 400 });
});

test("an option changes in every namespace of its kind and stays for later writes", { skip }, async () => {
  const db = await fresh();
  const german = changeOption(db, "p1", { scope: "messages", attribute: "text", option: "language", value: "german" });
  await german.finished;
  assert.equal(operations(db)[0]!.state, "done");
  await postMessage(db, { channelId: "c1", authorId: "p2", text: "Die Häuser sind fertig.", threadId: null });
  const { attributes } = await schemaView(db);
  assert.equal(attributes.find(({ scope, name }) => scope === "messages" && name === "text")!.options.language, "german");
  assert.deepEqual(await found(db, "p2", "Haus"), (await found(db, "p2", "Häuser")));
  assert.throws(() => changeOption(db, "p1", { scope: "messages", attribute: "channel_id", option: "filterable", value: false }), { status: 400 });
  assert.equal(changeOption(db, "p1", { scope: "messages", attribute: "text", option: "precision", value: "f16" }).operation, null);
  assert.ok((await schemaView(db)).attributes.find(({ scope, name }) => scope === "messages" && name === "text")!.needsRebuild);
  await rebuildIndex(db, () => {});
  const text = (await schemaView(db)).attributes.find(({ scope, name }) => scope === "messages" && name === "text")!;
  assert.deepEqual([text.options.precision, text.options.language, text.needsRebuild], ["f16", "german", false]);
});

test("recall, plans and warming work on the live index", { skip }, async () => {
  const db = await fresh();
  const { recall } = await measureRecall(db, "p1", () => {}) as { recall: Record<string, number | null> };
  assert.equal(recall["shoal-messages-2024"], 1);
  const { plans, reef: calls } = await explainSearch(db, "p1", { query: "photo uploads", scope: "messages" });
  const { fromIndex } = await capabilities();
  // A newer Reef explains the requests that were really sent.
  assert.equal(plans.length, fromIndex ? 0 : 4);
  assert.ok(plans.every(({ plan }) => plan.length > 10) && calls.length > 0);
  const warmed = await warmIndex(db, () => {});
  if (!fromIndex) assert.equal(Object.keys(warmed.milliseconds as object).length, 5);
  else {
    assert.equal(warmed.accepted, 5);
    assert.ok(calls.every(call => call.paths?.length && call.plans?.length && !call.paths.includes("scan")), JSON.stringify(calls));
    const { reef: wildcard } = await explainSearch(db, "p1", { query: "upl*ds", scope: "messages" });
    assert.ok(wildcard.some(call => call.paths?.includes("scan") && call.plans?.some(plan => /reads every one: .*Regex/.test(plan))), JSON.stringify(wildcard));
  }
  assert.equal(await hintWarm(db), fromIndex);
  assert.equal(await hintWarm(db), false, "once is enough for a while");
  assert.equal(lastFinished(db, "warm"), null);
});

test("a rebuild that was interrupted goes on with its copies", { skip }, async () => {
  const db = await fresh();
  await assert.rejects(rebuildIndex(db, ({ stage }) => { if (stage?.startsWith("Copying shoal-threads")) throw new Error("the process ended"); }), /the process ended/);
  const copies = db.prepare("SELECT name, open FROM index_builds ORDER BY name").all();
  assert.ok(copies.length > 0);
  await postMessage(db, { channelId: "c1", authorId: "p3", text: "The hopper was painted between the two attempts.", threadId: null });
  assert.equal((await found(db, "p3", "hopper painted")).length > 0, true, "the old index is still in use");
  await rebuildIndex(db, () => {});
  for (const { name, open } of copies) assert.equal(routeOf(db, String(name)).open, open);
  assert.ok((await found(db, "p3", "hopper painted")).length > 0);
});

test("a backup is a private folder with both databases, and they open", { skip }, async () => {
  const db = await fresh();
  const before = { ...process.env };
  Object.assign(process.env, { REEF_DB: real.database, SHOAL_BACKUPS: path.join(real.folder, "backups"), REEF_PYTHON: process.env.REEF_PYTHON ?? "" });
  try {
    const { name } = await makeBackup(db, () => {});
    const folder = path.join(real.folder, "backups", String(name));
    assert.deepEqual(readdirSync(folder).sort(), ["reef.sqlite3", "shoal.db"]);
    assert.equal(statSync(folder).mode & 0o077, 0, "nobody else on the machine may look into it");
    const copy = new DatabaseSync(path.join(folder, "shoal.db"), { readOnly: true });
    assert.equal(copy.prepare("SELECT count(*) AS n FROM messages").get()!.n, 8);
    copy.close();
    process.env.REEF_DB = path.join(real.folder, "missing.sqlite3");
    await assert.rejects(makeBackup(db, () => {}), /where it runs/);
  } finally { for (const key of ["REEF_DB", "SHOAL_BACKUPS", "REEF_PYTHON"]) { if (before[key] === undefined) delete process.env[key]; else process.env[key] = before[key]; } }
});

test("later backups add what is new, exports leave encrypted channels out, and both can be restored", { skip }, async t => {
  const db = await fresh("private-channels");
  const before = { ...process.env };
  let other: typeof real | undefined;
  let halted = false;
  Object.assign(process.env, { REEF_DB: real.database, SHOAL_BACKUPS: path.join(real.folder, "more-backups") });
  try {
    if (!canRun("chunkstore")) {
      await assert.rejects(makeIncrementalBackup(db, () => {}), /no command/);
      await assert.rejects(exportNamespaces(db, () => {}), /no command/);
      return t.skip("This Reef is the released one.");
    }
    const first = await makeIncrementalBackup(db, () => {});
    await postMessage(db, { channelId: "c1", authorId: "p2", text: "Written between the backups.", threadId: null });
    const second = await makeIncrementalBackup(db, () => {});
    assert.notEqual(first.name, second.name);
    const folder = path.join(process.env.SHOAL_BACKUPS!, "incremental");
    assert.equal(statSync(folder).mode & 0o077, 0);
    const count = (name: string) => { const copy = new DatabaseSync(path.join(folder, "app", `${name}.db`), { readOnly: true }); try { return copy.prepare("SELECT count(*) AS n FROM messages").get()!.n; } finally { copy.close(); } };
    assert.deepEqual([count(first.name), count(second.name)], [8, 9]);

    const exported = await exportNamespaces(db, () => {});
    assert.ok(exported.leftOut > 0);
    const files = path.join(process.env.SHOAL_BACKUPS!, exported.name);
    const texts = readdirSync(files).map(file => { assert.equal(statSync(path.join(files, file)).mode & 0o077, 0); return readFileSync(path.join(files, file), "utf8"); }).join("");
    assert.match(texts, /photo uploads/);
    assert.doesNotMatch(texts, /zebrafinch/);

    // The older backup does not know the later message.
    const rows = (await reef().namespace(routeOf(db, "shoal-messages-2025").open).metadata()).approx_row_count;
    const python = reefPython(reefFolder()!);
    const target = path.join(real.folder, "restored.sqlite3");
    const command = (...values: string[]) => { const { status, stderr } = spawnSync(python, ["-m", ...values], { cwd: reefFolder()!, encoding: "utf8", env: { ...process.env, REEF_KEYS_FILE: path.join(real.folder, "keys.json") } }); assert.equal(status, 0, stderr); };
    command("reef.chunkstore", "restore", path.join(folder, "manifests", `${second.name}.json`), "--output", target);
    command("reef.index", "check", "--db", target);
    command("reef.export", "load", "loaded-2025", "--input", path.join(files, `${routeOf(db, "shoal-messages-2025").open}.ndjson`), "--db", target);
    await real.halt();
    halted = true;
    other = await startRealReef({ REEF_DB: target, REEF_KEYS_FILE: path.join(real.folder, "keys.json") });
    assert.equal((await new Turbopuffer({ baseURL: process.env.REEF_URL!, apiKey: process.env.REEF_API_KEY! }).namespace("loaded-2025").metadata()).approx_row_count, rows);
    assert.equal((await new Turbopuffer({ baseURL: process.env.REEF_URL!, apiKey: process.env.REEF_API_KEY! }).namespace(routeOf(db, "shoal-messages-2025").open).metadata()).approx_row_count, rows);
  } finally {
    for (const key of ["REEF_DB", "SHOAL_BACKUPS", "REEF_URL"]) { if (before[key] === undefined) delete process.env[key]; else process.env[key] = before[key]; }
    if (halted) { await other?.stop(); await real.resume(); }
  }
});

test("Reef knows every language that the Index page offers", { skip }, async () => {
  for (const language of languages) {
    const namespace = reef().namespace(`language-${language}`);
    await namespace.write({ upsert_rows: [{ id: "1", text: "word" }], schema: { text: withOptions({ type: "string" }, { search: true, language }) } });
    await namespace.deleteAll();
  }
});

test("with a key, private channels are in encrypted namespaces, and members find them as before", { skip }, async () => {
  const db = await fresh("private-channels");
  const route = routeOf(db, "shoal-messages-2025");
  assert.equal(route.sealed, "shoal-messages-2025-private");
  const ids = async (name: string) => (await reef().namespace(name).query({ rank_by: ["id", "asc"], limit: 10 })).rows!.map(({ id }) => id);
  assert.deepEqual([await ids(route.open), await ids(route.sealed!)], [["m4", "m6"], ["m7", "m8"]]);
  assert.equal(((await reef().namespace(route.sealed!).metadata()).encryption as { mode?: string }).mode, "customer-managed");
  assert.deepEqual([await found(db, "p2", "zebrafinch"), await found(db, "p3", "zebrafinch")], [["m7", "m8"], []]);
  const { message } = await postMessage(db, { channelId: "c3", authorId: "p1", text: "The zebrafinch plan is ready.", threadId: null });
  assert.equal((await found(db, "p2", "zebrafinch")).length, 3);
  await removeMessage(db, "p1", message.id);
  // A public thread that goes to a private channel leaves the open namespace.
  await moveThreadTo(db, "p1", "m1", "c3");
  assert.ok(!(await ids("shoal-messages-2024")).includes("m1") && (await ids("shoal-messages-2024-private")).includes("m1"));
  assert.deepEqual([await found(db, "p2", "river"), await found(db, "p3", "river")], [["m1"], []]);
  const result = await rebuildIndex(db, () => {});
  assert.ok(result.vectorsKept >= 7, JSON.stringify(result));
  assert.deepEqual([await found(db, "p2", "zebrafinch"), await found(db, "p3", "zebrafinch")], [["m7", "m8"], []]);
});

test("a key that is added later takes effect with a rebuild", { skip }, async () => {
  const db = await fresh();
  process.env.SHOAL_PRIVATE_KEY_NAME = "private-channels";
  assert.equal(routeOf(db, "shoal-messages-2025").sealed, null);
  const { rows, vectorsKept, removed } = await rebuildIndex(db, () => {});
  assert.deepEqual([vectorsKept, removed], [rows, 0], "Reef copies the rows into encrypted namespaces, so nothing is embedded again");
  const { open, sealed } = routeOf(db, "shoal-messages-2025");
  const ids = async (name: string) => (await reef().namespace(name).query({ rank_by: ["id", "asc"], limit: 10 })).rows!.map(({ id }) => id);
  assert.deepEqual([await ids(open), await ids(sealed!)], [["m4", "m6"], ["m7", "m8"]]);
  assert.equal(((await reef().namespace(sealed!).metadata()).encryption as { mode?: string }).mode, "customer-managed");
  assert.deepEqual([await found(db, "p2", "zebrafinch"), await found(db, "p3", "zebrafinch")], [["m7", "m8"], []]);
});

test("a copy that a rebuild could not finish is deleted, and people go on with the index they had", { skip }, async () => {
  const db = await fresh();
  process.env.SHOAL_PRIVATE_KEY_NAME = "a-key-that-reef-does-not-have";
  await assert.rejects(rebuildIndex(db, () => {}));
  delete process.env.SHOAL_PRIVATE_KEY_NAME;
  const names = async () => (await reef().namespaces({ prefix: "shoal-" })).namespaces.map(({ id }) => id).filter(id => !routes(db).some(({ open }) => open === id));
  assert.equal((await names()).length, 1, "the half of a successor");
  assert.equal(db.prepare("SELECT COUNT(*) AS n FROM index_builds").get()!.n, 0);
  db.exec("UPDATE index_jobs SET next_attempt = 0");
  await drainQueue(db, 5_000);
  assert.deepEqual([await names(), await found(db, "p3", "photo")], [[], ["m5", "m6"]]);
});

test("posts are kept while Reef is away and found when it is back", { skip }, async () => {
  const db = await fresh();
  await real.halt();
  const { message } = await postMessage(db, { channelId: "c1", authorId: "p2", text: "Written during the outage.", threadId: null });
  assert.equal(message.state!.indexing, true);
  await real.resume();
  db.exec("UPDATE index_jobs SET next_attempt = 0");
  await drainQueue(db, 10_000);
  assert.deepEqual(await found(db, "p3", "outage"), [message.id]);
});
