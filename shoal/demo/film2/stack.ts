/** Starts Reef, the tap and the web app for one recording, on a copy of prepared data, so that a film can be recorded again from the same start. */
import { type ChildProcess, spawn, spawnSync } from "node:child_process";
import { randomBytes } from "node:crypto";
import { cpSync, existsSync, mkdirSync, openSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import path from "node:path";
import { Tap } from "./tap";

const root = path.resolve(import.meta.dirname, "../..");
const keyName = "private-channels";

const freePort = (): Promise<number> => new Promise(resolve => {
  const server = createServer().listen(0, "127.0.0.1", () => { const { port } = server.address() as { port: number }; server.close(() => resolve(port)); });
});

async function answers(url: string, headers: Record<string, string> = {}): Promise<void> {
  for (let attempt = 0; attempt < 300; attempt++) {
    if (await fetch(url, { headers }).then(response => response.ok, () => false)) return;
    await new Promise(resolve => setTimeout(resolve, 200));
  }
  throw new Error(`${url} did not start.`);
}

export interface StackOptions {
  /** Holds `prepared` with both databases, made when missing, and `run`, a copy that this recording changes. */
  data: string;
  /** The built web app, apps/web of a checkout. */
  app: string;
  /** Of the generated company. Prepared data belong to one seed. */
  seed: number;
}

export class Stack {
  private constructor(readonly base: string, readonly tap: Tap, readonly database: string, private readonly env: NodeJS.ProcessEnv, private readonly folder: string) {}
  private reef: ChildProcess | undefined;
  private web: ChildProcess | undefined;

  static async start({ data, app, seed }: StackOptions): Promise<Stack> {
    if (!existsSync(path.join(app, ".next", "BUILD_ID"))) throw new Error(`${app} is not built. Run npm run build there first.`);
    const prepared = path.join(data, "prepared"), folder = path.join(data, "run");
    mkdirSync(data, { recursive: true });
    const [reefPort, tapPort, webPort] = [await freePort(), await freePort(), await freePort()];
    const environment = (place: string): NodeJS.ProcessEnv => ({
      ...process.env, SHOAL_DB: path.join(place, "shoal.db"), REEF_DB: path.join(place, "reef.sqlite3"), SHOAL_BACKUPS: path.join(place, "backups"),
      REEF_API_KEY: process.env.REEF_API_KEY || "local-development-key", REEF_URL: `http://127.0.0.1:${reefPort}`, REEF_KEYS_FILE: path.join(data, "keys.json"),
      // Empty, so that settings in apps/web/.env.local do not decide what the film shows.
      OPENROUTER_API_KEY: process.env.OPENROUTER_API_KEY ?? "", REEF_EMBED_URL: process.env.REEF_EMBED_URL ?? "", REEF_EMBED_MODEL: process.env.REEF_EMBED_MODEL ?? "", SHOAL_PRIVATE_KEY_NAME: "",
    });
    if (!existsSync(path.join(data, "keys.json"))) writeFileSync(path.join(data, "keys.json"), JSON.stringify({ [keyName]: randomBytes(32).toString("base64") }), { mode: 0o600 });

    if (!existsSync(prepared)) {
      const making = path.join(data, "preparing");
      rmSync(making, { recursive: true, force: true });
      mkdirSync(making);
      const maker = new Stack("", new Tap(""), "", environment(making), making);
      try {
        maker.script("generate.ts", "--seed", String(seed));
        maker.script("passphrases.ts", "--sample");
        await maker.startReef();
        // Without the key, so that the rebuild in the film moves private channels into encrypted namespaces.
        maker.script("index.ts");
      } finally {
        await maker.stopReef();
      }
      cpSync(making, prepared, { recursive: true });
      rmSync(making, { recursive: true });
    }
    rmSync(folder, { recursive: true, force: true });
    cpSync(prepared, folder, { recursive: true });

    const env = environment(folder);
    const tap = new Tap(env.REEF_URL!);
    const stack = new Stack(`http://127.0.0.1:${webPort}`, tap, env.SHOAL_DB!, env, folder);
    try {
      await stack.startReef();
      await tap.listen(tapPort);
      const log = openSync(path.join(folder, "web.log"), "w");
      stack.web = spawn(process.execPath, [path.resolve(app, "../../node_modules/next/dist/bin/next"), "start", "--hostname", "127.0.0.1", "--port", String(webPort)], {
        cwd: app, env: { ...env, REEF_URL: `http://127.0.0.1:${tapPort}`, SHOAL_PRIVATE_KEY_NAME: keyName }, stdio: ["ignore", log, log],
      });
      await answers(`${stack.base}/api/session`);
    } catch (error) {
      await stack.stop();
      throw error;
    }
    return stack;
  }

  private script(name: string, ...values: string[]): void {
    const { status } = spawnSync(process.execPath, ["--disable-warning=ExperimentalWarning", "--import", "tsx", path.join(root, "scripts", name), ...values], { cwd: root, env: this.env, stdio: ["ignore", "ignore", "inherit"] });
    if (status !== 0) throw new Error(`${name} failed.`);
  }

  async startReef(): Promise<void> {
    const log = openSync(path.join(this.folder, "reef.log"), "a");
    this.reef = spawn(process.execPath, ["--disable-warning=ExperimentalWarning", "--import", "tsx", path.join(root, "scripts", "reef.ts")], { cwd: root, env: this.env, stdio: ["ignore", log, log] });
    await answers(`${this.env.REEF_URL}/v1/namespaces`, { Authorization: `Bearer ${this.env.REEF_API_KEY}` });
  }

  stopReef = (): Promise<void> => stopped(this.reef);

  async stop(): Promise<void> {
    await stopped(this.web);
    await this.stopReef();
    this.tap.close();
  }
}

const stopped = (child: ChildProcess | undefined): Promise<void> => new Promise(resolve => {
  if (!child || child.exitCode !== null || child.signalCode !== null) return resolve();
  child.once("exit", () => resolve());
  child.kill("SIGTERM");
});
