/**
 * Does help find what the search page itself does not? Uses texts that were written before help existed: the 60 descriptions of
 * eval/paraphrases.json. Somebody searches messages with each of them. Vectors only, no chat model: npm run eval:help
 */
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { runAgent } from "../apps/web/lib/agent";
import type { SearchHit, SearchRequest, SearchScope } from "../apps/web/lib/contract";
import { database } from "../apps/web/lib/db";
import { viewerFor } from "../apps/web/lib/scoped";
import { search } from "../apps/web/lib/search";
import { searchHelp } from "../apps/web/lib/search-help";
import * as store from "../apps/web/lib/store";
import { loadEnvironment } from "./environment";

const viewerId = "p1";
const looksAt = 5;

loadEnvironment();
const db = database();
const folder = path.resolve(import.meta.dirname, "../eval");
const descriptions = JSON.parse(readFileSync(path.join(folder, "paraphrases.json"), "utf8")) as { scope: SearchScope; id: string; topic: string; query: string }[];
const viewer = viewerFor(db, viewerId);

/** Everything that tells the same story: the records of the topic, their messages and threads, and the document. */
function targetsOf({ scope, id, topic }: (typeof descriptions)[number]): Set<string> {
  const messages = store.topicMessages(db, topic);
  return new Set([...messages.flatMap(message => [message.id, `r-${message.id}`, ...(message.threadId ? [message.threadId] : [])]), scope === "documents" ? id.split("-")[0]! : id]);
}

interface Outcome { id: string; scope: SearchScope; query: string; fit: string | null; search: boolean; help: boolean; agent: boolean; sure: boolean; searchMs: number; helpMs: number | null }
const outcomes: Outcome[] = [];
for (const item of descriptions) {
  const targets = targetsOf(item);
  const among = (hits: SearchHit[]) => hits.slice(0, looksAt).some(hit => targets.has(hit.id) || (hit.threadId !== null && targets.has(hit.threadId)));
  const request: SearchRequest = { query: item.query, scope: "messages", mode: "hybrid", sort: "relevance", limit: 20 };
  const plain = await search(db, viewer, request, { facets: true, correct: true });
  const help = plain.fit === "words" ? null : await searchHelp(db, viewer, request, { rewriter: null, rewrite: false });
  const { answer, citations } = await runAgent(db, { question: item.query, viewerId }, { mode: "demo" });
  outcomes.push({ id: item.id, scope: item.scope, query: item.query, fit: plain.fit, search: among(plain.hits), help: help !== null && among(help.hits), agent: citations.some(({ id, threadId }) => targets.has(id) || (threadId !== null && targets.has(threadId))), sure: !answer.startsWith("I found nothing close"), searchMs: plain.tookMs, helpMs: help?.tookMs ?? null });
}
writeFileSync(path.join(folder, "results-help.json"), `[\n${outcomes.map(item => JSON.stringify(item)).join(",\n")}\n]\n`);

const count = (test: (item: (typeof outcomes)[number]) => boolean) => outcomes.filter(test).length;
console.log(`Of ${outcomes.length} descriptions, the first ${looksAt} messages held the target for ${count(item => item.search)}, messages or help for ${count(item => item.search || item.help)}.`);
console.log(`Help was offered for ${count(item => item.helpMs !== null)} and held the target for ${count(item => item.help)}. The scripted agent cited it for ${count(item => item.agent)}, for ${count(item => item.agent && item.sure)} without a reservation.`);
db.close();
