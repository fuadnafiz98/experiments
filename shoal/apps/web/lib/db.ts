/** The app database: source of truth for everything Reef indexes. */
import { existsSync, mkdirSync } from "node:fs";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";

const schema = `
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, handle TEXT NOT NULL UNIQUE, title TEXT NOT NULL, team TEXT NOT NULL, is_admin INTEGER NOT NULL DEFAULT 0
);
-- Salted hashes only. is_sample marks the passphrase that everybody in the generated company shares.
CREATE TABLE IF NOT EXISTS credentials (
  person_id TEXT PRIMARY KEY REFERENCES people(id), salt TEXT NOT NULL, hash TEXT NOT NULL, is_sample INTEGER NOT NULL DEFAULT 0
) WITHOUT ROWID;
-- Sessions that were signed out before they expired.
CREATE TABLE IF NOT EXISTS ended_sessions (id TEXT PRIMARY KEY, expires INTEGER NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS channels (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL CHECK (kind IN ('public', 'private', 'dm')), topic TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memberships (
  channel_id TEXT NOT NULL REFERENCES channels(id), person_id TEXT NOT NULL REFERENCES people(id), PRIMARY KEY (channel_id, person_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY, channel_id TEXT NOT NULL REFERENCES channels(id), author_id TEXT NOT NULL REFERENCES people(id), ts TEXT NOT NULL,
  text TEXT NOT NULL, thread_id TEXT, is_root INTEGER NOT NULL DEFAULT 0, reply_count INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL DEFAULT 'message', topic TEXT, document_id TEXT
);
CREATE INDEX IF NOT EXISTS messages_channel ON messages(channel_id, ts, id);
CREATE INDEX IF NOT EXISTS messages_time ON messages(ts);
CREATE INDEX IF NOT EXISTS messages_thread ON messages(thread_id, ts) WHERE thread_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS messages_topic ON messages(topic) WHERE topic IS NOT NULL;
CREATE TABLE IF NOT EXISTS threads (
  id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, started_ts TEXT NOT NULL, last_ts TEXT NOT NULL, message_count INTEGER NOT NULL,
  participants TEXT NOT NULL, summary TEXT NOT NULL, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
  id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, author_id TEXT NOT NULL, ts TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memory (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, statement TEXT NOT NULL, status TEXT NOT NULL, channel_id TEXT NOT NULL, thread_id TEXT,
  owner_id TEXT, ts TEXT NOT NULL, topic TEXT NOT NULL, source_message_id TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS memory_topic ON memory(topic);
CREATE TABLE IF NOT EXISTS index_progress (target TEXT PRIMARY KEY, last_position INTEGER NOT NULL, rows INTEGER NOT NULL);
-- Only the evaluation reads this table. The app and the agent never do.
CREATE TABLE IF NOT EXISTS ground_truth (
  id TEXT PRIMARY KEY, category TEXT NOT NULL, question TEXT NOT NULL, viewer_id TEXT NOT NULL,
  expected TEXT NOT NULL, forbidden TEXT NOT NULL, sources TEXT NOT NULL
);
`;

export function databasePath(): string {
  if (process.env.SHOAL_DB) return path.resolve(process.env.SHOAL_DB);
  const root = existsSync("apps/web") ? process.cwd() : path.resolve(process.cwd(), "../..");
  return path.join(root, "data", "shoal.db");
}

export function openDatabase(file = databasePath()): DatabaseSync {
  if (file !== ":memory:") mkdirSync(path.dirname(file), { recursive: true });
  const db = new DatabaseSync(file);
  db.exec("PRAGMA journal_mode = WAL; PRAGMA synchronous = NORMAL; PRAGMA busy_timeout = 5000;");
  db.exec(schema);
  return db;
}

let shared: DatabaseSync | undefined;

/** The process-wide connection used by API routes and the page guard. */
export function database(): DatabaseSync {
  shared ??= openDatabase();
  return shared;
}

export function transaction<T>(db: DatabaseSync, work: () => T): T {
  db.exec("BEGIN IMMEDIATE");
  try {
    const result = work();
    db.exec("COMMIT");
    return result;
  } catch (error) {
    db.exec("ROLLBACK");
    throw error;
  }
}
