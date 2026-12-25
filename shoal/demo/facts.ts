/** What a correct answer looks like, worked out from the app database and the generator's ground truth, never from Reef. */
import { DatabaseSync, type SQLInputValue } from "node:sqlite";

export interface MessageFact { id: string; channelId: string; authorId: string; ts: string; text: string; threadId: string | null; kind: string; topic: string | null }
export interface Truth { question: string; viewerId: string; expected: string[]; forbidden: string[]; sources: string[] }
export interface RecordFact { id: string; kind: string; statement: string; status: string; channelId: string; ownerId: string | null; ts: string; topic: string }

const messageColumns = "id, channel_id AS channelId, author_id AS authorId, ts, text, thread_id AS threadId, kind, topic";
const recordColumns = "id, kind, statement, status, channel_id AS channelId, owner_id AS ownerId, ts, topic";

export class Facts {
  private readonly db: DatabaseSync;

  constructor(file: string) {
    this.db = new DatabaseSync(file, { readOnly: true });
  }

  all<T>(sql: string, ...values: SQLInputValue[]): T[] {
    return this.db.prepare(sql).all(...values) as T[];
  }

  /** The planted fact behind a question of the evaluation. */
  truth(question: string): Truth {
    const [row] = this.all<{ viewerId: string; expected: string; forbidden: string; sources: string }>(
      "SELECT viewer_id AS viewerId, expected, forbidden, sources FROM ground_truth WHERE question = ?", question);
    if (!row) throw new Error(`The generator planted no answer to "${question}".`);
    return { question, viewerId: row.viewerId, expected: JSON.parse(row.expected), forbidden: JSON.parse(row.forbidden), sources: JSON.parse(row.sources) };
  }

  person = (id: string): string => this.one<{ name: string }>("SELECT name FROM people WHERE id = ?", id).name;
  channelName = (id: string): string => this.one<{ name: string }>("SELECT name FROM channels WHERE id = ?", id).name;
  channelId = (name: string): string => this.one<{ id: string }>("SELECT id FROM channels WHERE name = ?", name).id;
  message = (id: string): MessageFact => this.one<MessageFact>(`SELECT ${messageColumns} FROM messages WHERE id = ?`, id);
  document = (id: string) => this.one<{ title: string; body: string }>("SELECT title, body FROM documents WHERE id = ?", id);
  get admin(): string { return this.one<{ name: string }>("SELECT name FROM people ORDER BY is_admin DESC, name").name; }

  one<T>(sql: string, ...values: SQLInputValue[]): T {
    const [row] = this.all<T>(sql, ...values);
    if (row === undefined) throw new Error(`Nothing found for ${sql} (${values.join(", ")})`);
    return row;
  }

  members = (channel: string): string[] =>
    this.all<{ name: string }>("SELECT p.name FROM memberships m JOIN people p ON p.id = m.person_id WHERE m.channel_id = ?", this.channelId(channel)).map(row => row.name);

  private readable(viewer: string): Set<string> {
    return new Set(this.all<{ id: string }>(`SELECT c.id FROM channels c WHERE c.kind = 'public'
      OR EXISTS (SELECT 1 FROM memberships m JOIN people p ON p.id = m.person_id WHERE m.channel_id = c.id AND p.name = ?)`, viewer).map(row => row.id));
  }

  /** Messages a person may read, newest first, optionally narrowed by a word pattern and an SQL condition. */
  messages(viewer: string, pattern?: RegExp, where = "1", ...values: SQLInputValue[]): MessageFact[] {
    const readable = this.readable(viewer);
    return this.all<MessageFact>(`SELECT ${messageColumns} FROM messages WHERE ${where} ORDER BY ts DESC, id DESC`, ...values)
      .filter(message => readable.has(message.channelId) && (!pattern || pattern.test(message.text)));
  }

  records(viewer: string, where = "1", ...values: SQLInputValue[]): RecordFact[] {
    const readable = this.readable(viewer);
    return this.all<RecordFact>(`SELECT ${recordColumns} FROM memory WHERE ${where} ORDER BY ts DESC`, ...values).filter(record => readable.has(record.channelId));
  }
}

export function countBy<T>(items: T[], key: (item: T) => string): Map<string, number> {
  const counts = new Map<string, number>();
  for (const item of items) counts.set(key(item), (counts.get(key(item)) ?? 0) + 1);
  return counts;
}

/** The entry with the highest count. */
export const most = (counts: Map<string, number>): [string, number] => [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]!;
