/** A real Reef in a folder of its own, for tests of what the stand-in cannot know: conditions, branches, copies and encryption. */
import { spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { createServer, type AddressInfo } from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { openDatabase, transaction, useDatabase } from "../db";
import { indexTarget, indexTargets } from "../indexer";
import { reefFolder, reefPython } from "../reef-folder";
import * as store from "../store";

const folder = reefFolder() ?? "";
const python = reefPython(folder);

/** The reason to skip these tests, or false. With SHOAL_REQUIRE_REEF=1, as in continuous integration, they fail instead. */
export const withoutReef: string | false = folder && spawnSync(python, ["-c", "import uvicorn, fastapi"], { cwd: folder }).status === 0
  ? false : "needs ../reef, or another in SHOAL_REEF_DIR, and its Python environment (REEF_PYTHON)";
if (withoutReef && process.env.SHOAL_REQUIRE_REEF === "1") throw new Error(`SHOAL_REQUIRE_REEF is set, but there is no Reef to test with: a Python with uvicorn and fastapi is needed. REEF_PYTHON is ${process.env.REEF_PYTHON ? "set to one without them" : "not set"}.`);

/** Reef refuses short keys. */
const apiKey = "key-of-the-tests-only";

const freePort = () => new Promise<number>(resolve => {
  const server = createServer().listen(0, "127.0.0.1", () => { const { port } = server.address() as AddressInfo; server.close(() => resolve(port)); });
});

export async function startRealReef(environment: Record<string, string> = {}) {
  const data = mkdtempSync(path.join(tmpdir(), "shoal-reef-"));
  const port = await freePort();
  writeFileSync(path.join(data, "keys.json"), JSON.stringify({ "private-channels": randomBytes(32).toString("base64") }), { mode: 0o600 });
  const database = path.join(data, "reef.sqlite3");
  let child = run();
  let log = "";
  function run() {
    const { REEF_EMBED_URL: _url, REEF_EMBED_MODEL: _model, ...inherited } = process.env;
    const started = spawn(python, ["-m", "uvicorn", "reef.api:create_app", "--factory", "--host", "127.0.0.1", "--port", String(port), "--no-access-log", "--log-level", "error"], {
      cwd: folder, stdio: ["ignore", "ignore", "pipe"], env: { ...inherited, REEF_DB: database, REEF_API_KEY: apiKey, REEF_KEYS_FILE: path.join(data, "keys.json"), OPENBLAS_NUM_THREADS: "1",
        // A misspelled attribute in a filter is an error then. The released Reef does not know the setting and ignores it.
        REEF_EXTENSIONS: "strict-filters,max-distance", ...environment },
    });
    started.stderr.on("data", (chunk: Buffer) => { log = (log + chunk.toString()).slice(-2_000); });
    return started;
  }
  process.env.REEF_URL = `http://127.0.0.1:${port}`;
  process.env.REEF_API_KEY = apiKey;
  delete process.env.REEF_EMBED_MODEL;
  const ready = async () => {
    for (let i = 0; i < 300; i++) {
      if (await fetch(`${process.env.REEF_URL}/v1/namespaces`, { headers: { Authorization: `Bearer ${apiKey}` } }).then(answer => answer.ok, () => false)) return;
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    child.kill();
    throw new Error(`Reef did not start. ${log}`);
  };
  const halt = () => new Promise<void>(resolve => { child.once("exit", () => resolve()); child.kill(); });
  await ready();
  return {
    database, folder: data, halt,
    /** Starts it again with the same data. */
    resume: async () => { child = run(); await ready(); },
    stop: async () => { if (child.exitCode === null && child.signalCode === null) await halt(); rmSync(data, { recursive: true, force: true }); },
  };
}

/**
 * A few people and channels. p1 is an administrator. p1 and p2 are in the private channel c3 and in the direct message c4, p3 is in
 * neither. A thread in c1 decides about the sampling interval, and c2 has old and new messages.
 */
export function smallCompany() {
  const db = openDatabase(":memory:");
  useDatabase(db);
  transaction(db, () => {
    for (const [id, name, admin] of [["p1", "Quill Coppergate", 1], ["p2", "Orla Quillon", 0], ["p3", "Tamsin Reedwater", 0]] as const) {
      db.prepare("INSERT INTO people (id, name, handle, title, team, is_admin) VALUES (?, ?, ?, 'Engineer', 'Platform', ?)").run(id, name, id, admin);
    }
    for (const [id, name, kind] of [["c1", "general", "public"], ["c2", "support", "public"], ["c3", "leadership", "private"], ["c4", "p1-p2", "dm"]] as const) {
      db.prepare("INSERT INTO channels (id, name, kind, topic) VALUES (?, ?, ?, '')").run(id, name, kind);
      for (const person of kind === "public" ? ["p1", "p2", "p3"] : ["p1", "p2"]) db.prepare("INSERT INTO memberships (channel_id, person_id) VALUES (?, ?)").run(id, person);
    }
    const say = (id: string, channelId: string, authorId: string, ts: string, text: string, threadId: string | null = null, isRoot = false) =>
      store.insertMessage(db, { id, channelId, authorId, ts: `${ts}T09:00:00.000Z`, text, threadId, isRoot, replyCount: isRoot ? 2 : 0, kind: "message", topic: null, documentId: null });
    say("m1", "c1", "p2", "2024-03-01", "How often should the river probes measure?", "m1", true);
    say("m2", "c1", "p1", "2024-03-02", "Every ten minutes drains the battery.", "m1");
    say("m3", "c1", "p3", "2024-03-03", "Agreed to measure every thirty minutes then.", "m1");
    say("m4", "c1", "p3", "2025-02-01", "The kitchen has new coffee beans.");
    say("m5", "c2", "p2", "2024-05-01", "A customer reports that photo uploads fail.");
    say("m6", "c2", "p3", "2025-06-01", "Another customer asks about photo uploads.");
    say("m7", "c3", "p1", "2025-03-01", "The zebrafinch budget is approved.");
    say("m8", "c4", "p2", "2025-04-01", "Lunch about the zebrafinch on Friday?");
    store.saveThread(db, { id: "m1", channelId: "c1", startedTs: "2024-03-01T09:00:00.000Z", lastTs: "2024-03-03T09:00:00.000Z", messageCount: 3, participants: ["p2", "p1", "p3"], summary: "How often should the river probes measure?", status: "open" });
    db.prepare("INSERT INTO documents (id, channel_id, author_id, ts, title, body) VALUES ('d1', 'c1', 'p1', '2024-03-01T09:00:00.000Z', 'Probe guide', 'River probes measure the water level.')").run();
  });
  return db;
}

export async function indexAll(db: ReturnType<typeof smallCompany>): Promise<void> {
  for (const target of indexTargets(db)) await indexTarget(db, target, () => {});
}
