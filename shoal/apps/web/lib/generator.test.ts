import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { categories, generateCompany } from "../../../scripts/company/generate";

const digest = (value: unknown) => createHash("sha256").update(JSON.stringify(value)).digest("hex");
const company = generateCompany(7, "small");
const messages = new Map(company.messages.map(message => [message.id, message]));

test("the same seed gives the same company, another seed a different one", () => {
  assert.equal(digest(generateCompany(7, "small")), digest(company));
  assert.notEqual(digest(generateCompany(8, "small")), digest(company));
});

test("sizes and references hold", () => {
  assert.ok(company.messages.length >= 20_000);
  assert.ok(company.people.length >= 55);
  const channels = new Map(company.channels.map(channel => [channel.id, channel]));
  for (const message of company.messages) {
    assert.ok(channels.get(message.channelId)!.memberIds.includes(message.authorId), "authors are members");
    if (message.threadId) assert.equal(messages.get(message.threadId)?.isRoot, true);
  }
  for (const thread of company.threads) {
    assert.equal(messages.get(thread.id)!.replyCount, thread.messageCount - 1);
    assert.equal(messages.get(thread.id)!.ts, thread.startedTs);
  }
});

test("every category has questions and sources state the expected answer", () => {
  assert.ok(company.groundTruth.length >= 120);
  for (const category of categories) assert.ok(company.groundTruth.some(item => item.category === category), category);
  const names = new Map(company.people.map(person => [person.handle, person.name]));
  const documents = new Map(company.documents.map(document => [document.id, document.body]));
  for (const truth of company.groundTruth.filter(item => item.sources.length)) {
    const text = truth.sources.map(id => messages.get(id)?.text ?? documents.get(id)).join(" ").replace(/@([a-z]+\.[a-z]+)/g, (_, handle: string) => names.get(handle)!).toLowerCase();
    for (const value of [...truth.expected, ...truth.forbidden]) assert.ok(text.includes(value.toLowerCase()), `${truth.question}: ${value}`);
  }
});

test("only the latest decision on a topic is current", () => {
  const decisions = Map.groupBy(company.memory.filter(record => record.kind === "decision"), record => record.topic);
  for (const [topic, records] of decisions) {
    const sorted = [...records].sort((a, b) => a.ts.localeCompare(b.ts));
    assert.deepEqual(sorted.map(record => record.status), sorted.map((_, index) => index === sorted.length - 1 ? "resolved" : "superseded"), topic);
  }
});

test("private facts are asked by someone outside the channel", () => {
  const channels = new Map(company.channels.map(channel => [channel.id, channel]));
  for (const truth of company.groundTruth.filter(item => item.category === "private fact")) {
    const channel = channels.get(messages.get(truth.sources[0])!.channelId)!;
    assert.equal(channel.kind, "private");
    assert.ok(!channel.memberIds.includes(truth.viewerId));
  }
});
