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
CREATE TABLE IF NOT EXISTS reactions (
  message_id TEXT NOT NULL, person_id TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY (message_id, name, person_id)
) WITHOUT ROWID;
-- Who removed, archived or changed what. It holds counts and never texts.
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, person_id TEXT NOT NULL, action TEXT NOT NULL, channel_id TEXT, channel_name TEXT, channel_kind TEXT, detail TEXT NOT NULL
);
-- What Reef still has to be told, see queue.ts. A row goes when its write has landed.
CREATE TABLE IF NOT EXISTS index_jobs (
  id INTEGER PRIMARY KEY AUTOINCREMENT, lane TEXT NOT NULL, priority INTEGER NOT NULL, work TEXT NOT NULL, person_id TEXT, channel_id TEXT,
  created INTEGER NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, next_attempt INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0, error TEXT
);
CREATE INDEX IF NOT EXISTS index_jobs_lane ON index_jobs(lane, priority, id);
-- Which namespaces in Reef hold a namespace of Shoal: the open one and, with a key, the encrypted one for private channels.
CREATE TABLE IF NOT EXISTS index_namespaces (name TEXT PRIMARY KEY, open TEXT NOT NULL, sealed TEXT) WITHOUT ROWID;
-- The copies that a rebuild fills while searches still read the old ones.
CREATE TABLE IF NOT EXISTS index_builds (name TEXT PRIMARY KEY, open TEXT NOT NULL, sealed TEXT, branched INTEGER NOT NULL, position INTEGER NOT NULL DEFAULT 0) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS index_options (scope TEXT NOT NULL, attribute TEXT NOT NULL, options TEXT NOT NULL, PRIMARY KEY (scope, attribute)) WITHOUT ROWID;
-- Long work for administrators, with its progress.
CREATE TABLE IF NOT EXISTS operations (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, person_id TEXT, state TEXT NOT NULL, stage TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0, started INTEGER NOT NULL, finished INTEGER, error TEXT, result TEXT
);
`;

/** Columns that a database from an earlier version does not have yet. `version` counts edits of the text, `revision` every change that the index has to follow. */
const addedColumns: [table: string, column: string, definition: string][] = [
  ["channels", "archived_ts", "TEXT"], ["channels", "retention_days", "INTEGER"],
  ["messages", "version", "INTEGER NOT NULL DEFAULT 1"], ["messages", "revision", "INTEGER NOT NULL DEFAULT 1"], ["messages", "edited_ts", "TEXT"],
  ["messages", "removed_ts", "TEXT"], ["messages", "pinned_ts", "TEXT"],
  ["threads", "chosen_status", "TEXT"],
  ["memory", "revision", "INTEGER NOT NULL DEFAULT 1"], ["memory", "drafted_by", "TEXT"],
];

function addColumns(db: DatabaseSync): void {
  const missing = () => addedColumns.filter(([table, column]) => !(db.prepare(`PRAGMA table_info(${table})`).all() as { name: string }[]).some(({ name }) => name === column));
  if (!missing().length) return;
  // Another process may have opened the same file at the same time, so look again inside the transaction.
  transaction(db, () => { for (const [table, column, definition] of missing()) db.exec(`ALTER TABLE ${table} ADD COLUMN ${column} ${definition}`); });
}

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
  addColumns(db);
  if (file !== ":memory:") opened.shoalDatabase ??= db;
  return db;
}

/** On the global object, because Next.js loads this module once per bundle, and the queue of index writes must exist once per process. */
const opened = globalThis as { shoalDatabase?: DatabaseSync };

/** The process-wide connection used by API routes and the page guard. */
export const database = (): DatabaseSync => opened.shoalDatabase ?? openDatabase();

/** The connection of this process if there is one. Requests to Reef look up in it where a namespace is. */
export const openedDatabase = (): DatabaseSync | undefined => opened.shoalDatabase?.isOpen ? opened.shoalDatabase : undefined;

/** Lets tests use a database in memory as the one of the process. */
export const useDatabase = (db: DatabaseSync | undefined): void => { opened.shoalDatabase = db; };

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
