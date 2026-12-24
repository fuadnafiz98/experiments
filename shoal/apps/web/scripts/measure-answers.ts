/**
 * How often the scripted agent cites the right record, and how often it says that it found nothing when there is nothing. For somebody in
 * no private channel. Needs the generated demo company and its index in a running Reef:
 * npx tsx apps/web/scripts/measure-answers.ts [--list]
 */
import { runAgent } from "../lib/agent";
import { database } from "../lib/db";
import { answerable, laterAnswerable, laterUnanswerable, unanswerable } from "../lib/testing/answer-examples";
import { halves } from "../lib/testing/closeness-examples";

const db = database();
const { id: viewerId } = db.prepare("SELECT id FROM people p WHERE is_admin = 0 AND NOT EXISTS (SELECT 1 FROM memberships m JOIN channels c ON c.id = m.channel_id WHERE m.person_id = p.id AND c.kind = 'private') ORDER BY id LIMIT 1").get() as { id: string };
const answer = (question: string) => runAgent(db, { question, viewerId }, { mode: "demo" });

async function measure(name: string, known: typeof answerable, unknown: string[]): Promise<void> {
  const wrong: string[] = [];
  let [right, refused] = [0, 0];
  for (const { topic, question } of known) {
    const sources = (db.prepare("SELECT source_message_id AS id FROM memory WHERE topic = ?").all(topic) as { id: string }[]).map(({ id }) => id);
    if (!sources.length) throw new Error(`Nothing is recorded about ${topic}.`);
    const { answer: text, citations } = await answer(question);
    if (citations.some(({ id }) => sources.includes(id))) right++; else wrong.push(`  ${question} -> ${text.replaceAll("\n", " ").slice(0, 160)}`);
  }
  for (const question of unknown) {
    const { answer: text, citations } = await answer(question);
    if (!citations.length) refused++; else wrong.push(`  ${question} -> ${text.replaceAll("\n", " ").slice(0, 160)}`);
  }
  console.log(`${name}: right ${right} of ${known.length}, nothing found ${refused} of ${unknown.length} without an answer`);
  if (process.argv.includes("--list")) console.log(wrong.join("\n"));
}

const [known, unknown] = [halves(answerable), halves(unanswerable)];
await measure("tuning half", known.tuning, unknown.tuning);
await measure("held-out half", known.heldOut, unknown.heldOut);
await measure("later set", laterAnswerable, laterUnanswerable);
process.exit(0);
