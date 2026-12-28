import type { DatabaseSync } from "node:sqlite";
import type { Company } from "./generate";

type Cell = string | number | null;

export function saveCompany(db: DatabaseSync, company: Company): void {
  const insertAll = (table: string, columns: string[], rows: Iterable<Cell[]>) => {
    const statement = db.prepare(`INSERT INTO ${table} (${columns.join(", ")}) VALUES (${columns.map(() => "?").join(", ")})`);
    for (const row of rows) statement.run(...row);
  };
  insertAll("people", ["id", "name", "handle", "title", "team", "is_admin"],
    company.people.map(p => [p.id, p.name, p.handle, p.title, p.team, Number(p.isAdmin)]));
  insertAll("channels", ["id", "name", "kind", "topic"], company.channels.map(c => [c.id, c.name, c.kind, c.topic]));
  insertAll("memberships", ["channel_id", "person_id"], company.channels.flatMap(c => c.memberIds.map(id => [c.id, id])));
  insertAll("messages", ["id", "channel_id", "author_id", "ts", "text", "thread_id", "is_root", "reply_count", "kind", "topic", "document_id"],
    company.messages.map(m => [m.id, m.channelId, m.authorId, m.ts, m.text, m.threadId, Number(m.isRoot), m.replyCount, m.kind, m.topic, m.documentId]));
  insertAll("threads", ["id", "channel_id", "started_ts", "last_ts", "message_count", "participants", "summary", "status"],
    company.threads.map(t => [t.id, t.channelId, t.startedTs, t.lastTs, t.messageCount, JSON.stringify(t.participants), t.summary, t.status]));
  insertAll("documents", ["id", "channel_id", "author_id", "ts", "title", "body"],
    company.documents.map(d => [d.id, d.channelId, d.authorId, d.ts, d.title, d.body]));
  insertAll("memory", ["id", "kind", "statement", "status", "channel_id", "thread_id", "owner_id", "ts", "topic", "source_message_id"],
    company.memory.map(r => [r.id, r.kind, r.statement, r.status, r.channelId, r.threadId, r.ownerId, r.ts, r.topic, r.sourceMessageId]));
  insertAll("ground_truth", ["id", "category", "question", "viewer_id", "expected", "forbidden", "sources"],
    company.groundTruth.map(g => [g.id, g.category, g.question, g.viewerId, JSON.stringify(g.expected), JSON.stringify(g.forbidden), JSON.stringify(g.sources)]));
}
